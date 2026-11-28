"""Real-time multi-language subtitle translation engine with multi-fallback providers."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
import urllib.parse
import urllib.request
import weakref
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable, Dict, Any, Optional, Tuple, Union

if TYPE_CHECKING:
    from obs_captioner.engines.nllb_translator import NLLBTranslator

logger = logging.getLogger("obs_captioner.translator")

SUPPORTED_LANGUAGES = {
    "es": "Spanish (Español)",
    "fr": "French (Français)",
    "de": "German (Deutsch)",
    "pt": "Portuguese (Português)",
    "it": "Italian (Italiano)",
    "zh": "Chinese Simplified (中文)",
    "ja": "Japanese (日本語)",
    "ko": "Korean (한국어)",
    "ru": "Russian (Русский)",
    "ar": "Arabic (العربية)",
    "hi": "Hindi (हिन्दी)",
    "nl": "Dutch (Nederlands)",
    "pl": "Polish (Polski)",
    "sv": "Swedish (Svenska)",
    "tr": "Turkish (Türkçe)",
    "uk": "Ukrainian (Українська)",
    "vi": "Vietnamese (Tiếng Việt)",
    "tl": "Tagalog / Filipino",
    "he": "Hebrew",
}

LANG_CODE_MAP = {
    "zh": "zh-CN",
    "zh-cn": "zh-CN",
    "zh-tw": "zh-TW",
}


@dataclass
class TranslationConfig:
    enabled: bool = False
    source_language: str = "auto"
    target_language: str = "es"  # e.g., "es" for Spanish
    display_mode: str = "dual"  # "dual" (original + translated), "translated_only"
    provider: str = "google_free"  # "google_free", "nllb", "gemini_live"
    interpreter_mode: bool = False  # When True and target != "en", uses gemini-3.5-live-translate-preview
    gemini_api_key: str = ""  # If empty, automatically falls back to gemini_live API key
    gemini_model: str = "gemini-3.8-flash"  # Gemini REST translation model ID
    temperature: float = 0.1
    dual_subtitle_color: str = "#FFD700"  # Classic Subtitle Gold/Yellow
    dual_subtitle_scale: float = 0.85  # Secondary subtitle font size scale (0.6 - 1.0)
    dual_subtitle_format: str = "clean"  # "clean" (clean 2-line stack) or "parentheses" ((Texto))
    enable_disk_cache: bool = True  # Persistent SQLite disk cache in ~/.cache/voxstream/


class _CoalescedLeaderCancelled(Exception):
    """Internal signal when an in-flight singleflight leader task is cancelled."""


class SubtitleTranslator:
    """Performs low-latency subtitle translation with memory caching and multi-provider fallbacks."""

    def __init__(
        self,
        config: Optional[TranslationConfig] = None,
        api_key_resolver: Optional[Callable[[], str]] = None,
        nllb_translator: Optional[NLLBTranslator] = None,
        disk_cache: Optional[Any] = None,
        json_cache_path: Optional[Union[str, Path]] = None,
    ):
        self.config = config or TranslationConfig()
        self.api_key_resolver = api_key_resolver
        self._cache: Dict[str, str] = {}
        self._nllb_translator: Optional[NLLBTranslator] = nllb_translator
        self._disk_cache = disk_cache
        self._closed: bool = False
        self._semaphores: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = weakref.WeakKeyDictionary()
        self._inflight: weakref.WeakKeyDictionary[
            asyncio.AbstractEventLoop, Dict[str, asyncio.Future[Tuple[str, bool]]]
        ] = weakref.WeakKeyDictionary()
        self.json_cache_path: Path = Path(json_cache_path or "translation_cache.json")
        self._load_disk_cache()

    def _load_disk_cache(self, path: Optional[Union[str, Path]] = None) -> None:
        """Load persistent JSON translation cache from disk into in-memory cache."""
        target_path = Path(path) if path else self.json_cache_path
        if not target_path.is_file():
            return
        try:
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    self._cache.update(data)
        except Exception as e:
            logger.debug(f"Failed to load translation JSON cache from {target_path}: {e}")

    def _save_disk_cache(self, path: Optional[Union[str, Path]] = None) -> bool:
        """Flush in-memory translation cache atomically to disk as JSON.

        Writes to a temporary .tmp file first, flushes, and atomically replaces
        the target file so sudden shutdown or power cut cannot corrupt the cache.
        """
        if self._disk_cache and hasattr(self._disk_cache, "flush"):
            try:
                self._disk_cache.flush()
            except Exception as e:
                logger.debug(f"Error flushing SQLite disk cache: {e}")

        target_path = Path(path) if path else self.json_cache_path
        tmp_path = target_path.with_suffix(".tmp")
        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(self._cache, f, indent=2, ensure_ascii=False)
                f.flush()
                try:
                    os.fsync(f.fileno())
                except Exception:
                    pass

            try:
                os.chmod(tmp_path, 0o600)
            except Exception:
                pass

            tmp_path.replace(target_path)
            logger.debug(f"Flushed {len(self._cache)} translations to disk cache: {target_path}")
            return True
        except Exception as e:
            logger.error(f"Failed to save translation cache to {target_path}: {e}")
            if tmp_path.is_file():
                try:
                    tmp_path.unlink()
                except Exception:
                    pass
            return False

    @property
    def disk_cache(self) -> Any:
        """Lazily obtain or create persistent SQLite disk cache."""
        if self._closed or self._disk_cache is False or not getattr(self.config, "enable_disk_cache", True):
            return None
        if self._disk_cache is None:
            try:
                from obs_captioner.translation_cache import TranslationDiskCache
                self._disk_cache = TranslationDiskCache()
            except Exception as e:
                logger.debug(f"Failed to initialize TranslationDiskCache: {e}")
        return self._disk_cache

    def close(self) -> None:
        """Flush and close owned persistent SQLite disk cache without touching CWD JSON."""
        self._closed = True
        dc = self._disk_cache
        self._disk_cache = None
        if dc and dc is not False:
            if hasattr(dc, "flush"):
                try:
                    dc.flush()
                except Exception as e:
                    logger.debug(f"Error flushing SQLite disk cache on close: {e}")
            if hasattr(dc, "close"):
                try:
                    dc.close()
                except Exception as e:
                    logger.debug(f"Error closing SQLite disk cache: {e}")

    @property
    def nllb_translator(self) -> Any:
        """Lazily obtain or create local NLLBTranslator instance."""
        if self._nllb_translator is None:
            from obs_captioner.engines.nllb_translator import NLLBTranslator
            self._nllb_translator = NLLBTranslator()
        return self._nllb_translator

    def get_gemini_api_key(self) -> str:
        """Resolve Gemini API key from translation config or global key resolver."""
        explicit_key = (getattr(self.config, "gemini_api_key", "") or "").strip()
        if explicit_key and explicit_key != "•••":
            return explicit_key
        if self.api_key_resolver:
            try:
                resolved = (self.api_key_resolver() or "").strip()
                if resolved and resolved != "•••":
                    return resolved
            except Exception as e:
                logger.debug(f"Error resolving fallback Gemini API key: {e}")
        return ""

    async def _fetch_gemini_translation(
        self, text: str, source: str, target: str, api_key: str
    ) -> Optional[str]:
        """Translate text using Gemini REST API with fallback."""
        if not api_key:
            return None

        loop = asyncio.get_running_loop()
        target_name = SUPPORTED_LANGUAGES.get(target.lower(), target)

        def _sync_gemini_call() -> Optional[str]:
            payload = {
                "systemInstruction": {
                    "parts": [{
                        "text": (
                            "You are a professional ecclesiastical interpreter for live church sermon subtitles. "
                            "Translate accurately and naturally into the target language while preserving theological precision. "
                            "Canonical ecclesiastical terms must match biblical standards (e.g. Spanish 'Reino de Dios', 'Espíritu Santo'; Korean '성령', '회개'). "
                            "Preacher names and church names must be preserved verbatim. "
                            "Return only the direct translation without quotes, commentary, or markdown."
                        )
                    }]
                },
                "generationConfig": {
                    "temperature": 0.0
                },
                "contents": [{"parts": [{"text": f"Translate to {target_name}: {text}"}]}],
            }
            data_bytes = json.dumps(payload).encode("utf-8")
            model_id = getattr(self.config, "gemini_model", "") or "gemini-3.8-flash"
            endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent?key={api_key}"
            try:
                req = urllib.request.Request(
                    endpoint,
                    data=data_bytes,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=3.5) as resp:
                    resp_bytes = resp.read()
                    data = json.loads(resp_bytes.decode("utf-8"))
                    candidates = data.get("candidates", [])
                    if candidates:
                        parts = candidates[0].get("content", {}).get("parts", [])
                        if parts:
                            res = parts[0].get("text", "").strip()
                            if (res.startswith('"') and res.endswith('"')) or (res.startswith("'") and res.endswith("'")):
                                res = res[1:-1].strip()
                            return res
            except Exception:
                return None
            return None

        try:
            return await loop.run_in_executor(None, _sync_gemini_call)
        except Exception:
            return None

    def _evict_cache_if_needed(self) -> None:
        """Evict oldest ~10% of cache items when cache size exceeds 3000."""
        if len(self._cache) > 3000:
            for old_key in list(self._cache.keys())[:300]:
                self._cache.pop(old_key, None)

    def _get_semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        sem = self._semaphores.get(loop)
        if sem is None:
            sem = asyncio.Semaphore(8)
            self._semaphores[loop] = sem
        return sem

    def _get_inflight_map(self) -> Dict[str, asyncio.Future[Tuple[str, bool]]]:
        loop = asyncio.get_running_loop()
        inflight = self._inflight.get(loop)
        if inflight is None:
            inflight = {}
            self._inflight[loop] = inflight
        return inflight

    async def translate_with_status(
        self,
        text: str,
        target_lang: str,
        source_lang: str = "auto",
        provider_override: Optional[str] = None,
        per_request_timeout: Optional[float] = None,
    ) -> Tuple[str, bool]:
        """Translate text and return ``(translated_or_original_text, did_translate)``."""
        if not text or not text.strip():
            return "", False

        clean_text = text.strip()
        t_code = target_lang.lower().strip() if target_lang else "en"
        s_code = source_lang.lower().strip() if source_lang else "auto"

        if t_code in ("original", "none", "") or (t_code == s_code and s_code != "auto") or (t_code == "en" and s_code in ("en", "auto")):
            return clean_text, False

        # Map language code if necessary (e.g. zh -> zh-CN)
        resolved_target = LANG_CODE_MAP.get(t_code, t_code)
        provider = (
            (provider_override or "").strip().lower()
            or (getattr(self.config, "provider", "google_free") or "google_free").strip().lower()
            or "google_free"
        )
        cache_key = f"{provider}:{s_code}:{resolved_target}:{clean_text}"

        # 1. Check L1 in-memory cache (<0.1ms)
        if cache_key in self._cache:
            return self._cache[cache_key], True

        # Per-loop singleflight coalescing on cache_key
        loop = asyncio.get_running_loop()
        inflight = self._get_inflight_map()
        while True:
            if cache_key in self._cache:
                return self._cache[cache_key], True
            existing_fut = inflight.get(cache_key)
            if existing_fut is not None and not existing_fut.done():
                waiter_fut: asyncio.Future[Tuple[str, bool]] = loop.create_future()

                def _forward_result(done_fut: asyncio.Future[Tuple[str, bool]]) -> None:
                    if waiter_fut.done():
                        return
                    if done_fut.cancelled():
                        waiter_fut.cancel()
                        return
                    exc = done_fut.exception()
                    if exc is not None:
                        waiter_fut.set_exception(exc)
                    else:
                        waiter_fut.set_result(done_fut.result())

                existing_fut.add_done_callback(_forward_result)
                try:
                    return await waiter_fut
                except _CoalescedLeaderCancelled:
                    continue
                finally:
                    if not existing_fut.done():
                        existing_fut.remove_done_callback(_forward_result)

            fut: asyncio.Future[Tuple[str, bool]] = loop.create_future()
            fut.add_done_callback(lambda f: f.exception() if not f.cancelled() else None)
            inflight[cache_key] = fut

            try:
                # 2. Check L2 persistent SQLite disk cache (<1ms on warm reboot)
                dc = self.disk_cache
                if dc:
                    cached_disk = await asyncio.to_thread(dc.get, cache_key)
                    if cached_disk:
                        self._cache[cache_key] = cached_disk
                        self._evict_cache_if_needed()
                        result: Tuple[str, bool] = (cached_disk, True)
                        if not fut.done():
                            fut.set_result(result)
                        return result

                translated: Optional[str] = None

                async def _run_providers() -> Optional[str]:
                    provider_result: Optional[str] = None
                    if provider in ("nllb", "local"):
                        try:
                            src_code = s_code if s_code and s_code != "auto" else "en"
                            provider_result = await self.nllb_translator.translate(
                                clean_text,
                                target_lang=resolved_target,
                                source_lang=src_code,
                            )
                            if not provider_result:
                                logger.debug("NLLB model not loaded or returned None. Falling back to default provider.")
                        except Exception as e:
                            logger.warning(f"NLLB-200 translation failed: {e}. Falling back to default provider.")
                            provider_result = None

                    elif provider in ("gemini", "gemini_flash", "gemini_live"):
                        api_key = self.get_gemini_api_key()
                        if api_key:
                            try:
                                provider_result = await self._fetch_gemini_translation(
                                    clean_text, s_code, resolved_target, api_key
                                )
                            except Exception as e:
                                logger.debug(f"Gemini translation failed: {e}")
                                provider_result = None
                        else:
                            logger.debug("Gemini translation requested but no API key available. Falling back to default provider.")

                    if not provider_result:
                        try:
                            provider_result = await self._fetch_translation(clean_text, s_code, resolved_target)
                        except Exception as e:
                            logger.debug(f"Fallback translation failed: {e}")
                            provider_result = None
                    return provider_result

                async with self._get_semaphore():
                    if per_request_timeout is not None and per_request_timeout > 0:
                        try:
                            translated = await asyncio.wait_for(_run_providers(), timeout=per_request_timeout)
                        except asyncio.TimeoutError:
                            logger.debug(
                                f"Translation timed out after {per_request_timeout}s for target={resolved_target}"
                            )
                            translated = None
                    else:
                        translated = await _run_providers()

                if translated:
                    self._cache[cache_key] = translated
                    dc = self.disk_cache
                    if dc:
                        await asyncio.to_thread(
                            dc.set,
                            cache_key=cache_key,
                            source_text=clean_text,
                            translated_text=translated,
                            provider=provider,
                            source_lang=s_code,
                            target_lang=resolved_target,
                        )
                    self._evict_cache_if_needed()
                    result = (translated, True)
                else:
                    result = (clean_text, False)

                if not fut.done():
                    fut.set_result(result)
                return result
            except asyncio.CancelledError:
                if not fut.done():
                    fut.set_exception(_CoalescedLeaderCancelled())
                raise
            except BaseException as exc:
                if not fut.done():
                    fut.set_exception(exc)
                raise
            finally:
                if inflight.get(cache_key) is fut:
                    inflight.pop(cache_key, None)

    async def translate_to_language(
        self, text: str, target_lang: str, source_lang: str = "auto", provider_override: Optional[str] = None
    ) -> str:
        """Translate text directly into a specified target language."""
        result, _ = await self.translate_with_status(
            text,
            target_lang=target_lang,
            source_lang=source_lang,
            provider_override=provider_override,
        )
        return result

    async def prewarm_async(self) -> bool:
        """Eagerly warm up the selected translation engine in the background."""
        provider = getattr(self.config, "provider", "google_free")
        if provider == "nllb":
            if self.nllb_translator.is_available():
                logger.info("Pre-warming Meta NLLB-200 translation engine...")
                return await self.nllb_translator.prewarm()
            return False
        return False

    async def translate_text(self, text: str) -> Tuple[str, Optional[str]]:
        """
        Translate input text based on global configuration.
        Returns: (primary_text, translated_text_if_dual)
        """
        if not self.config.enabled or not text.strip():
            return text, None

        clean_text = text.strip()
        target = self.config.target_language or "es"
        source = self.config.source_language or "auto"

        translated = await self.translate_to_language(clean_text, target_lang=target, source_lang=source)
        if not translated or translated == clean_text:
            return clean_text, None

        if self.config.display_mode == "translated_only":
            return translated, None
        else:
            # Dual mode: return original and translated
            return clean_text, translated

    async def _fetch_translation(self, text: str, source: str, target: str) -> Optional[str]:
        """Fetch translation using resilient multi-endpoint fallback pipeline."""
        loop = asyncio.get_running_loop()

        def _sync_fetch() -> Optional[str]:
            encoded_text = urllib.parse.quote(text)
            
            # List of high-speed free endpoints to try in order
            endpoints = [
                # 1. Google Chrome extension endpoint (fastest, no quota block)
                (
                    f"https://translate.googleapis.com/translate_a/single?"
                    f"client=dict-chrome-ex&sl={source}&tl={target}&dt=t&q={encoded_text}",
                    "google"
                ),
                # 2. Google WebApp client
                (
                    f"https://translate.googleapis.com/translate_a/single?"
                    f"client=webapp&sl={source}&tl={target}&dt=t&q={encoded_text}",
                    "google"
                ),
                # 3. MyMemory Free API
                (
                    f"https://api.mymemory.translated.net/get?q={encoded_text}&langpair={source if source and source != 'auto' else 'en'}|{target}",
                    "mymemory"
                )
            ]

            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "*/*",
            }

            for url, provider in endpoints:
                try:
                    req = urllib.request.Request(url, headers=headers)
                    with urllib.request.urlopen(req, timeout=2.0) as response:
                        raw = response.read().decode("utf-8")
                        data = json.loads(raw)
                        
                        if provider == "google":
                            if isinstance(data, list) and data and data[0]:
                                parts = [part[0] for part in data[0] if part and part[0]]
                                result = "".join(parts).strip()
                                if result:
                                    return result
                        elif provider == "mymemory":
                            if isinstance(data, dict) and "responseData" in data:
                                result = data["responseData"].get("translatedText", "").strip()
                                if result and not result.startswith("MYMEMORY WARNING:"):
                                    return result
                except Exception as e:
                    logger.debug(f"Translation provider {provider} failed: {e}")
                    continue

            return None

        return await loop.run_in_executor(None, _sync_fetch)
