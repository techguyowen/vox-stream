import argparse
import asyncio
import copy
import inspect
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

if __name__ == "__main__" and not __package__:
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "obs_captioner"

if sys.platform == "win32":
    try:
        from .engines.local_whisper import _setup_windows_cuda_dlls
        _setup_windows_cuda_dlls()
    except Exception:
        pass

from .config import load_config, get_config_path, AppConfig
from .audio_capture import AudioCapture, list_audio_devices
from .engines import create_engine
from .history import TranscriptHistory
from .obs import OBSWebSocketClient, CaptionSink
from .twitch_bot import TwitchCaptionBot
from .web import WebOverlayServer
from .updater import UpdateManager
from .subtitle_recorder import SubtitleRecorder
from .scheduler import CaptionScheduler
from .propresenter import ProPresenterClient
from .translator import SubtitleTranslator

logger = logging.getLogger("obs_captioner")


def setup_logging(log_level: str = "INFO"):
    """Configure structured logging."""
    level = getattr(logging, log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] [%(name)s]: %(message)s",
        datefmt="%H:%M:%S",
    )


_win_ctrl_handler_ref = None


def register_shutdown_handlers(loop: asyncio.AbstractEventLoop, shutdown_event: asyncio.Event, signal_handler=None):
    """Register graceful shutdown handlers with signal fallback and Windows SetConsoleCtrlHandler.

    loop.add_signal_handler raises NotImplementedError on Windows (ProactorEventLoop).
    Falls back to signal.signal (SIGINT, SIGTERM, SIGBREAK) calling loop.call_soon_threadsafe.
    On Windows, also registers a SetConsoleCtrlHandler to handle CTRL_CLOSE_EVENT (2),
    CTRL_LOGOFF_EVENT (5), and CTRL_SHUTDOWN_EVENT (6).
    """
    global _win_ctrl_handler_ref
    if signal_handler is None:
        def signal_handler():
            logger.info("Shutdown signal received. Stopping captioner...")
            shutdown_event.set()

    registered = False
    try:
        for s in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(s, signal_handler)
        registered = True
    except (NotImplementedError, AttributeError, Exception):
        registered = False

    if not registered:
        def _sync_signal_handler(signum, frame):
            try:
                loop.call_soon_threadsafe(signal_handler)
            except Exception:
                signal_handler()

        for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
            sig = getattr(signal, sig_name, None)
            if sig is not None:
                try:
                    signal.signal(sig, _sync_signal_handler)
                except Exception:
                    pass

    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            CTRL_HANDLER_T = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

            def _win_ctrl_handler(ctrl_type: int):
                # 2: CTRL_CLOSE_EVENT, 5: CTRL_LOGOFF_EVENT, 6: CTRL_SHUTDOWN_EVENT
                if ctrl_type in (2, 5, 6):
                    logger.info(f"Windows console control event ({ctrl_type}) received. Initiating graceful shutdown...")
                    try:
                        loop.call_soon_threadsafe(signal_handler)
                    except Exception:
                        signal_handler()
                    return True
                return False

            _win_ctrl_handler_ref = CTRL_HANDLER_T(_win_ctrl_handler)
            ctypes.windll.kernel32.SetConsoleCtrlHandler(_win_ctrl_handler_ref, True)
        except Exception as e:
            logger.debug(f"Failed to register Windows SetConsoleCtrlHandler: {e}")

    return signal_handler


async def cleanup_resources(
    memory_watchdog_task=None,
    pipeline_task=None,
    scheduler=None,
    propresenter_client=None,
    twitch_bot=None,
    subtitle_recorder=None,
    engine=None,
    audio_capture=None,
    sink=None,
    obs_client=None,
    web_server=None,
    tray_app=None,
    config=None,
    is_restart: bool = False,
    translator=None,
    history=None,
):
    """Gracefully stop and flush all captioning pipeline resources."""
    logger.info("Cleaning up resources...")
    if memory_watchdog_task:
        memory_watchdog_task.cancel()
        try:
            await asyncio.wait_for(memory_watchdog_task, timeout=0.5)
        except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
            pass
    if pipeline_task:
        pipeline_task.cancel()
        try:
            await asyncio.wait_for(pipeline_task, timeout=0.8)
        except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
            pass
    if engine:
        try:
            await asyncio.wait_for(engine.stop(), timeout=1.0)
        except Exception as e:
            logger.debug(f"Error stopping engine: {e}")
    if audio_capture:
        try:
            audio_capture.stop()
        except Exception as e:
            logger.debug(f"Error stopping audio capture: {e}")
    if web_server:
        try:
            await asyncio.wait_for(web_server.stop(), timeout=1.5)
        except Exception as e:
            logger.debug(f"Error stopping web server: {e}")
    if scheduler:
        try:
            scheduler.stop()
        except Exception as e:
            logger.debug(f"Error stopping scheduler: {e}")
    if propresenter_client:
        try:
            await asyncio.wait_for(propresenter_client.stop(), timeout=0.8)
        except Exception as e:
            logger.debug(f"Error stopping ProPresenter client: {e}")
    if twitch_bot:
        try:
            await asyncio.wait_for(twitch_bot.stop(), timeout=0.8)
        except Exception as e:
            logger.debug(f"Error stopping Twitch bot: {e}")
    if subtitle_recorder and getattr(subtitle_recorder, "is_recording", False):
        try:
            logger.info("Stopping subtitle recorder and flushing files...")
            subtitle_recorder.stop_recording()
        except Exception as e:
            logger.debug(f"Error stopping subtitle recorder: {e}")
    if sink:
        try:
            await asyncio.wait_for(sink.stop(), timeout=0.8)
        except Exception as e:
            logger.debug(f"Error stopping caption sink: {e}")
    # Close translator(s) AFTER web_server and sink have stopped so no queued
    # asyncio.to_thread(dc.get/set) call can reopen SQLite after close().
    seen_translator_ids = set()
    for t in (
        translator,
        getattr(web_server, "translator", None) if web_server else None,
        getattr(sink, "translator", None) if sink else None,
    ):
        if t is not None and id(t) not in seen_translator_ids:
            seen_translator_ids.add(id(t))
            if hasattr(t, "close"):
                try:
                    t.close()
                except Exception as e:
                    logger.debug(f"Error closing translator: {e}")
    hist_obj = (
        history
        or (getattr(sink, "history", None) if sink else None)
        or (getattr(web_server, "history", None) if web_server else None)
    )
    if hist_obj is not None:
        if hasattr(hist_obj, "close"):
            try:
                hist_obj.close()
            except Exception as e:
                logger.debug(f"Error closing transcript history: {e}")
        elif hasattr(hist_obj, "flush_disk"):
            try:
                hist_obj.flush_disk()
            except Exception as e:
                logger.debug(f"Error flushing transcript history: {e}")
    if obs_client:
        try:
            await asyncio.wait_for(obs_client.close(), timeout=0.8)
        except Exception as e:
            logger.debug(f"Error closing OBS client: {e}")
    if tray_app:
        try:
            tray_app.stop()
        except Exception:
            pass
    try:
        from .hardware import set_os_keep_awake
        set_os_keep_awake(False)
    except Exception as e:
        logger.debug(f"Error resetting keep-awake in cleanup: {e}")
    if not is_restart and getattr(config, "caddy", None) and config.caddy.enabled:
        try:
            from .caddy_manager import stop_caddy
            stop_caddy()
        except Exception as e:
            logger.debug(f"Error stopping Caddy: {e}")
    logger.info("OBS Live Captioner stopped gracefully.")


def get_model_detail(cfg: AppConfig, eng_override: Optional[str] = None) -> str:
    eng = eng_override or cfg.general.engine
    if eng == "vosk":
        model_variant = (cfg.vosk.model_name or "small").strip().lower()
        if model_variant in ("accurate", "large", "en-us-0.22", "vosk-model-en-us-0.22"):
            return "Vosk Accurate (1.8 GB)"
        return "Vosk Small (~40 MB)"
    elif eng == "local_whisper":
        w_size = cfg.local_whisper.model_size or "base.en"
        if w_size == "distil-large-v3":
            w_label = "Distil-Large-v3 (Anti-Hallucination)"
        elif w_size == "large-v3-turbo":
            w_label = "Large-v3-Turbo (SOTA Multilingual)"
        elif w_size == "base.en":
            w_label = "Base.en (Punctuation & Caps)"
        else:
            w_label = w_size
        return f"Faster-Whisper ({w_label})"
    elif eng == "moonshine":
        return f"Moonshine ONNX ({cfg.moonshine.model_name})"
    elif eng == "google_web":
        return "Google Web Speech (Real-Time Cloud • Free)"
    elif eng == "google_stt":
        return f"Google Cloud Speech v2 ({cfg.google_stt.model or 'latest_long'})"
    elif eng == "gemini_live":
        from .gemini_models import format_gemini_model_display_name
        model_id = (cfg.gemini_live.model or "gemini-transcribe-live-1").strip()
        return f"{format_gemini_model_display_name(model_id)} ({model_id})"
    elif eng in ("bandwidth", "labs.bandwidth.com", "bandwidth_labs"):
        return "Bandwidth Labs Live STT (Real-Time Cloud)"
    elif eng in ("sherpa", "sherpa_onnx", "zipformer"):
        return f"Sherpa-ONNX Zipformer ({cfg.sherpa.model_name})"
    elif eng in ("parakeet", "nemo", "nemo_parakeet", "fastconformer"):
        p_model = cfg.parakeet.model_name or "parakeet-fastconformer-large-24500"
        if "24500" in p_model:
            p_name = "FastConformer Large (24,500h CTC)"
        elif "tdt" in p_model:
            p_name = "Parakeet-TDT 0.6B (Transducer)"
        elif "large" in p_model:
            p_name = "Conformer Large int8"
        elif "medium" in p_model or "nemo" in p_model:
            p_name = "Conformer Medium int8"
        else:
            p_name = p_model
        return f"NVIDIA Parakeet ({p_name})"
    elif eng in ("sensevoice", "funasr"):
        return f"SenseVoice ({cfg.sensevoice.model_name} • Device: {cfg.sensevoice.device})"
    return eng


def get_app_status(
    config: Optional[AppConfig] = None,
    engine=None,
    fallback_active: bool = False,
    is_paused: bool = False,
    obs_client=None,
    audio_capture=None,
    initialized: bool = False,
    is_switching_engine: bool = False,
    engine_switch_status: str = "",
    engine_switch_target: str = "",
    engine_switch_error=None,
    sink=None,
    history=None,
) -> dict:
    if config is None:
        from .config import AppConfig
        config = AppConfig()
    from .hardware import get_ram_usage_mb, get_gpu_info
    sink_obj = sink
    hist_obj = history
    gpu_data = get_gpu_info(getattr(config.general, "preferred_gpu", "auto"))
    fallback_target = getattr(config.general, "fallback_engine", "vosk")
    active_eng = fallback_target if fallback_active else config.general.engine
    actual_model_detail = get_model_detail(config, eng_override=active_eng)
    return {
        "is_running": not is_paused,
        "obs_connected": obs_client.is_connected if obs_client else False,
        "audio_level_db": audio_capture.current_rms_db if audio_capture else -100.0,
        "audio_recovering": bool(audio_capture.is_recovering) if audio_capture else False,
        "audio_device": audio_capture.device_info.get("name") if (audio_capture and audio_capture.device_info) else "Default",
        "engine": active_eng,
        "primary_engine": config.general.engine,
        "engine_name": engine.name if engine else active_eng,
        "gemini_ping_ms": getattr(engine, "current_ping_ms", None) if engine else None,
        "model_detail": actual_model_detail,
        "fallback_active": bool(fallback_active),
        "fallback_engine": getattr(config.general, "fallback_engine", "vosk"),
        "enable_auto_fallback": getattr(config.general, "enable_auto_fallback", True),
        "engine_initialized": bool(initialized and (engine is not None)),
        "is_streaming": bool(engine and getattr(engine, "is_running", False) and not is_paused),
        "is_switching_engine": is_switching_engine,
        "engine_switch_status": engine_switch_status,
        "engine_switch_target": engine_switch_target,
        "engine_switch_error": engine_switch_error,
        "last_caption_time": getattr(sink_obj, "_last_caption_time", 0.0) if sink_obj else 0.0,
        "total_captions": len(hist_obj.entries) if hist_obj else 0,
        "ram_usage_mb": get_ram_usage_mb(),
        "gpu": gpu_data,
        "gpu_info": gpu_data,
        "preferred_gpu": getattr(config.general, "preferred_gpu", "auto"),
    }


_module_get_app_status = get_app_status
_module_get_model_detail = get_model_detail


def _should_reload_engine(
    new_cfg: AppConfig,
    *,
    active_engine_type: str,
    active_preferred_gpu: str,
    active_vosk_model: str,
    active_whisper_model: str,
    active_moonshine_model: str,
    active_gemini_key: str,
    active_gemini_model: str,
    active_bandwidth_key: str,
    active_sherpa_model: str,
    active_sherpa_path: str,
    active_sherpa_threads: int,
    active_sherpa_device: str,
    active_parakeet_model: str,
    active_parakeet_device: str,
    active_parakeet_threads: int,
    active_sensevoice_model: str,
    active_sensevoice_device: str,
    active_sensevoice_threads: int,
    active_sensevoice_events: bool,
    active_sensevoice_language: str,
    active_interpreter_mode: bool,
    active_translation_target: str,
    fallback_active: bool,
    engine_switch_error: Any = None,
    initialized: bool = True,
    engine: Any = object(),
) -> bool:
    """Return True if a config update requires reloading/switching the active STT engine.

    While emergency fallback is active, unrelated config updates (e.g. overlay style,
    OBS, or audio) must NOT tear down the working fallback engine or retry on stale
    engine_switch_error. Only explicit engine/model/GPU/API-key/interpreter changes
    should trigger a reload during fallback.
    """
    engine_settings_changed = (
        new_cfg.general.engine != active_engine_type
        or (getattr(new_cfg.general, "preferred_gpu", "auto") != active_preferred_gpu)
        or (new_cfg.general.engine == "vosk" and new_cfg.vosk.model_name != active_vosk_model)
        or (new_cfg.general.engine == "local_whisper" and new_cfg.local_whisper.model_size != active_whisper_model)
        or (new_cfg.general.engine == "moonshine" and new_cfg.moonshine.model_name != active_moonshine_model)
        or (
            new_cfg.general.engine == "gemini_live"
            and (
                new_cfg.gemini_live.api_key != active_gemini_key
                or new_cfg.gemini_live.model != active_gemini_model
            )
        )
        or (new_cfg.general.engine == "bandwidth" and new_cfg.bandwidth.api_key != active_bandwidth_key)
        or (
            new_cfg.general.engine in ("sherpa", "sherpa_onnx", "zipformer")
            and (
                new_cfg.sherpa.model_name != active_sherpa_model
                or new_cfg.sherpa.model_path != active_sherpa_path
                or new_cfg.sherpa.num_threads != active_sherpa_threads
                or new_cfg.sherpa.device != active_sherpa_device
            )
        )
        or (
            new_cfg.general.engine in ("parakeet", "nemo", "nemo_parakeet", "fastconformer")
            and (
                new_cfg.parakeet.model_name != active_parakeet_model
                or new_cfg.parakeet.device != active_parakeet_device
                or new_cfg.parakeet.num_threads != active_parakeet_threads
            )
        )
        or (
            new_cfg.general.engine in ("sensevoice", "funasr")
            and (
                new_cfg.sensevoice.model_name != active_sensevoice_model
                or new_cfg.sensevoice.device != active_sensevoice_device
                or new_cfg.sensevoice.num_threads != active_sensevoice_threads
                or new_cfg.sensevoice.detect_events != active_sensevoice_events
                or new_cfg.sensevoice.language != active_sensevoice_language
            )
        )
        or (
            new_cfg.general.engine == "gemini_live"
            and (
                getattr(new_cfg.translation, "interpreter_mode", False) != active_interpreter_mode
                or (
                    getattr(new_cfg.translation, "interpreter_mode", False)
                    and getattr(new_cfg.translation, "target_language", "es") != active_translation_target
                )
            )
        )
    )
    if fallback_active and engine is not None:
        return engine_settings_changed
    return (
        engine_settings_changed
        or (engine_switch_error is not None)
        or (not initialized)
        or (engine is None)
    )


async def main_async(args):
    """Main async execution loop."""
    config: AppConfig = load_config(args.config)

    # CLI Overrides
    if args.engine:
        config.general.engine = args.engine
    if args.device_index is not None:
        config.audio.device_index = args.device_index
    if args.device_name:
        config.audio.device_name_filter = args.device_name
    if args.no_obs:
        config.obs.enabled = False
    if args.no_overlay:
        config.overlay.enabled = False
    if getattr(args, "caddy", False):
        if not getattr(config, "caddy", None):
            from .config import CaddyConfig
            config.caddy = CaddyConfig()
        config.caddy.enabled = True

    setup_logging(config.general.log_level)
    logger = logging.getLogger("obs_captioner")
    logger.info("==================================================")
    logger.info("   OBS Real-Time Live Captioner Suite")
    logger.info(f"   Engine: {config.general.engine}")
    logger.info(f"   Censor Mode: {config.censor.mode} (Enabled: {config.censor.enabled})")
    logger.info(f"   Language: {config.general.language}")
    logger.info("==================================================")

    # Shared Transcript History (rolling session transcript persisted across hot-restarts)
    if getattr(config.general, "persist_session_transcript", True):
        session_dir = Path(get_config_path()).resolve().parent / "transcripts"
        session_file = session_dir / f"session_{time.strftime('%Y-%m-%d')}.jsonl"
        history = TranscriptHistory(persist_path=session_file)
    else:
        history = TranscriptHistory()

    # Synchronized Subtitle Sidecar Recorder (.srt / .vtt)
    subtitle_recorder = SubtitleRecorder(
        enabled=getattr(config.obs, "auto_record_subtitles", True),
        output_format=getattr(config.obs, "record_subtitles_format", "srt"),
        output_dir=getattr(config.obs, "record_subtitles_directory", ""),
    )

    # 1. Initialize OBS WebSocket Client
    obs_client = None
    if config.obs.enabled:
        obs_client = OBSWebSocketClient(config.obs)
        await obs_client.connect()

    # 2. State & Control references
    audio_capture = AudioCapture(config.audio)
    shared_translator = SubtitleTranslator(
        config.translation,
        api_key_resolver=lambda: (
            getattr(config.gemini_live, "api_key", "")
            or getattr(config.summary, "gemini_api_key", "")
        ),
    )
    sink = None
    engine = None
    initialized = False
    pipeline_task = None
    loop = asyncio.get_running_loop()
    is_paused = False
    auto_muted_by_automation = False
    is_restart = False
    is_switching_engine = False
    engine_lock = asyncio.Lock()
    shutdown_event = asyncio.Event()
    scheduler = None  # CaptionScheduler – initialized after on_start/on_stop callbacks are defined

    def get_model_detail(cfg: AppConfig, eng_override: Optional[str] = None) -> str:
        return _module_get_model_detail(cfg, eng_override=eng_override)

    engine_switch_status = ""
    engine_switch_target = ""
    engine_switch_error = None
    fallback_active = False
    is_streaming_in_pipeline = False

    def wire_engine_callbacks(eng):
        if web_server is not None:
            web_server.engine = eng
        if eng and hasattr(eng, "on_audio_data") and web_server:
            eng.on_audio_data = web_server.broadcast_translated_audio
        if eng and hasattr(eng, "on_ping"):
            def _on_gemini_ping(ping_ms: float):
                if web_server:
                    try:
                        asyncio.run_coroutine_threadsafe(
                            web_server.broadcast_control({
                                "type": "gemini_ping",
                                "ping_ms": ping_ms,
                            }),
                            loop,
                        )
                    except Exception:
                        pass
            eng.on_ping = _on_gemini_ping

    def get_app_status():
        return _module_get_app_status(
            config=config,
            engine=engine,
            fallback_active=fallback_active,
            is_paused=is_paused,
            obs_client=obs_client,
            audio_capture=audio_capture,
            initialized=initialized,
            is_switching_engine=is_switching_engine,
            engine_switch_status=engine_switch_status,
            engine_switch_target=engine_switch_target,
            engine_switch_error=engine_switch_error,
            sink=sink,
            history=history,
        )

    last_working_config: AppConfig = copy.deepcopy(config)
    active_preferred_gpu = getattr(config.general, "preferred_gpu", "auto")
    active_engine_type = config.general.engine
    active_vosk_model = config.vosk.model_name
    active_whisper_model = config.local_whisper.model_size
    active_moonshine_model = config.moonshine.model_name
    active_gemini_key = config.gemini_live.api_key
    active_gemini_model = config.gemini_live.model
    active_bandwidth_key = config.bandwidth.api_key
    active_sherpa_model = config.sherpa.model_name
    active_sherpa_path = config.sherpa.model_path
    active_sherpa_threads = config.sherpa.num_threads
    active_sherpa_device = config.sherpa.device
    active_parakeet_model = config.parakeet.model_name
    active_parakeet_device = config.parakeet.device
    active_parakeet_threads = config.parakeet.num_threads
    active_sensevoice_model = config.sensevoice.model_name
    active_sensevoice_device = config.sensevoice.device
    active_sensevoice_threads = config.sensevoice.num_threads
    active_sensevoice_events = config.sensevoice.detect_events
    active_sensevoice_language = config.sensevoice.language
    active_interpreter_mode = getattr(config.translation, 'interpreter_mode', False)
    active_translation_target = getattr(config.translation, 'target_language', 'es')
    propresenter_client = None  # Created after the web server starts; stays None until then.

    def _sync_active_engine_tracking(cfg: AppConfig) -> None:
        nonlocal active_preferred_gpu, active_engine_type, active_vosk_model, active_whisper_model, active_moonshine_model
        nonlocal active_gemini_key, active_gemini_model, active_bandwidth_key
        nonlocal active_sherpa_model, active_sherpa_path, active_sherpa_threads, active_sherpa_device
        nonlocal active_parakeet_model, active_parakeet_device, active_parakeet_threads
        nonlocal active_sensevoice_model, active_sensevoice_device, active_sensevoice_threads, active_sensevoice_events, active_sensevoice_language
        nonlocal active_interpreter_mode, active_translation_target
        active_preferred_gpu = getattr(cfg.general, "preferred_gpu", "auto")
        active_engine_type = cfg.general.engine
        active_vosk_model = cfg.vosk.model_name
        active_whisper_model = cfg.local_whisper.model_size
        active_moonshine_model = cfg.moonshine.model_name
        active_gemini_key = cfg.gemini_live.api_key
        active_gemini_model = cfg.gemini_live.model
        active_bandwidth_key = cfg.bandwidth.api_key
        active_sherpa_model = cfg.sherpa.model_name
        active_sherpa_path = cfg.sherpa.model_path
        active_sherpa_threads = cfg.sherpa.num_threads
        active_sherpa_device = cfg.sherpa.device
        active_parakeet_model = cfg.parakeet.model_name
        active_parakeet_device = cfg.parakeet.device
        active_parakeet_threads = cfg.parakeet.num_threads
        active_sensevoice_model = cfg.sensevoice.model_name
        active_sensevoice_device = cfg.sensevoice.device
        active_sensevoice_threads = cfg.sensevoice.num_threads
        active_sensevoice_events = cfg.sensevoice.detect_events
        active_sensevoice_language = cfg.sensevoice.language
        active_interpreter_mode = getattr(cfg.translation, 'interpreter_mode', False)
        active_translation_target = getattr(cfg.translation, 'target_language', 'es')

    async def switch_engine_async(new_cfg: AppConfig, prev_cfg: Optional[AppConfig] = None):
        nonlocal config, last_working_config, engine, initialized, is_switching_engine, engine_switch_status, engine_switch_target, engine_switch_error, fallback_active
        async with engine_lock:
            is_switching_engine = True
            engine_switch_error = None
            restore_cfg = copy.deepcopy(last_working_config or prev_cfg or config)
            was_fallback_active = fallback_active
            target_name = get_model_detail(new_cfg)
            engine_switch_target = target_name
            engine_switch_status = f"Preparing to load {target_name}..."

            async def broadcast_status(text: str, is_err: bool = False):
                nonlocal engine_switch_status, engine_switch_error
                engine_switch_status = text
                if is_err:
                    engine_switch_error = text
                if web_server:
                    await web_server.broadcast_control({
                        "type": "engine_switching_status",
                        "is_switching": is_switching_engine,
                        "status_text": text,
                        "target_engine": new_cfg.general.engine,
                        "target_name": target_name,
                        "is_error": is_err,
                    })

            def status_callback(msg: str):
                logger.info(f"Engine status update: {msg}")
                asyncio.run_coroutine_threadsafe(broadcast_status(msg, is_err="❌" in msg), loop)

            async def _restore_previous_engine():
                nonlocal config, last_working_config, engine, initialized, fallback_active
                try:
                    if was_fallback_active:
                        fb_target = getattr(restore_cfg.general, "fallback_engine", "vosk")
                        if fb_target and fb_target != "none":
                            fallback_eng = create_engine(restore_cfg, override_engine=fb_target)
                        else:
                            fallback_eng = create_engine(restore_cfg)
                    else:
                        fallback_eng = create_engine(restore_cfg)
                    if await fallback_eng.initialize():
                        engine = fallback_eng
                        wire_engine_callbacks(engine)
                        initialized = True
                        fallback_active = was_fallback_active
                        config = copy.deepcopy(restore_cfg)
                        if web_server is not None and getattr(web_server, "config", None) is not None:
                            web_server.config = config
                        last_working_config = copy.deepcopy(restore_cfg)
                        _sync_active_engine_tracking(restore_cfg)
                        logger.info(f"Restored previous engine: {engine.name}")
                    else:
                        try:
                            await fallback_eng.stop()
                        except Exception:
                            pass
                        fallback_active = False
                        initialized = False
                except Exception as fe:
                    logger.warning(f"Could not restore previous engine: {fe}")
                    fallback_active = False
                    initialized = False

            new_eng = None
            try:
                await broadcast_status("Stopping previous recognition engine & releasing RAM...")
                if engine:
                    logger.info(f"Stopping active engine: {engine.name}...")
                    await engine.stop()
                    engine = None
                    # Wait briefly for run_pipeline() to exit start_streaming() and release audio generator
                    wait_deadline = time.monotonic() + 1.0
                    while is_streaming_in_pipeline and time.monotonic() < wait_deadline:
                        await asyncio.sleep(0.05)
                    from .hardware import release_stt_memory
                    release_stt_memory()
                    await asyncio.sleep(0.05)

                await broadcast_status(f"Initializing {target_name} (checking cache / downloading weights)...")
                logger.info(f"Instantiating new STT engine for: {new_cfg.general.engine}...")
                new_eng = create_engine(new_cfg)
                wire_engine_callbacks(new_eng)
                init_ok = await new_eng.initialize(status_callback=status_callback)
                if init_ok:
                    engine = new_eng
                    new_eng = None
                    initialized = True
                    fallback_active = False
                    engine_switch_error = None
                    engine_switch_status = f"✅ {engine.name} ready!"
                    last_working_config = copy.deepcopy(new_cfg)
                    _sync_active_engine_tracking(new_cfg)
                    logger.info(f"✅ STT engine switched to: {engine.name} ({get_model_detail(new_cfg)})")
                    if web_server:
                        await web_server.broadcast_control({
                            "type": "engine_changed",
                            "engine": new_cfg.general.engine,
                            "engine_name": engine.name,
                            "model_detail": get_model_detail(new_cfg),
                        })
                else:
                    err_msg = engine_switch_error or f"Failed to initialize '{target_name}'. See server logs for details."
                    await broadcast_status(err_msg, is_err=True)
                    logger.error(f"Failed to initialize engine '{new_eng.name}'. Restoring previous working engine...")
                    await new_eng.stop()
                    new_eng = None
                    from .hardware import release_stt_memory
                    release_stt_memory()
                    await _restore_previous_engine()
            except Exception as e:
                err_msg = f"Error during engine switch: {e}"
                await broadcast_status(err_msg, is_err=True)
                logger.error(f"Error during engine switch: {e}", exc_info=True)
                if new_eng is not None:
                    try:
                        await new_eng.stop()
                    except Exception:
                        pass
                    new_eng = None
                from .hardware import release_stt_memory
                release_stt_memory()
                await _restore_previous_engine()
            finally:
                is_switching_engine = False
                if web_server:
                    await web_server.broadcast_control({
                        "type": "engine_switching_status",
                        "is_switching": False,
                        "status_text": engine_switch_status,
                        "target_engine": new_cfg.general.engine,
                        "target_name": target_name,
                        "is_error": bool(engine_switch_error),
                    })

    def on_config_updated(new_cfg: AppConfig):
        nonlocal config, last_working_config
        nonlocal active_interpreter_mode, active_translation_target
        nonlocal auto_muted_by_automation, is_paused

        prev_cfg = copy.deepcopy(last_working_config)
        config = new_cfg
        if shared_translator is not None:
            shared_translator.config = new_cfg.translation
        if sink:
            sink.update_config(new_cfg)
        if subtitle_recorder:
            subtitle_recorder.update_config(new_cfg.obs)
        if obs_client:
            obs_client.config = new_cfg.obs
        if propresenter_client is not None:
            was_running = propresenter_client.is_running
            propresenter_client.config = new_cfg.propresenter
            now_enabled = bool(getattr(new_cfg.propresenter, "enabled", False))
            now_auto_mute = bool(getattr(new_cfg.propresenter, "auto_mute_on_lyrics", True))
            # If auto-mute or sync is disabled while currently auto-muted, immediately resume captioning!
            if (not now_enabled or not now_auto_mute) and auto_muted_by_automation and is_paused:
                auto_muted_by_automation = False
                on_start_requested(_from_automation=True)
                logger.info("Presentation auto-mute disabled in settings while muted — resumed captioning.")
            if not now_enabled and was_running:
                logger.info("Presentation sync disabled via config update — stopping ProPresenter/Proclaim client...")
                try:
                    asyncio.run_coroutine_threadsafe(propresenter_client.stop(), loop)
                except Exception as pe:
                    logger.warning(f"Could not stop ProPresenter/Proclaim sync: {pe}")
            elif now_enabled and not was_running:
                logger.info("Presentation sync enabled via config update — starting ProPresenter/Proclaim client...")
                try:
                    asyncio.run_coroutine_threadsafe(propresenter_client.start(), loop)
                except Exception as pe:
                    logger.warning(f"Could not start ProPresenter/Proclaim sync: {pe}")
            elif now_enabled and was_running:
                logger.info("Presentation sync settings updated while running — restarting ProPresenter/Proclaim client...")
                try:
                    async def _restart_presentation():
                        await propresenter_client.stop()
                        await propresenter_client.start()
                    asyncio.run_coroutine_threadsafe(_restart_presentation(), loop)
                except Exception as pe:
                    logger.warning(f"Could not restart ProPresenter/Proclaim sync: {pe}")
        if audio_capture:
            if hasattr(audio_capture, "update_device_async") and loop.is_running():
                fut = asyncio.run_coroutine_threadsafe(
                    audio_capture.update_device_async(new_cfg.audio),
                    loop,
                )
                fut.add_done_callback(
                    lambda f: logger.debug(f"Async audio device update error: {f.exception()}")
                    if not f.cancelled() and f.exception() is not None
                    else None
                )
            else:
                audio_capture.update_device(new_cfg.audio)
        if engine:
            if hasattr(engine, "config"):
                engine.config = new_cfg
            if hasattr(engine, "vad"):
                engine.vad.update_config(new_cfg.audio)
        logger.info("Configuration hot-reloaded.")

        needs_engine_reload = _should_reload_engine(
            new_cfg,
            active_engine_type=active_engine_type,
            active_preferred_gpu=active_preferred_gpu,
            active_vosk_model=active_vosk_model,
            active_whisper_model=active_whisper_model,
            active_moonshine_model=active_moonshine_model,
            active_gemini_key=active_gemini_key,
            active_gemini_model=active_gemini_model,
            active_bandwidth_key=active_bandwidth_key,
            active_sherpa_model=active_sherpa_model,
            active_sherpa_path=active_sherpa_path,
            active_sherpa_threads=active_sherpa_threads,
            active_sherpa_device=active_sherpa_device,
            active_parakeet_model=active_parakeet_model,
            active_parakeet_device=active_parakeet_device,
            active_parakeet_threads=active_parakeet_threads,
            active_sensevoice_model=active_sensevoice_model,
            active_sensevoice_device=active_sensevoice_device,
            active_sensevoice_threads=active_sensevoice_threads,
            active_sensevoice_events=active_sensevoice_events,
            active_sensevoice_language=active_sensevoice_language,
            active_interpreter_mode=active_interpreter_mode,
            active_translation_target=active_translation_target,
            fallback_active=fallback_active,
            engine_switch_error=engine_switch_error,
            initialized=initialized,
            engine=engine,
        )
        active_interpreter_mode = getattr(new_cfg.translation, 'interpreter_mode', False)
        active_translation_target = getattr(new_cfg.translation, 'target_language', 'es')

        if needs_engine_reload:
            logger.info(f"STT engine change requested: {active_engine_type} -> {new_cfg.general.engine}. Hot-switching engine...")
            asyncio.run_coroutine_threadsafe(
                switch_engine_async(copy.deepcopy(new_cfg), prev_cfg=prev_cfg),
                loop,
            )
        elif initialized and engine is not None and not fallback_active:
            last_working_config = copy.deepcopy(new_cfg)

    def on_start_requested(_from_automation: bool = False):
        nonlocal is_paused, auto_muted_by_automation
        if not _from_automation:
            # Manual operator action overrides any automation mute state.
            auto_muted_by_automation = False
        is_paused = False
        try:
            from .hardware import set_os_keep_awake
            set_os_keep_awake(True)
        except Exception as _e:
            logger.debug(f"set_os_keep_awake(True) error: {_e}")
        # Drain any stale audio queued while stopped so the engine
        # doesn't process stale audio on resume.
        try:
            while not audio_capture._queue.empty():
                audio_capture._queue.get_nowait()
        except Exception:
            pass
        logger.info("Captioning started via API.")

    def on_stop_requested(_from_automation: bool = False):
        nonlocal is_paused, auto_muted_by_automation
        if not _from_automation:
            # Manual operator action overrides any automation mute state.
            auto_muted_by_automation = False
        is_paused = True
        try:
            from .hardware import set_os_keep_awake
            set_os_keep_awake(False)
        except Exception as _e:
            logger.debug(f"set_os_keep_awake(False) error: {_e}")
        # CRITICAL: Stop the active cloud engine streaming session immediately
        # to prevent cloud token waste (Gemini Live, Bandwidth, Google STT).
        # run_pipeline() will automatically restart the stream when is_paused becomes False.
        if engine is not None:
            try:
                asyncio.run_coroutine_threadsafe(engine.stop(), loop)
            except Exception as _e:
                logger.debug(f"engine.stop() during pause: {_e}")
        logger.info("Captioning stopped via API — cloud streaming session terminated.")

    def _apply_automation_mute(should_pause: bool, source_label: str):
        """Apply scene/slide automation mute without overriding manual pauses.

        Automation mutes stop the cloud engine (via on_stop_requested) so no
        tokens stream during muted worship scenes/slides, and auto-resume only
        when the pause originated from automation — never overriding an
        operator's manual pause.
        """
        nonlocal auto_muted_by_automation
        if should_pause and not is_paused:
            auto_muted_by_automation = True
            on_stop_requested(_from_automation=True)
            logger.info(f"🔇 Automation muted captioning ({source_label}).")
        elif not should_pause and is_paused and auto_muted_by_automation:
            auto_muted_by_automation = False
            on_start_requested(_from_automation=True)
            logger.info(f"🔊 Automation resumed captioning ({source_label}).")

    def on_restart_requested():
        nonlocal is_restart
        is_restart = True
        logger.info("Application restart triggered via API/Dashboard.")
        shutdown_event.set()

    def on_shutdown_requested():
        nonlocal is_restart
        is_restart = False
        logger.info("Application shutdown triggered via API/Dashboard.")
        shutdown_event.set()

    # 3. Initialize Web Overlay, Dashboard Server, and GitHub Updater
    web_server = None
    updater = UpdateManager(on_restart_requested=on_restart_requested)

    def on_trim_memory() -> float:
        nonlocal engine
        if engine is not None and hasattr(engine, "trim_memory"):
            try:
                engine.trim_memory()
            except Exception as te:
                logger.debug(f"Engine trim_memory error: {te}")
        from .hardware import release_stt_memory
        return release_stt_memory(log_details=True)

    async def _periodic_memory_watchdog():
        """Periodically release cached allocator pages and trim OS working set (especially on Windows)."""
        while not shutdown_event.is_set():
            try:
                await asyncio.sleep(600.0)  # Auto-trim every 10 minutes
                if shutdown_event.is_set():
                    break
                freed = on_trim_memory()
                logger.debug(f"🧹 Periodic memory trim completed (freed {freed:.1f} MB)")
            except asyncio.CancelledError:
                break
            except Exception as me:
                logger.debug(f"Periodic memory trim error: {me}")

    if config.overlay.enabled:
        server_kwargs = dict(
            config=config,
            history=history,
            on_config_updated=on_config_updated,
            on_start_requested=on_start_requested,
            on_stop_requested=on_stop_requested,
            on_restart_requested=on_restart_requested,
            on_shutdown_requested=on_shutdown_requested,
            get_app_status=get_app_status,
            obs_client=obs_client,
            audio_capture=audio_capture,
            updater=updater,
            subtitle_recorder=subtitle_recorder,
            on_trim_memory=on_trim_memory,
        )
        try:
            if "translator" in inspect.signature(WebOverlayServer.__init__).parameters:
                server_kwargs["translator"] = shared_translator
        except (TypeError, ValueError):
            pass

        web_server = WebOverlayServer(**server_kwargs)
        existing_ws_translator = getattr(web_server, "translator", None)
        if existing_ws_translator is not None and existing_ws_translator is not shared_translator:
            if hasattr(existing_ws_translator, "close"):
                try:
                    existing_ws_translator.close()
                except Exception as te:
                    logger.debug(f"Error closing redundant WebOverlayServer translator: {te}")
            web_server.translator = shared_translator
        await web_server.start()

    # 3b. Initialize Caption Scheduler (auto-stop timers & recurring weekly schedules)
    def _scheduler_broadcast(payload: dict):
        if web_server:
            try:
                asyncio.run_coroutine_threadsafe(
                    web_server.broadcast_control(payload),
                    loop,
                )
            except Exception:
                pass

    scheduler = CaptionScheduler(
        scheduler_config=config.scheduler,
        on_stop_callback=on_stop_requested,
        on_start_callback=on_start_requested,
        on_broadcast=_scheduler_broadcast,
    )
    if web_server:
        web_server.scheduler = scheduler
    scheduler.start(loop)

    # Hook VU level meter to broadcast over WebSockets
    if web_server:
        last_meter_broadcast = 0.0

        def on_vu_level(db_level: float):
            nonlocal last_meter_broadcast
            now = loop.time()
            if now - last_meter_broadcast > 0.06:  # ~16 FPS meter updates
                last_meter_broadcast = now
                try:
                    asyncio.run_coroutine_threadsafe(
                        web_server.broadcast_vu_level(db_level),
                        loop,
                    )
                except Exception:
                    pass

        audio_capture.on_level_meter = on_vu_level

    def on_recovery_status(status: str, device_name: str):
        logger.info(f"Audio recovery status changed: status={status}, device='{device_name}'")
        if web_server:
            try:
                asyncio.run_coroutine_threadsafe(
                    web_server.broadcast_control({
                        "type": "audio_recovery_status",
                        "status": status,
                        "device": device_name,
                    }),
                    loop,
                )
            except Exception:
                pass

    # 4. Initialize System Tray Applet (automatic by default on Windows and macOS menu bar)
    tray_app = None
    should_enable_tray = getattr(args, "tray", None)
    if should_enable_tray is None:
        should_enable_tray = getattr(config.general, "tray_icon", True) and sys.platform in ("win32", "darwin")

    if should_enable_tray:
        try:
            from .tray import VoxStreamTray, is_tray_supported
            if is_tray_supported():
                port = config.overlay.port if config.overlay.enabled else 8765
                host = config.overlay.host if config.overlay.enabled else "127.0.0.1"
                tray_app = VoxStreamTray(
                    port=port,
                    host=host,
                    on_pause=on_stop_requested,
                    on_resume=on_start_requested,
                    on_restart=on_restart_requested,
                    on_shutdown=on_shutdown_requested,
                )
                tray_app.start()
            else:
                logger.info("System tray enabled but pystray/Pillow is not installed.")
        except Exception as te:
            logger.warning(f"Could not initialize system tray applet: {te}")

    audio_capture.on_recovery_status = on_recovery_status
    if not audio_capture.start(loop=loop):
        logger.warning("Initial audio capture start returned False; audio watchdog will continue auto-recovery.")

    # 4. Initialize Twitch Chat Bot
    twitch_bot = None
    if config.twitch.enabled:
        twitch_bot = TwitchCaptionBot(config.twitch)
        await twitch_bot.start()

    # 5. Initialize Caption Sink (is_paused gates dispatch so Stop works even
    # while a continuous engine's streaming loop is still running)
    sink = CaptionSink(
        config,
        obs_client=obs_client,
        web_server=web_server,
        history=history,
        twitch_bot=twitch_bot,
        is_paused=lambda: is_paused,
        subtitle_recorder=subtitle_recorder,
        translator=shared_translator,
    )

    # 6. Initialize STT Engine
    try:
        engine = create_engine(config)
        wire_engine_callbacks(engine)
    except Exception as e:
        logger.error(f"Failed to create STT engine: {e}")
        return

    logger.info(f"Initializing {engine.name}...")
    def initial_status_cb(msg: str):
        nonlocal engine_switch_status
        engine_switch_status = msg
        logger.info(f"Engine startup status: {msg}")
        if web_server:
            asyncio.run_coroutine_threadsafe(
                web_server.broadcast_control({
                    "type": "engine_switching_status",
                    "is_switching": True,
                    "status_text": msg,
                    "target_engine": config.general.engine,
                    "target_name": engine.name,
                }),
                loop,
            )

    initialized = await engine.initialize(status_callback=initial_status_cb)
    active_gemini_model = config.gemini_live.model
    if not initialized:
        logger.error(f"Failed to initialize engine '{engine.name}'. Please check API keys / credentials in Dashboard or config.json.")
        fallback_target = getattr(config.general, "fallback_engine", "vosk")
        if (
            getattr(config.general, "enable_auto_fallback", True)
            and fallback_target
            and fallback_target != "none"
            and fallback_target.lower() != (config.general.engine or "").lower()
        ):
            logger.warning(
                f"⚠️ Primary engine '{engine.name}' failed on startup. Activating emergency offline fallback ({fallback_target})..."
            )
            try:
                fallback_eng = create_engine(config, override_engine=fallback_target)
                if await fallback_eng.initialize():
                    if engine:
                        try:
                            await engine.stop()
                        except Exception:
                            pass
                    engine = fallback_eng
                    wire_engine_callbacks(engine)
                    initialized = True
                    fallback_active = True
                    engine_switch_status = f"⚠️ Emergency offline engine active: {engine.name} (Primary offline)"
                    logger.info(f"✅ Emergency offline fallback activated: {engine.name}")
                    try:
                        from .hardware import send_os_notification
                        send_os_notification(
                            "VoxStream Emergency Failover",
                            f"Primary engine '{config.general.engine}' failed on startup. Using offline fallback {engine.name}.",
                            tray_icon=getattr(tray_app, "_icon", None) if tray_app else None,
                        )
                    except Exception:
                        pass
                    if web_server:
                        asyncio.run_coroutine_threadsafe(
                            web_server.broadcast_control({
                                "type": "emergency_fallback_activated",
                                "primary_engine": config.general.engine,
                                "fallback_engine": fallback_target,
                                "fallback_name": engine.name,
                                "fallback_model_detail": get_model_detail(config, eng_override=fallback_target),
                                "status_text": engine_switch_status,
                            }),
                            loop,
                        )
            except Exception as fe:
                logger.error(f"Failed to activate emergency fallback engine '{fallback_target}': {fe}")
    else:
        engine_switch_status = f"✅ {engine.name} ready!"
        if web_server:
            asyncio.run_coroutine_threadsafe(
                web_server.broadcast_control({
                    "type": "engine_switching_status",
                    "is_switching": False,
                    "status_text": engine_switch_status,
                    "target_engine": config.general.engine,
                    "target_name": engine.name,
                }),
                loop,
            )

    # 6. Ensure Audio Capture is active
    if not audio_capture.stream and not audio_capture.is_recovering:
        if not audio_capture.start(loop=loop):
            logger.error("Failed to start audio capture stream.")

    # Hook OBS auto-start / auto-stop events & recording sync
    if obs_client:
        def on_stream_state(active: bool):
            if active and config.obs.auto_start_on_stream:
                logger.info("OBS Streaming started → Captioner active.")
                on_start_requested()
            elif not active and config.obs.auto_stop_on_stream:
                logger.info("OBS Streaming stopped → Auto-stopping captioning (auto_stop_on_stream).")
                on_stop_requested()
                if web_server:
                    asyncio.run_coroutine_threadsafe(
                        web_server.broadcast_control({
                            "type": "auto_stop_triggered",
                            "reason": "obs_stream_stopped",
                            "message": "📡 OBS Streaming stopped — captioning auto-stopped.",
                        }),
                        loop,
                    )

        def on_record_state(active: bool, output_path: str = ""):
            if active and config.obs.auto_start_on_record:
                logger.info(f"OBS Recording started (output: '{output_path}') → Captioner active.")
                on_start_requested()
            elif not active and config.obs.auto_stop_on_record:
                logger.info("OBS Recording stopped → Auto-stopping captioning (auto_stop_on_record).")
                on_stop_requested()
                if web_server:
                    asyncio.run_coroutine_threadsafe(
                        web_server.broadcast_control({
                            "type": "auto_stop_triggered",
                            "reason": "obs_record_stopped",
                            "message": "⏺ OBS Recording stopped — captioning auto-stopped.",
                        }),
                        loop,
                    )

            # Auto synchronized subtitle sidecar (.srt / .vtt)
            if config.obs.auto_record_subtitles and subtitle_recorder:
                if active:
                    subtitle_recorder.start_recording(video_path=output_path)
                else:
                    subtitle_recorder.stop_recording()

        def on_scene_changed(scene_name: str):
            if not config.obs.scene_auto_mute_enabled or not scene_name:
                return
            clean_name = scene_name.strip()
            cur_lower = clean_name.lower()
            muted_scenes = [s.strip().lower() for s in config.obs.scene_muted_names if s.strip()]
            active_scenes = [s.strip().lower() for s in config.obs.scene_active_names if s.strip()]

            should_pause = None
            if muted_scenes and not active_scenes:
                # If only muted scenes specified: pause if in muted scenes, unpause if not
                should_pause = (cur_lower in muted_scenes)
            elif active_scenes and not muted_scenes:
                # If only active scenes specified: unpause if in active scenes, pause if not
                should_pause = (cur_lower not in active_scenes)
            elif muted_scenes and active_scenes:
                # If both specified: prioritize explicit lists
                if cur_lower in muted_scenes:
                    should_pause = True
                elif cur_lower in active_scenes:
                    should_pause = False

            if should_pause is not None:
                was_paused = is_paused
                _apply_automation_mute(should_pause, f"OBS scene '{clean_name}'")
                if was_paused == is_paused:
                    return
                action = "Auto-Muted (Paused)" if is_paused else "Auto-Resumed (Active)"
                logger.info(f"🎬 OBS Scene changed to '{clean_name}' -> Captions {action}.")
                if web_server:
                    asyncio.run_coroutine_threadsafe(
                        web_server.broadcast_control({
                            "type": "obs_scene_auto_mute",
                            "scene_name": clean_name,
                            "is_paused": is_paused,
                        }),
                        loop,
                    )

        obs_client.on_stream_state_changed = on_stream_state
        obs_client.on_record_state_changed = on_record_state
        obs_client.on_scene_changed = on_scene_changed

    # 6b. ProPresenter / Faithlife Proclaim lyrics sync (auto-mute worship slides)
    def on_propresenter_lyrics_changed(is_lyrics: bool, source_label: str):
        if not getattr(config.propresenter, "enabled", False):
            if auto_muted_by_automation and is_paused:
                _apply_automation_mute(False, "presentation sync disabled")
            return

        if is_lyrics:
            if getattr(config.propresenter, "auto_mute_on_lyrics", True):
                _apply_automation_mute(True, f"presentation lyrics ({source_label})")
            elif auto_muted_by_automation and is_paused:
                _apply_automation_mute(False, "auto_mute_on_lyrics disabled")
        else:
            _apply_automation_mute(False, f"presentation lyrics ({source_label})")

        if web_server:
            try:
                asyncio.run_coroutine_threadsafe(
                    web_server.broadcast_control({
                        "type": "propresenter_lyrics_state",
                        "is_lyrics": is_lyrics,
                        "source": source_label,
                        "is_paused": is_paused,
                    }),
                    loop,
                )
            except Exception:
                pass

    def on_presentation_slide_changed(slide_text: str, slide_label: str, source: str):
        if not web_server or not getattr(config, "bible", None) or not config.bible.enabled:
            return
        if not getattr(config.propresenter, "auto_display_scripture_slides", True):
            return
        if propresenter_client and propresenter_client.is_lyrics_slide_active:
            return
        target = f"{slide_label}. {slide_text}".strip()
        if target:
            try:
                asyncio.run_coroutine_threadsafe(
                    web_server.trigger_scripture_lookup(target),
                    loop,
                )
            except Exception:
                pass

    propresenter_client = ProPresenterClient(
        config.propresenter,
        on_lyrics_state_changed=on_propresenter_lyrics_changed,
        on_slide_changed=on_presentation_slide_changed,
    )
    if web_server:
        web_server.propresenter_client = propresenter_client
    if config.propresenter.enabled:
        try:
            await propresenter_client.start()
            logger.info(f"ProPresenter/Proclaim sync enabled (provider={config.propresenter.provider}).")
        except Exception as pe:
            logger.warning(f"Could not start ProPresenter/Proclaim sync: {pe}")

    # 7. Run streaming pipeline
    def signal_handler():
        logger.info("Shutdown signal received. Stopping captioner...")
        shutdown_event.set()

    register_shutdown_handlers(loop, shutdown_event, signal_handler)

    # 7b. Optional Caddy Reverse Proxy supervision
    caddy_cfg = getattr(config, "caddy", None)
    if caddy_cfg and caddy_cfg.enabled:
        from .caddy_manager import start_caddy, is_caddy_running
        if not is_caddy_running(getattr(caddy_cfg, "port_http", 80), getattr(caddy_cfg, "port_https", 443)):
            logger.info("🛡️ [Caddy] Auto-starting reverse proxy with local SSL...")
            c_ok, c_msg = start_caddy()
            if not c_ok:
                logger.warning(f"⚠️ [Caddy] Could not auto-start Caddy: {c_msg}")

    from .hardware import get_local_ip
    from .caddy_manager import is_caddy_running
    lan_ip = get_local_ip()
    port = config.overlay.port or 8765

    caddy_active = is_caddy_running(
        getattr(caddy_cfg, "port_http", 80) if caddy_cfg else 80,
        getattr(caddy_cfg, "port_https", 443) if caddy_cfg else 443,
    )
    caddy_ssl = getattr(caddy_cfg, "ssl", True) if caddy_cfg else True

    logger.info("═" * 60)
    logger.info("🎙️  VoxStream Live Captioner Ready!")
    if caddy_active:
        scheme = "https" if caddy_ssl else "http"
        logger.info(f"👉 Local Dashboard:        {scheme}://127.0.0.1/dashboard")
        logger.info(f"👉 OBS Browser Source:     http://127.0.0.1:{port}/")
        if lan_ip and lan_ip != "127.0.0.1":
            logger.info(f"🌐 Network Dashboard:      {scheme}://{lan_ip}/dashboard")
            logger.info(f"🔒 Secure Stage Display:   {scheme}://{lan_ip}/display")
    else:
        logger.info(f"👉 Local Dashboard:        http://127.0.0.1:{port}/dashboard")
        logger.info(f"👉 OBS Browser Source:     http://127.0.0.1:{port}/")
        if lan_ip and lan_ip != "127.0.0.1":
            logger.info(f"🌐 Network Dashboard:      http://{lan_ip}:{port}/dashboard")
            logger.info(f"📱 Mobile & Stage Display: http://{lan_ip}:{port}/display")
    logger.info("═" * 60)

    if (
        config.overlay.enabled
        and getattr(config.overlay, "auto_open_browser", True)
        and not getattr(args, "no_browser", False)
        and not os.environ.get("PYTEST_CURRENT_TEST")
    ):
        dashboard_url = f"http://127.0.0.1:{port}/dashboard"
        def _open_default_dashboard(url: str = dashboard_url):
            try:
                import webbrowser
                webbrowser.open(url)
            except Exception as _be:
                logger.debug(f"Could not auto-open browser: {_be}")
        threading.Thread(target=_open_default_dashboard, daemon=True).start()

    # Background recovery: if the engine failed its initial startup handshake
    # (e.g. transient network/DNS after reboot or update), keep retrying
    # initialization so the pipeline connects automatically once the network
    # is up instead of stalling forever on `initialized == False`.
    ENGINE_INIT_RETRY_INTERVAL = 5.0

    async def _fallback_recovery_watcher():
        """Probe the primary engine in the background while fallback streams.

        `engine.start_streaming()` blocks for the whole fallback session, so the
        in-loop recovery probe is unreachable while streaming — this watcher
        keeps probing every 15s instead. Restoring the primary stops the
        fallback engine, which lets its `start_streaming()` return so
        `run_pipeline()` loops straight into streaming on the restored primary.
        """
        nonlocal engine, initialized, fallback_active, engine_switch_status, engine_switch_error, last_working_config
        while fallback_active and not is_paused and not shutdown_event.is_set():
            await asyncio.sleep(15.0)
            if not (fallback_active and not is_paused and not shutdown_event.is_set()) or is_switching_engine:
                break
            probe_target = config.general.engine
            probe_eng = None
            try:
                probe_eng = create_engine(config, override_engine=probe_target)
                try:
                    restored = await probe_eng.initialize()
                except asyncio.CancelledError:
                    try:
                        await probe_eng.stop()
                    except Exception:
                        pass
                    probe_eng = None
                    raise
                except Exception:
                    restored = False
                if restored:
                    restored_name = None
                    restored_status = None
                    async with engine_lock:
                        if (
                            not fallback_active
                            or is_paused
                            or shutdown_event.is_set()
                            or is_switching_engine
                            or config.general.engine != probe_target
                        ):
                            break
                        logger.info(f"✅ Primary cloud engine ({probe_target}) is back online! Restoring from emergency fallback...")
                        if engine:
                            try:
                                await engine.stop()
                            except Exception:
                                pass
                        engine = probe_eng
                        probe_eng = None  # Ownership transferred; skip stop in finally.
                        wire_engine_callbacks(engine)
                        initialized = True
                        fallback_active = False
                        engine_switch_error = None
                        last_working_config = copy.deepcopy(config)
                        _sync_active_engine_tracking(config)
                        engine_switch_status = f"✅ {engine.name} restored and ready!"
                        restored_name = engine.name
                        restored_status = engine_switch_status
                        logger.info(f"STT primary restored: {restored_name}")
                    if restored_name is not None:
                        try:
                            from .hardware import send_os_notification
                            send_os_notification(
                                "VoxStream Engine Restored",
                                f"Primary engine ({probe_target}) is back online and restored.",
                                tray_icon=getattr(tray_app, "_icon", None) if tray_app else None,
                            )
                        except Exception:
                            pass
                        if web_server:
                            await web_server.broadcast_control({
                                "type": "emergency_fallback_restored",
                                "primary_engine": probe_target,
                                "primary_name": restored_name,
                                "primary_model_detail": get_model_detail(config, eng_override=probe_target),
                                "status_text": restored_status,
                            })
                        break
            except asyncio.CancelledError:
                break
            except Exception as pe:
                logger.debug(f"Primary engine background probe: {pe}")
            finally:
                if probe_eng is not None:
                    try:
                        await probe_eng.stop()
                    except Exception:
                        pass

    async def run_pipeline():
        nonlocal initialized, engine_switch_status, engine_switch_error, engine, fallback_active, is_streaming_in_pipeline, last_working_config
        last_engine_retry = 0.0
        last_primary_probe = 0.0
        while not shutdown_event.is_set():
            if is_paused or engine is None or is_switching_engine:
                await asyncio.sleep(0.1)
                continue

            # If emergency fallback is active, periodically probe primary engine to restore it
            if fallback_active:
                now = time.monotonic()
                if now - last_primary_probe >= 15.0:
                    last_primary_probe = now
                    probe_target = config.general.engine
                    probe_eng = None
                    try:
                        probe_eng = create_engine(config, override_engine=probe_target)
                        if await probe_eng.initialize():
                            restored_name = None
                            restored_status = None
                            async with engine_lock:
                                if (
                                    fallback_active
                                    and not is_paused
                                    and not shutdown_event.is_set()
                                    and not is_switching_engine
                                    and config.general.engine == probe_target
                                ):
                                    logger.info(f"✅ Primary cloud engine ({probe_target}) is back online! Restoring from emergency fallback...")
                                    if engine:
                                        try:
                                            await engine.stop()
                                        except Exception:
                                            pass
                                    engine = probe_eng
                                    probe_eng = None  # Ownership transferred; skip stop in finally.
                                    wire_engine_callbacks(engine)
                                    initialized = True
                                    fallback_active = False
                                    engine_switch_error = None
                                    last_working_config = copy.deepcopy(config)
                                    _sync_active_engine_tracking(config)
                                    engine_switch_status = f"✅ {engine.name} restored and ready!"
                                    restored_name = engine.name
                                    restored_status = engine_switch_status
                                    logger.info(f"STT primary restored: {restored_name}")
                            if restored_name is not None:
                                try:
                                    from .hardware import send_os_notification
                                    send_os_notification(
                                        "VoxStream Engine Restored",
                                        f"Primary engine ({probe_target}) is back online and restored.",
                                        tray_icon=getattr(tray_app, "_icon", None) if tray_app else None,
                                    )
                                except Exception:
                                    pass
                                if web_server:
                                    await web_server.broadcast_control({
                                        "type": "emergency_fallback_restored",
                                        "primary_engine": probe_target,
                                        "primary_name": restored_name,
                                        "primary_model_detail": get_model_detail(config, eng_override=probe_target),
                                        "status_text": restored_status,
                                    })
                    except asyncio.CancelledError:
                        break
                    except Exception as pe:
                        logger.debug(f"Primary engine probe check: {pe}")
                    finally:
                        if probe_eng is not None:
                            try:
                                await probe_eng.stop()
                            except Exception:
                                pass

            if not initialized:
                now = time.monotonic()
                if now - last_engine_retry >= ENGINE_INIT_RETRY_INTERVAL:
                    last_engine_retry = now
                    target_eng = engine
                    if target_eng is None:
                        await asyncio.sleep(0.5)
                        continue
                    logger.info("Engine not initialized — retrying background initialization...")
                    try:
                        retry_ok = await target_eng.initialize(status_callback=initial_status_cb)
                        if retry_ok:
                            reinit_name = None
                            reinit_status = None
                            async with engine_lock:
                                if (
                                    engine is target_eng
                                    and not is_switching_engine
                                    and not shutdown_event.is_set()
                                ):
                                    initialized = True
                                    engine_switch_error = None
                                    last_working_config = copy.deepcopy(config)
                                    _sync_active_engine_tracking(config)
                                    engine_switch_status = f"✅ {target_eng.name} ready!"
                                    reinit_name = target_eng.name
                                    reinit_status = engine_switch_status
                                    logger.info(f"✅ Engine background re-initialization succeeded: {reinit_name}")
                            if reinit_name is not None and web_server:
                                asyncio.run_coroutine_threadsafe(
                                    web_server.broadcast_control({
                                        "type": "engine_switching_status",
                                        "is_switching": False,
                                        "status_text": reinit_status,
                                        "target_engine": config.general.engine,
                                        "target_name": reinit_name,
                                    }),
                                    loop,
                                )
                        else:
                            fallback_target = getattr(config.general, "fallback_engine", "vosk")
                            if (
                                getattr(config.general, "enable_auto_fallback", True)
                                and fallback_target
                                and fallback_target != "none"
                                and not fallback_active
                            ):
                                logger.warning(f"Primary engine retry failed. Activating emergency fallback ({fallback_target})...")
                                fallback_eng = None
                                try:
                                    fallback_eng = create_engine(config, override_engine=fallback_target)
                                    if await fallback_eng.initialize():
                                        activated_name = None
                                        activated_status = None
                                        async with engine_lock:
                                            if (
                                                engine is target_eng
                                                and not is_switching_engine
                                                and not fallback_active
                                                and not shutdown_event.is_set()
                                            ):
                                                if engine:
                                                    try:
                                                        await engine.stop()
                                                    except Exception:
                                                        pass
                                                engine = fallback_eng
                                                fallback_eng = None  # Ownership transferred.
                                                wire_engine_callbacks(engine)
                                                initialized = True
                                                fallback_active = True
                                                engine_switch_status = f"⚠️ Emergency offline engine active: {engine.name}"
                                                activated_name = engine.name
                                                activated_status = engine_switch_status
                                        if activated_name is not None:
                                            try:
                                                from .hardware import send_os_notification
                                                send_os_notification(
                                                    "VoxStream Emergency Failover",
                                                    f"Primary engine retry failed. Activated emergency fallback ({activated_name}).",
                                                    tray_icon=getattr(tray_app, "_icon", None) if tray_app else None,
                                                )
                                            except Exception:
                                                pass
                                            if web_server:
                                                asyncio.run_coroutine_threadsafe(
                                                    web_server.broadcast_control({
                                                        "type": "emergency_fallback_activated",
                                                        "primary_engine": config.general.engine,
                                                        "fallback_engine": fallback_target,
                                                        "fallback_name": activated_name,
                                                        "fallback_model_detail": get_model_detail(config, eng_override=fallback_target),
                                                        "status_text": activated_status,
                                                    }),
                                                    loop,
                                                )
                                except asyncio.CancelledError:
                                    raise
                                except Exception as fe:
                                    logger.error(f"Failed to activate emergency fallback: {fe}")
                                finally:
                                    if fallback_eng is not None:
                                        try:
                                            await fallback_eng.stop()
                                        except Exception:
                                            pass
                    except asyncio.CancelledError:
                        break
                    except Exception as e:
                        logger.warning(f"Engine background re-initialization error: {e}; will retry.")
                await asyncio.sleep(0.5)
                continue
            current_eng = engine
            try:
                is_streaming_in_pipeline = True
                probe_task = asyncio.create_task(_fallback_recovery_watcher())
                try:
                    await current_eng.start_streaming(
                        audio_stream=audio_capture.stream_generator(),
                        on_transcript=sink.handle_transcript,
                    )
                finally:
                    is_streaming_in_pipeline = False
                    probe_task.cancel()
                    try:
                        await probe_task
                    except (asyncio.CancelledError, Exception):
                        pass
            except asyncio.CancelledError:
                break
            except Exception as e:
                if is_switching_engine or engine is not current_eng:
                    continue
                if getattr(e, "__class__", None).__name__ == "AudioStreamError":
                    logger.error("Audio device lost. Attempting to re-initialize audio capture in 3 seconds...")
                    audio_capture.stop()
                    await asyncio.sleep(3.0)
                    if not audio_capture.start(loop=loop):
                        logger.error("Failed to recover audio capture stream. Will retry.")
                else:
                    logger.error(f"Pipeline error: {e}", exc_info=True)
                    # If primary cloud engine fails during streaming, check auto-fallback
                    fallback_target = getattr(config.general, "fallback_engine", "vosk")
                    if (
                        getattr(config.general, "enable_auto_fallback", True)
                        and fallback_target
                        and fallback_target != "none"
                        and not fallback_active
                    ):
                        logger.warning(f"⚠️ Primary engine failed during streaming. Failing over to {fallback_target}...")
                        fallback_eng = None
                        try:
                            fallback_eng = create_engine(config, override_engine=fallback_target)
                            if await fallback_eng.initialize():
                                activated_name = None
                                activated_status = None
                                async with engine_lock:
                                    if (
                                        not is_switching_engine
                                        and engine is current_eng
                                        and not fallback_active
                                        and not is_paused
                                        and not shutdown_event.is_set()
                                    ):
                                        if engine:
                                            try:
                                                await engine.stop()
                                            except Exception:
                                                pass
                                        engine = fallback_eng
                                        fallback_eng = None  # Ownership transferred.
                                        wire_engine_callbacks(engine)
                                        initialized = True
                                        fallback_active = True
                                        engine_switch_status = f"⚠️ Emergency offline engine active: {engine.name}"
                                        activated_name = engine.name
                                        activated_status = engine_switch_status
                                if activated_name is not None:
                                    try:
                                        from .hardware import send_os_notification
                                        send_os_notification(
                                            "VoxStream Emergency Failover",
                                            f"Primary engine failed during streaming. Activated emergency fallback ({activated_name}).",
                                            tray_icon=getattr(tray_app, "_icon", None) if tray_app else None,
                                        )
                                    except Exception:
                                        pass
                                    if web_server:
                                        asyncio.run_coroutine_threadsafe(
                                            web_server.broadcast_control({
                                                "type": "emergency_fallback_activated",
                                                "primary_engine": config.general.engine,
                                                "fallback_engine": fallback_target,
                                                "fallback_name": activated_name,
                                                "fallback_model_detail": get_model_detail(config, eng_override=fallback_target),
                                                "status_text": activated_status,
                                            }),
                                            loop,
                                        )
                        except asyncio.CancelledError:
                            break
                        except Exception as fe:
                            logger.error(f"Emergency failover error: {fe}")
                        finally:
                            if fallback_eng is not None:
                                try:
                                    await fallback_eng.stop()
                                except Exception:
                                    pass
                await asyncio.sleep(1.0)

    if not is_paused:
        try:
            from .hardware import set_os_keep_awake
            set_os_keep_awake(True)
        except Exception as _e:
            logger.debug(f"Initial keep-awake error: {_e}")

    pipeline_task = asyncio.create_task(run_pipeline())
    memory_watchdog_task = asyncio.create_task(_periodic_memory_watchdog())

    async def cleanup_all():
        try:
            from .hardware import set_os_keep_awake
            set_os_keep_awake(False)
        except Exception as _e:
            logger.debug(f"cleanup_all keep-awake error: {_e}")
        await cleanup_resources(
            memory_watchdog_task=memory_watchdog_task,
            pipeline_task=pipeline_task,
            scheduler=scheduler,
            propresenter_client=propresenter_client,
            twitch_bot=twitch_bot,
            subtitle_recorder=subtitle_recorder,
            engine=engine,
            audio_capture=audio_capture,
            sink=sink,
            obs_client=obs_client,
            web_server=web_server,
            tray_app=tray_app,
            config=config,
            is_restart=is_restart,
            translator=shared_translator,
            history=history,
        )

    # Wait until shutdown requested
    try:
        await shutdown_event.wait()
    except KeyboardInterrupt:
        logger.info("KeyboardInterrupt received.")
    finally:
        try:
            await asyncio.wait_for(cleanup_all(), timeout=5.0)
        except asyncio.TimeoutError:
            logger.warning("Resource cleanup timed out after 5.0s, proceeding with exit.")
        except Exception as e:
            logger.error(f"Error during cleanup: {e}")
    return 42 if is_restart else 0


def main():
    """CLI parsing entry point."""
    parser = argparse.ArgumentParser(description="OBS Real-Time Live Captioner")
    parser.add_argument("--config", "-c", type=str, default=None, help="Path to config.json")
    parser.add_argument("--engine", "-e", type=str, choices=["google_web", "gemini_live", "google_stt", "local_whisper", "vosk", "moonshine", "bandwidth", "sherpa", "parakeet", "sensevoice"], help="Override STT engine")
    parser.add_argument("--device-index", "-d", type=int, default=None, help="Audio input device index")
    parser.add_argument("--device-name", "-n", type=str, default=None, help="Audio input device name filter")
    parser.add_argument("--list-devices", "-l", action="store_true", help="List all available audio input devices and exit")
    parser.add_argument("--no-obs", action="store_true", help="Disable OBS WebSocket client")
    parser.add_argument("--no-overlay", action="store_true", help="Disable Browser Source web overlay")
    parser.add_argument("--caddy", action="store_true", help="Enable Caddy reverse proxy with SSL")
    parser.add_argument("--tray", dest="tray", action="store_true", default=None, help="Enable system tray icon (Windows taskbar / macOS menu bar; default: auto-enabled on Windows and macOS)")
    parser.add_argument("--no-tray", dest="tray", action="store_false", help="Disable system tray icon")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open the dashboard in the default web browser on startup")

    args = parser.parse_args()

    if args.list_devices:
        devices = list_audio_devices()
        print("\nAvailable Audio Input Devices:")
        print("--------------------------------------------------------------------------------")
        print(f"{'Idx':<4} | {'Host API':<18} | {'Channels':<8} | {'Sample Rate':<11} | {'Device Name'}")
        print("--------------------------------------------------------------------------------")
        for d in devices:
            print(f"{d['index']:<4} | {d['hostapi']:<18} | {d['channels']:<8} | {int(d['default_samplerate']):<11} | {d['name']}")
        print("--------------------------------------------------------------------------------\n")
        return

    exit_code = 0
    try:
        exit_code = asyncio.run(main_async(args))
    except KeyboardInterrupt:
        exit_code = 0
    except Exception as e:
        logger.error(f"Fatal error during execution: {e}", exc_info=True)
        exit_code = 1

    if exit_code == 42:
        logger.info("🔄 [VoxStream] Application restart requested. Handing over to launcher...")
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except Exception:
            pass

        restart_cmd = [sys.executable, "-m", "obs_captioner.main"]
        if len(sys.argv) > 1:
            restart_cmd.extend(sys.argv[1:])

        # If running under batch/shell wrapper or GUI launcher, exit with code 42 so parent supervisor restarts cleanly
        is_runner = os.environ.get("VOXSTREAM_RUNNER") in ("bat", "sh", "launcher_gui", "launcher_bat")
        if is_runner:
            os._exit(42)
        elif sys.platform == "win32":
            # Standalone Windows execution without wrapper: spawn delayed replacement process so OS ports/audio handles release first
            detached_flags = 0x00000008 | 0x00000200
            trampoline_code = (
                "import time, subprocess, sys, os; "
                "time.sleep(1.2); "
                "subprocess.Popen(sys.argv[1:], cwd=os.getcwd(), close_fds=True)"
            )
            trampoline_cmd = [
                sys.executable,
                "-c",
                trampoline_code,
                *restart_cmd,
            ]
            try:
                subprocess.Popen(
                    trampoline_cmd,
                    creationflags=detached_flags,
                    close_fds=True,
                    cwd=str(Path(__file__).resolve().parent.parent),
                )
            except Exception as restart_err:
                logger.error(f"Failed to spawn replacement restart process: {restart_err}")
            os._exit(42)
        else:
            # Standalone POSIX execution: re-exec Python process in-place
            try:
                os.execv(sys.executable, restart_cmd)
            except Exception:
                os._exit(42)
    else:
        logger.info("🛑 [VoxStream] Application shutdown complete.")
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except Exception:
            pass
        os._exit(exit_code or 0)


if __name__ == "__main__":
    main()
