"""Hardened Web and WebSocket Server for OBS Browser Source, Dashboard, and REST API."""

import asyncio
import base64
import collections
import hashlib
import inspect
import ipaddress
import json
import logging
import math
import mimetypes
import os
import re
import secrets
import time
import urllib.parse
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Set, Tuple

from aiohttp import web

# Explicit MIME mappings to guard against corrupted Windows registry MIME associations
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("application/json", ".json")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("image/png", ".png")
mimetypes.add_type("image/jpeg", ".jpg")
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("font/woff", ".woff")
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("font/ttf", ".ttf")
mimetypes.add_type("application/manifest+json", ".webmanifest")

from ..config import AppConfig, VocabularyConfig, save_config
from ..audio_capture import list_audio_devices
from ..censor import ContentFilter
from ..history import TranscriptHistory
from ..themes import THEME_PRESETS, get_all_presets
from ..translator import SUPPORTED_LANGUAGES, SubtitleTranslator
from ..summary_engine import SermonSummaryEngine
from ..vocabulary import VocabularyReplacer
from ..model_downloader import ModelDownloadManager
from ..bible_engine import BibleEngine, ScriptureLookupResult
from ..security import (
    SimpleRateLimiter,
    escape_html,
    extract_bearer_token,
    get_header_ci,
    get_query_param,
    is_loopback_ip,
    require_api_auth,
    sanitize_filename,
    sanitize_text,
    validate_censor_term,
)

logger = logging.getLogger("obs_captioner.web")

PUBLIC_CORS_GET_PATHS = frozenset({
    "/api/status",
    "/api/public/config",
    "/api/history",
    "/api/transcript/history",
    "/api/transcript/stats",
    "/api/transcript/export",
    "/api/languages",
    "/api/presets",
    "/api/engine/benchmark",
    "/api/bible/versions",
    "/api/bible/lookup",
    "/api/bible/context",
    "/api/presentation/status",
    "/api/display/qr",
    "/api/qr",
    "/api/caddy/ca.crt",
    "/api/ssl/ca.crt",
    "/api/translate",
})
PUBLIC_CORS_POST_PATHS = frozenset({"/api/translate"})
PUBLIC_STATIC_PWA_EXACT_PATHS = frozenset({
    "/manifest.json",
    "/manifest.webmanifest",
    "/manifest-display.json",
    "/manifest-dashboard.json",
    "/sw.js",
    "/favicon.ico",
    "/apple-touch-icon.png",
    "/apple-touch-icon-precomposed.png",
})


def _is_public_cors_path(path: str, method: str) -> bool:
    m = (method or "GET").upper()
    if not path.startswith("/api/"):
        return path.startswith("/static/") or path in PUBLIC_STATIC_PWA_EXACT_PATHS
    if m in ("GET", "HEAD"):
        return path in PUBLIC_CORS_GET_PATHS
    if m == "POST":
        return path in PUBLIC_CORS_POST_PATHS
    if m == "OPTIONS":
        return path in PUBLIC_CORS_GET_PATHS or path in PUBLIC_CORS_POST_PATHS
    return False


def _strip_port(host_value: str) -> str:
    h = host_value.strip().lower()
    if h.startswith("[") and "]" in h:
        return h[1:h.index("]")]
    if h.count(":") == 1:
        host_part, port_part = h.split(":", 1)
        if port_part.isdigit():
            return host_part
    return h


def _is_cross_origin_blocked(request: web.Request) -> bool:
    """Block cross-origin state-changing requests on non-public /api/* routes (CSRF defense)."""
    if not request.path.startswith("/api/"):
        return False
    if request.method.upper() not in ("POST", "PUT", "DELETE", "PATCH"):
        return False
    if request.path in PUBLIC_CORS_POST_PATHS:
        return False
    origin = get_header_ci(request, "Origin")
    if origin is None:
        return False
    origin_clean = origin.strip()
    if not origin_clean or origin_clean.lower() == "null":
        return True
    parsed_origin = urllib.parse.urlsplit(origin_clean)
    origin_netloc = (parsed_origin.netloc or "").lower()
    origin_hostname = (parsed_origin.hostname or "").lower()
    if not origin_netloc or not origin_hostname:
        return True

    allowed_hosts = set()
    req_host = getattr(request, "host", None)
    if isinstance(req_host, str) and req_host.strip():
        allowed_hosts.add(req_host.strip().lower())
    xfh = get_header_ci(request, "X-Forwarded-Host")
    if xfh:
        xfh_hop = xfh.split(",")[-1].strip().lower()
        if xfh_hop:
            allowed_hosts.add(xfh_hop)

    if origin_netloc in allowed_hosts:
        return False

    # Allow Caddy-proxied default-port Origin matching X-Forwarded-Host hostname
    if xfh:
        xfh_hop = xfh.split(",")[-1].strip().lower()
        scheme = (parsed_origin.scheme or "").lower()
        default_port = parsed_origin.port is None or (
            (scheme == "https" and parsed_origin.port == 443)
            or (scheme == "http" and parsed_origin.port == 80)
        )
        if default_port and origin_hostname == _strip_port(xfh_hop):
            return False

    return True


def is_secret_placeholder(val: Any) -> bool:
    """Returns True if val is a string and represents a secret sentinel or bullet placeholder."""
    if not isinstance(val, str):
        return False
    s = val.strip()
    if not s:
        return False
    return s == "•••" or s in ("•••", "••", "•", "••••", "••••••••", "••••••••••••", "***") or all(c in "•*· " for c in s)


class _FallbackProPresenterClient:
    """In-memory lyrics-slide tracker used when no ProPresenter/Proclaim integration is configured."""

    LYRICS_LABEL_KEYWORDS = (
        "lyric", "verse", "chorus", "bridge", "song", "worship",
        "hymn", "music", "pre-chorus", "prechorus", "anthem", "psalm",
    )

    def __init__(self, config=None):
        self.config = config
        self._slide_text = ""
        self._slide_label = ""
        self._is_lyrics_slide_active = False

    @property
    def is_running(self) -> bool:
        return False

    def get_status(self) -> dict:
        cfg = self.config
        return {
            "enabled": bool(getattr(cfg, "enabled", False)),
            "provider": getattr(cfg, "provider", "propresenter"),
            "is_connected": False,
            "is_lyrics_slide_active": self._is_lyrics_slide_active,
        }

    def update_slide_state(self, slide_text: str = "", slide_label: str = "", source: str = "propresenter") -> bool:
        self._slide_text = slide_text or ""
        self._slide_label = slide_label or ""
        label = (slide_label or "").lower()
        self._is_lyrics_slide_active = bool(slide_text) and any(k in label for k in self.LYRICS_LABEL_KEYWORDS)
        return self._is_lyrics_slide_active

    async def send_proclaim_command(self, command: str, index=None) -> bool:
        return False


class WebOverlayServer:
    """Provides WebSocket and HTTP endpoints for OBS overlay, stage display, and control dashboard."""

    def __init__(
        self,
        config: AppConfig,
        history: Optional[TranscriptHistory] = None,
        on_config_updated: Optional[Callable[[AppConfig], None]] = None,
        on_start_requested: Optional[Callable[[], None]] = None,
        on_stop_requested: Optional[Callable[[], None]] = None,
        on_restart_requested: Optional[Callable[[], None]] = None,
        on_shutdown_requested: Optional[Callable[[], None]] = None,
        get_app_status: Optional[Callable[[], dict]] = None,
        obs_client: Optional[Any] = None,
        audio_capture: Optional[Any] = None,
        updater: Optional[Any] = None,
        subtitle_recorder: Optional[Any] = None,
        on_trim_memory: Optional[Callable[[], float]] = None,
        engine: Optional[Any] = None,
        translator: Optional[SubtitleTranslator] = None,
    ):
        self.config = config
        self.history = history or TranscriptHistory()
        self.on_config_updated = on_config_updated
        self.on_start_requested = on_start_requested
        self.on_stop_requested = on_stop_requested
        self.on_restart_requested = on_restart_requested
        self.on_shutdown_requested = on_shutdown_requested
        self.on_trim_memory = on_trim_memory
        self.get_app_status = get_app_status
        self.obs_client = obs_client
        self.audio_capture = audio_capture
        self.updater = updater
        self.subtitle_recorder = subtitle_recorder
        self.engine = engine  # Active STT engine ref, set by main.py (enables session telemetry)
        self.scheduler = None  # Set by main.py after scheduler is instantiated
        self._updater_task: Optional[asyncio.Task] = None
        if translator is not None:
            self.translator = translator
            self._owns_translator = False
        else:
            self.translator = SubtitleTranslator(
                self.config.translation,
                api_key_resolver=lambda: (
                    getattr(self.config.gemini_live, "api_key", "")
                    or getattr(self.config.summary, "gemini_api_key", "")
                ),
            )
            self._owns_translator = True
        self.server_start_time = time.time()
        self.instance_id = str(uuid.uuid4())[:8]

        if self.subtitle_recorder:
            def _on_rec_status(st: dict):
                try:
                    loop = asyncio.get_event_loop()
                    if loop.is_running():
                        asyncio.run_coroutine_threadsafe(
                            self.broadcast_control({"type": "recording_state_changed", "recording": st}),
                            loop,
                        )
                except Exception:
                    pass
            self.subtitle_recorder.on_status_changed = _on_rec_status

        # Generous: a dashboard (4s poll) + stage display (5s poll) + restart
        # polling from the same IP must not starve each other into 429s.
        self.rate_limiter = SimpleRateLimiter(max_requests=300, window_seconds=60.0)
        self.model_downloader = ModelDownloadManager()
        self.bible_engine = BibleEngine()
        self.summary_engine = SermonSummaryEngine(getattr(self.config, "summary", None), self.history, app_config=self.config)
        self.propresenter_client = None
        self._last_scripture = None
        # Auto-lookup dedup: the same citation auto-triggered again shortly
        # after it was shown (duplicate finals, extension updates, following
        # sentences) must not keep re-broadcasting the same verse card.
        # Manual displays via broadcast_scripture bypass this guard.
        self._last_auto_scripture_key: Optional[str] = None
        self._last_auto_scripture_at: float = 0.0
        self._auto_scripture_dedup_window_sec: float = 45.0
        # Rolling snapshot of recent final caption payloads, replayed to newly
        # connected /ws clients so refreshed views aren't blank until the next utterance.
        self._recent_finals: list = []
        self._max_snapshot_lines = 10
        self._caption_translate_chains: Dict[str, asyncio.Task] = {}
        self._caption_translate_seqs: Dict[str, int] = {}
        self._panic_epoch: int = 0

        @web.middleware
        async def cors_middleware(request, handler):
            if _is_cross_origin_blocked(request):
                return web.json_response({"error": "Cross-origin request blocked"}, status=403)
            is_public = _is_public_cors_path(request.path, request.method)
            if request.method == "OPTIONS":
                response = web.Response(status=204)
                if is_public:
                    response.headers["Access-Control-Allow-Origin"] = "*"
                    response.headers["Access-Control-Allow-Methods"] = (
                        "GET, POST, OPTIONS" if request.path in PUBLIC_CORS_POST_PATHS else "GET, HEAD, OPTIONS"
                    )
                    response.headers["Access-Control-Allow-Headers"] = (
                        "Content-Type, Authorization, X-API-Key"
                        if request.path in PUBLIC_CORS_POST_PATHS
                        else "Content-Type"
                    )
                return response

            response = await handler(request)
            if is_public and not getattr(response, "prepared", False) and not isinstance(response, web.WebSocketResponse):
                response.headers["Access-Control-Allow-Origin"] = "*"
                response.headers["Access-Control-Allow-Methods"] = (
                    "GET, POST, OPTIONS" if request.path in PUBLIC_CORS_POST_PATHS else "GET, HEAD, OPTIONS"
                )
                response.headers["Access-Control-Allow-Headers"] = (
                    "Content-Type, Authorization, X-API-Key"
                    if request.path in PUBLIC_CORS_POST_PATHS
                    else "Content-Type"
                )
            if request.method in ("GET", "HEAD") and request.path.startswith("/static/") and "Cache-Control" not in response.headers:
                response.headers["Cache-Control"] = "no-cache"
            return response

        self.app = web.Application(middlewares=[cors_middleware])
        self.runner: web.AppRunner = None
        self.site: web.TCPSite = None
        self.caption_sockets: Dict[web.WebSocketResponse, str] = {}
        self.socket_roles: Dict[web.WebSocketResponse, str] = {}
        self.control_sockets: Set[web.WebSocketResponse] = set()
        self.caption_queues: Dict[web.WebSocketResponse, asyncio.Queue] = {}
        self.caption_tasks: Dict[web.WebSocketResponse, asyncio.Task] = {}
        self._snapshot_tasks: Set[asyncio.Task] = set()
        self._status_cache: collections.OrderedDict[str, Tuple[float, dict]] = collections.OrderedDict()
        self._status_cache_max_entries: int = 64
        self._status_cache_ttl: float = 2.0
        self._status_push_task: Optional[asyncio.Task] = None
        self._status_push_interval: float = 2.0
        self._last_broadcast_display_status: Optional[dict] = None
        self._last_vu_db: float = -100.0
        self._display_asset_version_cache: Optional[Tuple[tuple, str]] = None
        self._display_html_cache: Optional[Tuple[Tuple[int, int, str], str]] = None

        self._setup_routes()

    @property
    def _caption_translate_chain(self) -> Optional[asyncio.Future]:
        pending = [t for t in self._caption_translate_chains.values() if t and not t.done()]
        if not pending:
            return None
        if len(pending) == 1:
            return pending[0]
        return asyncio.gather(*pending, return_exceptions=True)

    @_caption_translate_chain.setter
    def _caption_translate_chain(self, value: Optional[asyncio.Task]):
        if value is None:
            self._caption_translate_chains.clear()
        else:
            self._caption_translate_chains["_default"] = value

    async def _translate_with_status(
        self,
        text: str,
        target_lang: str,
        source_lang: Optional[str] = None,
        provider_override: Optional[str] = None,
        per_request_timeout: Optional[float] = None,
    ) -> Tuple[str, bool]:
        """Translate text via self.translator while honoring test-monkeypatched translate_to_language."""
        clean = (text or "").strip()
        if not clean:
            return "", False
        tr = getattr(self, "translator", None)
        if tr is None:
            return clean, False

        tr_dict = getattr(tr, "__dict__", {})
        use_with_status = False
        if "translate_with_status" in tr_dict:
            use_with_status = True
        elif "translate_to_language" in tr_dict:
            use_with_status = False
        elif isinstance(tr, SubtitleTranslator):
            use_with_status = True
        else:
            from unittest.mock import NonCallableMock
            if not isinstance(tr, NonCallableMock) and callable(getattr(tr, "translate_with_status", None)):
                use_with_status = True

        if use_with_status:
            status_kwargs: Dict[str, Any] = {
                "target_lang": target_lang,
                "source_lang": source_lang or "auto",
                "provider_override": provider_override,
            }
            if per_request_timeout is not None:
                try:
                    sig = inspect.signature(tr.translate_with_status)
                    params = sig.parameters
                    accepts_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
                    if accepts_var_kw or "per_request_timeout" in params:
                        status_kwargs["per_request_timeout"] = per_request_timeout
                except (TypeError, ValueError):
                    pass
            res = await tr.translate_with_status(clean, **status_kwargs)
            if isinstance(res, tuple) and len(res) == 2:
                out_text, did_tr = res
                return (out_text if isinstance(out_text, str) and out_text else clean), bool(did_tr)
            if isinstance(res, str) and res.strip():
                return res.strip(), res.strip() != clean
            return clean, False

        fn = getattr(tr, "translate_to_language", None)
        if not callable(fn):
            return clean, False

        call_kwargs: Dict[str, Any] = {"target_lang": target_lang}
        if source_lang is not None or provider_override is not None:
            try:
                sig = inspect.signature(fn)
                params = sig.parameters
                accepts_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
                if source_lang is not None and (accepts_var_kw or "source_lang" in params):
                    call_kwargs["source_lang"] = source_lang
                if provider_override is not None and (accepts_var_kw or "provider_override" in params):
                    call_kwargs["provider_override"] = provider_override
            except (TypeError, ValueError):
                if provider_override is not None:
                    call_kwargs["provider_override"] = provider_override

        translated = await fn(clean, **call_kwargs)
        if not isinstance(translated, str) or not translated.strip():
            return clean, False
        t_clean = translated.strip()
        if t_clean == clean:
            return clean, False
        return t_clean, True

    def _client_ip(self, request: web.Request) -> str:
        raw_remote = getattr(request, "remote", None)
        remote = raw_remote if isinstance(raw_remote, str) and raw_remote else "127.0.0.1"
        caddy_cfg = getattr(self.config, "caddy", None)
        caddy_enabled = bool(getattr(caddy_cfg, "enabled", False)) if caddy_cfg else False
        if (remote in ("127.0.0.1", "::1") or raw_remote is None) and caddy_enabled:
            xff = get_header_ci(request, "X-Forwarded-For")
            if xff:
                hops = [h.strip() for h in xff.split(",") if h.strip()]
                if hops:
                    return hops[-1]
        return remote

    def _check_auth(self, request: web.Request) -> bool:
        api_key = getattr(getattr(self.config, "api", None), "api_key", "") or ""
        return require_api_auth(api_key, allow_loopback_when_unset=True)(request)

    def _check_operator_auth(self, request: web.Request) -> bool:
        """Two-tier access: full API key OR limited operator PIN."""
        if self._check_auth(request):
            return True
        pin = getattr(getattr(self.config, "api", None), "operator_pin", "") or ""
        if not pin:
            return False
        pin_bytes = pin.encode("utf-8")
        candidates = (
            extract_bearer_token(request),
            get_header_ci(request, "X-Operator-Pin") or "",
            get_header_ci(request, "X-API-Key") or "",
            get_query_param(request, "pin"),
            get_query_param(request, "api_key"),
        )
        for raw in candidates:
            supplied = raw.strip()
            if not supplied:
                continue
            try:
                if secrets.compare_digest(supplied.encode("utf-8"), pin_bytes):
                    return True
            except Exception:
                pass
        return False

    def _make_filter(self) -> ContentFilter:
        return ContentFilter(self.config.censor, church_mode=getattr(self.config.general, "church_mode", True))

    def _setup_routes(self):
        static_dir = Path(__file__).parent / "static"
        
        # HTML Pages with comprehensive aliases
        for path in ("/", "/index", "/index.html", "/overlay", "/overlay.html"):
            self.app.router.add_get(path, self._handle_index)

        for path in ("/bible", "/bible/", "/bible.html"):
            self.app.router.add_get(path, self._handle_bible_page)
        
        for path in ("/dashboard", "/dashboard/", "/dashboard.html", "/dock", "/dock/", "/settings", "/settings/", "/control"):
            self.app.router.add_get(path, self._handle_dashboard)

        for path in ("/display", "/display/", "/display.html", "/monitor", "/monitor/", "/stage", "/confidence"):
            self.app.router.add_get(path, self._handle_display)

        for path in ("/operator", "/operator/", "/operator.html", "/mobile", "/mobile/", "/remote", "/remote/"):
            self.app.router.add_get(path, self._handle_operator_page)

        # Favicons & Icons
        self.app.router.add_get("/favicon.ico", self._handle_favicon)
        self.app.router.add_get("/apple-touch-icon.png", self._handle_apple_touch_icon)
        self.app.router.add_get("/apple-touch-icon-precomposed.png", self._handle_apple_touch_icon)

        # Progressive Web App (PWA) Manifest & Service Worker
        self.app.router.add_get("/manifest.json", self._handle_manifest)
        self.app.router.add_get("/manifest.webmanifest", self._handle_manifest)
        self.app.router.add_get("/manifest-display.json", self._handle_manifest_display)
        self.app.router.add_get("/manifest-dashboard.json", self._handle_manifest_dashboard)
        self.app.router.add_get("/sw.js", self._handle_service_worker)
        
        # WebSockets
        self.app.router.add_get("/ws", self._handle_caption_ws)
        self.app.router.add_get("/ws/bible", self._handle_caption_ws)
        self.app.router.add_get("/ws/stage", self._handle_caption_ws)
        self.app.router.add_get("/api/control/ws", self._handle_control_ws)
        self.app.router.add_get("/api/audio/stream", self._handle_audio_stream_ws)
        self.app.router.add_post("/api/audio/chunk", self._handle_audio_chunk_post)

        # REST API Routes
        self.app.router.add_get("/api/status", self._handle_get_status)
        self.app.router.add_get("/api/config", self._handle_get_config)
        self.app.router.add_get("/api/public/config", self._handle_get_public_config)
        self.app.router.add_post("/api/config", self._handle_post_config)
        self.app.router.add_get("/api/devices", self._handle_get_devices)
        self.app.router.add_get("/api/audio/devices", self._handle_get_devices)
        self.app.router.add_get("/api/hardware/gpus", self._handle_get_hardware_gpus)
        self.app.router.add_get("/api/presets", self._handle_get_presets)
        self.app.router.add_post("/api/presets/apply", self._handle_apply_preset)
        self.app.router.add_post("/api/presets/save", self._handle_save_preset)
        self.app.router.add_post("/api/presets/delete", self._handle_delete_preset)
        self.app.router.add_get("/api/languages", self._handle_get_languages)
        self.app.router.add_get("/api/engine/benchmark", self._handle_get_benchmark)
        self.app.router.add_post("/api/engine/reset_tokens", self._handle_reset_token_usage)
        
        # Control Endpoints
        self.app.router.add_post("/api/control/start", self._handle_control_start)
        self.app.router.add_post("/api/control/stop", self._handle_control_stop)
        self.app.router.add_post("/api/control/toggle", self._handle_control_toggle)
        self.app.router.add_post("/api/control/panic", self._handle_control_panic)
        self.app.router.add_post("/api/control/restart", self._handle_control_restart)
        self.app.router.add_post("/api/control/shutdown", self._handle_control_shutdown)
        self.app.router.add_post("/api/control/reopen-screen", self._handle_control_reopen_screen)
        self.app.router.add_post("/api/control/restore-display", self._handle_control_reopen_screen)

        # Auto-Stop Scheduler API
        self.app.router.add_get("/api/scheduler/status", self._handle_scheduler_status)
        self.app.router.add_post("/api/scheduler/timer", self._handle_scheduler_set_timer)
        self.app.router.add_post("/api/scheduler/timer/cancel", self._handle_scheduler_cancel_timer)
        self.app.router.add_get("/api/scheduler/schedules", self._handle_scheduler_get_schedules)
        self.app.router.add_post("/api/scheduler/schedules", self._handle_scheduler_post_schedule)
        self.app.router.add_delete("/api/scheduler/schedules/{schedule_id}", self._handle_scheduler_delete_schedule)
        self.app.router.add_post("/api/scheduler/config", self._handle_scheduler_update_config)


        # OBS Projector & Display Automation
        self.app.router.add_get("/api/obs/status", self._handle_get_obs_status)
        self.app.router.add_post("/api/obs/reconnect", self._handle_post_obs_reconnect)
        self.app.router.add_post("/api/obs/projector/open", self._handle_open_projector)
        self.app.router.add_get("/api/obs/monitors", self._handle_get_monitors)
        self.app.router.add_get("/api/obs/scenes", self._handle_get_scenes)
        
        # Transcript, Chapters, Summary, Translation & Export
        self.app.router.add_get("/api/transcript/history", self._handle_get_history)
        self.app.router.add_get("/api/history", self._handle_get_history)
        self.app.router.add_post("/api/transcript/clear", self._handle_clear_history)
        self.app.router.add_post("/api/history/clear", self._handle_clear_history)
        self.app.router.add_get("/api/transcript/stats", self._handle_get_transcript_stats)
        self.app.router.add_get("/api/transcript/chapters", self._handle_get_chapters)
        self.app.router.add_get("/api/transcript/ai-chapters", self._handle_ai_chapters)
        self.app.router.add_post("/api/transcript/ai-chapters", self._handle_ai_chapters)
        self.app.router.add_get("/api/transcript/summary", self._handle_sermon_summary)
        self.app.router.add_post("/api/transcript/summary", self._handle_sermon_summary)
        self.app.router.add_get("/api/transcript/summary/status", self._handle_summary_status)
        self.app.router.add_get("/api/transcript/export", self._handle_export_transcript)
        self.app.router.add_get("/api/translate", self._handle_translate_text)
        self.app.router.add_post("/api/translate", self._handle_translate_text)
        self.app.router.add_post("/api/translation/prewarm", self._handle_translation_prewarm)
        self.app.router.add_get("/api/translation/stats", self._handle_translation_stats)
        
        # Filter Management CRUD
        self.app.router.add_get("/api/filter/state", self._handle_filter_state)
        self.app.router.add_post("/api/filter/test", self._handle_filter_test)
        self.app.router.add_post("/api/filter/blacklist/add", self._handle_add_blacklist)
        self.app.router.add_post("/api/filter/blacklist/remove", self._handle_remove_blacklist)
        self.app.router.add_post("/api/filter/whitelist/add", self._handle_add_whitelist)
        self.app.router.add_post("/api/filter/whitelist/remove", self._handle_remove_whitelist)
        self.app.router.add_post("/api/filter/replacements/set", self._handle_set_replacement)
        self.app.router.add_post("/api/filter/replacements/remove", self._handle_remove_replacement)
        self.app.router.add_get("/api/filter/export", self._handle_export_filter)
        self.app.router.add_post("/api/filter/import", self._handle_import_filter)

        # Custom Vocabulary & Glossary CRUD
        self.app.router.add_get("/api/vocabulary", self._handle_get_vocabulary)
        self.app.router.add_post("/api/vocabulary/set", self._handle_set_vocabulary)
        self.app.router.add_post("/api/vocabulary/remove", self._handle_remove_vocabulary)
        self.app.router.add_post("/api/vocabulary/test", self._handle_test_vocabulary)
        self.app.router.add_post("/api/vocabulary/bulk", self._handle_bulk_vocabulary)
        self.app.router.add_get("/api/vocabulary/export", self._handle_export_vocabulary)
        self.app.router.add_post("/api/vocabulary/clear", self._handle_clear_vocabulary)

        # Modular Organization Profiles
        self.app.router.add_get("/api/profiles", self._handle_get_profiles)
        self.app.router.add_post("/api/profiles", self._handle_post_profiles)
        self.app.router.add_get("/api/profiles/export", self._handle_export_profile)
        self.app.router.add_post("/api/profiles/import", self._handle_import_profile)
        self.app.router.add_post("/api/profiles/biasing", self._handle_post_profile_biasing)

        # Full System Backup & Migration (Move to New Machine)
        self.app.router.add_get("/api/system/backup/export", self._handle_export_system_backup)
        self.app.router.add_post("/api/system/backup/import", self._handle_import_system_backup)
        self.app.router.add_get("/api/export/streamdeck_profile", self._handle_export_streamdeck_profile)


        # Model Downloader & Cache Manager
        self.app.router.add_get("/api/models/status", self._handle_get_models_status)
        self.app.router.add_post("/api/models/download", self._handle_download_model)
        self.app.router.add_post("/api/models/cancel", self._handle_cancel_download_model)
        self.app.router.add_post("/api/models/delete", self._handle_delete_model)
        self.app.router.add_delete("/api/models", self._handle_delete_model)

        # Gemini Dynamic Model Scanner & Sunsetting Awareness
        self.app.router.add_get("/api/gemini/models", self._handle_gemini_models)
        self.app.router.add_post("/api/gemini/scan", self._handle_gemini_models_scan)

        # Offline Bible & Scripture Engine
        self.app.router.add_get("/api/bible/versions", self._handle_bible_versions)
        self.app.router.add_get("/api/bible/lookup", self._handle_bible_lookup)
        self.app.router.add_post("/api/bible/display", self._handle_bible_display)
        self.app.router.add_post("/api/bible/dismiss", self._handle_bible_dismiss)
        self.app.router.add_post("/api/bible/show", self._handle_bible_display)
        self.app.router.add_post("/api/bible/hide", self._handle_bible_dismiss)
        self.app.router.add_post("/api/bible/next", self._handle_bible_next)
        self.app.router.add_post("/api/bible/prev", self._handle_bible_prev)

        # ProPresenter & Faithlife Proclaim Display Sync
        self.app.router.add_get("/api/presentation/status", self._handle_presentation_status)
        self.app.router.add_post("/api/presentation/slide", self._handle_presentation_slide)
        self.app.router.add_post("/api/presentation/proclaim/command", self._handle_proclaim_command)
        self.app.router.add_get("/api/bible/context", self._handle_get_bible_context)
        self.app.router.add_post("/api/bible/context", self._handle_post_bible_context)

        # Software Updater
        self.app.router.add_get("/api/updater/status", self._handle_updater_status)
        self.app.router.add_post("/api/updater/check", self._handle_updater_check)
        self.app.router.add_post("/api/updater/apply", self._handle_updater_apply)

        # Network Info & Stage QR Code
        self.app.router.add_get("/api/network/info", self._handle_get_network_info)
        self.app.router.add_get("/api/display/qr", self._handle_get_display_qr)
        self.app.router.add_get("/api/qr", self._handle_get_display_qr)

        # Synchronized Subtitle Sidecar Recording (.srt / .vtt)
        self.app.router.add_get("/api/recording/status", self._handle_get_recording_status)
        self.app.router.add_post("/api/recording/start", self._handle_recording_start)
        self.app.router.add_post("/api/recording/stop", self._handle_recording_stop)

        # Hardware & Memory System Controls
        self.app.router.add_post("/api/system/trim_memory", self._handle_trim_memory)

        # Caddy Reverse Proxy & Local SSL Endpoints
        self.app.router.add_get("/api/caddy/status", self._handle_get_caddy_status)
        self.app.router.add_post("/api/caddy/start", self._handle_post_caddy_start)
        self.app.router.add_post("/api/caddy/stop", self._handle_post_caddy_stop)
        self.app.router.add_post("/api/caddy/download", self._handle_post_caddy_download)
        self.app.router.add_post("/api/caddy/trust", self._handle_post_caddy_trust)
        self.app.router.add_get("/api/caddy/ca.crt", self._handle_get_caddy_ca)
        self.app.router.add_get("/api/ssl/ca.crt", self._handle_get_caddy_ca)

        # Static Assets
        self.app.router.add_static("/static/", path=str(static_dir), name="static")

    async def _handle_index(self, request: web.Request) -> web.FileResponse:
        index_file = Path(__file__).parent / "static" / "index.html"
        return web.FileResponse(index_file, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})

    async def _handle_bible_page(self, request: web.Request) -> web.FileResponse:
        bible_file = Path(__file__).parent / "static" / "bible.html"
        return web.FileResponse(bible_file, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})

    async def _handle_dashboard(self, request: web.Request) -> web.FileResponse:
        dash_file = Path(__file__).parent / "static" / "dashboard.html"
        return web.FileResponse(dash_file, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})

    async def _handle_display(self, request: web.Request) -> web.Response:
        display_file = Path(__file__).parent / "static" / "display.html"

        def _render_display_html() -> str:
            version = self._get_display_asset_version()
            st = display_file.stat()
            cache_key = (st.st_mtime_ns, st.st_size, version)
            cached = self._display_html_cache
            if cached is not None and cached[0] == cache_key:
                return cached[1]
            raw_html = display_file.read_text(encoding="utf-8")
            meta_tag = f'<meta name="voxstream-asset-version" content="{escape_html(version)}">'
            pattern = re.compile(
                r'<meta\s+name=["\']voxstream-asset-version["\']\s+content=["\'][^"\']*["\']\s*/?>',
                re.IGNORECASE,
            )
            rendered, count = pattern.subn(meta_tag, raw_html, count=1)
            if count == 0:
                if "</head>" in rendered:
                    rendered = rendered.replace("</head>", f"    {meta_tag}\n</head>", 1)
                else:
                    rendered = meta_tag + "\n" + rendered
            self._display_html_cache = (cache_key, rendered)
            return rendered

        html_text = await asyncio.to_thread(_render_display_html)
        return web.Response(
            text=html_text,
            content_type="text/html",
            charset="utf-8",
            headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
        )

    async def _handle_operator_page(self, request: web.Request) -> web.FileResponse:
        op_file = Path(__file__).parent / "static" / "operator.html"
        return web.FileResponse(op_file, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})

    async def _handle_manifest(self, request: web.Request) -> web.FileResponse:
        manifest_file = Path(__file__).parent / "static" / "manifest-display.json"
        return web.FileResponse(manifest_file, headers={"Content-Type": "application/manifest+json"})

    async def _handle_manifest_display(self, request: web.Request) -> web.FileResponse:
        manifest_file = Path(__file__).parent / "static" / "manifest-display.json"
        return web.FileResponse(manifest_file, headers={"Content-Type": "application/manifest+json"})

    async def _handle_manifest_dashboard(self, request: web.Request) -> web.FileResponse:
        manifest_file = Path(__file__).parent / "static" / "manifest-dashboard.json"
        return web.FileResponse(manifest_file, headers={"Content-Type": "application/manifest+json"})

    async def _handle_service_worker(self, request: web.Request) -> web.FileResponse:
        sw_file = Path(__file__).parent / "static" / "sw.js"
        return web.FileResponse(sw_file, headers={
            "Content-Type": "application/javascript",
            "Service-Worker-Allowed": "/",
            "Cache-Control": "no-cache"
        })

    def _get_display_asset_version(self) -> str:
        assets = (
            "display.html",
            "display.css",
            "display-state.js",
            "display-i18n.js",
            "display-renderer.js",
            "wake-lock.js",
            "display-features.js",
            "display-settings.js",
            "display-ws.js",
            "manifest-display.json",
            "sw.js",
        )
        static_dir = Path(__file__).parent / "static"
        stats = []
        for name in assets:
            path = static_dir / name
            if path.exists():
                st = path.stat()
                stats.append((st.st_mtime_ns, st.st_size))
            else:
                stats.append((0, 0))
        stat_signature = tuple(stats)
        cached = self._display_asset_version_cache
        if cached is not None and cached[0] == stat_signature:
            return cached[1]
        digest_source = hashlib.sha256()
        for name in assets:
            path = static_dir / name
            if path.exists():
                digest_source.update(name.encode("utf-8"))
                digest_source.update(path.read_bytes())
        digest = digest_source.hexdigest()[:12]
        self._display_asset_version_cache = (stat_signature, digest)
        return digest

    def _collect_status_probes(self) -> dict:
        from ..hardware import get_ram_usage_mb, get_gpu_info, get_available_gpus, get_local_ip
        from ..caddy_manager import is_caddy_running

        preferred_gpu = getattr(self.config.general, "preferred_gpu", "auto")
        caddy_cfg = getattr(self.config, "caddy", None)
        caddy_enabled = getattr(caddy_cfg, "enabled", False) if caddy_cfg else False
        port_http = getattr(caddy_cfg, "port_http", 80) if caddy_cfg else 80
        port_https = getattr(caddy_cfg, "port_https", 443) if caddy_cfg else 443
        caddy_ssl = getattr(caddy_cfg, "ssl", True) if caddy_cfg else True

        app_status = {}
        if self.get_app_status:
            try:
                app_status = self.get_app_status() or {}
            except Exception:
                logger.warning("get_app_status hook failed", exc_info=True)

        session_stats = None
        if hasattr(self.engine, "get_session_stats"):
            try:
                session_stats = self.engine.get_session_stats()
            except Exception:
                session_stats = None

        return {
            "lan_ip": get_local_ip(),
            "ram_usage_mb": get_ram_usage_mb(),
            "gpu": get_gpu_info(preferred_gpu),
            "preferred_gpu": preferred_gpu,
            "available_gpus": get_available_gpus(),
            "display_asset_version": self._get_display_asset_version(),
            "port_http": port_http,
            "port_https": port_https,
            "caddy_ssl": caddy_ssl,
            "caddy_active": is_caddy_running(port_http, port_https) if caddy_enabled else False,
            "recording": self.subtitle_recorder.get_status() if self.subtitle_recorder else None,
            "history_stats": self.history.get_stats() if self.history else None,
            "total_transcript_lines": len(self.history.entries) if self.history else 0,
            "app_status": app_status,
            "session_stats": session_stats,
        }

    def _assemble_status_payload(self, probes: dict, host_key: str) -> dict:
        from ..version import VERSION
        lan_ip = probes["lan_ip"]
        req_host = _strip_port(host_key) if host_key else ""
        if lan_ip == "127.0.0.1" and req_host and req_host not in ("127.0.0.1", "localhost", "0.0.0.0"):
            lan_ip = req_host
        port = self.config.overlay.port or 8765
        status_info = {
            "app_version": VERSION,
            "engine": self.config.general.engine,
            "language": self.config.general.language,
            "audio_device": self.config.audio.device_name_filter,
            "total_transcript_lines": probes["total_transcript_lines"],
            "theme": self.config.overlay.theme_id,
            "translation_enabled": self.config.translation.enabled,
            "timestamp": time.time(),
            "instance_id": self.instance_id,
            "display_asset_version": probes["display_asset_version"],
            "server_start_time": self.server_start_time,
            "uptime_seconds": round(time.time() - self.server_start_time, 1),
            "ram_usage_mb": probes["ram_usage_mb"],
            "gpu": probes["gpu"],
            "preferred_gpu": probes["preferred_gpu"],
            "available_gpus": probes["available_gpus"],
            "lan_ip": lan_ip,
            "port": port,
        }

        port_http = probes["port_http"]
        port_https = probes["port_https"]
        caddy_ssl = probes["caddy_ssl"]
        caddy_active = probes["caddy_active"]

        if caddy_active:
            p_http_str = "" if port_http == 80 else f":{port_http}"
            p_https_str = "" if port_https == 443 else f":{port_https}"
            status_info["display_url"] = f"http://{lan_ip}{p_http_str}/display"
            status_info["display_https_url"] = f"https://{lan_ip}{p_https_str}/display"
            status_info["dashboard_url"] = f"https://{lan_ip}{p_https_str}/dashboard" if caddy_ssl else f"http://{lan_ip}{p_http_str}/dashboard"
            status_info["overlay_url"] = f"http://{lan_ip}{p_http_str}/"
            status_info["bible_url"] = f"http://{lan_ip}{p_http_str}/bible"
            status_info["operator_url"] = f"http://{lan_ip}{p_http_str}/operator"
        else:
            status_info["display_url"] = f"http://{lan_ip}:{port}/display"
            status_info["display_https_url"] = ""
            status_info["dashboard_url"] = f"http://{lan_ip}:{port}/dashboard"
            status_info["overlay_url"] = f"http://{lan_ip}:{port}/"
            status_info["bible_url"] = f"http://{lan_ip}:{port}/bible"
            status_info["operator_url"] = f"http://{lan_ip}:{port}/operator"

        status_info["caddy_active"] = caddy_active
        status_info["caddy_ssl"] = caddy_ssl

        if probes["recording"] is not None:
            status_info["recording"] = probes["recording"]
        if probes["history_stats"]:
            status_info.update(probes["history_stats"])
        if probes["app_status"]:
            status_info.update(probes["app_status"])
        s_stats = probes["session_stats"]
        if isinstance(s_stats, dict):
            status_info["gemini_session_uptime"] = s_stats.get("uptime_seconds")
            status_info["gemini_rotations"] = s_stats.get("rotations")
            if "token_usage" in s_stats:
                status_info["token_usage"] = s_stats["token_usage"]
        offline_engines = ("vosk", "local_whisper", "moonshine", "sherpa", "parakeet", "sensevoice")
        if self.config.general.engine in offline_engines:
            status_info["token_usage"] = {
                "prompt_tokens": 0,
                "response_tokens": 0,
                "total_tokens": 0,
                "estimated_cost_usd": 0.0,
                "cost_rate_per_hour": "$0.00 / hr",
                "audio_seconds": 0.0,
                "model": self.config.general.engine,
                "is_offline": True,
                "notes": "100% Free (Offline Engine)",
            }
        status_info["status"] = "online"
        status_info["model"] = status_info.get("model_detail") or status_info.get("engine")
        status_info.setdefault("is_running", False)
        return status_info

    def _store_status_cache(self, host_key: str, now: float, status_info: dict) -> None:
        expired = [k for k, (ts, _) in self._status_cache.items() if (now - ts) >= self._status_cache_ttl]
        for k in expired:
            self._status_cache.pop(k, None)
        if host_key in self._status_cache:
            self._status_cache.move_to_end(host_key)
        self._status_cache[host_key] = (now, status_info)
        while len(self._status_cache) > self._status_cache_max_entries:
            self._status_cache.popitem(last=False)

    @staticmethod
    def _extract_host_key(request: Optional[web.Request]) -> str:
        raw_host = getattr(request, "host", None) if request is not None else None
        return raw_host[:255] if isinstance(raw_host, str) else ""

    def _get_status_payload(self, request: Optional[web.Request] = None) -> dict:
        now = time.monotonic()
        host_key = self._extract_host_key(request)
        cached = self._status_cache.get(host_key)
        if cached is not None and (now - cached[0]) < self._status_cache_ttl:
            self._status_cache.move_to_end(host_key)
            return cached[1]
        probes = self._collect_status_probes()
        status_info = self._assemble_status_payload(probes, host_key)
        self._store_status_cache(host_key, now, status_info)
        return status_info

    async def _get_status_payload_async(
        self, request: Optional[web.Request] = None, force_refresh: bool = False
    ) -> dict:
        now = time.monotonic()
        host_key = self._extract_host_key(request)
        if not force_refresh:
            cached = self._status_cache.get(host_key)
            if cached is not None and (now - cached[0]) < self._status_cache_ttl:
                self._status_cache.move_to_end(host_key)
                return cached[1]
        probes = await asyncio.to_thread(self._collect_status_probes)
        status_info = self._assemble_status_payload(probes, host_key)
        self._store_status_cache(host_key, now, status_info)
        return status_info

    def _extract_display_status(self, status_info: dict) -> dict:
        engine = status_info.get("engine") or getattr(self.config.general, "engine", "vosk")
        engine_name = status_info.get("engine_name") or engine
        model_detail = status_info.get("model_detail") or status_info.get("model") or engine_name or engine
        return {
            "engine": engine,
            "engine_name": engine_name,
            "model_detail": model_detail,
            "is_running": bool(status_info.get("is_running", False)),
            "is_switching_engine": bool(status_info.get("is_switching_engine", False)),
            "engine_switch_status": status_info.get("engine_switch_status", "") or "",
            "instance_id": status_info.get("instance_id", self.instance_id),
            "display_asset_version": status_info.get("display_asset_version", ""),
            "display_url": status_info.get("display_url", ""),
        }

    async def broadcast_display_status_if_changed(self, force_refresh: bool = False) -> None:
        display_sockets = [
            ws for ws in list(self.caption_sockets.keys())
            if self.socket_roles.get(ws) == "display"
        ]
        if not display_sockets:
            return
        status_info = await self._get_status_payload_async(None, force_refresh=force_refresh)
        display_status = self._extract_display_status(status_info)
        if display_status != self._last_broadcast_display_status:
            self._last_broadcast_display_status = dict(display_status)
            msg_str = json.dumps({"type": "status", **display_status})
            for ws in display_sockets:
                if ws in self.caption_sockets and self.socket_roles.get(ws) == "display":
                    self._enqueue_caption(ws, is_final=False, msg_str=msg_str)

    async def _status_push_loop(self, stop_when_no_display: bool = False) -> None:
        try:
            while True:
                await asyncio.sleep(self._status_push_interval)
                has_display = any(
                    self.socket_roles.get(ws) == "display"
                    for ws in list(self.caption_sockets.keys())
                )
                if not has_display:
                    if stop_when_no_display and self.runner is None:
                        break
                    continue
                try:
                    await self.broadcast_display_status_if_changed(force_refresh=True)
                except Exception:
                    logger.debug("Status push iteration failed", exc_info=True)
        except asyncio.CancelledError:
            pass

    async def _handle_get_status(self, request: web.Request) -> web.Response:
        client_ip = self._client_ip(request)
        if not self.rate_limiter.is_allowed(client_ip):
            return web.json_response({"error": "Rate limit exceeded"}, status=429)

        status_info = await self._get_status_payload_async(request)
        return web.json_response(status_info)

    async def _handle_get_network_info(self, request: web.Request) -> web.Response:
        """Return LAN IP address and direct mobile/stage display links."""
        from ..hardware import get_local_ip
        from ..caddy_manager import is_caddy_running
        lan_ip = get_local_ip()
        req_host = (request.host or "").split(":")[0].strip()
        if lan_ip == "127.0.0.1" and req_host and req_host not in ("127.0.0.1", "localhost", "0.0.0.0"):
            lan_ip = req_host
        port = self.config.overlay.port or 8765

        caddy_cfg = getattr(self.config, "caddy", None)
        port_http = getattr(caddy_cfg, "port_http", 80) if caddy_cfg else 80
        port_https = getattr(caddy_cfg, "port_https", 443) if caddy_cfg else 443
        caddy_ssl = getattr(caddy_cfg, "ssl", True) if caddy_cfg else True
        caddy_active = is_caddy_running(port_http, port_https)

        if caddy_active:
            p_http_str = "" if port_http == 80 else f":{port_http}"
            p_https_str = "" if port_https == 443 else f":{port_https}"
            # Stage / mobile display defaults to clean HTTP (port 80) so mobile phones never show certificate warnings
            display_url = f"http://{lan_ip}{p_http_str}/display"
            dashboard_url = f"https://{lan_ip}{p_https_str}/dashboard" if caddy_ssl else f"http://{lan_ip}{p_http_str}/dashboard"
            overlay_url = f"http://{lan_ip}{p_http_str}/"
            bible_url = f"http://{lan_ip}{p_http_str}/bible"
            operator_url = f"http://{lan_ip}{p_http_str}/operator"
        else:
            display_url = f"http://{lan_ip}:{port}/display"
            dashboard_url = f"http://{lan_ip}:{port}/dashboard"
            overlay_url = f"http://{lan_ip}:{port}/"
            bible_url = f"http://{lan_ip}:{port}/bible"
            operator_url = f"http://{lan_ip}:{port}/operator"

        return web.json_response({
            "lan_ip": lan_ip,
            "port": port,
            "caddy_active": caddy_active,
            "caddy_ssl": caddy_ssl,
            "display_url": display_url,
            "display_https_url": f"https://{lan_ip}:{port_https}/display" if (caddy_active and port_https != 443) else f"https://{lan_ip}/display",
            "dashboard_url": dashboard_url,
            "overlay_url": overlay_url,
            "bible_url": bible_url,
            "operator_url": operator_url,
        })

    @staticmethod
    def _is_allowed_qr_host(host: str, detected_local_ip: str, req_host: str) -> bool:
        h = (host or "").strip().lower()
        if not h or any(c.isspace() or c in ("/", "\\", "?", "#", "@") or ord(c) < 32 for c in h):
            return False
        ip_cand = h[1:-1] if (h.startswith("[") and h.endswith("]")) else h
        try:
            addr = ipaddress.ip_address(ip_cand)
            if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
                addr = addr.ipv4_mapped
            return (
                addr.is_private
                or addr.is_loopback
                or addr.is_link_local
                or ip_cand == (detected_local_ip or "").strip().lower()
                or ip_cand == (req_host or "").strip().lower()
            )
        except ValueError:
            pass
        if not re.fullmatch(r"[a-z0-9.-]+", h):
            return False
        if h == "localhost" or h.endswith(".local"):
            return True
        if detected_local_ip and h == detected_local_ip.strip().lower():
            return True
        if req_host and h == req_host.strip().lower() and (
            req_host.strip().lower() in ("localhost", "127.0.0.1", "::1")
            or req_host.strip().lower().endswith(".local")
        ):
            return True
        return False

    async def _handle_get_display_qr(self, request: web.Request) -> web.Response:
        """Return scalable vector SVG QR code for the Stage Confidence Monitor / Reader Display or Dashboard."""
        from ..hardware import get_local_ip
        from ..caddy_manager import is_caddy_running
        from ..qr_generator import generate_qr_svg

        detected_local_ip = await asyncio.to_thread(get_local_ip)
        raw_req_host = getattr(request, "host", None) or ""
        req_host = _strip_port(raw_req_host) if isinstance(raw_req_host, str) else ""
        req_port = None
        if isinstance(raw_req_host, str) and ":" in raw_req_host:
            tail = raw_req_host.rsplit(":", 1)[-1].strip()
            if tail.isdigit():
                req_port = int(tail)

        host_override = (
            request.query.get("host", "").strip()
            or request.query.get("ip", "").strip()
        )
        if host_override:
            if not self._is_allowed_qr_host(host_override, detected_local_ip, req_host):
                return web.json_response({"error": "Invalid host parameter"}, status=400)
            lan_ip = host_override
        else:
            lan_ip = detected_local_ip
            if lan_ip == "127.0.0.1" and req_host and req_host not in ("127.0.0.1", "localhost", "0.0.0.0"):
                lan_ip = req_host

        port = self.config.overlay.port or 8765
        caddy_cfg = getattr(self.config, "caddy", None)
        port_http = getattr(caddy_cfg, "port_http", 80) if caddy_cfg else 80
        port_https = getattr(caddy_cfg, "port_https", 443) if caddy_cfg else 443
        caddy_ssl = getattr(caddy_cfg, "ssl", True) if caddy_cfg else True
        caddy_active = await asyncio.to_thread(is_caddy_running, port_http, port_https)

        want_ssl = request.query.get("ssl", "").strip().lower() in ("1", "true", "yes")

        if caddy_active:
            if want_ssl and caddy_ssl:
                p_str = "" if port_https == 443 else f":{port_https}"
                base_url = f"https://{lan_ip}{p_str}"
            else:
                p_str = "" if port_http == 80 else f":{port_http}"
                base_url = f"http://{lan_ip}{p_str}"
        else:
            base_url = f"http://{lan_ip}:{port}"

        custom_url = request.query.get("url", "").strip()
        qr_type = request.query.get("type", "").strip().lower()
        if custom_url:
            if any(c.isspace() or ord(c) < 32 for c in custom_url):
                return web.json_response({"error": "Invalid url parameter"}, status=400)
            if custom_url.startswith("/"):
                if custom_url.startswith("//") or "\\" in custom_url or "@" in custom_url:
                    return web.json_response({"error": "Invalid url parameter"}, status=400)
                target_url = f"{base_url}{custom_url}"
            else:
                parsed = urllib.parse.urlsplit(custom_url)
                if (
                    parsed.scheme.lower() not in ("http", "https")
                    or parsed.username is not None
                    or parsed.password is not None
                    or not parsed.hostname
                    or not self._is_allowed_qr_host(parsed.hostname, detected_local_ip, req_host)
                ):
                    return web.json_response({"error": "Invalid url parameter"}, status=400)
                allowed_ports = {80, 443, port, port_http, port_https}
                if req_port is not None:
                    allowed_ports.add(req_port)
                if parsed.port is not None and parsed.port not in allowed_ports:
                    return web.json_response({"error": "Invalid url parameter"}, status=400)
                target_url = custom_url
        elif qr_type == "dashboard":
            target_url = f"{base_url}/dashboard"
        elif qr_type == "overlay":
            target_url = f"{base_url}/"
        elif qr_type == "bible":
            target_url = f"{base_url}/bible"
        elif qr_type in ("operator", "mobile", "remote"):
            target_url = f"{base_url}/operator"
        else:
            lang = sanitize_text(request.query.get("lang", "")).lower().strip()
            if lang and lang not in ("en", "original", "none"):
                target_url = f"{base_url}/display?lang={urllib.parse.quote(lang)}"
            else:
                target_url = f"{base_url}/display"

        svg_content = generate_qr_svg(target_url)
        return web.Response(
            body=svg_content,
            content_type="image/svg+xml",
            headers={"Cache-Control": "public, max-age=60"},
        )

    # --- Caddy Reverse Proxy Endpoints ---
    async def _handle_get_caddy_status(self, request: web.Request) -> web.Response:
        """Return Caddy reverse proxy telemetry, status, and clean URLs."""
        from ..caddy_manager import get_caddy_telemetry
        data = get_caddy_telemetry(self.config)
        return web.json_response(data)

    async def _handle_post_caddy_start(self, request: web.Request) -> web.Response:
        """Start Caddy reverse proxy."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        from ..caddy_manager import start_caddy
        success, msg = start_caddy()
        if success and getattr(self.config, "caddy", None):
            self.config.caddy.enabled = True
            from ..config import save_config
            save_config(self.config)
        return web.json_response({"success": success, "message": msg}, status=200 if success else 400)

    async def _handle_post_caddy_stop(self, request: web.Request) -> web.Response:
        """Stop Caddy reverse proxy."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        from ..caddy_manager import stop_caddy
        success, msg = stop_caddy()
        if success and getattr(self.config, "caddy", None):
            self.config.caddy.enabled = False
            from ..config import save_config
            save_config(self.config)
        return web.json_response({"success": success, "message": msg}, status=200 if success else 400)

    async def _handle_post_caddy_download(self, request: web.Request) -> web.Response:
        """Download Caddy binary."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        from ..caddy_manager import download_caddy
        success, msg = download_caddy()
        return web.json_response({"success": success, "message": msg}, status=200 if success else 400)

    async def _handle_post_caddy_trust(self, request: web.Request) -> web.Response:
        """Install Caddy root CA into system trust store."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        from ..caddy_manager import trust_caddy_ca
        success, msg = trust_caddy_ca()
        return web.json_response({"success": success, "message": msg}, status=200 if success else 400)

    async def _handle_get_caddy_ca(self, request: web.Request) -> web.Response:
        """Download Caddy's auto-generated local Root CA certificate."""
        from ..caddy_manager import get_caddy_root_ca_path
        ca_path = get_caddy_root_ca_path()
        if not ca_path or not ca_path.is_file():
            return web.Response(text="Caddy Root CA certificate not found. Start Caddy with SSL first.", status=404)
        return web.FileResponse(
            ca_path,
            headers={
                "Content-Type": "application/x-x509-ca-cert",
                "Content-Disposition": 'attachment; filename="voxstream-caddy-ca.crt"',
            },
        )

    async def _handle_get_recording_status(self, request: web.Request) -> web.Response:
        """Return current live subtitle recording telemetry."""
        if not self.subtitle_recorder:
            return web.json_response({"is_recording": False, "error": "Recorder not configured"})
        return web.json_response(self.subtitle_recorder.get_status())

    async def _handle_recording_start(self, request: web.Request) -> web.Response:
        """Manually trigger synchronized subtitle sidecar recording."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if not self.subtitle_recorder:
            return web.json_response({"error": "Recorder not configured"}, status=400)
        try:
            body = await request.json()
        except Exception:
            body = {}
        video_path = body.get("video_path")
        self.subtitle_recorder.start_recording(video_path=video_path, allow_arbitrary_video_path=False)
        status = self.subtitle_recorder.get_status()
        await self.broadcast_control({"type": "recording_state_changed", "recording": status})
        return web.json_response({"status": "started", "recording": status})

    async def _handle_recording_stop(self, request: web.Request) -> web.Response:
        """Manually stop synchronized subtitle sidecar recording and finalize files."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if not self.subtitle_recorder:
            return web.json_response({"error": "Recorder not configured"}, status=400)
        res = self.subtitle_recorder.stop_recording()
        await self.broadcast_control({"type": "recording_state_changed", "recording": res})
        return web.json_response({"status": "stopped", "recording": res})

    async def _handle_trim_memory(self, request: web.Request) -> web.Response:
        """Trigger on-demand garbage collection and physical working set memory trim."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        from ..hardware import release_stt_memory, get_ram_usage_mb
        if self.on_trim_memory and callable(self.on_trim_memory):
            try:
                freed = self.on_trim_memory()
            except Exception as e:
                logger.error(f"Error in on_trim_memory hook: {e}")
                freed = release_stt_memory(log_details=True)
        else:
            freed = release_stt_memory(log_details=True)

        current_ram = get_ram_usage_mb()
        await self.broadcast_control({
            "type": "ram_trimmed",
            "freed_mb": freed,
            "current_ram_mb": current_ram,
        })
        return web.json_response({
            "status": "success",
            "freed_mb": freed,
            "current_ram_mb": current_ram,
        })

    async def _handle_get_transcript_stats(self, request: web.Request) -> web.Response:
        """Return live Words Per Minute (WPM), total words, and speaking session statistics."""
        return web.json_response(self.history.get_stats())

    async def _handle_get_benchmark(self, request: web.Request) -> web.Response:
        """Return church sermon benchmark rankings and evaluation metrics."""
        rankings_file = Path(__file__).resolve().parent / "static" / "engine_rankings.json"
        if rankings_file.exists():
            try:
                with open(rankings_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return web.json_response(data)
            except Exception as e:
                logger.error(f"Error reading engine_rankings.json: {e}")
        return web.json_response({"error": "Benchmark rankings not found", "rankings": []}, status=404)

    async def _handle_reset_token_usage(self, request: web.Request) -> web.Response:
        """Reset the active engine's session token/cost counters."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if hasattr(self.engine, "reset_token_usage"):
            try:
                self.engine.reset_token_usage()
            except Exception:
                logger.warning("reset_token_usage failed", exc_info=True)
        return web.json_response({"status": "ok", "message": "Token counter reset"})

    # Sentinel used in place of secret values in GET /api/config responses.
    # POSTing the sentinel back leaves the stored secret unchanged.
    SECRET_SENTINEL = "•••"
    SECRET_FIELDS = {
        "gemini_live": ("api_key",),
        "bandwidth": ("api_key",),
        "twitch": ("oauth_token",),
        "obs": ("password",),
        "api": ("api_key", "operator_pin"),
        "summary": ("gemini_api_key",),
        "translation": ("gemini_api_key",),
        "propresenter": ("password", "proclaim_password"),
    }

    def get_masked_config_dict(self) -> dict:
        """Return configuration dict with sensitive credentials masked."""
        data = asdict(self.config)
        for section, fields in self.SECRET_FIELDS.items():
            for f in fields:
                if data.get(section, {}).get(f):
                    data[section][f] = self.SECRET_SENTINEL
                    if section != "api" and f in ("api_key", "gemini_api_key", "oauth_token"):
                        raw_val = str(self.config.__dict__.get(section, {}).__dict__.get(f, "") if hasattr(self.config, section) and hasattr(getattr(self.config, section), f) else getattr(getattr(self.config, section, None), f, "") or "")
                        if len(raw_val) >= 12:
                            data[section][f"{f}_preview"] = f"{raw_val[:4]}...{raw_val[-4:]}"
                        elif raw_val:
                            data[section][f"{f}_preview"] = "••••"
        return data

    def get_public_config_dict(self) -> dict:
        """Return sanitized display/overlay config with zero secrets (safe for LAN displays)."""
        return {
            "general": {
                "church_name": getattr(self.config.general, "church_name", ""),
                "language": getattr(self.config.general, "language", "en-US"),
            },
            "overlay": asdict(self.config.overlay),
            "display": asdict(self.config.display),
            "bible": asdict(self.config.bible),
            "translation": {
                "enabled": getattr(self.config.translation, "enabled", False),
                "target_language": getattr(self.config.translation, "target_language", "es"),
                "display_mode": getattr(self.config.translation, "display_mode", "dual"),
                "dual_subtitle_color": getattr(self.config.translation, "dual_subtitle_color", "#FFD700"),
                "dual_subtitle_scale": getattr(self.config.translation, "dual_subtitle_scale", 0.85),
                "dual_subtitle_format": getattr(self.config.translation, "dual_subtitle_format", "clean"),
                "interpreter_mode": getattr(self.config.translation, "interpreter_mode", False),
            },
        }

    async def _handle_get_public_config(self, request: web.Request) -> web.Response:
        return web.json_response(self.get_public_config_dict())

    async def _handle_get_config(self, request: web.Request) -> web.Response:
        if self._check_auth(request):
            return web.json_response(self.get_masked_config_dict())
        if str(request.query.get("admin", "")).lower() in ("1", "true", "yes"):
            return web.json_response({"error": "Unauthorized"}, status=401)
        return web.json_response(self.get_public_config_dict())

    async def _handle_post_config(self, request: web.Request) -> web.Response:
        """Update live settings and persist to config.json."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)

        try:
            body = await request.json()
            for key, val in body.items():
                if hasattr(self.config, key) and isinstance(val, dict):
                    section = getattr(self.config, key)
                    secret_fields = self.SECRET_FIELDS.get(key, ())
                    for sec_k, sec_v in val.items():
                        if not hasattr(section, sec_k):
                            continue
                        # Handle secret / credential fields
                        if sec_k in secret_fields:
                            # 1) If masked sentinel or bullet placeholder, leave existing secret unchanged
                            if is_secret_placeholder(sec_v):
                                continue
                            # 2) If explicit clear command, wipe the key
                            if sec_v == "__CLEAR__":
                                setattr(section, sec_k, "")
                                continue
                            # 3) If empty string or None, and an existing key is present:
                            # preserve existing key unless explicit clear flag is set
                            if (sec_v == "" or sec_v is None) and getattr(section, sec_k, ""):
                                clear_flag = val.get(f"clear_{sec_k}", False) or body.get(f"clear_{key}_{sec_k}", False)
                                if not clear_flag:
                                    continue
                                sec_v = ""
                            elif isinstance(sec_v, str) and ("api_key" in sec_k or "key" in sec_k):
                                from ..gemini_models import sanitize_gemini_api_key
                                sec_v = sanitize_gemini_api_key(sec_v)
                                if is_secret_placeholder(sec_v):
                                    continue

                        setattr(section, sec_k, sec_v)

            if getattr(self.config, "translation", None) and getattr(self.config.translation, "interpreter_mode", False):
                if getattr(self.config.translation, "provider", "") != "gemini_live":
                    self.config.translation.provider = "gemini_live"

            save_config(self.config)
            if hasattr(self, "translator") and self.translator:
                self.translator.config = self.config.translation
                if getattr(self.config.translation, "enabled", False) and getattr(self.config.translation, "provider", "") == "nllb":
                    asyncio.create_task(self.translator.prewarm_async())

            if self.on_config_updated:
                self.on_config_updated(self.config)

            self._status_cache.clear()
            await self.broadcast_control({"type": "config_updated", "config": self.get_masked_config_dict()})
            await self.broadcast_display_status_if_changed(force_refresh=True)
            return web.json_response({"status": "success", "message": "Configuration updated and saved."})
        except Exception as e:
            logger.error(f"Error saving config via API: {e}")
            return web.json_response({"status": "error", "message": str(e)}, status=400)

    async def _handle_get_devices(self, request: web.Request) -> web.Response:
        devices = list_audio_devices()
        return web.json_response({"devices": devices})

    async def _handle_get_hardware_gpus(self, request: web.Request) -> web.Response:
        """Return list of available system GPUs, selected preference, and active GPU."""
        from ..hardware import get_available_gpus, get_gpu_info
        preferred = getattr(self.config.general, "preferred_gpu", "auto")
        return web.json_response({
            "gpus": get_available_gpus(),
            "preferred_gpu": preferred,
            "active_gpu": get_gpu_info(preferred),
        })

    async def _handle_get_presets(self, request: web.Request) -> web.Response:
        return web.json_response({"presets": get_all_presets(self.config.custom_presets)})

    async def _handle_apply_preset(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            data = await request.json()
            theme_id = sanitize_text(data.get("theme_id", ""))

            applied = self.config.overlay.apply_theme(theme_id, self.config.custom_presets)
            if not applied:
                return web.json_response({"error": f"Unknown theme preset '{theme_id}'"}, status=404)

            save_config(self.config)

            if self.on_config_updated:
                self.on_config_updated(self.config)

            self._status_cache.clear()
            await self.broadcast_control({"type": "config_updated", "config": self.get_masked_config_dict()})
            await self.broadcast_display_status_if_changed(force_refresh=True)

            # Find applied preset info
            applied_preset = None
            for p in get_all_presets(self.config.custom_presets):
                if p["id"] == theme_id:
                    applied_preset = p
                    break

            return web.json_response({"status": "success", "theme": applied_preset or {"id": theme_id}})
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def _handle_save_preset(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            data = await request.json()
            name = sanitize_text(data.get("name", "").strip(), max_len=60)
            if not name:
                return web.json_response({"error": "Preset name is required."}, status=400)

            # Auto-generate preset ID
            raw_id = sanitize_text(data.get("id", "").strip().lower(), max_len=50)
            if not raw_id:
                raw_id = re.sub(r"[^a-z0-9_]+", "_", name.lower()).strip("_")
            if not raw_id:
                raw_id = f"custom_{int(time.time())}"

            desc = sanitize_text(data.get("description", "Custom user preset."), max_len=150)

            preset_entry = {
                "id": raw_id,
                "name": name,
                "description": desc,
                "font_family": data.get("font_family", self.config.overlay.font_family),
                "font_size": data.get("font_size", self.config.overlay.font_size),
                "font_weight": data.get("font_weight", self.config.overlay.font_weight),
                "line_height": data.get("line_height", self.config.overlay.line_height),
                "text_color": data.get("text_color", self.config.overlay.text_color),
                "interim_color": data.get("interim_color", self.config.overlay.interim_color),
                "highlight_color": data.get("highlight_color", self.config.overlay.highlight_color),
                "background_box_color": data.get("background_box_color", self.config.overlay.background_box_color),
                "border_radius": data.get("border_radius", self.config.overlay.border_radius),
                "box_padding": data.get("box_padding", self.config.overlay.box_padding),
                "text_shadow": data.get("text_shadow", self.config.overlay.text_shadow),
                "text_stroke": data.get("text_stroke", self.config.overlay.text_stroke),
                "animation_style": data.get("animation_style", self.config.overlay.animation_style),
                "is_custom": True,
            }

            self.config.custom_presets[raw_id] = preset_entry
            save_config(self.config)

            if self.on_config_updated:
                self.on_config_updated(self.config)

            return web.json_response({
                "status": "success",
                "message": f"Preset '{name}' saved successfully.",
                "preset": preset_entry,
                "presets": get_all_presets(self.config.custom_presets),
            })
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def _handle_delete_preset(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            data = await request.json()
            preset_id = sanitize_text((data.get("id") or data.get("preset_id") or "").strip())
            if preset_id in THEME_PRESETS:
                return web.json_response({"error": "Cannot delete built-in theme presets."}, status=400)

            if preset_id not in self.config.custom_presets:
                return web.json_response({"error": f"Custom preset '{preset_id}' not found."}, status=404)

            deleted = self.config.custom_presets.pop(preset_id, None)
            save_config(self.config)

            if self.on_config_updated:
                self.on_config_updated(self.config)

            return web.json_response({
                "status": "success",
                "message": "Preset deleted.",
                "presets": get_all_presets(self.config.custom_presets),
            })
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def _handle_get_languages(self, request: web.Request) -> web.Response:
        return web.json_response({"languages": SUPPORTED_LANGUAGES})

    async def _handle_control_toggle(self, request: web.Request) -> web.Response:
        if not self._check_operator_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        is_running = False
        if self.get_app_status:
            try:
                st = self.get_app_status()
                is_running = st.get("is_running", False)
            except Exception:
                pass
        if is_running:
            if self.on_stop_requested:
                self.on_stop_requested()
            new_state = False
            msg = "Captioner stopped."
        else:
            if self.on_start_requested:
                self.on_start_requested()
            new_state = True
            msg = "Captioner started."
        self._status_cache.clear()
        await self.broadcast_display_status_if_changed(force_refresh=True)
        return web.json_response({"status": "success", "is_running": new_state, "message": msg})

    async def _handle_control_panic(self, request: web.Request) -> web.Response:
        if not self._check_operator_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        self._recent_finals.clear()
        self._panic_epoch += 1
        for task in list(self._caption_translate_chains.values()):
            if task and not task.done():
                task.cancel()
        self._caption_translate_chains.clear()
        panic_payload = {"text": "", "is_final": True, "is_censored": True, "panic": True, "timestamp": time.time()}
        msg_str = json.dumps(panic_payload)
        for ws in list(self.caption_sockets.keys()):
            self._enqueue_caption(ws, is_final=True, msg_str=msg_str, clear_interims=True)
        if self.obs_client and self.config.obs.update_text_source and self.config.obs.text_source_name:
            try:
                await self.obs_client.update_text_source(self.config.obs.text_source_name, "")
            except Exception:
                pass
        logger.info("[PANIC BUTTON] Live captions wiped from all screens.")
        return web.json_response({"status": "success", "message": "Panic button triggered: live captions cleared."})

    async def _handle_get_chapters(self, request: web.Request) -> web.Response:
        client_ip = self._client_ip(request)
        if not self.rate_limiter.is_allowed(client_ip):
            return web.json_response({"error": "Rate limit exceeded"}, status=429)

        engine = sanitize_text(request.query.get("engine", "") or request.query.get("provider", "")).strip().lower()
        needs_ai = (engine not in ("", "heuristic", "offline", "local")) or (
            engine == ""
            and hasattr(self, "summary_engine")
            and self.summary_engine
            and bool(self.summary_engine.get_api_key())
        )
        if needs_ai and not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)

        try:
            raw_interval = float(request.query.get("min_interval", 45.0))
            if re.search(r"nan|inf", str(raw_interval).lower()):
                min_interval = 45.0
            else:
                min_interval = max(10.0, min(3600.0, raw_interval))
        except (ValueError, TypeError):
            min_interval = 45.0

        try:
            raw_offset = float(request.query.get("offset", 0.0))
            if re.search(r"nan|inf", str(raw_offset).lower()):
                offset = 0.0
            else:
                offset = max(-86400.0, min(86400.0, raw_offset))
        except (ValueError, TypeError):
            offset = 0.0

        anchor = sanitize_text(request.query.get("anchor", "first_speech")).strip().lower()
        if anchor not in ("first_speech", "session"):
            anchor = "first_speech"

        format_style = sanitize_text(request.query.get("format", "hhmmss")).strip().lower()
        if format_style not in ("hhmmss", "mmss", "auto"):
            format_style = "hhmmss"

        model = sanitize_text(request.query.get("model", "")).strip() or None

        if engine in ("gemini", "ai"):
            result = await self.summary_engine.generate_ai_chapters(
                entries=self.history.entries,
                min_interval_seconds=min_interval,
                time_offset_seconds=offset,
                anchor=anchor,
                format_style=format_style,
                provider_override="gemini",
                model_override=model,
            )
            return web.json_response(result)

        if engine in ("heuristic", "offline", "local"):
            chapters = self.history.generate_chapters(
                min_interval_seconds=min_interval,
                time_offset_seconds=offset,
                anchor=anchor,
                format_style=format_style,
            )
            formatted = self.history.export_youtube_chapters(
                min_interval_seconds=min_interval,
                time_offset_seconds=offset,
                anchor=anchor,
                format_style=format_style,
            )
            youtube_compliant = len(chapters) >= 3 and (chapters[0]["seconds"] == 0.0 if chapters else False)
            return web.json_response({
                "chapters": chapters,
                "formatted": formatted,
                "count": len(chapters),
                "provider_used": "heuristic",
                "youtube_compliant": youtube_compliant,
                "min_interval": min_interval,
                "offset": offset,
                "anchor": anchor,
                "format": format_style,
            })

        # Default / Auto: If Gemini API key is configured, use Gemini, else fallback to heuristic
        if hasattr(self, "summary_engine") and self.summary_engine and self.summary_engine.get_api_key():
            result = await self.summary_engine.generate_ai_chapters(
                entries=self.history.entries,
                min_interval_seconds=min_interval,
                time_offset_seconds=offset,
                anchor=anchor,
                format_style=format_style,
                provider_override="gemini",
                model_override=model,
            )
            return web.json_response(result)

        chapters = self.history.generate_chapters(
            min_interval_seconds=min_interval,
            time_offset_seconds=offset,
            anchor=anchor,
            format_style=format_style,
        )
        formatted = self.history.export_youtube_chapters(
            min_interval_seconds=min_interval,
            time_offset_seconds=offset,
            anchor=anchor,
            format_style=format_style,
        )
        youtube_compliant = len(chapters) >= 3 and (chapters[0]["seconds"] == 0.0 if chapters else False)

        return web.json_response({
            "chapters": chapters,
            "formatted": formatted,
            "count": len(chapters),
            "provider_used": "heuristic",
            "youtube_compliant": youtube_compliant,
            "min_interval": min_interval,
            "offset": offset,
            "anchor": anchor,
            "format": format_style,
        })

    async def _handle_summary_status(self, request: web.Request) -> web.Response:
        """Return availability and configuration of AI sermon summary & chapter providers."""
        client_ip = self._client_ip(request)
        if not self.rate_limiter.is_allowed(client_ip):
            return web.json_response({"error": "Rate limit exceeded"}, status=429)
        return web.json_response(self.summary_engine.get_status())

    async def _handle_ai_chapters(self, request: web.Request) -> web.Response:
        """Generate semantic, YouTube-compliant timestamped video chapters using AI or heuristics."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        client_ip = self._client_ip(request)
        if not self.rate_limiter.is_allowed(client_ip):
            return web.json_response({"error": "Rate limit exceeded"}, status=429)

        min_interval = 45.0
        offset = 0.0
        anchor = "first_speech"
        format_style = "hhmmss"
        provider = None
        model = None

        if request.method == "POST":
            try:
                body = await request.json()
                min_interval = float(body.get("min_interval", min_interval))
                offset = float(body.get("offset", offset))
                anchor = sanitize_text(body.get("anchor", anchor)).strip().lower()
                format_style = sanitize_text(body.get("format", format_style)).strip().lower()
                provider = sanitize_text(body.get("provider", "") or body.get("engine", "")).strip().lower() or None
                model = sanitize_text(body.get("model", "")).strip() or None
            except Exception:
                pass
        else:
            try:
                min_interval = float(request.query.get("min_interval", 45.0))
                offset = float(request.query.get("offset", 0.0))
                anchor = sanitize_text(request.query.get("anchor", "first_speech")).strip().lower()
                format_style = sanitize_text(request.query.get("format", "hhmmss")).strip().lower()
                provider = sanitize_text(request.query.get("provider", "") or request.query.get("engine", "")).strip().lower() or None
                model = sanitize_text(request.query.get("model", "")).strip() or None
            except Exception:
                pass

        if anchor not in ("first_speech", "session"):
            anchor = "first_speech"
        if format_style not in ("hhmmss", "mmss", "auto"):
            format_style = "hhmmss"

        result = await self.summary_engine.generate_ai_chapters(
            entries=self.history.entries,
            min_interval_seconds=min_interval,
            time_offset_seconds=offset,
            anchor=anchor,
            format_style=format_style,
            provider_override=provider,
            model_override=model,
        )
        return web.json_response(result)

    async def _handle_sermon_summary(self, request: web.Request) -> web.Response:
        """Generate comprehensive sermon summary, bulletin outline, and discussion questions."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        client_ip = self._client_ip(request)
        if not self.rate_limiter.is_allowed(client_ip):
            return web.json_response({"error": "Rate limit exceeded"}, status=429)

        provider = None
        model = None
        if request.method == "POST":
            try:
                body = await request.json()
                provider = sanitize_text(body.get("provider", "")).strip().lower() or None
                model = sanitize_text(body.get("model", "")).strip() or None
            except Exception:
                pass
        else:
            provider = sanitize_text(request.query.get("provider", "")).strip().lower() or None
            model = sanitize_text(request.query.get("model", "")).strip() or None

        result = await self.summary_engine.generate_sermon_summary(
            entries=self.history.entries,
            provider_override=provider,
            model_override=model,
        )
        return web.json_response(result)

    async def _handle_translate_text(self, request: web.Request) -> web.Response:
        client_ip = self._client_ip(request)
        if not self.rate_limiter.is_allowed(client_ip):
            return web.json_response({"error": "Rate limit exceeded"}, status=429)

        if request.method == "POST":
            try:
                body = await request.json()
            except Exception:
                body = {}
            text = sanitize_text(body.get("text", "")).strip()
            target = sanitize_text(body.get("target") or body.get("target_lang", "es")).strip().lower()
            source = sanitize_text(body.get("source") or body.get("source_lang", "auto")).strip().lower()
            provider = sanitize_text(body.get("provider", "")).strip().lower() or None
        else:
            text = sanitize_text(request.query.get("text", "")).strip()
            target = sanitize_text(request.query.get("target") or request.query.get("target_lang") or "es").strip().lower()
            source = sanitize_text(request.query.get("source", "auto")).strip().lower()
            provider = sanitize_text(request.query.get("provider", "")).strip().lower() or None

        text = text[:1000]
        if not text:
            return web.json_response({"original": "", "translated": "", "target": target})
        if not self._check_auth(request):
            provider = "google_free"
        translated, _ = await self._translate_with_status(
            text, target_lang=target, source_lang=source, provider_override=provider
        )
        return web.json_response({
            "original": text,
            "translated": translated or text,
            "target": target,
            "source": source
        })

    async def _handle_translation_prewarm(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        client_ip = self._client_ip(request)
        if not self.rate_limiter.is_allowed(client_ip):
            return web.json_response({"error": "Rate limit exceeded"}, status=429)
        try:
            data = await request.json()
        except Exception:
            data = {}
        provider = sanitize_text(data.get("provider", "")).strip().lower() or getattr(self.config.translation, "provider", "nllb")
        if hasattr(self, "translator") and self.translator:
            asyncio.create_task(self.translator.prewarm_async())
        return web.json_response({"status": "prewarming", "provider": provider})

    async def _handle_translation_stats(self, request: web.Request) -> web.Response:
        stats = {}
        if hasattr(self, "translator") and self.translator and hasattr(self.translator, "disk_cache") and self.translator.disk_cache:
            stats = self.translator.disk_cache.get_stats()
        return web.json_response({"status": "ok", "stats": stats})

    async def _handle_control_start(self, request: web.Request) -> web.Response:
        if not self._check_operator_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if self.on_start_requested:
            self.on_start_requested()
        self._status_cache.clear()
        await self.broadcast_display_status_if_changed(force_refresh=True)
        return web.json_response({"status": "success", "message": "Captioner started."})

    async def _handle_control_stop(self, request: web.Request) -> web.Response:
        if not self._check_operator_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if self.on_stop_requested:
            self.on_stop_requested()
        self._status_cache.clear()
        await self.broadcast_display_status_if_changed(force_refresh=True)
        return web.json_response({"status": "success", "message": "Captioner stopped."})

    # ──────────────────────────────────────────────────────────────────────────
    # Scheduler API Handlers
    # ──────────────────────────────────────────────────────────────────────────

    def _scheduler_status_payload(self) -> dict:
        """Build a full scheduler status dict for API responses."""
        from dataclasses import asdict
        sched = self.scheduler
        if sched is None:
            return {
                "scheduler_enabled": False,
                "timer": {"active": False, "remaining_seconds": 0, "target_timestamp": None, "target_formatted": None},
                "schedules": [],
                "next_event": None,
                "obs_auto_stop_on_stream": getattr(self.config.obs, "auto_stop_on_stream", False),
                "obs_auto_stop_on_record": getattr(self.config.obs, "auto_stop_on_record", False),
            }
        return {
            "scheduler_enabled": sched._config.enabled,
            "timer": sched.get_timer_status(),
            "schedules": [asdict(s) for s in sched.get_schedules()],
            "next_event": sched.get_next_event(),
            "obs_auto_stop_on_stream": getattr(self.config.obs, "auto_stop_on_stream", False),
            "obs_auto_stop_on_record": getattr(self.config.obs, "auto_stop_on_record", False),
        }

    async def _handle_scheduler_status(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        return web.json_response(self._scheduler_status_payload())

    async def _handle_scheduler_set_timer(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if self.scheduler is None:
            return web.json_response({"error": "Scheduler not initialized."}, status=503)
        try:
            data = await request.json()
        except Exception:
            data = {}

        target_ts = None
        action_msg = "Auto-stop timer set."
        if "add_minutes" in data:
            target_ts = self.scheduler.add_duration(float(data["add_minutes"]) * 60.0)
            action_msg = f"Added {data['add_minutes']}m to timer."
        elif "add_seconds" in data:
            target_ts = self.scheduler.add_duration(float(data["add_seconds"]))
            action_msg = f"Added {data['add_seconds']}s to timer."
        elif "end_time" in data and data["end_time"]:
            target_ts = self.scheduler.set_end_time(str(data["end_time"]))
            if target_ts is None:
                return web.json_response({"error": f"Could not parse end_time: '{data['end_time']}'"}, status=400)
        elif "duration_seconds" in data:
            target_ts = self.scheduler.set_duration(float(data["duration_seconds"]))
        elif "duration_minutes" in data:
            target_ts = self.scheduler.set_duration(float(data["duration_minutes"]) * 60.0)
        else:
            return web.json_response({"error": "Provide 'add_minutes', 'duration_minutes', 'duration_seconds', or 'end_time'."}, status=400)

        from .config import save_config
        save_config(self.config)
        return web.json_response({
            "status": "success",
            "message": action_msg,
            "timer": self.scheduler.get_timer_status(),
        })

    async def _handle_scheduler_cancel_timer(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if self.scheduler is None:
            return web.json_response({"error": "Scheduler not initialized."}, status=503)
        self.scheduler.cancel_timer()
        return web.json_response({"status": "success", "message": "Timer cancelled.", "timer": self.scheduler.get_timer_status()})

    async def _handle_scheduler_get_schedules(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        from dataclasses import asdict
        schedules = [asdict(s) for s in (self.scheduler.get_schedules() if self.scheduler else [])]
        return web.json_response({"status": "success", "schedules": schedules})

    async def _handle_scheduler_post_schedule(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if self.scheduler is None:
            return web.json_response({"error": "Scheduler not initialized."}, status=503)
        try:
            data = await request.json()
        except Exception:
            return web.json_response({"error": "Invalid JSON body."}, status=400)

        schedule_id = data.get("id", "")
        if schedule_id:
            # Update existing
            updated = self.scheduler.update_schedule(schedule_id, data)
            if not updated:
                return web.json_response({"error": f"Schedule '{schedule_id}' not found."}, status=404)
            msg = "Schedule updated."
        else:
            # Create new
            updated = self.scheduler.add_schedule(data)
            msg = "Schedule created."

        from dataclasses import asdict
        from obs_captioner.config import save_config
        save_config(self.config)
        return web.json_response({"status": "success", "message": msg, "schedule": asdict(updated)})

    async def _handle_scheduler_delete_schedule(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if self.scheduler is None:
            return web.json_response({"error": "Scheduler not initialized."}, status=503)
        schedule_id = request.match_info.get("schedule_id", "")
        removed = self.scheduler.remove_schedule(schedule_id)
        if not removed:
            return web.json_response({"error": f"Schedule '{schedule_id}' not found."}, status=404)
        from obs_captioner.config import save_config
        save_config(self.config)
        return web.json_response({"status": "success", "message": f"Schedule '{schedule_id}' deleted."})

    async def _handle_scheduler_update_config(self, request: web.Request) -> web.Response:
        """Update OBS auto-stop toggles and global scheduler enabled flag."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            data = await request.json()
        except Exception:
            return web.json_response({"error": "Invalid JSON body."}, status=400)

        if "auto_stop_on_stream" in data:
            self.config.obs.auto_stop_on_stream = bool(data["auto_stop_on_stream"])
        if "auto_stop_on_record" in data:
            self.config.obs.auto_stop_on_record = bool(data["auto_stop_on_record"])
        if "scheduler_enabled" in data and self.scheduler is not None:
            self.scheduler._config.enabled = bool(data["scheduler_enabled"])
            self.config.scheduler.enabled = self.scheduler._config.enabled

        from obs_captioner.config import save_config
        save_config(self.config)
        return web.json_response({
            "status": "success",
            "message": "Scheduler config updated.",
            **self._scheduler_status_payload(),
        })

    async def _handle_control_restart(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        logger.info("Received request to restart application.")
        if self.on_restart_requested:
            # Notify connected clients via WebSocket
            try:
                await self.broadcast_control({
                    "type": "server_restarting",
                    "instance_id": self.instance_id,
                    "message": "Application is restarting now...",
                })
            except Exception:
                pass

            asyncio.get_event_loop().call_later(0.2, self.on_restart_requested)
            return web.json_response({
                "status": "restarting",
                "instance_id": self.instance_id,
                "message": "Application is restarting...",
            })
        return web.json_response({"error": "Restart handler not configured."}, status=500)

    async def _handle_control_shutdown(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        logger.info("Received request to shut down application.")
        if self.on_shutdown_requested:
            asyncio.get_event_loop().call_later(0.2, self.on_shutdown_requested)
            return web.json_response({"status": "shutting_down", "message": "Application is shutting down..."})
        return web.json_response({"error": "Shutdown handler not configured."}, status=500)

    async def _handle_control_reopen_screen(self, request: web.Request) -> web.Response:
        """1-Click Emergency Trigger: Restores the screen projector and starts live captions."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)

        try:
            data = await request.json()
        except Exception:
            data = {}

        try:
            mon_idx = int(request.query.get("monitor", data.get("monitor_index", self.config.obs.projector_monitor_index or 1)))
        except (ValueError, TypeError):
            mon_idx = 1
        mix_type = sanitize_text(request.query.get("mix_type", data.get("mix_type", self.config.obs.projector_type or "preview")))

        # 1. Start / Resume live captioning
        if self.on_start_requested:
            self.on_start_requested()

        # 2. Trigger OBS Projector Open
        projector_ok = False
        if self.obs_client:
            projector_ok = await self.obs_client.open_projector(mix_type=mix_type, monitor_index=mon_idx)

        self._status_cache.clear()
        await self.broadcast_display_status_if_changed(force_refresh=True)
        return web.json_response({
            "status": "success",
            "action": "reopen_screen",
            "message": f"Screen Projector ({mix_type} on Monitor {mon_idx}) triggered and Live Captions active.",
            "monitor_index": mon_idx,
            "projector_opened": projector_ok,
            "captions_active": True,
        })

    async def _handle_get_obs_status(self, request: web.Request) -> web.Response:
        """Return real-time OBS WebSocket connection status and diagnostic telemetry."""
        if not self.obs_client:
            return web.json_response({
                "enabled": getattr(self.config.obs, "enabled", False),
                "connected": False,
                "host": getattr(self.config.obs, "host", "127.0.0.1"),
                "port": getattr(self.config.obs, "port", 4455),
                "has_password": bool(getattr(self.config.obs, "password", "")),
                "current_scene": "",
                "last_connect_error": "OBS WebSocket client not initialized in this process.",
                "last_projector_error": None,
            })
        status = self.obs_client.get_status()
        return web.json_response(status)

    async def _handle_post_obs_reconnect(self, request: web.Request) -> web.Response:
        """Update OBS WebSocket connection credentials and trigger immediate reconnect."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if not self.obs_client:
            return web.json_response({"error": "OBS WebSocket client not initialized"}, status=503)

        try:
            body = await request.json()
            if "host" in body and str(body["host"]).strip():
                self.config.obs.host = str(body["host"]).strip()
            if "port" in body:
                try:
                    self.config.obs.port = int(body["port"])
                except (ValueError, TypeError):
                    pass
            if "password" in body and body["password"] != self.SECRET_SENTINEL:
                self.config.obs.password = str(body["password"]).strip()
            if "enabled" in body:
                self.config.obs.enabled = bool(body["enabled"])
            save_config(self.config)
        except Exception as ex:
            logger.debug(f"Error parsing reconnect payload: {ex}")

        connected = await self.obs_client.reconnect(self.config.obs)
        if connected:
            return web.json_response({
                "status": "success",
                "connected": True,
                "message": f"Successfully connected and authenticated with OBS Studio WebSocket (ws://{self.config.obs.host}:{self.config.obs.port})!",
                "current_scene": self.obs_client.current_scene or "",
            })
        else:
            err_msg = self.obs_client.last_connect_error or f"Could not connect to OBS Studio at ws://{self.config.obs.host}:{self.config.obs.port}. Please verify OBS Studio is running and WebSocket server is enabled in Tools -> WebSocket Server Settings."
            return web.json_response({
                "status": "error",
                "connected": False,
                "message": err_msg,
                "last_connect_error": self.obs_client.last_connect_error,
            }, status=400)

    async def _handle_open_projector(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if not self.obs_client:
            return web.json_response({
                "status": "error",
                "message": "OBS WebSocket client not initialized"
            }, status=503)

        try:
            data = await request.json()
        except Exception:
            data = {}

        mix_type = sanitize_text(data.get("mix_type", self.config.obs.projector_type or "preview"))
        try:
            raw_mon = data.get("monitor_index", self.config.obs.projector_monitor_index)
            monitor_index = int(raw_mon) if raw_mon is not None else 1
        except (ValueError, TypeError):
            monitor_index = 1
        source_name = sanitize_text(data.get("source_name", self.config.obs.projector_source_name or ""))

        success = await self.obs_client.open_projector(
            mix_type=mix_type,
            monitor_index=monitor_index,
            source_name=source_name if source_name else None,
        )

        target_label = "Windowed Projector" if monitor_index == -1 else f"Screen {monitor_index + 1} (Monitor {monitor_index})"
        if success:
            return web.json_response({
                "status": "success",
                "message": f"Successfully opened OBS Projector ({mix_type.upper()}) on {target_label}!",
                "mix_type": mix_type,
                "monitor_index": monitor_index,
            })
        else:
            err = self.obs_client.last_projector_error or self.obs_client.last_connect_error or "Failed to open projector. Check OBS WebSocket."
            return web.json_response({
                "status": "error",
                "message": f"Failed to open OBS projector: {err}",
                "last_projector_error": self.obs_client.last_projector_error,
                "connected": self.obs_client.is_connected,
            }, status=500)

    async def _handle_get_monitors(self, request: web.Request) -> web.Response:
        if not self.obs_client:
            return web.json_response({"monitors": []})
        monitors = await self.obs_client.get_monitors()
        return web.json_response({"monitors": monitors})

    async def _handle_get_scenes(self, request: web.Request) -> web.Response:
        if not self.obs_client:
            return web.json_response({"connected": False, "current_scene": "", "scenes": []})
        scene_info = await self.obs_client.get_scene_list()
        return web.json_response(scene_info)

    async def _handle_get_history(self, request: web.Request) -> web.Response:
        search = sanitize_text(request.query.get("search", ""), max_len=100)
        try:
            limit = min(500, max(1, int(request.query.get("limit", 100))))
        except ValueError:
            limit = 100
        entries = self.history.get_history(limit=limit, search=search)

        since_id_param = request.query.get("since_id")
        if since_id_param is not None:
            try:
                since_id_val = int(since_id_param)
                entries = [e for e in entries if e.get("id", 0) > since_id_val]
            except ValueError:
                pass

        since_ts_param = request.query.get("since_ts")
        if since_ts_param is not None:
            try:
                since_ts_val = float(since_ts_param)
                if math.isfinite(since_ts_val):
                    entries = [e for e in entries if e.get("timestamp", 0) > since_ts_val]
            except ValueError:
                pass

        if since_id_param is None and since_ts_param is None:
            since_param = request.query.get("since")
            if since_param is not None:
                try:
                    since_val = float(since_param)
                    if math.isfinite(since_val):
                        if since_val >= 1_000_000_000:
                            entries = [e for e in entries if e.get("timestamp", 0) > since_val]
                        else:
                            entries = [e for e in entries if e.get("id", 0) > since_val]
                except ValueError:
                    pass

        lang = sanitize_text(request.query.get("lang", "")).strip().lower()
        if lang and lang not in ("en", "original", "none", ""):
            target_cfg_lang = getattr(getattr(self.config, "translation", None), "target_language", "")
            batch_timeout = max(15.0, min(60.0, len(entries) * 0.5))

            async def _translate_entry(entry: dict) -> dict:
                src = entry.get("text", "")
                if not src:
                    return {**{k: v for k, v in entry.items() if k != "original_text"}, "translated": False}
                if lang == target_cfg_lang and entry.get("translated_text"):
                    return {
                        **entry,
                        "text": entry["translated_text"],
                        "original_text": src,
                        "translated": True,
                    }
                if getattr(self, "translator", None):
                    try:
                        t_text, did_tr = await asyncio.wait_for(
                            self._translate_with_status(
                                src,
                                target_lang=lang,
                                per_request_timeout=5.0,
                            ),
                            timeout=batch_timeout,
                        )
                        if did_tr and t_text:
                            return {**entry, "text": t_text, "original_text": src, "translated": True}
                    except Exception:
                        pass
                return {**{k: v for k, v in entry.items() if k != "original_text"}, "translated": False}

            results = await asyncio.gather(*[_translate_entry(e) for e in entries], return_exceptions=True)
            entries = [
                r if isinstance(r, dict) else {**{k: v for k, v in e.items() if k != "original_text"}, "translated": False}
                for r, e in zip(results, entries)
            ]
        return web.json_response({"history": entries})

    async def _handle_clear_history(self, request: web.Request) -> web.Response:
        if not self._check_operator_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        self.history.clear()
        return web.json_response({"status": "success", "message": "History cleared."})

    async def _handle_export_transcript(self, request: web.Request) -> web.Response:
        fmt = sanitize_text(request.query.get("format", "srt").lower(), max_len=5)
        raw_filename = f"captions_{int(time.time())}.{fmt}"
        safe_filename = sanitize_filename(raw_filename)

        if fmt == "vtt":
            content = self.history.export_vtt()
            content_type = "text/vtt"
        elif fmt == "txt":
            content = self.history.export_txt()
            content_type = "text/plain"
        else:
            content = self.history.export_srt()
            content_type = "text/plain"

        headers = {
            "Content-Disposition": f'attachment; filename="{safe_filename}"',
        }
        return web.Response(text=content, content_type=content_type, headers=headers)

    async def _handle_filter_state(self, request: web.Request) -> web.Response:
        censor = self._make_filter()
        return web.json_response(censor.get_filter_state())

    async def _handle_filter_test(self, request: web.Request) -> web.Response:
        client_ip = self._client_ip(request)
        if not self.rate_limiter.is_allowed(client_ip):
            return web.json_response({"error": "Rate limit exceeded"}, status=429)
        try:
            data = await request.json()
            test_text = sanitize_text(data.get("text", ""))
            censor = self._make_filter()
            filtered, was_censored = censor.filter_text(test_text)
            return web.json_response({
                "original": test_text,
                "filtered": filtered,
                "was_censored": was_censored,
                "mode": self.config.censor.mode,
            })
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def _handle_add_blacklist(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            data = await request.json()
            term = data.get("term", "")
            valid, msg = validate_censor_term(term)
            if not valid:
                return web.json_response({"error": msg}, status=400)
            
            censor = self._make_filter()
            censor.add_blacklist_term(msg)
            save_config(self.config)
            if self.on_config_updated:
                self.on_config_updated(self.config)
            return web.json_response({"status": "success", "filter_state": censor.get_filter_state()})
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def _handle_remove_blacklist(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            data = await request.json()
            term = data.get("term", "")
            censor = self._make_filter()
            censor.remove_blacklist_term(term)
            save_config(self.config)
            if self.on_config_updated:
                self.on_config_updated(self.config)
            return web.json_response({"status": "success", "filter_state": censor.get_filter_state()})
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def _handle_add_whitelist(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            data = await request.json()
            term = data.get("term", "")
            valid, msg = validate_censor_term(term)
            if not valid:
                return web.json_response({"error": msg}, status=400)
            
            censor = self._make_filter()
            censor.add_whitelist_term(msg)
            save_config(self.config)
            if self.on_config_updated:
                self.on_config_updated(self.config)
            return web.json_response({"status": "success", "filter_state": censor.get_filter_state()})
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def _handle_remove_whitelist(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            data = await request.json()
            term = data.get("term", "")
            censor = self._make_filter()
            censor.remove_whitelist_term(term)
            save_config(self.config)
            if self.on_config_updated:
                self.on_config_updated(self.config)
            return web.json_response({"status": "success", "filter_state": censor.get_filter_state()})
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def _handle_set_replacement(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            data = await request.json()
            original = data.get("original", "")
            replacement = data.get("replacement", "")
            v1, orig_clean = validate_censor_term(original)
            v2, rep_clean = validate_censor_term(replacement)
            if not v1 or not v2:
                return web.json_response({"error": "Invalid replacement term."}, status=400)

            censor = self._make_filter()
            censor.set_replacement(orig_clean, rep_clean)
            save_config(self.config)
            if self.on_config_updated:
                self.on_config_updated(self.config)
            return web.json_response({"status": "success", "filter_state": censor.get_filter_state()})
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def _handle_remove_replacement(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            data = await request.json()
            original = data.get("original", "")
            censor = self._make_filter()
            censor.remove_replacement(original)
            save_config(self.config)
            if self.on_config_updated:
                self.on_config_updated(self.config)
            return web.json_response({"status": "success", "filter_state": censor.get_filter_state()})
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def _handle_export_filter(self, request: web.Request) -> web.Response:
        """Export custom blacklist, whitelist, and replacements as a portable JSON file."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        payload = {
            "blacklist": self.config.censor.custom_blacklist,
            "whitelist": self.config.censor.custom_whitelist,
            "replacements": self.config.censor.custom_replacements,
        }
        return web.Response(
            text=json.dumps(payload, indent=2),
            content_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="voxstream_filters.json"'},
        )

    async def _handle_import_filter(self, request: web.Request) -> web.Response:
        """Import filter rules from JSON. Merges by default; replaces all when replace_all is true."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                return web.json_response({"error": "Import body must be a JSON object."}, status=400)
            blacklist = body.get("blacklist") or []
            whitelist = body.get("whitelist") or []
            replacements = body.get("replacements") or {}
            if isinstance(blacklist, str):
                blacklist = [blacklist]
            if isinstance(whitelist, str):
                whitelist = [whitelist]
            if not isinstance(replacements, dict):
                return web.json_response({"error": "'replacements' must be a JSON object."}, status=400)
            replace_all = bool(body.get("replace_all", False))

            if replace_all:
                self.config.censor.custom_blacklist = list(blacklist)
                self.config.censor.custom_whitelist = list(whitelist)
                self.config.censor.custom_replacements = dict(replacements)
            else:
                existing_bl = {str(t).strip().lower() for t in self.config.censor.custom_blacklist}
                for term in blacklist:
                    key = str(term).strip().lower()
                    if key and key not in existing_bl:
                        existing_bl.add(key)
                        self.config.censor.custom_blacklist.append(term)
                existing_wl = {str(t).strip().lower() for t in self.config.censor.custom_whitelist}
                for term in whitelist:
                    key = str(term).strip().lower()
                    if key and key not in existing_wl:
                        existing_wl.add(key)
                        self.config.censor.custom_whitelist.append(term)
                self.config.censor.custom_replacements.update(dict(replacements))

            save_config(self.config)
            if self.on_config_updated:
                self.on_config_updated(self.config)
            return web.json_response({
                "status": "success",
                "message": "Imported filter rules successfully",
                "blacklist": self.config.censor.custom_blacklist,
                "whitelist": self.config.censor.custom_whitelist,
                "replacements": self.config.censor.custom_replacements,
            })
        except Exception as e:
            logger.error(f"Error importing filter rules: {e}")
            return web.json_response({"error": str(e)}, status=400)

    async def _handle_get_vocabulary(self, request: web.Request) -> web.Response:
        church_name = getattr(self.config.general, "church_name", "")
        vocab = VocabularyReplacer(self.config.vocabulary, church_name=church_name)
        return web.json_response({
            "enabled": self.config.vocabulary.enabled,
            "terms": vocab.get_terms(),
            "count": len(vocab.get_terms()),
            "church_name": church_name,
            "church_mode": getattr(self.config.general, "church_mode", True),
        })

    async def _handle_set_vocabulary(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            data = await request.json()
            original = sanitize_text(data.get("original", "")).strip()
            replacement = sanitize_text(data.get("replacement", "")).strip()
            if not original or not replacement:
                return web.json_response({"error": "Both original and replacement are required."}, status=400)

            church_name = getattr(self.config.general, "church_name", "")
            from ..profiles import get_profile_manager
            pm = get_profile_manager()
            prof = pm.get_profile(church_name)
            prof_terms = dict(prof.get("terms", {}))
            orig_key = original.lower()
            prof_terms[orig_key] = replacement
            pm.update_profile_words(church_name, terms=prof_terms)
            self.config.vocabulary.terms = prof_terms

            vocab = VocabularyReplacer(self.config.vocabulary, church_name=church_name)
            vocab.add_term(original, replacement)
            save_config(self.config)
            if self.on_config_updated:
                self.on_config_updated(self.config)
            return web.json_response({"status": "success", "terms": vocab.get_terms()})
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def _handle_remove_vocabulary(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            data = await request.json()
            original = sanitize_text(data.get("original", "")).strip()
            church_name = getattr(self.config.general, "church_name", "")
            from ..profiles import get_profile_manager
            pm = get_profile_manager()
            prof = pm.get_profile(church_name)
            prof_terms = dict(prof.get("terms", {}))
            orig_lower = original.lower()
            if original in prof_terms:
                del prof_terms[original]
            if orig_lower in prof_terms:
                del prof_terms[orig_lower]
            pm.update_profile_words(church_name, terms=prof_terms)

            vocab = VocabularyReplacer(self.config.vocabulary, church_name=church_name)
            vocab.remove_term(original)
            self.config.vocabulary.terms = prof_terms
            save_config(self.config)
            if self.on_config_updated:
                self.on_config_updated(self.config)
            return web.json_response({"status": "success", "terms": vocab.get_terms()})
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def _handle_test_vocabulary(self, request: web.Request) -> web.Response:
        try:
            data = await request.json()
            sample_text = data.get("text", "")
            church_name = getattr(self.config.general, "church_name", "")
            vocab = VocabularyReplacer(self.config.vocabulary, church_name=church_name)
            modified, was_changed = vocab.replace(sample_text)
            return web.json_response({
                "original": sample_text,
                "modified": modified,
                "was_modified": was_changed,
            })
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def _handle_bulk_vocabulary(self, request: web.Request) -> web.Response:
        """Bulk import custom vocabulary terms from CSV, TSV, or dictionary."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            data = await request.json()
            csv_data = data.get("csv_data", "")
            terms_dict = data.get("terms", {})
            replace_all = bool(data.get("replace_all", False))

            church_name = getattr(self.config.general, "church_name", "")
            from ..profiles import get_profile_manager
            pm = get_profile_manager()
            prof = pm.get_profile(church_name)
            prof_terms = {} if replace_all else dict(prof.get("terms", {}))

            imported = 0

            if csv_data:
                temp_cfg = VocabularyConfig(terms={})
                temp_replacer = VocabularyReplacer(temp_cfg)
                imported = temp_replacer.import_csv(csv_data, replace_all=True)
                for k, v in temp_cfg.terms.items():
                    prof_terms[k] = v
            elif terms_dict and isinstance(terms_dict, dict):
                for orig, rep in terms_dict.items():
                    k = str(orig).strip().lower()
                    v = str(rep).strip()
                    if k and v:
                        prof_terms[k] = v
                        imported += 1

            pm.update_profile_words(church_name, terms=prof_terms)
            self.config.vocabulary.terms = prof_terms
            save_config(self.config)
            if self.on_config_updated:
                self.on_config_updated(self.config)

            vocab = VocabularyReplacer(self.config.vocabulary, church_name=church_name)
            return web.json_response({
                "status": "success",
                "imported_count": imported,
                "total_count": len(self.config.vocabulary.terms),
                "terms": vocab.get_terms(),
            })
        except Exception as e:
            logger.error(f"Bulk vocabulary import error: {e}")
            return web.json_response({"error": str(e)}, status=400)

    async def _handle_export_vocabulary(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        church_name = getattr(self.config.general, "church_name", "")
        vocab = VocabularyReplacer(self.config.vocabulary, church_name=church_name)
        csv_text = vocab.export_csv()
        filename = f"voxstream_glossary_{int(time.time())}.csv"
        headers = {
            "Content-Disposition": f'attachment; filename="{filename}"',
        }
        return web.Response(text=csv_text, content_type="text/csv", headers=headers)

    async def _handle_clear_vocabulary(self, request: web.Request) -> web.Response:
        """Clear all custom vocabulary terms."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        church_name = getattr(self.config.general, "church_name", "")
        from ..profiles import get_profile_manager
        pm = get_profile_manager()
        pm.update_profile_words(church_name, terms={})
        self.config.vocabulary.terms = {}
        vocab = VocabularyReplacer(self.config.vocabulary)
        vocab.clear()
        save_config(self.config)
        if self.on_config_updated:
            self.on_config_updated(self.config)
        return web.json_response({"status": "success", "message": "Glossary cleared.", "terms": {}})

    async def _handle_get_profiles(self, request: web.Request) -> web.Response:
        """List available organization profiles metadata and the active profile data."""
        from ..profiles import get_profile_manager
        pm = get_profile_manager()
        profiles_meta = pm.list_profiles_metadata()
        church_name = getattr(self.config.general, "church_name", "Waypoint Church")
        active_data = pm.get_profile(church_name)

        active_slug = "waypoint" if church_name.strip().lower().startswith("waypoint") else "default"
        c_lower = church_name.strip().lower()
        for p in profiles_meta:
            if p["id"].lower() == c_lower or p["name"].strip().lower() == c_lower:
                active_slug = p["id"]
                break

        return web.json_response({
            "profiles": profiles_meta,
            "active_profile": active_slug,
            "profile": active_data,
        })

    async def _handle_post_profiles(self, request: web.Request) -> web.Response:
        """Create, select, or delete organization profiles."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            from ..profiles import get_profile_manager
            from ..config import save_config
            pm = get_profile_manager()
            action = body.get("action", "").lower().strip()

            active_slug = ""
            active_data = None

            # a) Create profile
            if action == "create" or body.get("create"):
                name = body.get("name", "Custom")
                church_mode = bool(body.get("church_mode", True))
                copy_from = body.get("copy_from")
                slug, prof = pm.create_profile(
                    name=name,
                    church_mode=church_mode,
                    copy_from=copy_from,
                )
                self.config.general.church_name = prof.get("name", name)
                self.config.general.church_mode = bool(prof.get("church_mode", True))
                self.config.vocabulary.terms = dict(prof.get("terms", {}))
                self.config.gemini_live.custom_vocabulary = list(prof.get("speech_biasing_words", []))
                save_config(self.config)
                if self.on_config_updated:
                    self.on_config_updated(self.config)
                active_slug = slug
                active_data = prof

            # b) Delete profile
            elif action == "delete" or body.get("delete"):
                slug = body.get("slug") or body.get("name") or ""
                deleted = pm.delete_profile(slug)
                curr_church = getattr(self.config.general, "church_name", "")
                if deleted:
                    curr_slug = re.sub(r"[^\w\-]+", "_", curr_church.strip().lower()).strip("_")
                    if curr_slug == slug or curr_church.strip().lower() == slug.lower():
                        if getattr(self.config.general, "church_mode", True):
                            self.config.general.church_name = "Waypoint Church"
                            self.config.general.church_mode = True
                            active_slug = "waypoint"
                        else:
                            self.config.general.church_name = "General Organization"
                            self.config.general.church_mode = False
                            active_slug = "default"
                        save_config(self.config)
                        if self.on_config_updated:
                            self.on_config_updated(self.config)
                active_data = pm.get_profile(self.config.general.church_name)
                if not active_slug:
                    active_slug = "waypoint" if self.config.general.church_name.strip().lower().startswith("waypoint") else "default"

            # c) Select or update profile
            else:
                target = (body.get("name") or body.get("select") or body.get("slug") or "").strip()
                data = body.get("data")
                if data and target:
                    pm.save_profile(target, data)
                if target:
                    prof = pm.get_profile(target)
                    self.config.vocabulary.terms = dict(prof.get("terms", {}))
                    self.config.gemini_live.custom_vocabulary = list(prof.get("speech_biasing_words", []))
                    self.config.general.church_name = prof.get("name", target)
                    if "church_mode" in prof:
                        self.config.general.church_mode = bool(prof["church_mode"])
                    save_config(self.config)
                    if self.on_config_updated:
                        self.on_config_updated(self.config)
                    active_slug = target
                    active_data = prof
                else:
                    active_data = pm.get_profile(self.config.general.church_name)
                    active_slug = "waypoint" if self.config.general.church_name.strip().lower().startswith("waypoint") else "default"

            await self.broadcast_control({"type": "config_updated", "config": self.get_masked_config_dict()})

            profiles_meta = pm.list_profiles_metadata()
            if not active_slug:
                active_slug = "waypoint" if getattr(self.config.general, "church_mode", True) else "default"
            if not active_data:
                active_data = pm.get_profile(self.config.general.church_name)

            return web.json_response({
                "status": "success",
                "profiles": profiles_meta,
                "active_profile": active_slug,
                "profile": active_data,
            })
        except Exception as e:
            logger.error(f"Error managing profiles: {e}")
            return web.json_response({"status": "error", "message": str(e)}, status=400)

    async def _handle_export_profile(self, request: web.Request) -> web.Response:
        """Export an organization profile as a portable JSON file download."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        from ..profiles import get_profile_manager
        slug = (request.query.get("slug") or "").strip()
        if not slug:
            slug = getattr(self.config.general, "church_name", "") or ""
        pm = get_profile_manager()
        profile_data = pm.get_profile(slug)
        safe_slug = re.sub(r"[^\w\-. ]+", "_", slug or "profile").strip() or "profile"
        filename = f"{safe_slug}.json"
        return web.Response(
            text=json.dumps(profile_data, indent=2),
            content_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    async def _handle_import_profile(self, request: web.Request) -> web.Response:
        """Import an organization profile from JSON (wrapped or raw form) and activate it."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                return web.json_response({"status": "error", "message": "Import body must be a JSON object."}, status=400)
            from ..profiles import get_profile_manager
            pm = get_profile_manager()
            if isinstance(body.get("data"), dict):
                data = dict(body["data"])
                name = (body.get("name") or data.get("name") or "").strip()
            else:
                data = dict(body)
                name = (data.get("name") or "").strip()
            if not name:
                return web.json_response({"status": "error", "message": "Imported profile must include a 'name'."}, status=400)
            data.setdefault("name", name)
            slug = pm.save_profile(name, data)
            self.config.general.church_name = data.get("name", name)
            if "church_mode" in data:
                self.config.general.church_mode = bool(data["church_mode"])
            if "terms" in data and isinstance(data["terms"], dict):
                self.config.vocabulary.terms = dict(data["terms"])
            if "speech_biasing_words" in data and isinstance(data["speech_biasing_words"], list):
                self.config.gemini_live.custom_vocabulary = list(data["speech_biasing_words"])
            save_config(self.config)
            if self.on_config_updated:
                self.on_config_updated(self.config)
            return web.json_response({
                "status": "success",
                "message": f"Imported profile '{name}'",
                "profiles": pm.list_profiles_metadata(),
                "active_profile": slug,
                "profile": data,
            })
        except Exception as e:
            logger.error(f"Error importing profile: {e}")
            return web.json_response({"status": "error", "message": str(e)}, status=400)

    async def _handle_post_profile_biasing(self, request: web.Request) -> web.Response:
        """Update speech biasing words for the active organization profile."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            data = await request.json()
            raw_words = data.get("words", [])
            if isinstance(raw_words, str):
                raw_words = re.split(r"[\n,]+", raw_words)
            cleaned_words = []
            seen = set()
            for w in raw_words:
                item = sanitize_text(str(w)).strip()
                if item and item.lower() not in seen:
                    seen.add(item.lower())
                    cleaned_words.append(item)

            church_name = getattr(self.config.general, "church_name", "")
            from ..profiles import get_profile_manager
            pm = get_profile_manager()
            pm.update_profile_words(church_name, speech_biasing_words=cleaned_words)

            self.config.gemini_live.custom_vocabulary = cleaned_words
            save_config(self.config)
            if self.on_config_updated:
                self.on_config_updated(self.config)

            return web.json_response({
                "status": "success",
                "count": len(cleaned_words),
                "words": cleaned_words,
            })
        except Exception as e:
            logger.error(f"Error updating profile speech biasing: {e}")
            return web.json_response({"error": str(e)}, status=400)

    def _ensure_caption_queue(self, ws: web.WebSocketResponse) -> asyncio.Queue:
        queue = self.caption_queues.get(ws)
        if queue is None:
            queue = asyncio.Queue(maxsize=64)
            self.caption_queues[ws] = queue
            self.caption_tasks[ws] = asyncio.create_task(self._caption_sender_loop(ws, queue))
        return queue

    def _close_caption_client(self, ws: web.WebSocketResponse):
        self.caption_sockets.pop(ws, None)
        self.socket_roles.pop(ws, None)
        self.caption_queues.pop(ws, None)
        task = self.caption_tasks.pop(ws, None)
        current = asyncio.current_task()
        if task and task is not current and not task.done():
            task.cancel()
        try:
            res = ws.close()
            if asyncio.iscoroutine(res):
                close_task = asyncio.create_task(res)
                close_task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)
        except Exception:
            pass

    async def _caption_sender_loop(self, ws: web.WebSocketResponse, queue: asyncio.Queue):
        try:
            while True:
                item = await queue.get()
                try:
                    msg = item[1] if isinstance(item, tuple) else item
                    await ws.send_str(msg)
                finally:
                    queue.task_done()
        except asyncio.CancelledError:
            pass
        except Exception:
            pass
        finally:
            self._close_caption_client(ws)

    def _enqueue_caption(
        self,
        ws: web.WebSocketResponse,
        is_final: bool,
        msg_str: str,
        clear_interims: bool = False,
    ):
        if ws not in self.caption_sockets:
            return
        queue = self._ensure_caption_queue(ws)
        if clear_interims or queue.full():
            items = []
            while not queue.empty():
                try:
                    item = queue.get_nowait()
                    queue.task_done()
                    items.append(item)
                except asyncio.QueueEmpty:
                    break

            for item in items:
                if isinstance(item, tuple) and item[0]:
                    queue.put_nowait(item)
                elif not isinstance(item, tuple):
                    queue.put_nowait(item)

            if not queue.full():
                queue.put_nowait((is_final, msg_str))
            else:
                if is_final:
                    self._close_caption_client(ws)
        else:
            try:
                queue.put_nowait((is_final, msg_str))
            except asyncio.QueueFull:
                pass

    async def _handle_caption_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=25.0)
        await ws.prepare(request)
        lang = sanitize_text(get_query_param(request, "lang") or "en").lower().strip() or "en"
        role = sanitize_text(get_query_param(request, "role") or get_query_param(request, "type") or "").lower().strip()
        referer = (get_header_ci(request, "Referer") or "").lower()
        if not role:
            req_path = getattr(request, "path", "") or ""
            if "/ws/bible" in req_path or "/bible" in referer:
                role = "bible"
            elif "/ws/stage" in req_path or "/display" in referer or "/stage" in referer:
                role = "display"
            else:
                role = "caption"

        self.caption_sockets[ws] = lang
        self.socket_roles[ws] = role
        self._ensure_caption_queue(ws)
        if role == "display" and (self._status_push_task is None or self._status_push_task.done()):
            self._status_push_task = asyncio.create_task(self._status_push_loop(stop_when_no_display=True))
        try:
            try:
                status_info = await self._get_status_payload_async(request)
                display_status = self._extract_display_status(status_info)
                if self._last_broadcast_display_status is None:
                    self._last_broadcast_display_status = dict(display_status)

                snapshot_lines = list(self._recent_finals)
                if not snapshot_lines and self.history:
                    entries = self.history.get_history(limit=10)
                    for e in reversed(entries):
                        txt = e.get("text", "").strip()
                        if txt:
                            line_obj = {
                                "text": txt,
                                "is_final": True,
                                "timestamp": e.get("timestamp", 0),
                                "history_id": e.get("id", 0),
                            }
                            if e.get("translated_text") is not None:
                                line_obj["translated_text"] = e["translated_text"]
                            snapshot_lines.append(line_obj)

                if lang in ("en", "original", "none", ""):
                    self._enqueue_caption(
                        ws,
                        is_final=True,
                        msg_str=json.dumps({
                            "type": "snapshot",
                            "lines": snapshot_lines,
                            "translated": False,
                            "status": display_status,
                        }),
                    )
                elif not snapshot_lines or not getattr(self, "translator", None):
                    self._enqueue_caption(
                        ws,
                        is_final=True,
                        msg_str=json.dumps({
                            "type": "snapshot",
                            "lines": snapshot_lines,
                            "translated": False,
                            "status": display_status,
                        }),
                    )
                else:
                    async def _translate_snapshot():
                        try:
                            target_cfg_lang = getattr(getattr(self.config, "translation", None), "target_language", "")

                            async def _tr_line(line: dict) -> Tuple[dict, bool]:
                                t = (line.get("text") or "").strip()
                                if not t:
                                    return {**{k: v for k, v in line.items() if k != "original_text"}, "translated": False}, False
                                if lang == target_cfg_lang and line.get("translated_text"):
                                    return {
                                        **line,
                                        "text": line["translated_text"],
                                        "original_text": t,
                                        "translated": True,
                                    }, True
                                try:
                                    t_text, did_tr = await asyncio.wait_for(
                                        self._translate_with_status(t, target_lang=lang),
                                        timeout=5.0,
                                    )
                                    if did_tr and t_text:
                                        return {
                                            **line,
                                            "text": t_text,
                                            "original_text": t,
                                            "translated": True,
                                        }, True
                                except Exception:
                                    pass
                                fallback_line = {k: v for k, v in line.items() if k != "original_text"}
                                fallback_line["translated"] = False
                                return fallback_line, False

                            results = await asyncio.gather(*[_tr_line(l) for l in snapshot_lines], return_exceptions=True)
                            translated_lines = []
                            any_translated = False
                            for orig_line, res in zip(snapshot_lines, results):
                                if isinstance(res, tuple) and len(res) == 2 and isinstance(res[0], dict):
                                    translated_lines.append(res[0])
                                    if res[1]:
                                        any_translated = True
                                else:
                                    fallback_line = {k: v for k, v in orig_line.items() if k != "original_text"}
                                    fallback_line["translated"] = False
                                    translated_lines.append(fallback_line)

                            if ws in self.caption_sockets:
                                self._enqueue_caption(
                                    ws,
                                    is_final=True,
                                    msg_str=json.dumps({
                                        "type": "snapshot",
                                        "lines": translated_lines,
                                        "translated": any_translated,
                                        "status": display_status,
                                    }),
                                )
                        except asyncio.CancelledError:
                            pass
                        except Exception:
                            if ws in self.caption_sockets:
                                fallback_lines = [
                                    {**{k: v for k, v in l.items() if k != "original_text"}, "translated": False}
                                    for l in snapshot_lines
                                ]
                                self._enqueue_caption(
                                    ws,
                                    is_final=True,
                                    msg_str=json.dumps({
                                        "type": "snapshot",
                                        "lines": fallback_lines,
                                        "translated": False,
                                        "status": display_status,
                                    }),
                                )

                    task = asyncio.create_task(_translate_snapshot())
                    self._snapshot_tasks.add(task)
                    task.add_done_callback(self._snapshot_tasks.discard)
            except Exception:
                pass
            authorized = self._check_auth(request)
            async for msg in ws:
                if msg.type == web.WSMsgType.TEXT:
                    try:
                        data = json.loads(msg.data)
                        if data.get("type") in ("config_update", "config_updated") and role == "bible" and authorized:
                            await self.broadcast_control({"type": "config_updated", "config": self.get_masked_config_dict()})
                    except Exception:
                        pass
        finally:
            self._close_caption_client(ws)
        return ws

    async def _handle_control_ws(self, request: web.Request) -> web.WebSocketResponse:
        is_admin = self._check_auth(request)
        if not (is_admin or self._check_operator_auth(request)):
            return web.json_response({"error": "Unauthorized"}, status=401)
        ws = web.WebSocketResponse(heartbeat=25.0)
        await ws.prepare(request)
        self.control_sockets.add(ws)
        initial_db = getattr(self, "_last_vu_db", -100.0)
        try:
            await ws.send_json({"type": "vu_meter", "level_db": initial_db})
        except Exception:
            pass
        try:
            async for msg in ws:
                if msg.type == web.WSMsgType.TEXT:
                    try:
                        cmd = json.loads(msg.data)
                        action = cmd.get("action")
                        if action == "start":
                            if self.on_start_requested:
                                self.on_start_requested()
                            self._status_cache.clear()
                            await self.broadcast_display_status_if_changed(force_refresh=True)
                        elif action == "stop":
                            if self.on_stop_requested:
                                self.on_stop_requested()
                            self._status_cache.clear()
                            await self.broadcast_display_status_if_changed(force_refresh=True)
                        elif action in ("restart", "shutdown"):
                            if not is_admin:
                                await ws.send_str(json.dumps({"type": "error", "message": "Unauthorized"}))
                                continue
                            if action == "restart" and self.on_restart_requested:
                                self.on_restart_requested()
                            elif action == "shutdown" and self.on_shutdown_requested:
                                self.on_shutdown_requested()
                    except Exception:
                        pass
        finally:
            self.control_sockets.discard(ws)
        return ws

    async def _handle_audio_stream_ws(self, request: web.Request) -> web.WebSocketResponse:
        """WebSocket intake for raw 16kHz linear PCM audio bytes (e.g. streamed directly from OBS)."""
        if not self._check_auth(request):
            ws = web.WebSocketResponse(heartbeat=25.0)
            await ws.prepare(request)
            await ws.close(code=web.WSCloseCode.POLICY_VIOLATION, message=b"Unauthorized")
            return ws
        ws = web.WebSocketResponse(max_msg_size=1024 * 1024)
        await ws.prepare(request)
        logger.info("Direct OBS Audio stream connected via WebSocket.")

        try:
            async for msg in ws:
                if msg.type == web.WSMsgType.BINARY:
                    if self.audio_capture:
                        self.audio_capture.inject_audio_chunk(msg.data)
                elif msg.type == web.WSMsgType.ERROR:
                    logger.debug(f"Audio stream ws closed with exception {ws.exception()}")
        finally:
            logger.info("Direct OBS Audio stream disconnected.")
        return ws

    async def _handle_audio_chunk_post(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        data = await request.read()
        if self.audio_capture and data:
            self.audio_capture.inject_audio_chunk(data)
        return web.Response(text="OK")

    def _record_snapshot(self, payload: dict):
        """Track recent finals for replay to newly connected clients."""
        if not payload.get("is_final"):
            return
        text = (payload.get("text") or "").strip()
        if text:
            if payload.get("replace_last") and self._recent_finals:
                self._recent_finals[-1] = payload
            else:
                self._recent_finals.append(payload)
                if len(self._recent_finals) > self._max_snapshot_lines:
                    self._recent_finals.pop(0)

    async def broadcast_caption(self, payload: dict):
        self._record_snapshot(payload)
        if not self.caption_sockets:
            return
        raw_text = (payload.get("text") or "").strip()
        is_final = bool(payload.get("is_final"))
        target_cfg_lang = getattr(getattr(self.config, "translation", None), "target_language", "")

        lang_payloads: Dict[str, str] = {}
        non_english_finals_by_lang: Dict[str, list] = {}

        for ws, lang in list(self.caption_sockets.items()):
            if lang in ("en", "original", "none", "") or not raw_text:
                if "en" not in lang_payloads:
                    lang_payloads["en"] = json.dumps(payload)
                msg_str = lang_payloads["en"]
            elif not is_final:
                if lang not in lang_payloads:
                    if payload.get("translated_text") and lang == target_cfg_lang:
                        custom_payload = {
                            **payload,
                            "text": payload["translated_text"],
                            "original_text": raw_text,
                            "translated": True,
                        }
                    else:
                        custom_payload = {
                            **payload,
                            "text": raw_text,
                            "original_text": raw_text,
                            "translated": False,
                        }
                    lang_payloads[lang] = json.dumps(custom_payload)
                msg_str = lang_payloads[lang]
            else:
                non_english_finals_by_lang.setdefault(lang, []).append(ws)
                continue

            self._enqueue_caption(ws, is_final, msg_str)

        if non_english_finals_by_lang and raw_text:
            base_payload = {k: v for k, v in payload.items() if k != "original_text"}
            my_epoch = self._panic_epoch
            queued_at = time.monotonic()

            for lang, targets in non_english_finals_by_lang.items():
                self._caption_translate_seqs[lang] = self._caption_translate_seqs.get(lang, 0) + 1
                my_seq = self._caption_translate_seqs[lang]
                previous = self._caption_translate_chains.get(lang)

                async def _chained_lang_translate(
                    target_lang: str = lang,
                    lang_targets: list = targets,
                    prev_task: Optional[asyncio.Task] = previous,
                    seq_num: int = my_seq,
                ):
                    if prev_task is not None and not prev_task.done():
                        try:
                            await prev_task
                        except Exception:
                            pass

                    if my_epoch != self._panic_epoch:
                        return

                    active_targets = [
                        w for w in lang_targets
                        if w in self.caption_sockets and self.caption_sockets.get(w) == target_lang
                    ]
                    if not active_targets:
                        return

                    did_translate = False
                    t_text = raw_text
                    if target_lang == target_cfg_lang and payload.get("translated_text"):
                        t_text = payload["translated_text"]
                        did_translate = True
                    elif (
                        (self._caption_translate_seqs.get(target_lang, 0) - seq_num >= 5)
                        or (
                            self._caption_translate_seqs.get(target_lang, 0) > seq_num
                            and (time.monotonic() - queued_at) > 3.0
                        )
                    ):
                        t_text = raw_text
                        did_translate = False
                    else:
                        try:
                            t_text, did_translate = await asyncio.wait_for(
                                self._translate_with_status(raw_text, target_lang=target_lang),
                                timeout=5.0,
                            )
                        except (asyncio.TimeoutError, Exception):
                            t_text = raw_text
                            did_translate = False

                    if my_epoch != self._panic_epoch:
                        return

                    if did_translate and t_text:
                        out_payload = {
                            **base_payload,
                            "text": t_text,
                            "original_text": raw_text,
                            "translated": True,
                        }
                    else:
                        out_payload = {
                            **base_payload,
                            "text": raw_text,
                            "translated": False,
                        }

                    msg_str = json.dumps(out_payload)
                    for w in active_targets:
                        if w in self.caption_sockets and self.caption_sockets.get(w) == target_lang:
                            self._enqueue_caption(w, is_final=True, msg_str=msg_str)
                    await asyncio.sleep(0)

                task = asyncio.create_task(_chained_lang_translate())
                self._caption_translate_chains[lang] = task

                def _cleanup_chain(done_task: asyncio.Task, chain_lang: str = lang):
                    if self._caption_translate_chains.get(chain_lang) is done_task:
                        self._caption_translate_chains.pop(chain_lang, None)

                task.add_done_callback(_cleanup_chain)

        if is_final and self.control_sockets and self.history:
            try:
                stats = self.history.get_stats()
                asyncio.create_task(self.broadcast_control({"type": "stats_update", **stats}))
            except Exception:
                pass

    def broadcast_translated_audio(self, audio_bytes: bytes, mime_type: str = "audio/pcm;rate=24000", target_lang: Optional[str] = None):
        """Fan out synthesized interpreter audio to clients viewing in the target language."""
        if not self.caption_sockets or not audio_bytes:
            return
        target = target_lang or getattr(getattr(self.config, "translation", None), "target_language", "es") or "es"
        # First preference: non-English display clients whose lang strictly matches target
        matching_sockets = [
            ws for ws, lang in self.caption_sockets.items()
            if lang == target and lang not in ("en", "original", "none", "") and self.socket_roles.get(ws) == "display"
        ]
        if not matching_sockets:
            # Second preference: any client whose lang strictly matches target
            matching_sockets = [
                ws for ws, lang in self.caption_sockets.items()
                if lang == target and lang not in ("en", "original", "none", "")
            ]
        if not matching_sockets:
            return
        audio_b64 = base64.b64encode(audio_bytes).decode("ascii")
        msg_str = json.dumps({
            "type": "translated_audio",
            "mime": mime_type,
            "data": audio_b64,
        })
        for ws in matching_sockets:
            self._enqueue_caption(ws, is_final=False, msg_str=msg_str)

    async def broadcast_control(self, payload: dict):
        """Broadcast telemetry/config events to dashboard control websockets."""
        message = json.dumps(payload)
        if self.control_sockets:
            stale = []
            for ws in list(self.control_sockets):
                try:
                    await ws.send_str(message)
                except Exception:
                    stale.append(ws)
            for ws in stale:
                self.control_sockets.discard(ws)

        evt_type = payload.get("type")
        if evt_type in ("config_updated", "config_update"):
            public_msg = json.dumps({"type": "config_updated", "config": self.get_public_config_dict()})
            for ws in list(self.caption_sockets.keys()):
                if self.socket_roles.get(ws, "caption") in ("bible", "caption"):
                    self._enqueue_caption(ws, is_final=True, msg_str=public_msg)

        if evt_type in (
            "engine_changed",
            "config_updated",
            "config_update",
            "auto_mute_state_changed",
            "auto_stop_triggered",
            "engine_switch_progress",
        ):
            self._status_cache.clear()
            await self.broadcast_display_status_if_changed(force_refresh=True)

    async def broadcast_vu_level(self, db_level: float):
        """Broadcast audio VU level to dashboard clients."""
        self._last_vu_db = db_level
        await self.broadcast_control({"type": "vu_meter", "level_db": db_level})

    async def start(self) -> bool:
        """Start the web server."""
        if not self.config.overlay.enabled:
            return False

        host = self.config.overlay.host
        initial_port = self.config.overlay.port or 8765

        self.runner = web.AppRunner(self.app)
        await self.runner.setup()

        # Attempt to bind to requested port, auto-fallback if port is occupied (e.g. by REAPER)
        bound = False
        for retry in range(6):
            try:
                self.site = web.TCPSite(self.runner, host, initial_port, shutdown_timeout=1.0, reuse_address=True)
                await self.site.start()
                self.config.overlay.port = initial_port
                bound = True
                break
            except OSError:
                if retry < 5:
                    await asyncio.sleep(0.5)

        if not bound:
            for offset in range(1, 10):
                current_port = initial_port + offset
                try:
                    self.site = web.TCPSite(self.runner, host, current_port, shutdown_timeout=1.0, reuse_address=True)
                    await self.site.start()
                    self.config.overlay.port = current_port
                    bound = True
                    break
                except OSError:
                    continue

        if not bound:
            logger.error(f"Failed to bind web server to any port between {initial_port} and {initial_port + 9}")
            return False

        from ..hardware import get_local_ip
        lan_ip = get_local_ip()
        logger.info(f"✅ Local Dashboard:       http://127.0.0.1:{self.config.overlay.port}/dashboard")
        logger.info(f"✅ OBS Browser Source:     http://127.0.0.1:{self.config.overlay.port}/")
        if lan_ip and lan_ip != "127.0.0.1":
            logger.info(f"🌐 Network Dashboard:     http://{lan_ip}:{self.config.overlay.port}/dashboard")
            logger.info(f"📱 Mobile / Stage View:   http://{lan_ip}:{self.config.overlay.port}/display")
        if getattr(self.config, "update", None) and self.config.update.auto_check and self.updater:
            self._updater_task = asyncio.create_task(self._auto_check_updates_loop())
        if self._status_push_task is None or self._status_push_task.done():
            self._status_push_task = asyncio.create_task(self._status_push_loop(stop_when_no_display=False))
        return True

    async def stop(self):
        """Stop the web server cleanly with fast timeout."""
        tasks_to_await = []

        if self._status_push_task:
            if not self._status_push_task.done():
                self._status_push_task.cancel()
                tasks_to_await.append(self._status_push_task)
            self._status_push_task = None

        if self._updater_task:
            if not self._updater_task.done():
                self._updater_task.cancel()
                tasks_to_await.append(self._updater_task)
            self._updater_task = None

        for task in list(self._caption_translate_chains.values()):
            if task and not task.done():
                task.cancel()
                tasks_to_await.append(task)
        self._caption_translate_chains.clear()
        self._caption_translate_seqs.clear()

        for task in list(self._snapshot_tasks):
            if not task.done():
                task.cancel()
                tasks_to_await.append(task)
        self._snapshot_tasks.clear()

        for task in list(self.caption_tasks.values()):
            if not task.done():
                task.cancel()
                tasks_to_await.append(task)
        self.caption_tasks.clear()
        self.caption_queues.clear()

        if tasks_to_await:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*tasks_to_await, return_exceptions=True),
                    timeout=0.5,
                )
            except Exception:
                pass

        all_sockets = list(set(self.caption_sockets.keys()) | self.control_sockets)
        self.caption_sockets.clear()
        self.socket_roles.clear()
        self.control_sockets.clear()

        for ws in all_sockets:
            try:
                await asyncio.wait_for(ws.close(), timeout=0.3)
            except Exception:
                pass

        if self.runner:
            try:
                await asyncio.wait_for(self.runner.cleanup(), timeout=1.5)
            except Exception as e:
                logger.debug(f"Runner cleanup error or timeout: {e}")
            self.runner = None

        if getattr(self, "_owns_translator", False) and self.translator and hasattr(self.translator, "close"):
            try:
                self.translator.close()
            except Exception as e:
                logger.debug(f"Error closing owned translator: {e}")

        logger.info("Overlay and API server stopped.")


    async def _handle_get_models_status(self, request: web.Request) -> web.Response:
        """Return catalog of all offline speech recognition models and their download status."""
        summary = self.model_downloader.get_summary()
        return web.json_response(summary)

    async def _handle_download_model(self, request: web.Request) -> web.Response:
        """Trigger background pre-download of a specific model or all models."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)

        try:
            data = await request.json()
        except Exception:
            data = {}

        model_id = sanitize_text(data.get("model_id", "all")).strip()
        if self.model_downloader.is_downloading:
            return web.json_response({"status": "already_downloading", "message": "A model download is already in progress."}, status=409)

        async def _broadcast_cb(evt: dict):
            await self.broadcast_control(evt)

        def _sync_cb(evt: dict):
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    asyncio.run_coroutine_threadsafe(_broadcast_cb(evt), loop)
            except Exception:
                pass

        asyncio.create_task(self.model_downloader.download_model(model_id, _sync_cb))

        return web.json_response({
            "status": "started",
            "model_id": model_id,
            "message": f"Pre-download for model '{model_id}' started in background.",
        })

    async def _handle_cancel_download_model(self, request: web.Request) -> web.Response:
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)

        self.model_downloader.cancel_download()
        return web.json_response({"status": "canceled", "message": "Model download cancellation requested."})

    async def _handle_gemini_models(self, request: web.Request) -> web.Response:
        """Return available Gemini models categorized by task and check deprecation status."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        from ..gemini_models import scan_gemini_models, check_model_deprecation
        api_key = self.config.gemini_live.api_key or os.environ.get("GEMINI_API_KEY", "")
        data = await scan_gemini_models(api_key=api_key, force_refresh=False)

        current_live_model = self.config.gemini_live.model or "gemini-3.5-transcribe-live"
        current_dep = check_model_deprecation(current_live_model)

        response_data = dict(data)
        response_data["current_configured_model"] = current_live_model
        response_data["current_is_deprecated"] = current_dep is not None
        response_data["current_deprecation_notice"] = current_dep["notice"] if current_dep else ""
        response_data["current_recommended_replacement"] = current_dep["recommended_replacement"] if current_dep else ""
        return web.json_response(response_data)

    async def _handle_gemini_models_scan(self, request: web.Request) -> web.Response:
        """Force a live scan of Gemini models from Google AI Studio."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        from ..gemini_models import scan_gemini_models, check_model_deprecation
        try:
            req_data = await request.json()
        except Exception:
            req_data = {}
        api_key = req_data.get("api_key") or self.config.gemini_live.api_key or os.environ.get("GEMINI_API_KEY", "")
        data = await scan_gemini_models(api_key=api_key, force_refresh=True)

        current_live_model = self.config.gemini_live.model or "gemini-3.5-transcribe-live"
        current_dep = check_model_deprecation(current_live_model)

        response_data = dict(data)
        response_data["current_configured_model"] = current_live_model
        response_data["current_is_deprecated"] = current_dep is not None
        response_data["current_deprecation_notice"] = current_dep["notice"] if current_dep else ""
        response_data["current_recommended_replacement"] = current_dep["recommended_replacement"] if current_dep else ""
        return web.json_response(response_data)


    async def _handle_favicon(self, request: web.Request) -> web.FileResponse:
        fav_file = Path(__file__).parent / "static" / "favicon.ico"
        return web.FileResponse(fav_file, headers={"Content-Type": "image/x-icon", "Cache-Control": "public, max-age=86400"})

    async def _handle_apple_touch_icon(self, request: web.Request) -> web.FileResponse:
        icon_file = Path(__file__).parent / "static" / "apple-touch-icon.png"
        return web.FileResponse(icon_file, headers={"Content-Type": "image/png", "Cache-Control": "public, max-age=86400"})


    async def _handle_delete_model(self, request: web.Request) -> web.Response:
        """Delete one or all offline speech recognition models from disk cache."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)

        try:
            data = await request.json()
        except Exception:
            data = {}

        model_id = sanitize_text(data.get("model_id", "")).strip()
        if not model_id:
            return web.json_response({"error": "Missing 'model_id' parameter."}, status=400)

        ok, msg, freed_mb = self.model_downloader.delete_model(model_id)
        if ok:
            await self.broadcast_control({
                "type": "model_cache_updated",
                "model_id": model_id,
                "freed_mb": freed_mb,
                "message": msg,
            })
            return web.json_response({
                "status": "success",
                "message": msg,
                "freed_mb": freed_mb,
                "model_id": model_id,
            })
        else:
            return web.json_response({"status": "error", "message": msg}, status=400)


    async def _handle_bible_versions(self, request: web.Request) -> web.Response:
        """Return all available offline Bible translations."""
        versions = self.bible_engine.get_available_versions()
        return web.json_response({"versions": versions})

    async def _handle_bible_lookup(self, request: web.Request) -> web.Response:
        """Lookup a Bible verse or full chapter offline."""
        citation = request.query.get("citation", "").strip()
        version = request.query.get("version", getattr(self.config.bible, "default_version", "bsb")).strip()
        full_chapter = str(request.query.get("full_chapter", "")).lower() in ("1", "true", "yes")

        if not full_chapter:
            if not citation:
                return web.json_response({"error": "Missing 'citation' parameter."}, status=400)
            res = self.bible_engine.parse_and_lookup_first(citation, version=version)
            if not res:
                return web.json_response({"error": f"Scripture citation '{citation}' not found."}, status=404)
            return web.json_response(res.to_dict())

        # Full chapter lookup
        res = None
        book = None
        ch = None
        v_start = None
        v_end = None

        if not citation or citation.lower() == "active":
            if getattr(self, "_last_scripture", None):
                res = self._last_scripture
                book = res.book
                ch = res.chapter
                v_start = res.verse_start
                v_end = res.verse_end
            elif self.bible_engine.primary_book and self.bible_engine.primary_chapter:
                book = self.bible_engine.primary_book
                ch = self.bible_engine.primary_chapter
            elif self.bible_engine.recent_book and self.bible_engine.recent_chapter:
                book = self.bible_engine.recent_book
                ch = self.bible_engine.recent_chapter
            else:
                return web.json_response({"error": "No active scripture or context found."}, status=404)
        else:
            res = self.bible_engine.parse_and_lookup_first(citation, version=version)
            if res:
                book = res.book
                ch = res.chapter
                v_start = res.verse_start
                v_end = res.verse_end
            else:
                cits = self.bible_engine.extract_citations_from_text(citation)
                if cits:
                    book, ch, v_start, v_end = cits[0]
                else:
                    return web.json_response({"error": f"Scripture citation '{citation}' not found."}, status=404)

        if not book or not ch:
            return web.json_response({"error": f"Could not determine book and chapter for '{citation}'."}, status=404)

        chap_data = self.bible_engine.lookup_chapter(book, ch, version=version)
        if not chap_data:
            return web.json_response({"error": f"Chapter '{book} {ch}' not found."}, status=404)

        payload = res.to_dict() if res else {}
        payload.update({
            "chapter_verses": chap_data["verses"],
            "highlight_start": v_start,
            "highlight_end": v_end or v_start,
            "book": chap_data["book"],
            "chapter": chap_data["chapter"],
            "citation": res.citation if res else chap_data["citation"],
            "version": chap_data["version"],
            "version_name": chap_data["version_name"],
        })
        return web.json_response(payload)

    async def _handle_bible_display(self, request: web.Request) -> web.Response:
        """Manually trigger display of a scripture passage across OBS overlays and stage monitors."""
        if not self._check_operator_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
            
        try:
            data = await request.json()
        except Exception:
            data = {}
            
        citation = sanitize_text(data.get("citation", "")).strip()
        version = sanitize_text(data.get("version", getattr(self.config.bible, "default_version", "bsb"))).strip()
        duration = float(data.get("duration", getattr(self.config.bible, "display_duration_seconds", 14.0)))
        
        if not citation:
            return web.json_response({"error": "Missing 'citation' parameter."}, status=400)
            
        res = self.bible_engine.parse_and_lookup_first(citation, version=version)
        if not res:
            return web.json_response({"error": f"Scripture citation '{citation}' not found."}, status=404)
            
        await self.broadcast_scripture(res, duration_seconds=duration)
        return web.json_response({
            "status": "success",
            "message": f"Displayed {res.citation} [{res.version}] on scripture overlay and stage monitors.",
            "scripture": res.to_dict(),
        })

    async def _handle_bible_dismiss(self, request: web.Request) -> web.Response:
        """Dismiss any active scripture popup on stream and stage screens."""
        if not self._check_operator_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
            
        await self.dismiss_scripture()
        return web.json_response({"status": "success", "message": "Scripture card dismissed."})

    async def _handle_bible_next(self, request: web.Request) -> web.Response:
        """Advance the displayed scripture passage by one verse window."""
        if not self._check_operator_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        return await self._step_scripture(request, direction=1)

    async def _handle_bible_prev(self, request: web.Request) -> web.Response:
        """Move the displayed scripture passage back by one verse window."""
        if not self._check_operator_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        return await self._step_scripture(request, direction=-1)

    async def _step_scripture(self, request: web.Request, direction: int) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            body = {}
        version = sanitize_text(str(body.get("version", "") or "")).strip() or getattr(self.config.bible, "default_version", "bsb")
        try:
            duration = float(body.get("duration", getattr(self.config.bible, "display_duration_seconds", 14.0)))
        except (ValueError, TypeError):
            duration = getattr(self.config.bible, "display_duration_seconds", 14.0)
        citation = sanitize_text(str(body.get("citation", "") or "")).strip()
        if not citation:
            last = self._last_scripture
            if last is None:
                return web.json_response({"error": "No active scripture to step from. Provide 'citation'."}, status=400)
            try:
                window = max(1, min(6, int(getattr(self.config.bible, "max_verses_per_slide", 2) or 2)))
            except (ValueError, TypeError):
                window = 2
            new_start = max(1, (last.verse_start or 1) + direction * window)
            citation = f"{last.book} {last.chapter}:{new_start}-{new_start + window - 1}"
            version = last.version or version
        res = self.bible_engine.parse_and_lookup_first(citation, version=version)
        if not res:
            return web.json_response({"error": f"Scripture citation '{citation}' not found."}, status=404)
        await self.broadcast_scripture(res, duration_seconds=duration)
        return web.json_response({
            "status": "success",
            "message": f"Displayed {res.citation} [{res.version}] on scripture overlay and stage monitors.",
            "scripture": res.to_dict(),
        })

    def _get_presenter_client(self):
        """Return the ProPresenter/Proclaim client, lazily instantiating a fallback."""
        if self.propresenter_client is None:
            try:
                from ..propresenter import ProPresenterClient, ProPresenterConfig
                cfg = getattr(self.config, "propresenter", None) or ProPresenterConfig()
                self.propresenter_client = ProPresenterClient(cfg)
            except Exception:
                self.propresenter_client = _FallbackProPresenterClient(getattr(self.config, "propresenter", None))
        return self.propresenter_client

    async def _handle_presentation_status(self, request: web.Request) -> web.Response:
        """Return ProPresenter/Proclaim lyrics-slide sync status (public; contains no secrets)."""
        if self.propresenter_client is not None:
            try:
                status = self.propresenter_client.get_status()
                if asyncio.iscoroutine(status):
                    status = await status
                return web.json_response(status)
            except Exception:
                pass
        pp_cfg = getattr(self.config, "propresenter", None)
        return web.json_response({
            "enabled": getattr(pp_cfg, "enabled", False),
            "provider": getattr(pp_cfg, "provider", "propresenter"),
            "is_connected": False,
            "is_lyrics_slide_active": False,
        })

    async def _handle_presentation_slide(self, request: web.Request) -> web.Response:
        """Sync current ProPresenter/Proclaim slide text for lyrics-slide caption suppression."""
        if not self._check_operator_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
        except Exception:
            body = {}
        provider = sanitize_text(str(body.get("provider", "propresenter") or "propresenter")).strip().lower() or "propresenter"
        slide_text = str(body.get("slide_text") or body.get("text") or "")
        slide_label = str(
            body.get("slide_label")
            or body.get("label")
            or body.get("item_type")
            or body.get("itemType")
            or ""
        )
        client = self._get_presenter_client()
        is_lyrics = client.update_slide_state(slide_text, slide_label, source=provider)
        if asyncio.iscoroutine(is_lyrics):
            is_lyrics = await is_lyrics
        if not is_lyrics and getattr(self.config, "bible", None) and self.config.bible.enabled and getattr(getattr(self.config, "propresenter", None), "auto_display_scripture_slides", True):
            if not getattr(client, "on_slide_changed", None) and getattr(client, "last_slide_changed", True):
                target = f"{slide_label}. {slide_text}".strip()
                if target:
                    asyncio.create_task(self.trigger_scripture_lookup(target))
        return web.json_response({"status": "ok", "is_lyrics_slide_active": bool(is_lyrics)})

    async def _handle_proclaim_command(self, request: web.Request) -> web.Response:
        """Relay a remote-control command to Faithlife Proclaim."""
        if not self._check_operator_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
        except Exception:
            body = {}
        command = sanitize_text(str(body.get("command", "") or "")).strip()
        allowed = ("nextSlide", "previousSlide", "goToServiceItem", "blankScreen", "showText", "logoScreen", "lastSlide")
        if command not in allowed:
            return web.json_response({"error": f"Unknown command '{command}'."}, status=400)
        index = body.get("index", None)
        try:
            index = int(index) if index is not None else None
        except (ValueError, TypeError):
            index = None
        client = self._get_presenter_client()
        result = client.send_proclaim_command(command, index=index)
        ok = await result if asyncio.iscoroutine(result) else result
        return web.json_response({"status": "ok" if ok else "error", "command": command})

    async def _handle_get_bible_context(self, request: web.Request) -> web.Response:
        """Return active sermon scripture context."""
        return web.json_response({
            "status": "success",
            "context": self.bible_engine.get_context_status(),
            "last_scripture": self._last_scripture.to_dict() if getattr(self, "_last_scripture", None) else None,
        })

    async def _handle_post_bible_context(self, request: web.Request) -> web.Response:
        """Set or clear active sermon scripture context."""
        if not self._check_operator_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        data = await request.json()
        action = data.get("action", "")
        if action == "clear":
            self.bible_engine.clear_context()
            ctx_status = self.bible_engine.get_context_status()
            await self.broadcast_control({"type": "bible_context_updated", "context": ctx_status})
            return web.json_response({
                "status": "success",
                "message": "Sermon scripture context reset.",
                "context": ctx_status
            })
        citation = data.get("citation", "").strip()
        if citation:
            pattern = re.compile(
                r"^((?:(?:1st|2nd|3rd|first|second|third|[1-3])\s+)?[A-Za-z]+(?:\s+of\s+[A-Za-z]+)?)(?:\s+(\d+))?",
                re.IGNORECASE
            )
            match = pattern.search(citation)
            if match:
                raw_book = match.group(1).strip()
                canonical = self.bible_engine.normalize_book_name(raw_book)
                if canonical:
                    ch = int(match.group(2)) if match.group(2) else 1
                    self.bible_engine.set_context(canonical, ch, is_primary=True)
                    ctx_status = self.bible_engine.get_context_status()
                    await self.broadcast_control({"type": "bible_context_updated", "context": ctx_status})
                    return web.json_response({
                        "status": "success",
                        "message": f"Primary sermon context set to {canonical} {ch}.",
                        "context": ctx_status
                    })
                else:
                    return web.json_response({"error": f"Unknown Bible book '{raw_book}'."}, status=400)
            else:
                return web.json_response({"error": "Invalid citation format. Specify e.g. 'Romans 8' or 'John 3'"}, status=400)
        return web.json_response({"error": "Citation cannot be empty. Specify e.g. 'Romans 8'"}, status=400)

    async def trigger_scripture_lookup(self, text: str):
        """Auto-lookup scripture citation from finalized transcript and broadcast if found."""
        if not getattr(self.config, "bible", None) or not self.config.bible.enabled:
            return
            
        version = getattr(self.config.bible, "default_version", "bsb")
        res = self.bible_engine.parse_and_lookup_first(text, version=version)
        if res:
            dedup_key = f"{res.citation}|{res.version}".casefold()
            now_mono = time.monotonic()
            window = float(getattr(self, "_auto_scripture_dedup_window_sec", 45.0) or 0.0)
            if (
                window > 0
                and getattr(self, "_last_auto_scripture_key", None) == dedup_key
                and (now_mono - float(getattr(self, "_last_auto_scripture_at", 0.0) or 0.0)) < window
            ):
                logger.info(f"📖 [BIBLE AUTO-LOOKUP] Duplicate {res.citation} [{res.version}] suppressed within {window:.0f}s window.")
                return
            self._last_auto_scripture_key = dedup_key
            self._last_auto_scripture_at = now_mono
            logger.info(f"📖 [BIBLE AUTO-LOOKUP] Found {res.citation} [{res.version}]: {res.text[:60]}...")
            await self.broadcast_scripture(res, duration_seconds=getattr(self.config.bible, "display_duration_seconds", 14.0))

    async def broadcast_scripture(self, res: ScriptureLookupResult, duration_seconds: float = 14.0):
        """Broadcast scripture passage payload to all connected caption overlays and control dashboards."""
        self._last_scripture = res
        show_on_stream = bool(getattr(self.config.bible, "show_on_stream_overlay", False)) if getattr(self.config, "bible", None) else False
        show_on_stage = bool(getattr(self.config.bible, "show_on_stage_display", True)) if getattr(self.config, "bible", None) else True

        msg = {
            "type": "scripture_verse",
            "citation": res.citation,
            "book": res.book,
            "chapter": res.chapter,
            "verse_start": res.verse_start,
            "verse_end": res.verse_end,
            "text": res.text,
            "version": res.version,
            "version_name": res.version_name,
            "inferred_context": getattr(res, "inferred_context", None),
            "duration_seconds": duration_seconds,
            "timestamp": time.time(),
            "show_on_stream_overlay": show_on_stream,
            "show_on_stage_display": show_on_stage,
        }
        msg_str = json.dumps(msg)

        for ws in list(self.caption_sockets.keys()):
            role = self.socket_roles.get(ws, "caption")
            if role == "bible":
                pass
            elif role == "display" and not show_on_stage:
                continue
            elif role == "caption" and not show_on_stream:
                continue
            self._enqueue_caption(ws, is_final=True, msg_str=msg_str)

        dead_ctrls = []
        for ws in list(self.control_sockets):
            try:
                await ws.send_str(msg_str)
            except Exception:
                dead_ctrls.append(ws)
        for ws in dead_ctrls:
            self.control_sockets.discard(ws)

    async def dismiss_scripture(self):
        """Dismiss active scripture popup."""
        msg_str = json.dumps({"type": "scripture_dismiss", "timestamp": time.time()})
        for ws in list(self.caption_sockets.keys()):
            self._enqueue_caption(ws, is_final=True, msg_str=msg_str)
        dead_ctrls = []
        for ws in list(self.control_sockets):
            try:
                await ws.send_str(msg_str)
            except Exception:
                dead_ctrls.append(ws)
        for ws in dead_ctrls:
            self.control_sockets.discard(ws)

    async def _handle_updater_status(self, request: web.Request) -> web.Response:
        """Return current version and cached update status."""
        if not self.updater:
            return web.json_response({"error": "Updater not configured", "update_available": False})
        force = request.query.get("force", "false").lower() in ("true", "1", "yes")
        if force and not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        status = await self.updater.check_update(force=force)
        return web.json_response(status)

    async def _handle_updater_check(self, request: web.Request) -> web.Response:
        """Force immediate GitHub update check."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if not self.updater:
            return web.json_response({"error": "Updater not configured", "update_available": False})
        status = await self.updater.check_update(force=True)
        if status.get("update_available"):
            await self.broadcast_control({"type": "update_available", "status": status})
        return web.json_response(status)

    async def _handle_updater_apply(self, request: web.Request) -> web.Response:
        """Download latest updates, sync dependencies, and restart VoxStream."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if not self.updater:
            return web.json_response({"error": "Updater not configured"}, status=503)

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = asyncio.get_event_loop()

        def progress_cb(msg: str):
            logger.info(f"[UPDATER] {msg}")
            try:
                loop.call_soon_threadsafe(
                    lambda m=msg: asyncio.create_task(
                        self.broadcast_control({"type": "updater_progress", "message": m})
                    )
                )
            except Exception as ex:
                logger.debug(f"Failed to dispatch progress broadcast: {ex}")

        try:
            success, message = await self.updater.apply_update(progress_cb=progress_cb)
            if success:
                try:
                    await self.broadcast_control({
                        "type": "server_restarting",
                        "instance_id": self.instance_id,
                        "message": message or "VoxStream update applied. Restarting backend...",
                    })
                except Exception:
                    pass
                return web.json_response({"status": "restarting", "message": message})
            else:
                return web.json_response({"status": "error", "message": message}, status=500)
        except Exception as e:
            logger.error(f"Error executing update apply: {e}", exc_info=True)
            return web.json_response({"status": "error", "message": str(e)}, status=500)

    async def _handle_export_system_backup(self, request: web.Request) -> web.Response:
        """Export complete VoxStream backup (all profiles, glossaries, biasing lists, API keys, styles, and settings)."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        from datetime import datetime, timezone
        from dataclasses import asdict
        from ..profiles import get_profile_manager

        pm = get_profile_manager()
        profiles_dict = {}
        if pm.profiles_dir.exists():
            for p in sorted(pm.profiles_dir.glob("*.json")):
                try:
                    profiles_dict[p.stem] = json.loads(p.read_text(encoding="utf-8"))
                except Exception as err:
                    logger.warning(f"Could not read profile {p.name} for backup: {err}")

        if not profiles_dict:
            from ..profiles import DEFAULT_PROFILE_DATA, WAYPOINT_PROFILE_DATA
            profiles_dict = {
                "default": DEFAULT_PROFILE_DATA,
                "waypoint": WAYPOINT_PROFILE_DATA,
            }

        from ..version import VERSION
        if request.query.get("include_secrets", "").lower() not in ("1", "true", "yes"):
            config_dict = self.get_masked_config_dict()
            for section in list(config_dict.keys()):
                if isinstance(config_dict[section], dict):
                    for k in [k for k in config_dict[section] if k.endswith("_preview")]:
                        del config_dict[section][k]
        else:
            config_dict = asdict(self.config)

        bundle = {
            "voxstream_backup": {
                "version": "1.0",
                "exported_at": datetime.now(timezone.utc).isoformat(),
                "app_name": "VoxStream",
                "app_version": VERSION,
            },
            "config": config_dict,
            "profiles": profiles_dict,
        }

        timestamp_str = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        filename = f"voxstream_full_backup_{timestamp_str}.json"
        return web.Response(
            text=json.dumps(bundle, indent=2),
            content_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    async def _handle_export_streamdeck_profile(self, request: web.Request) -> web.Response:
        """Export Stream Deck / Bitfocus Companion configuration template with mapped endpoints."""
        profile = {
            "name": "VoxStream Captioner Companion Profile",
            "version": "1.0",
            "description": "Stream Deck / Bitfocus Companion pre-configured actions for VoxStream Live Captioner",
            "base_url": "http://127.0.0.1:8765",
            "actions": [
                {"name": "Start Captioning", "method": "POST", "endpoint": "/api/control/start", "description": "Starts live speech recognition and overlays."},
                {"name": "Stop Captioning", "method": "POST", "endpoint": "/api/control/stop", "description": "Stops live speech recognition."},
                {"name": "Toggle Captioning", "method": "POST", "endpoint": "/api/control/toggle", "description": "1-button Play/Pause for live captions."},
                {"name": "Emergency Panic Censor", "method": "POST", "endpoint": "/api/control/panic", "description": "Instantly wipes visible captions from OBS and stage displays."},
                {"name": "Restore Projector", "method": "POST", "endpoint": "/api/control/reopen-screen", "description": "Re-triggers fullscreen preview to external projector / stage screen."},
                {"name": "Clear History", "method": "POST", "endpoint": "/api/transcript/clear", "description": "Clears current session transcript memory."}
            ]
        }
        return web.Response(
            text=json.dumps(profile, indent=2),
            content_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="voxstream_streamdeck_companion_profile.json"'},
        )

    async def _handle_import_system_backup(self, request: web.Request) -> web.Response:
        """Restore complete VoxStream system backup (all profiles, glossaries, biasing lists, API keys, and settings)."""
        if not self._check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)

        try:
            data = None
            if request.content_type and "multipart" in request.content_type:
                reader = await request.multipart()
                while True:
                    field = await reader.next()
                    if field is None:
                        break
                    if field.name in ("file", "backup", "data"):
                        content = await field.read()
                        data = json.loads(content.decode("utf-8"))
                        break
            else:
                data = await request.json()

            if not isinstance(data, dict):
                return web.json_response(
                    {"status": "error", "message": "Invalid backup payload format. Expected JSON object."},
                    status=400,
                )

            config_dict = data.get("config")
            profiles_dict = data.get("profiles")

            if not config_dict and not profiles_dict and not data.get("voxstream_backup"):
                return web.json_response(
                    {"status": "error", "message": "Invalid backup payload: missing config and profiles data."},
                    status=400,
                )

            from ..profiles import get_profile_manager
            pm = get_profile_manager()
            pm.profiles_dir.mkdir(parents=True, exist_ok=True)
            profiles_restored = 0

            # 1. Restore all profiles
            if isinstance(profiles_dict, dict):
                for slug, prof_data in profiles_dict.items():
                    clean_slug = re.sub(r"[^\w\-]+", "_", str(slug).strip().lower()).strip("_") or "profile"
                    target_path = pm.profiles_dir / f"{clean_slug}.json"
                    try:
                        with open(target_path, "w", encoding="utf-8") as f:
                            json.dump(prof_data, f, indent=2)
                        profiles_restored += 1
                    except Exception as err:
                        logger.warning(f"Could not restore profile {clean_slug}: {err}")

            # 2. Restore Configuration
            if isinstance(config_dict, dict):
                for section, sub_dict in config_dict.items():
                    if hasattr(self.config, section) and isinstance(sub_dict, dict):
                        target_sec = getattr(self.config, section)
                        secret_fields = self.SECRET_FIELDS.get(section, ())
                        for k, v in sub_dict.items():
                            if k in secret_fields and is_secret_placeholder(v):
                                continue
                            if k.endswith("_preview") and not hasattr(target_sec, k):
                                continue
                            if hasattr(target_sec, k):
                                setattr(target_sec, k, v)

            # 3. Synchronize active profile with config
            active_name = getattr(self.config.general, "church_name", "") or "Waypoint Church"
            active_profile_data = pm.get_profile(active_name)
            if active_profile_data:
                if "terms" in active_profile_data and isinstance(active_profile_data["terms"], dict):
                    self.config.vocabulary.terms = dict(active_profile_data["terms"])
                if "speech_biasing_words" in active_profile_data and isinstance(active_profile_data["speech_biasing_words"], list):
                    self.config.gemini_live.custom_vocabulary = list(active_profile_data["speech_biasing_words"])
                if "church_mode" in active_profile_data:
                    self.config.general.church_mode = bool(active_profile_data["church_mode"])

            save_config(self.config)

            if self.on_config_updated:
                self.on_config_updated(self.config)

            return web.json_response({
                "status": "success",
                "message": "Full system backup restored successfully!",
                "profiles_restored": profiles_restored,
                "active_profile": active_name,
            })
        except Exception as e:
            logger.error(f"Error restoring system backup: {e}")
            return web.json_response({"status": "error", "message": f"Failed to restore backup: {str(e)}"}, status=400)

    async def _auto_check_updates_loop(self):
        """Background periodic update checker."""
        try:
            # Wait 10 seconds after server startup
            await asyncio.sleep(10.0)
            while True:
                try:
                    if self.updater and getattr(self.config, "update", None) and self.config.update.auto_check:
                        status = await self.updater.check_update(force=False)
                        if status.get("update_available"):
                            logger.info(
                                f"✨ [UPDATER] New VoxStream version available: {status.get('latest_commit')} "
                                f"('{status.get('commit_message')}')"
                            )
                            await self.broadcast_control({"type": "update_available", "status": status})
                except Exception as e:
                    logger.debug(f"Background update check failed: {e}")
                hours = getattr(getattr(self.config, "update", None), "check_interval_hours", 6) or 6
                await asyncio.sleep(max(1, hours) * 3600)
        except asyncio.CancelledError:
            pass


# Convenience alias
WebServer = WebOverlayServer


