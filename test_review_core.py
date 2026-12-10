"""Dedicated unit tests for VoxStream Milestone M1 (Core Backend) remediation."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp

from obs_captioner.audio_capture import AudioCapture
from obs_captioner.config import AppConfig, AudioConfig, TranslationConfig
from obs_captioner.engines.base import TranscriptEvent
from obs_captioner.engines.gemini_live import (
    DISCONNECT_DEDUP_WINDOW_SEC,
    GeminiLiveEngine,
    _TurnStateSnapshot,
)
from obs_captioner.formatter import (
    TextFormatter,
    _get_known_words,
    is_hallucinated_or_leaked_text,
)
from obs_captioner.history import HistoryEntry, TranscriptHistory
from obs_captioner.obs.caption_sink import CaptionSink
from obs_captioner.translation_cache import TranslationDiskCache
from obs_captioner.translator import SUPPORTED_LANGUAGES, SubtitleTranslator


class TestAudioCaptureExecutor(unittest.IsolatedAsyncioTestCase):
    """R1.4a: AudioCapture uses a dedicated 1-worker executor and async device switching."""

    async def test_stream_generator_uses_dedicated_executor_not_default_pool(self):
        ac = AudioCapture(AudioConfig())
        ac._running = True

        loop = asyncio.get_running_loop()
        seen_executors = []
        real_run_in_executor = loop.run_in_executor

        def spy_run_in_executor(executor, func, *args):
            seen_executors.append(executor)
            return real_run_in_executor(executor, func, *args)

        gen = ac.stream_generator()
        try:
            with patch.object(loop, "run_in_executor", side_effect=spy_run_in_executor):
                next_task = asyncio.create_task(gen.__anext__())
                await asyncio.sleep(0.02)
                ac._queue.put_nowait(b"\x01\x02" * 160)
                chunk = await asyncio.wait_for(next_task, timeout=1.0)
            self.assertEqual(chunk, b"\x01\x02" * 160)
            self.assertEqual(len(seen_executors), 1)
            dedicated = seen_executors[0]
            self.assertIsInstance(dedicated, concurrent.futures.ThreadPoolExecutor)
            self.assertIs(dedicated, ac._executor)
            self.assertEqual(dedicated._max_workers, 1)
            self.assertTrue(dedicated._thread_name_prefix.startswith("voxstream-audio-capture"))
        finally:
            ac.stop()
            await gen.aclose()

        self.assertIsNone(ac._executor)
        self.assertTrue(dedicated._shutdown)

    async def test_stream_generator_unblocked_when_default_pool_saturated(self):
        saturated_pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
        barrier = threading.Event()
        entered = threading.Event()
        count = 0
        count_lock = threading.Lock()

        def blocker():
            nonlocal count
            with count_lock:
                count += 1
                if count == 2:
                    entered.set()
            barrier.wait(timeout=3.0)

        loop = asyncio.get_running_loop()
        orig_default = getattr(loop, "_default_executor", None)
        loop.set_default_executor(saturated_pool)
        # Saturate both workers of the default executor
        f1 = loop.run_in_executor(None, blocker)
        f2 = loop.run_in_executor(None, blocker)
        await asyncio.to_thread(entered.wait, 1.0)

        ac = AudioCapture(AudioConfig())
        ac._running = True

        gen = ac.stream_generator()
        try:
            t0 = time.monotonic()
            next_task = asyncio.create_task(gen.__anext__())
            await asyncio.sleep(0.02)
            ac._queue.put_nowait(b"\x05\x06" * 80)
            chunk = await asyncio.wait_for(next_task, timeout=0.5)
            elapsed = time.monotonic() - t0
            self.assertEqual(chunk, b"\x05\x06" * 80)
            self.assertLess(elapsed, 0.5)
        finally:
            barrier.set()
            ac.stop()
            await gen.aclose()
            await asyncio.gather(f1, f2, return_exceptions=True)
            if orig_default is not None:
                loop.set_default_executor(orig_default)
            else:
                fresh_default = concurrent.futures.ThreadPoolExecutor()
                loop.set_default_executor(fresh_default)
                self.addCleanup(fresh_default.shutdown, wait=True)
            saturated_pool.shutdown(wait=True)

    async def test_older_stream_generator_exit_does_not_shutdown_newer_executor(self):
        ac = AudioCapture(AudioConfig())
        ac._running = True
        gen1 = ac.stream_generator()
        t1 = asyncio.create_task(gen1.__anext__())
        await asyncio.sleep(0.02)
        ac._queue.put_nowait(b"\x01\x01")
        chunk1 = await asyncio.wait_for(t1, timeout=1.0)
        self.assertEqual(chunk1, b"\x01\x01")
        exec1 = ac._executor
        self.assertIsNotNone(exec1)

        # Simulate stop() + immediate restart() before gen1 exits
        ac.stop()
        ac._running = True
        gen2 = ac.stream_generator()
        t2 = asyncio.create_task(gen2.__anext__())
        await asyncio.sleep(0.02)
        ac._queue.put_nowait(b"\x02\x02")
        chunk2 = await asyncio.wait_for(t2, timeout=1.0)
        self.assertEqual(chunk2, b"\x02\x02")
        exec2 = ac._executor
        self.assertIsNotNone(exec2)
        self.assertIsNot(exec1, exec2)

        # Closing old generator must NOT shut down or clear exec2
        await gen1.aclose()
        self.assertIs(ac._executor, exec2)
        self.assertFalse(exec2._shutdown)

        ac.stop()
        await gen2.aclose()
        self.assertIsNone(ac._executor)
        self.assertTrue(exec2._shutdown)

    async def test_update_device_async_nonblocking(self):
        ac = AudioCapture(AudioConfig())
        ac._running = False
        ac.device_index = 0
        ac.device_info = {"name": "Old Mic", "index": 0}
        new_cfg = AudioConfig(device_index=3, device_name_filter="USB Mic")

        with patch("obs_captioner.audio_capture.find_audio_device_async", new_callable=AsyncMock) as mock_async_find, \
             patch("obs_captioner.audio_capture.find_audio_device") as mock_sync_find:
            mock_async_find.return_value = (3, {"name": "USB Mic", "index": 3})
            ok = await ac.update_device_async(new_cfg)

        self.assertTrue(ok)
        mock_async_find.assert_awaited_once_with(new_cfg)
        mock_sync_find.assert_not_called()
        self.assertEqual(ac.device_index, 3)
        self.assertEqual(ac.device_info["name"], "USB Mic")

    async def test_stream_generator_propagates_unexpected_runtime_error_while_running(self):
        ac = AudioCapture(AudioConfig())
        ac._running = True
        gen = ac.stream_generator()
        loop = asyncio.get_running_loop()

        async def fail_executor(*args, **kwargs):
            raise RuntimeError("PortAudio device vanished")

        try:
            with patch.object(loop, "run_in_executor", side_effect=fail_executor):
                with self.assertRaisesRegex(RuntimeError, "PortAudio device vanished"):
                    await gen.__anext__()
        finally:
            ac.stop()
            await gen.aclose()

    async def test_overlapping_stream_generators_without_stop_do_not_kill_each_other(self):
        ac = AudioCapture(AudioConfig())
        ac._running = True
        g1 = ac.stream_generator()
        g2 = None
        try:
            t1 = asyncio.create_task(g1.__anext__())
            await asyncio.sleep(0.02)
            ac._queue.put_nowait(b"\x01\x01")
            chunk1 = await asyncio.wait_for(t1, timeout=1.0)
            self.assertEqual(chunk1, b"\x01\x01")
            exec1 = ac._executor
            self.assertIsNotNone(exec1)

            g2 = ac.stream_generator()
            t2 = asyncio.create_task(g2.__anext__())
            await asyncio.sleep(0.02)
            ac._queue.put_nowait(b"\x02\x02")
            chunk2 = await asyncio.wait_for(t2, timeout=1.0)
            self.assertEqual(chunk2, b"\x02\x02")
            exec2 = ac._executor
            self.assertIsNotNone(exec2)
            self.assertIsNot(exec1, exec2)

            await g1.aclose()
            self.assertTrue(exec1._shutdown)
            self.assertIs(ac._executor, exec2)
            self.assertFalse(exec2._shutdown)

            t3 = asyncio.create_task(g2.__anext__())
            await asyncio.sleep(0.02)
            ac._queue.put_nowait(b"\x03\x03")
            chunk3 = await asyncio.wait_for(t3, timeout=1.0)
            self.assertEqual(chunk3, b"\x03\x03")
        finally:
            ac.stop()
            await g1.aclose()
            if g2 is not None:
                await g2.aclose()
        self.assertIsNone(ac._executor)
        self.assertTrue(exec2._shutdown)

    async def test_find_audio_device_async_does_not_block_event_loop(self):
        import obs_captioner.audio_capture as audio_capture_mod

        fake_devices = [
            {
                "index": 0,
                "name": "USB Mic",
                "hostapi": "Windows WASAPI",
                "channels": 1,
                "default_samplerate": 16000,
                "is_loopback": False,
            }
        ]

        def slow_list():
            time.sleep(0.12)
            return fake_devices

        def slow_query_hostapis():
            time.sleep(0.08)
            return [{"name": "Windows WASAPI", "default_input_device": -1}]

        class SlowDefault:
            @property
            def device(self):
                time.sleep(0.08)
                return (0, 0)

        ticks = 0
        stop_ticker = False

        async def ticker():
            nonlocal ticks
            while not stop_ticker:
                ticks += 1
                await asyncio.sleep(0.01)

        fake_sd = types.SimpleNamespace(
            query_hostapis=slow_query_hostapis,
            default=SlowDefault(),
        )

        ticker_task = asyncio.create_task(ticker())
        try:
            with patch.object(audio_capture_mod, "list_audio_devices", side_effect=slow_list), \
                 patch.object(audio_capture_mod.sys, "platform", "win32"), \
                 patch.object(audio_capture_mod, "sd", fake_sd):
                idx, dev = await audio_capture_mod.find_audio_device_async(
                    AudioConfig(device_name_filter="default"),
                    wait_settle=False,
                )
        finally:
            stop_ticker = True
            await ticker_task

        self.assertEqual(idx, 0)
        self.assertEqual(dev["name"], "USB Mic")
        self.assertGreaterEqual(ticks, 5)


class TestTranslatorConcurrencyAndHebrew(unittest.IsolatedAsyncioTestCase):
    """R1.4a & R3.4a: Hebrew support, translate_with_status, singleflight, semaphore."""

    async def test_hebrew_supported_language_and_translation(self):
        self.assertIn("he", SUPPORTED_LANGUAGES)
        self.assertEqual(SUPPORTED_LANGUAGES["he"], "Hebrew")

        with tempfile.TemporaryDirectory() as tmpdir:
            tr = SubtitleTranslator(
                TranslationConfig(enabled=True, enable_disk_cache=False),
                json_cache_path=Path(tmpdir) / "cache.json",
            )
            with patch.object(tr, "_fetch_translation", new_callable=AsyncMock, return_value="שלום עולם") as mock_fetch:
                res, did_translate = await tr.translate_with_status("Hello world", target_lang="he")
            self.assertTrue(did_translate)
            self.assertEqual(res, "שלום עולם")
            mock_fetch.assert_awaited_once()
            tr.close()

    async def test_translate_with_status_fallback_and_backward_compat(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tr = SubtitleTranslator(
                TranslationConfig(enabled=True, enable_disk_cache=False),
                json_cache_path=Path(tmpdir) / "cache.json",
            )
            with patch.object(tr, "_fetch_translation", new_callable=AsyncMock, return_value=None):
                res, did_translate = await tr.translate_with_status("Grace and peace", target_lang="es")
                self.assertEqual((res, did_translate), ("Grace and peace", False))
                str_res = await tr.translate_to_language("Grace and peace", target_lang="es")
                self.assertEqual(str_res, "Grace and peace")

            res_en, did_en = await tr.translate_with_status("Hello", target_lang="en")
            self.assertEqual((res_en, did_en), ("Hello", False))
            res_orig, did_orig = await tr.translate_with_status("Hello", target_lang="original")
            self.assertEqual((res_orig, did_orig), ("Hello", False))
            tr.close()

    async def test_singleflight_coalesces_concurrent_identical_keys_and_normalizes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tr = SubtitleTranslator(
                TranslationConfig(enabled=True, enable_disk_cache=False),
                json_cache_path=Path(tmpdir) / "cache.json",
            )
            calls = 0

            async def slow_fetch(text, src, tgt):
                nonlocal calls
                calls += 1
                await asyncio.sleep(0.03)
                return "Hola iglesia"

            with patch.object(tr, "_fetch_translation", side_effect=slow_fetch):
                tasks = [
                    asyncio.create_task(
                        tr.translate_with_status(
                            "Hello church",
                            target_lang="es" if i % 2 == 0 else "ES",
                            source_lang="en" if i % 3 == 0 else "EN",
                            provider_override="google_free" if i % 2 == 0 else " GOOGLE_FREE ",
                        )
                    )
                    for i in range(20)
                ]
                results = await asyncio.gather(*tasks)

            self.assertEqual(calls, 1)
            self.assertTrue(all(r == ("Hola iglesia", True) for r in results))
            tr.close()

    async def test_singleflight_cancelled_waiter_does_not_cancel_leader(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tr = SubtitleTranslator(
                TranslationConfig(enabled=True, enable_disk_cache=False),
                json_cache_path=Path(tmpdir) / "cache.json",
            )
            started = asyncio.Event()
            release = asyncio.Event()

            async def slow_fetch(text, src, tgt):
                started.set()
                await release.wait()
                return "Paz"

            with patch.object(tr, "_fetch_translation", side_effect=slow_fetch):
                leader = asyncio.create_task(tr.translate_with_status("Peace", target_lang="es"))
                await started.wait()
                waiter = asyncio.create_task(tr.translate_with_status("Peace", target_lang="es"))
                await asyncio.sleep(0.01)
                waiter.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await waiter
                release.set()
                res = await leader
                self.assertEqual(res, ("Paz", True))
            tr.close()

    async def test_singleflight_cancelled_leader_does_not_kill_waiter(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tr = SubtitleTranslator(
                TranslationConfig(enabled=True, enable_disk_cache=False),
                json_cache_path=Path(tmpdir) / "cache.json",
            )
            leader_started = asyncio.Event()
            calls = 0

            async def slow_fetch(text, src, tgt):
                nonlocal calls
                calls += 1
                if calls == 1:
                    leader_started.set()
                    await asyncio.sleep(5.0)
                    return "ShouldNotFinish"
                await asyncio.sleep(0.02)
                return "Hola"

            with patch.object(tr, "_fetch_translation", side_effect=slow_fetch):
                leader = asyncio.create_task(tr.translate_with_status("Hello", target_lang="es"))
                await leader_started.wait()
                waiter1 = asyncio.create_task(tr.translate_with_status("Hello", target_lang="es"))
                waiter2 = asyncio.create_task(tr.translate_with_status("Hello", target_lang="es"))
                await asyncio.sleep(0.01)
                leader.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await leader
                res1, res2 = await asyncio.gather(waiter1, waiter2)
                self.assertEqual(res1, ("Hola", True))
                self.assertEqual(res2, ("Hola", True))
                # Waiter1 and Waiter2 coalesce onto 1 retry attempt (2 total calls)
                self.assertEqual(calls, 2)
            tr.close()

    async def test_singleflight_cleans_up_on_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tr = SubtitleTranslator(
                TranslationConfig(enabled=True, enable_disk_cache=True),
                json_cache_path=Path(tmpdir) / "cache.json",
            )
            # Force unhandled exception in leader via disk_cache.get raising RuntimeError
            bad_dc = MagicMock()
            bad_dc.get.side_effect = RuntimeError("db error")
            tr._disk_cache = bad_dc
            with self.assertRaises(RuntimeError):
                await tr.translate_with_status("Good", target_lang="es")

            # After error cleanup, next call with working cache/provider succeeds
            tr._disk_cache = False
            with patch.object(tr, "_fetch_translation", new_callable=AsyncMock, return_value="Bueno"):
                res = await tr.translate_with_status("Good", target_lang="es")
            self.assertEqual(res, ("Bueno", True))
            tr.close()

    async def test_semaphore_caps_concurrent_calls_at_8(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tr = SubtitleTranslator(
                TranslationConfig(enabled=True, enable_disk_cache=False),
                json_cache_path=Path(tmpdir) / "cache.json",
            )
            in_flight = 0
            max_in_flight = 0

            async def tracked_fetch(text, src, tgt):
                nonlocal in_flight, max_in_flight
                in_flight += 1
                max_in_flight = max(max_in_flight, in_flight)
                await asyncio.sleep(0.03)
                in_flight -= 1
                return f"es:{text}"

            with patch.object(tr, "_fetch_translation", side_effect=tracked_fetch):
                tasks = [
                    asyncio.create_task(tr.translate_with_status(f"Phrase {i}", target_lang="es"))
                    for i in range(24)
                ]
                results = await asyncio.gather(*tasks)

            self.assertEqual(len(results), 24)
            self.assertLessEqual(max_in_flight, 8)
            self.assertGreaterEqual(max_in_flight, 2)
            tr.close()

    async def test_whitespace_provider_override_falls_back_to_configured_provider(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tr = SubtitleTranslator(
                TranslationConfig(enabled=True, provider="gemini_flash", gemini_api_key="k", enable_disk_cache=False),
                json_cache_path=Path(tmpdir) / "cache.json",
            )
            with patch.object(tr, "_fetch_gemini_translation", new_callable=AsyncMock, return_value="Hola") as mock_gem, \
                 patch.object(tr, "_fetch_translation", new_callable=AsyncMock) as mock_google:
                res, did_translate = await tr.translate_with_status(
                    "Good morning",
                    target_lang="es",
                    provider_override="   \t ",
                )
            self.assertEqual((res, did_translate), ("Hola", True))
            mock_gem.assert_awaited_once()
            mock_google.assert_not_called()
            # Cache key also matches normal provider_override=None without extra provider call
            with patch.object(tr, "_fetch_gemini_translation", new_callable=AsyncMock) as mock_gem2:
                res2, did_translate2 = await tr.translate_with_status("Good morning", target_lang="es")
            self.assertEqual((res2, did_translate2), ("Hola", True))
            mock_gem2.assert_not_called()
            tr.close()

    async def test_cancelled_waiter_before_leader_cancel_emits_zero_loop_errors(self):
        loop = asyncio.get_running_loop()
        loop_errors = []
        orig_handler = loop.get_exception_handler()

        def capture_handler(lp, ctx):
            loop_errors.append(ctx)

        loop.set_exception_handler(capture_handler)
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                tr = SubtitleTranslator(
                    TranslationConfig(enabled=True, enable_disk_cache=False),
                    json_cache_path=Path(tmpdir) / "cache.json",
                )
                leader_started = asyncio.Event()
                calls = 0

                async def slow_fetch(text, src, tgt):
                    nonlocal calls
                    calls += 1
                    if calls == 1:
                        leader_started.set()
                        await asyncio.sleep(5.0)
                        return "Never"
                    await asyncio.sleep(0.01)
                    return "Shalom"

                with patch.object(tr, "_fetch_translation", side_effect=slow_fetch):
                    leader = asyncio.create_task(tr.translate_with_status("Peace", target_lang="he"))
                    await leader_started.wait()
                    cancelled_waiter = asyncio.create_task(tr.translate_with_status("Peace", target_lang="he"))
                    surviving_waiter = asyncio.create_task(tr.translate_with_status("Peace", target_lang="he"))
                    await asyncio.sleep(0.01)

                    cancelled_waiter.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await cancelled_waiter

                    leader.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await leader

                    res = await surviving_waiter
                    self.assertEqual(res, ("Shalom", True))
                tr.close()
                await asyncio.sleep(0)
        finally:
            loop.set_exception_handler(orig_handler)

        self.assertEqual(loop_errors, [], f"Unexpected loop exception handler errors: {loop_errors}")


class TestFormatterFalseSplits(unittest.TestCase):
    """R2.1: Formatter preserves modern compounds, proper nouns, and enforces 2-letter guards."""

    def test_modern_compound_words_preserved(self):
        fmt = TextFormatter()
        words = [
            "feedback", "software", "livestream", "dashboard", "offline", "workflow",
            "asset", "assets", "platforms", "frameworks", "overview", "overviews",
            "outline", "headline", "guideline", "deadline", "baseline", "lifeline",
            "sideline", "underline", "notebook", "notebooks", "noteworthy", "noticeable",
            "allowable", "hotspot", "hotspots", "touchscreen", "earbuds", "streamline",
            "waterproof", "airdrop", "facetime", "powerpoint", "passcode", "comebacks",
            "drawbacks", "setbacks", "standbys", "signups", "checkups", "followups",
            "breakouts", "breakthroughs", "cutbacks", "flashbacks", "paybacks",
            "pushbacks", "throwbacks", "inlet", "inmate", "inquest", "insect", "inset",
            "insure", "intake", "asphalt", "assort", "forage", "formidable", "fortnight",
            "feedlot", "feedstock", "headcount", "headfirst", "headlight", "headquarters",
            "headroom", "headway", "heartache", "heartbeat", "heartbreak", "heartfelt",
            "heartland", "heartwarming", "heavenward", "thereunder", "wasabi",
            "watchdog", "waterfall", "waterfront", "watermark", "watershed", "webcast",
            "wellbeing", "westbound", "wholesale",
        ]
        for w in words:
            formatted = fmt.format_text(w, is_final=False)
            self.assertEqual(formatted.lower(), w, f"False split on {w!r}: got {formatted!r}")

    def test_proper_nouns_and_church_terms_not_split_before_master_pattern(self):
        fmt = TextFormatter()
        self.assertEqual(
            fmt.format_text("bluetooth moonshine intel facebook spanish youthy", is_final=False),
            "Bluetooth Moonshine Intel Facebook Spanish Uthe",
        )

    def test_bible_db_contraction_and_2letter_fragments_excluded(self):
        known = _get_known_words()
        for frag in ("s", "t", "m", "d", "re", "ve", "ll", "er", "ar", "ch"):
            self.assertNotIn(frag, known, f"Invalid fragment {frag!r} leaked into _KNOWN_WORDS")

    def test_step1_prefix_split_enforces_valid_2letter_words(self):
        fmt = TextFormatter()
        for bogus in ("thear", "forll", "ined", "toch", "hisll", "ourre", "wasve"):
            self.assertEqual(fmt.fix_concatenated_words(bogus), bogus)
        self.assertEqual(fmt.format_text("God'skingdom", is_final=True), "God's kingdom.")
        self.assertEqual(fmt.fix_concatenated_words("toraise"), "to raise")
        self.assertEqual(fmt.fix_concatenated_words("theangels"), "the angels")

    def test_church_everyday_tech_words_and_bible_footnote_exclusion(self):
        fmt = TextFormatter()
        known = _get_known_words()
        for leaked in ("chro", "ier"):
            self.assertNotIn(leaked, known, f"bible.db footnote artifact {leaked!r} leaked into _KNOWN_WORDS")

        preserved_words = [
            "adoration", "chrome", "header", "headers", "output", "outputs", "outlook",
            "workshop", "indoor", "indoors", "overtime", "overseas", "headache",
            "moonlight", "spotlight", "formatter", "checkbox", "clipboard",
            "motherboard", "tooltip", "tooltips", "logout", "seashell", "actor",
            "incorrect", "inbox", "inbound", "inline", "insecure", "teamwork",
            "homework", "healthcare", "classroom", "bathroom", "eyewitness",
            "landlord", "backstage", "offshore", "deadlock", "islet",
            "abhorrent", "accountant", "actionable", "firefox",
        ]
        for w in preserved_words:
            self.assertEqual(fmt.fix_concatenated_words(w), w, f"False split on {w!r}")

        # Verify cross-platform protection even when system /usr/share/dict/words is absent
        with patch("obs_captioner.formatter._get_dict_words", return_value=set()):
            for w in preserved_words:
                self.assertEqual(fmt.fix_concatenated_words(w), w, f"Cross-platform false split on {w!r}")

        # Real glued phrases continue to split properly
        glued_expected = [
            ("thelord", "the lord"),
            ("injesus", "in jesus"),
            ("goodmorning", "good morning"),
            ("thankyou", "thank you"),
            ("helloworld", "hello world"),
            ("formy", "for my"),
            ("tobe", "to be"),
        ]
        for src, expected in glued_expected:
            self.assertEqual(fmt.fix_concatenated_words(src), expected)

    def test_apostrophe_surnames_preserved_while_glued_contractions_split(self):
        fmt = TextFormatter()
        surnames = [
            "O'Malley", "O'Sullivan", "D'Souza", "O'Donnell", "O'Toole",
            "O'Reilly", "O'Shea", "De'Souza", "o'malley", "o'sullivan", "c'mon",
        ]
        for name in surnames:
            self.assertEqual(fmt.fix_concatenated_words(name), name, f"Surname falsely split: {name!r}")

        glued_contractions = [
            ("God'skingdom", "God's kingdom"),
            ("we'reregardless", "we're regardless"),
            ("doesn'tstop", "doesn't stop"),
            ("I'mgoing", "I'm going"),
            ("I'llbe", "I'll be"),
            ("he'sgone", "he's gone"),
            ("it'snot", "it's not"),
            ("they'recoming", "they're coming"),
            ("won'tstop", "won't stop"),
            ("can'tdo", "can't do"),
            ("'thelord'", "'the lord'"),
        ]
        for src, expected in glued_contractions:
            self.assertEqual(fmt.fix_concatenated_words(src), expected)

        post_apo_surnames = [
            "D'Orsay", "M'Carthy", "d'Artagnan", "d'orsay", "m'carthy",
            "L'Enfant", "D'Angelo", "De'Veon", "Le'Veon", "O'CONNOR",
            "de'souza", "DE'SOUZA", "de'veon", "le'veon", "LE'VEON",
            "mc'donald", "st'denis", "la'shaun",
        ]
        for name in post_apo_surnames:
            self.assertEqual(fmt.fix_concatenated_words(name), name, f"Post-apostrophe surname split: {name!r}")

        self.assertEqual(fmt.format_text("DE'SOUZA SPOKE TODAY", is_final=True), "De'souza spoke today.")
        self.assertEqual(fmt.format_text("LE'VEON CAME TO CHURCH", is_final=True), "Le'veon came to church.")

    def test_short_ed_ing_inflections_and_cross_platform_coverage(self):
        fmt = TextFormatter()
        inflected_words = [
            "adoring", "adored", "bowled", "dueled", "bulking",
            "beefed", "addled", "carred", "carring",
            "starred", "starring", "stopped", "stopping", "planned", "planning",
            "loveliest", "happiest", "easiest", "lovelier", "happier",
        ]
        for w in inflected_words:
            self.assertEqual(fmt.fix_concatenated_words(w), w, f"Inflected word false-split: {w!r}")

        modern_preserved = [
            "touchpad", "mousepad", "trackpad", "ethernet", "anytime",
            "parttime", "fulltime", "nighttime", "airplane", "airplanes",
            "airport", "airports", "seaport", "passport", "carport",
            "dishwasher", "dishwashers", "infraction", "infractions", "infringe",
            "ingrain", "intonation", "inverse", "inobedience", "turnstile",
            "beehive", "keynote", "drugstore", "forgather", "forestall",
            "hereto", "overall", "overalls", "outside", "outdoors",
            "outcome", "aftermath", "afternoon", "afterward",
            "deadeye", "deadfall", "deadhead", "deadlight", "deadwood",
            "someplace", "someway", "somehow",
            "backache", "backboard", "backdoor", "backdrop", "backfield",
            "backfire", "backhand", "backlash", "backlog", "backside",
            "backstroke", "backtrack", "backyard", "backward", "backwards",
        ]
        for w in modern_preserved:
            self.assertEqual(fmt.fix_concatenated_words(w), w, f"Modern word false-split: {w!r}")

        cross_platform_words = [
            "inaccurate", "indirect", "inequality", "inexpensive", "insincere",
            "involuntary", "inpatient", "insanity", "inaction", "incapacity",
            "incoherent", "incompetent", "inconvenient", "indefinite", "indistinct",
            "inequity", "inessential", "inexact", "inhuman", "inopportune",
            "adoring", "adored", "bowled", "dueled", "bulking", "loveliest",
            "heater", "tornado", "alternative", "forthcoming", "deadbeat", "deadpan",
            "handbook", "textbook", "workbook", "cookbook", "fireworks",
            "arrowstone", "drumskin",
        ] + modern_preserved

        glued_phrases = [
            ("thebed", "the bed"),
            ("thewing", "the wing"),
            ("forbed", "for bed"),
            ("weneed", "we need"),
            ("toneed", "to need"),
            ("noneed", "no need"),
            ("hereed", "he reed"),
            ("wereed", "we reed"),
            ("weseed", "we seed"),
            ("noseed", "no seed"),
            ("nodeed", "no deed"),
            ("todeed", "to deed"),
            ("insilence", "in silence"),
            ("indarkness", "in darkness"),
            ("inglory", "in glory"),
            ("inunity", "in unity"),
            ("incommunity", "in community"),
            ("ineternity", "in eternity"),
            ("inpresence", "in presence"),
            ("inpatience", "in patience"),
            ("inconfidence", "in confidence"),
            ("increation", "in creation"),
            ("inmusic", "in music"),
            ("inforgiveness", "in forgiveness"),
            ("invictory", "in victory"),
            ("inhistory", "in history"),
            ("walkin", "walk in"),
            ("livein", "live in"),
            ("comein", "come in"),
            ("faithin", "faith in"),
            ("somepeople", "some people"),
            ("backhome", "back home"),
            ("goodbook", "good book"),
            ("goodwork", "good work"),
            ("wrongway", "wrong way"),
            ("deadend", "dead end"),
            ("overmy", "over my"),
            ("overhis", "over his"),
            ("underhis", "under his"),
            ("underour", "under our"),
            ("aftergod", "after god"),
            ("afterthis", "after this"),
            ("afterall", "after all"),
            ("outof", "out of"),
            ("withher", "with her"),
            ("forthekingdom", "for the kingdom"),
            ("withoutnecessarilyexperiencing", "without necessarily experiencing"),
        ]
        for src, expected in glued_phrases:
            self.assertEqual(fmt.fix_concatenated_words(src), expected, f"Default-dict glued failure on {src!r}")

        with patch("obs_captioner.formatter._get_dict_words", return_value=set()):
            for w in cross_platform_words:
                self.assertEqual(fmt.fix_concatenated_words(w), w, f"Cross-platform false split on {w!r}")

            glued_without_dict = [
                ("injesus", "in jesus"),
                ("inthe", "in the"),
                ("ingod", "in god"),
                ("inlove", "in love"),
                ("deadand", "dead and"),
                ("thelord", "the lord"),
                ("formy", "for my"),
                ("tobe", "to be"),
                ("countrygo", "country go"),
            ] + glued_phrases
            for src, expected in glued_without_dict:
                self.assertEqual(fmt.fix_concatenated_words(src), expected, f"No-dict glued failure on {src!r}")


class TestMainFailoverAndConfigReload(unittest.IsolatedAsyncioTestCase):
    """R2.5: main.py reload guards, get_app_status, async audio update, and engine_lock."""

    def test_get_app_status_receives_sink_and_history(self):
        from obs_captioner.main import get_app_status

        cfg = AppConfig()
        sink_stub = types.SimpleNamespace(_last_caption_time=1234.5)
        history_stub = TranscriptHistory()
        history_stub.add_entry("Hello", 1.0, 2.0)

        status = get_app_status(config=cfg, sink=sink_stub, history=history_stub)
        self.assertEqual(status["last_caption_time"], 1234.5)
        self.assertEqual(status["total_captions"], 1)

        # Ensure main.py no longer uses fragile `'sink' in locals()` pattern
        main_src = Path("obs_captioner/main.py").read_text(encoding="utf-8")
        self.assertNotIn("'sink' in locals()", main_src)
        self.assertNotIn("'history' in locals()", main_src)

    def test_should_reload_engine_preserves_fallback_on_unrelated_changes(self):
        from obs_captioner.main import _should_reload_engine

        cfg = AppConfig()
        cfg.general.engine = "gemini_live"
        cfg.gemini_live.api_key = "k1"
        cfg.gemini_live.model = "gemini-transcribe-live-1"

        kwargs = dict(
            active_engine_type="gemini_live",
            active_preferred_gpu="auto",
            active_vosk_model=cfg.vosk.model_name,
            active_whisper_model=cfg.local_whisper.model_size,
            active_moonshine_model=cfg.moonshine.model_name,
            active_gemini_key="k1",
            active_gemini_model="gemini-transcribe-live-1",
            active_bandwidth_key=cfg.bandwidth.api_key,
            active_sherpa_model=cfg.sherpa.model_name,
            active_sherpa_path=cfg.sherpa.model_path,
            active_sherpa_threads=cfg.sherpa.num_threads,
            active_sherpa_device=cfg.sherpa.device,
            active_parakeet_model=cfg.parakeet.model_name,
            active_parakeet_device=cfg.parakeet.device,
            active_parakeet_threads=cfg.parakeet.num_threads,
            active_sensevoice_model=cfg.sensevoice.model_name,
            active_sensevoice_device=cfg.sensevoice.device,
            active_sensevoice_threads=cfg.sensevoice.num_threads,
            active_sensevoice_events=cfg.sensevoice.detect_events,
            active_sensevoice_language=cfg.sensevoice.language,
            active_interpreter_mode=False,
            active_translation_target="es",
            fallback_active=True,
            engine_switch_error="Previous primary failure",
            initialized=True,
            engine=object(),
        )

        # Unrelated overlay/font change during fallback_active must NOT trigger reload
        unrelated_cfg = AppConfig()
        unrelated_cfg.general.engine = "gemini_live"
        unrelated_cfg.gemini_live.api_key = "k1"
        unrelated_cfg.gemini_live.model = "gemini-transcribe-live-1"
        unrelated_cfg.overlay.font_size = 56
        self.assertFalse(_should_reload_engine(unrelated_cfg, **kwargs))

        # Changing engine or API key during fallback_active MUST trigger reload
        switch_cfg = AppConfig()
        switch_cfg.general.engine = "vosk"
        self.assertTrue(_should_reload_engine(switch_cfg, **kwargs))

        key_cfg = AppConfig()
        key_cfg.general.engine = "gemini_live"
        key_cfg.gemini_live.api_key = "new-key"
        key_cfg.gemini_live.model = "gemini-transcribe-live-1"
        self.assertTrue(_should_reload_engine(key_cfg, **kwargs))

    async def test_on_config_updated_schedules_async_audio_and_keeps_fallback(self):
        from obs_captioner.main import main_async

        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = AppConfig()
            cfg.general.engine = "gemini_live"
            cfg.general.fallback_engine = "vosk"
            cfg.general.enable_auto_fallback = True
            cfg.general.persist_session_transcript = False
            cfg.translation.enable_disk_cache = False
            cfg.obs.enabled = False
            cfg.overlay.enabled = True
            cfg.twitch.enabled = False
            cfg.propresenter.enabled = False

            captured = {}

            class FakeWebServer:
                def __init__(self, **kw):
                    captured["on_config_updated"] = kw["on_config_updated"]
                    captured["get_app_status"] = kw["get_app_status"]
                    self.translator = kw.get("translator")
                    self.scheduler = None
                    self.propresenter_client = None
                    self.engine = None
                    self.history = kw["history"]

                async def start(self):
                    pass

                async def stop(self):
                    pass

                async def broadcast_control(self, payload):
                    pass

                async def broadcast_vu_level(self, lvl):
                    pass

                async def broadcast_translated_audio(self, *a, **kw):
                    pass

            class FakeAudioCapture:
                def __init__(self, audio_cfg):
                    self.config = audio_cfg
                    self._queue = MagicMock()
                    self._queue.empty.return_value = True
                    self.device_info = {"name": "Fake Mic"}
                    self.stream = object()
                    self.current_rms_db = -40.0
                    self.is_recovering = False
                    self.on_level_meter = None
                    self.on_recovery_status = None
                    self.update_device = MagicMock()
                    self.async_updates = []

                def start(self, loop=None):
                    return True

                def stop(self):
                    pass

                async def update_device_async(self, new_cfg):
                    self.async_updates.append(new_cfg)
                    return True

                async def stream_generator(self):
                    while False:
                        yield b""
                    await asyncio.sleep(0.05)

            primary_eng = MagicMock()
            primary_eng.name = "GeminiLive"
            primary_eng.initialize = AsyncMock(return_value=False)
            primary_eng.stop = AsyncMock()

            fallback_eng = MagicMock()
            fallback_eng.name = "VoskFallback"
            fallback_eng.initialize = AsyncMock(return_value=True)
            fallback_eng.stop = AsyncMock()

            async def _fallback_stream(audio_stream=None, **kw):
                if audio_stream is not None and hasattr(audio_stream, "aclose"):
                    await audio_stream.aclose()
                await asyncio.sleep(0.1)

            fallback_eng.start_streaming = AsyncMock(side_effect=_fallback_stream)

            created_engines = []

            def fake_create_engine(c, override_engine=None):
                eng = fallback_eng if override_engine == "vosk" else primary_eng
                created_engines.append((override_engine or c.general.engine, eng))
                return eng

            shutdown_ev = asyncio.Event()
            args = types.SimpleNamespace(
                config=str(Path(tmpdir) / "config.json"),
                engine=None,
                device_index=None,
                device_name=None,
                no_obs=True,
                no_overlay=False,
                caddy=False,
                tray=False,
                no_browser=True,
            )

            audio_instances = []

            def make_audio(acfg):
                inst = FakeAudioCapture(acfg)
                audio_instances.append(inst)
                return inst

            with patch("obs_captioner.main.load_config", return_value=cfg), \
                 patch("obs_captioner.main.WebOverlayServer", FakeWebServer), \
                 patch("obs_captioner.main.AudioCapture", side_effect=make_audio), \
                 patch("obs_captioner.main.create_engine", side_effect=fake_create_engine), \
                 patch("obs_captioner.main.register_shutdown_handlers"), \
                 patch("obs_captioner.main.asyncio.Event", return_value=shutdown_ev), \
                 patch("obs_captioner.main.CaptionScheduler") as mock_sched, \
                 patch("obs_captioner.main.ProPresenterClient") as mock_pp, \
                 patch("obs_captioner.hardware.send_os_notification"):
                mock_sched.return_value = MagicMock()
                mock_pp.return_value.is_running = False
                mock_pp.return_value.start = AsyncMock()
                mock_pp.return_value.stop = AsyncMock()
                task = asyncio.create_task(main_async(args))
                for _ in range(50):
                    if "on_config_updated" in captured and captured["get_app_status"]()["fallback_active"]:
                        break
                    await asyncio.sleep(0.02)

                self.assertTrue(captured["get_app_status"]()["fallback_active"])
                count_before = len(created_engines)
                new_cfg = AppConfig()
                new_cfg.general.engine = "gemini_live"
                new_cfg.general.fallback_engine = "vosk"
                new_cfg.overlay.font_size = 64
                captured["on_config_updated"](new_cfg)
                await asyncio.sleep(0.05)

                # Sync update_device NOT called; async update_device_async WAS scheduled
                audio_instances[0].update_device.assert_not_called()
                self.assertEqual(len(audio_instances[0].async_updates), 1)
                # Fallback remained active and primary was NOT reloaded on unrelated edit
                self.assertTrue(captured["get_app_status"]()["fallback_active"])
                self.assertEqual(len(created_engines), count_before)
                fallback_eng.stop.assert_not_awaited()

                shutdown_ev.set()
                await asyncio.wait_for(task, timeout=3.0)

    async def test_failover_and_switch_serialized_under_engine_lock(self):
        from obs_captioner.main import main_async

        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = AppConfig()
            cfg.general.engine = "gemini_live"
            cfg.general.fallback_engine = "vosk"
            cfg.general.enable_auto_fallback = True
            cfg.general.persist_session_transcript = False
            cfg.translation.enable_disk_cache = False
            cfg.obs.enabled = False
            cfg.overlay.enabled = True
            cfg.twitch.enabled = False
            cfg.propresenter.enabled = False

            captured = {}

            class FakeWebServer:
                def __init__(self, **kw):
                    captured["on_config_updated"] = kw["on_config_updated"]
                    captured["get_app_status"] = kw["get_app_status"]
                    self.translator = kw.get("translator")
                    self.scheduler = None
                    self.propresenter_client = None
                    self.engine = None
                    self.history = kw["history"]

                async def start(self):
                    pass

                async def stop(self):
                    pass

                async def broadcast_control(self, payload):
                    pass

                async def broadcast_vu_level(self, lvl):
                    pass

                async def broadcast_translated_audio(self, *a, **kw):
                    pass

            class FakeAudioCapture:
                def __init__(self, audio_cfg):
                    self.config = audio_cfg
                    self._queue = MagicMock()
                    self._queue.empty.return_value = True
                    self.device_info = {"name": "Fake Mic"}
                    self.stream = object()
                    self.current_rms_db = -40.0
                    self.is_recovering = False
                    self.on_level_meter = None
                    self.on_recovery_status = None

                def start(self, loop=None):
                    return True

                def stop(self):
                    pass

                async def update_device_async(self, new_cfg):
                    return True

                async def stream_generator(self):
                    while False:
                        yield b""
                    await asyncio.sleep(0.05)

            stream_started = asyncio.Event()
            fail_stream = asyncio.Event()
            fallback_init_started = asyncio.Event()
            release_fallback_init = asyncio.Event()

            primary_eng = MagicMock()
            primary_eng.name = "GeminiPrimary"
            primary_eng.initialize = AsyncMock(return_value=True)
            primary_eng.stop = AsyncMock()

            async def primary_stream(audio_stream=None, **kw):
                if audio_stream is not None and hasattr(audio_stream, "aclose"):
                    await audio_stream.aclose()
                stream_started.set()
                await fail_stream.wait()
                raise RuntimeError("network drop")

            primary_eng.start_streaming = AsyncMock(side_effect=primary_stream)

            stale_fallback = MagicMock()
            stale_fallback.name = "StaleVoskFallback"
            stale_fallback.stop = AsyncMock()

            async def slow_fallback_init(**kw):
                fallback_init_started.set()
                await release_fallback_init.wait()
                return True

            async def _sleep_stream(audio_stream=None, **kw):
                if audio_stream is not None and hasattr(audio_stream, "aclose"):
                    await audio_stream.aclose()
                await asyncio.sleep(0.1)

            stale_fallback.initialize = AsyncMock(side_effect=slow_fallback_init)
            stale_fallback.start_streaming = AsyncMock(side_effect=_sleep_stream)

            user_switched_eng = MagicMock()
            user_switched_eng.name = "UserWhisper"
            user_switched_eng.initialize = AsyncMock(return_value=True)
            user_switched_eng.stop = AsyncMock()
            user_switched_eng.start_streaming = AsyncMock(side_effect=_sleep_stream)

            def fake_create_engine(c, override_engine=None):
                target = override_engine or c.general.engine
                if target == "vosk":
                    return stale_fallback
                if target == "local_whisper":
                    return user_switched_eng
                return primary_eng

            shutdown_ev = asyncio.Event()
            args = types.SimpleNamespace(
                config=str(Path(tmpdir) / "config.json"),
                engine=None,
                device_index=None,
                device_name=None,
                no_obs=True,
                no_overlay=False,
                caddy=False,
                tray=False,
                no_browser=True,
            )

            with patch("obs_captioner.main.load_config", return_value=cfg), \
                 patch("obs_captioner.main.WebOverlayServer", FakeWebServer), \
                 patch("obs_captioner.main.AudioCapture", FakeAudioCapture), \
                 patch("obs_captioner.main.create_engine", side_effect=fake_create_engine), \
                 patch("obs_captioner.main.register_shutdown_handlers"), \
                 patch("obs_captioner.main.asyncio.Event", return_value=shutdown_ev), \
                 patch("obs_captioner.main.CaptionScheduler") as mock_sched, \
                 patch("obs_captioner.main.ProPresenterClient") as mock_pp, \
                 patch("obs_captioner.hardware.send_os_notification"):
                mock_sched.return_value = MagicMock()
                mock_pp.return_value.is_running = False
                mock_pp.return_value.start = AsyncMock()
                mock_pp.return_value.stop = AsyncMock()
                task = asyncio.create_task(main_async(args))
                await asyncio.wait_for(stream_started.wait(), timeout=2.0)

                # Trigger streaming failure -> pipeline enters slow fallback_eng.initialize()
                fail_stream.set()
                await asyncio.wait_for(fallback_init_started.wait(), timeout=2.0)

                # While fallback initializes, user explicitly switches to local_whisper
                switch_cfg = AppConfig()
                switch_cfg.general.engine = "local_whisper"
                switch_cfg.general.fallback_engine = "vosk"
                captured["on_config_updated"](switch_cfg)
                for _ in range(50):
                    if captured["get_app_status"]()["engine_name"] == "UserWhisper":
                        break
                    await asyncio.sleep(0.02)
                self.assertEqual(captured["get_app_status"]()["engine_name"], "UserWhisper")

                # Now let the stale fallback initialize finish; it must NOT overwrite UserWhisper
                release_fallback_init.set()
                await asyncio.sleep(0.05)

                status = captured["get_app_status"]()
                self.assertEqual(status["engine_name"], "UserWhisper")
                self.assertFalse(status["fallback_active"])
                stale_fallback.stop.assert_awaited()

                shutdown_ev.set()
                await asyncio.wait_for(task, timeout=3.0)

    def test_should_reload_engine_reloads_when_fallback_active_and_engine_none(self):
        from obs_captioner.main import _should_reload_engine

        cfg = AppConfig()
        cfg.general.engine = "gemini_live"
        cfg.gemini_live.api_key = "k1"
        cfg.gemini_live.model = "gemini-transcribe-live-1"

        kwargs = dict(
            active_engine_type="gemini_live",
            active_preferred_gpu="auto",
            active_vosk_model=cfg.vosk.model_name,
            active_whisper_model=cfg.local_whisper.model_size,
            active_moonshine_model=cfg.moonshine.model_name,
            active_gemini_key="k1",
            active_gemini_model="gemini-transcribe-live-1",
            active_bandwidth_key=cfg.bandwidth.api_key,
            active_sherpa_model=cfg.sherpa.model_name,
            active_sherpa_path=cfg.sherpa.model_path,
            active_sherpa_threads=cfg.sherpa.num_threads,
            active_sherpa_device=cfg.sherpa.device,
            active_parakeet_model=cfg.parakeet.model_name,
            active_parakeet_device=cfg.parakeet.device,
            active_parakeet_threads=cfg.parakeet.num_threads,
            active_sensevoice_model=cfg.sensevoice.model_name,
            active_sensevoice_device=cfg.sensevoice.device,
            active_sensevoice_threads=cfg.sensevoice.num_threads,
            active_sensevoice_events=cfg.sensevoice.detect_events,
            active_sensevoice_language=cfg.sensevoice.language,
            active_interpreter_mode=False,
            active_translation_target="es",
            fallback_active=True,
            engine_switch_error=None,
            initialized=False,
            engine=None,
        )
        unrelated_cfg = AppConfig()
        unrelated_cfg.general.engine = "gemini_live"
        unrelated_cfg.gemini_live.api_key = "k1"
        unrelated_cfg.gemini_live.model = "gemini-transcribe-live-1"
        unrelated_cfg.overlay.font_size = 72
        self.assertTrue(_should_reload_engine(unrelated_cfg, **kwargs))

    async def test_failed_engine_switch_restores_previous_working_engine(self):
        from obs_captioner.main import main_async

        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = AppConfig()
            cfg.general.engine = "vosk"
            cfg.general.fallback_engine = "vosk"
            cfg.general.enable_auto_fallback = False
            cfg.general.persist_session_transcript = False
            cfg.translation.enable_disk_cache = False
            cfg.obs.enabled = False
            cfg.overlay.enabled = True
            cfg.twitch.enabled = False
            cfg.propresenter.enabled = False

            captured = {}

            class FakeWebServer:
                def __init__(self, **kw):
                    captured["on_config_updated"] = kw["on_config_updated"]
                    captured["get_app_status"] = kw["get_app_status"]
                    self.config = kw["config"]
                    self.translator = kw.get("translator")
                    self.scheduler = None
                    self.propresenter_client = None
                    self.engine = None
                    self.history = kw["history"]

                async def start(self):
                    pass

                async def stop(self):
                    pass

                async def broadcast_control(self, payload):
                    pass

                async def broadcast_vu_level(self, lvl):
                    pass

                async def broadcast_translated_audio(self, *a, **kw):
                    pass

            class FakeAudioCapture:
                def __init__(self, audio_cfg):
                    self.config = audio_cfg
                    self._queue = MagicMock()
                    self._queue.empty.return_value = True
                    self.device_info = {"name": "Fake Mic"}
                    self.stream = object()
                    self.current_rms_db = -40.0
                    self.is_recovering = False
                    self.on_level_meter = None
                    self.on_recovery_status = None

                def start(self, loop=None):
                    return True

                def stop(self):
                    pass

                async def update_device_async(self, new_cfg):
                    return True

                async def stream_generator(self):
                    while False:
                        yield b""
                    await asyncio.sleep(0.05)

            async def _sleep_stream(audio_stream=None, **kw):
                if audio_stream is not None and hasattr(audio_stream, "aclose"):
                    await audio_stream.aclose()
                await asyncio.sleep(0.05)

            created_engines = []

            def fake_create_engine(c, override_engine=None):
                target = override_engine or c.general.engine
                created_engines.append(target)
                eng = MagicMock()
                if target == "local_whisper":
                    eng.name = "BrokenWhisper"
                    eng.initialize = AsyncMock(return_value=False)
                else:
                    eng.name = "WorkingVosk"
                    eng.initialize = AsyncMock(return_value=True)
                eng.stop = AsyncMock()
                eng.start_streaming = AsyncMock(side_effect=_sleep_stream)
                return eng

            shutdown_ev = asyncio.Event()
            args = types.SimpleNamespace(
                config=str(Path(tmpdir) / "config.json"),
                engine=None,
                device_index=None,
                device_name=None,
                no_obs=True,
                no_overlay=False,
                caddy=False,
                tray=False,
                no_browser=True,
            )

            with patch("obs_captioner.main.load_config", return_value=cfg), \
                 patch("obs_captioner.main.WebOverlayServer", FakeWebServer), \
                 patch("obs_captioner.main.AudioCapture", FakeAudioCapture), \
                 patch("obs_captioner.main.create_engine", side_effect=fake_create_engine), \
                 patch("obs_captioner.main.register_shutdown_handlers"), \
                 patch("obs_captioner.main.asyncio.Event", return_value=shutdown_ev), \
                 patch("obs_captioner.main.CaptionScheduler") as mock_sched, \
                 patch("obs_captioner.main.ProPresenterClient"):
                mock_sched.return_value = MagicMock()
                task = asyncio.create_task(main_async(args))
                for _ in range(50):
                    if "get_app_status" in captured and captured["get_app_status"]()["engine_initialized"]:
                        break
                    await asyncio.sleep(0.02)

                self.assertEqual(created_engines, ["vosk"])
                # Simulate WebOverlayServer mutating shared config in place and calling on_config_updated
                cfg.general.engine = "local_whisper"
                captured["on_config_updated"](cfg)
                for _ in range(50):
                    st = captured["get_app_status"]()
                    if not st["is_switching_engine"] and st["engine_switch_error"]:
                        break
                    await asyncio.sleep(0.02)

                st = captured["get_app_status"]()
                self.assertEqual(created_engines, ["vosk", "local_whisper", "vosk"])
                self.assertTrue(st["engine_initialized"])
                self.assertEqual(st["engine"], "vosk")
                self.assertEqual(st["engine_name"], "WorkingVosk")
                self.assertIsNotNone(st["engine_switch_error"])

                shutdown_ev.set()
                await asyncio.wait_for(task, timeout=3.0)

    async def test_fallback_recovery_watcher_clears_switch_error_and_races_switch(self):
        from obs_captioner.main import main_async

        real_sleep = asyncio.sleep

        async def fast_sleep(delay, *a, **kw):
            if delay == 15.0:
                return await real_sleep(0.02)
            return await real_sleep(delay, *a, **kw)

        # Scenario A: Watcher restores primary, clears engine_switch_error, and unrelated edit does NOT reload
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = AppConfig()
            cfg.general.engine = "gemini_live"
            cfg.general.fallback_engine = "vosk"
            cfg.general.enable_auto_fallback = True
            cfg.general.persist_session_transcript = False
            cfg.translation.enable_disk_cache = False
            cfg.obs.enabled = False
            cfg.overlay.enabled = True
            cfg.twitch.enabled = False
            cfg.propresenter.enabled = False

            captured = {}

            class FakeWebServer:
                def __init__(self, **kw):
                    captured["on_config_updated"] = kw["on_config_updated"]
                    captured["get_app_status"] = kw["get_app_status"]
                    self.config = kw["config"]
                    self.translator = kw.get("translator")
                    self.scheduler = None
                    self.propresenter_client = None
                    self.engine = None
                    self.history = kw["history"]

                async def start(self):
                    pass

                async def stop(self):
                    pass

                async def broadcast_control(self, payload):
                    pass

                async def broadcast_vu_level(self, lvl):
                    pass

                async def broadcast_translated_audio(self, *a, **kw):
                    pass

            class FakeAudioCapture:
                def __init__(self, audio_cfg):
                    self.config = audio_cfg
                    self._queue = MagicMock()
                    self._queue.empty.return_value = True
                    self.device_info = {"name": "Fake Mic"}
                    self.stream = object()
                    self.current_rms_db = -40.0
                    self.is_recovering = False
                    self.on_level_meter = None
                    self.on_recovery_status = None

                def start(self, loop=None):
                    return True

                def stop(self):
                    pass

                async def update_device_async(self, new_cfg):
                    return True

                async def stream_generator(self):
                    while False:
                        yield b""
                    await real_sleep(0.05)

            primary_should_succeed = {"ok": True}
            created_calls = []
            primary_stream_started = asyncio.Event()
            fail_primary_stream = asyncio.Event()

            def fake_create_engine(c, override_engine=None):
                target = override_engine or c.general.engine
                created_calls.append(target)
                eng = MagicMock()
                stopped_ev = asyncio.Event()

                async def _stop():
                    stopped_ev.set()

                eng.stop = AsyncMock(side_effect=_stop)

                async def _primary_stream(audio_stream=None, **kw):
                    if audio_stream is not None and hasattr(audio_stream, "aclose"):
                        await audio_stream.aclose()
                    primary_stream_started.set()
                    wait_fail = asyncio.create_task(fail_primary_stream.wait())
                    wait_stop = asyncio.create_task(stopped_ev.wait())
                    done, pending = await asyncio.wait(
                        {wait_fail, wait_stop}, return_when=asyncio.FIRST_COMPLETED
                    )
                    for p in pending:
                        p.cancel()
                    if stopped_ev.is_set():
                        return
                    if primary_should_succeed["ok"] is False:
                        raise RuntimeError("transient outage")
                    await stopped_ev.wait()

                async def _fallback_stream(audio_stream=None, **kw):
                    if audio_stream is not None and hasattr(audio_stream, "aclose"):
                        await audio_stream.aclose()
                    await stopped_ev.wait()

                if target == "moonshine":
                    eng.name = "BrokenMoonshine"
                    eng.initialize = AsyncMock(return_value=False)
                    eng.start_streaming = AsyncMock(side_effect=_fallback_stream)
                elif target == "vosk":
                    eng.name = "VoskFallback"
                    eng.initialize = AsyncMock(return_value=True)
                    eng.start_streaming = AsyncMock(side_effect=_fallback_stream)
                else:
                    eng.name = "GeminiPrimary"
                    eng.initialize = AsyncMock(return_value=primary_should_succeed["ok"])
                    eng.start_streaming = AsyncMock(side_effect=_primary_stream)
                return eng

            shutdown_holder = {}

            def capture_shutdown(lp, ev, handler=None):
                shutdown_holder["ev"] = ev

            args = types.SimpleNamespace(
                config=str(Path(tmpdir) / "config.json"),
                engine=None,
                device_index=None,
                device_name=None,
                no_obs=True,
                no_overlay=False,
                caddy=False,
                tray=False,
                no_browser=True,
            )

            with patch("obs_captioner.main.load_config", return_value=cfg), \
                 patch("obs_captioner.main.WebOverlayServer", FakeWebServer), \
                 patch("obs_captioner.main.AudioCapture", FakeAudioCapture), \
                 patch("obs_captioner.main.create_engine", side_effect=fake_create_engine), \
                 patch("obs_captioner.main.register_shutdown_handlers", side_effect=capture_shutdown), \
                 patch("obs_captioner.hardware.release_stt_memory", return_value=0.0), \
                 patch("obs_captioner.main.asyncio.sleep", side_effect=fast_sleep), \
                 patch("obs_captioner.main.CaptionScheduler") as mock_sched, \
                 patch("obs_captioner.main.ProPresenterClient") as mock_pp, \
                 patch("obs_captioner.hardware.send_os_notification"):
                mock_sched.return_value = MagicMock()
                mock_pp.return_value.is_running = False
                mock_pp.return_value.start = AsyncMock()
                mock_pp.return_value.stop = AsyncMock()
                task = asyncio.create_task(main_async(args))

                for _ in range(50):
                    if "on_config_updated" in captured and captured["get_app_status"]()["engine_initialized"]:
                        break
                    await real_sleep(0.02)

                # Create a prior failed switch so engine_switch_error becomes non-None while primary is restored
                primary_stream_started.clear()
                bad_cfg = AppConfig()
                bad_cfg.general.engine = "moonshine"
                bad_cfg.general.fallback_engine = "vosk"
                captured["on_config_updated"](bad_cfg)
                for _ in range(50):
                    st = captured["get_app_status"]()
                    if not st["is_switching_engine"] and st["engine_switch_error"]:
                        break
                    await real_sleep(0.02)
                self.assertIsNotNone(captured["get_app_status"]()["engine_switch_error"])

                # Trigger primary stream outage -> vosk fallback activates
                await asyncio.wait_for(primary_stream_started.wait(), timeout=2.0)
                primary_should_succeed["ok"] = False
                fail_primary_stream.set()
                for _ in range(60):
                    if captured["get_app_status"]()["fallback_active"]:
                        break
                    await real_sleep(0.02)
                self.assertTrue(captured["get_app_status"]()["fallback_active"])

                # Now allow primary probe in _fallback_recovery_watcher to succeed
                primary_should_succeed["ok"] = True
                for _ in range(60):
                    st = captured["get_app_status"]()
                    if not st["fallback_active"] and st["engine_name"] == "GeminiPrimary":
                        break
                    await real_sleep(0.02)

                st = captured["get_app_status"]()
                self.assertFalse(st["fallback_active"])
                self.assertEqual(st["engine_name"], "GeminiPrimary")
                self.assertIsNone(st["engine_switch_error"])

                # Unrelated overlay config save after recovery must NOT reload GeminiPrimary
                count_before = len(created_calls)
                unrelated_cfg = AppConfig()
                unrelated_cfg.general.engine = "gemini_live"
                unrelated_cfg.general.fallback_engine = "vosk"
                unrelated_cfg.overlay.font_size = 72
                captured["on_config_updated"](unrelated_cfg)
                await real_sleep(0.05)
                self.assertEqual(len(created_calls), count_before)

                shutdown_holder["ev"].set()
                await asyncio.wait_for(task, timeout=3.0)

        # Scenario B: _fallback_recovery_watcher racing switch_engine_async
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = AppConfig()
            cfg.general.engine = "gemini_live"
            cfg.general.fallback_engine = "vosk"
            cfg.general.enable_auto_fallback = True
            cfg.general.persist_session_transcript = False
            cfg.translation.enable_disk_cache = False
            cfg.obs.enabled = False
            cfg.overlay.enabled = True
            cfg.twitch.enabled = False
            cfg.propresenter.enabled = False

            captured = {}

            class FakeWebServer:
                def __init__(self, **kw):
                    captured["on_config_updated"] = kw["on_config_updated"]
                    captured["get_app_status"] = kw["get_app_status"]
                    self.config = kw["config"]
                    self.translator = kw.get("translator")
                    self.scheduler = None
                    self.propresenter_client = None
                    self.engine = None
                    self.history = kw["history"]

                async def start(self):
                    pass

                async def stop(self):
                    pass

                async def broadcast_control(self, payload):
                    pass

                async def broadcast_vu_level(self, lvl):
                    pass

                async def broadcast_translated_audio(self, *a, **kw):
                    pass

            class FakeAudioCapture:
                def __init__(self, audio_cfg):
                    self.config = audio_cfg
                    self._queue = MagicMock()
                    self._queue.empty.return_value = True
                    self.device_info = {"name": "Fake Mic"}
                    self.stream = object()
                    self.current_rms_db = -40.0
                    self.is_recovering = False
                    self.on_level_meter = None
                    self.on_recovery_status = None

                def start(self, loop=None):
                    return True

                def stop(self):
                    pass

                async def update_device_async(self, new_cfg):
                    return True

                async def stream_generator(self):
                    while False:
                        yield b""
                    await real_sleep(0.05)

            probe_started = asyncio.Event()
            release_probe = asyncio.Event()
            probe_engines = []
            gemini_calls = 0

            async def _sleep_stream(audio_stream=None, **kw):
                if audio_stream is not None and hasattr(audio_stream, "aclose"):
                    await audio_stream.aclose()
                await real_sleep(0.3)

            def fake_create_engine(c, override_engine=None):
                nonlocal gemini_calls
                target = override_engine or c.general.engine
                eng = MagicMock()
                eng.stop = AsyncMock()
                eng.start_streaming = AsyncMock(side_effect=_sleep_stream)
                if target == "vosk":
                    eng.name = "VoskFallback"
                    eng.initialize = AsyncMock(return_value=True)
                elif target == "local_whisper":
                    eng.name = "UserWhisper"
                    eng.initialize = AsyncMock(return_value=True)
                else:
                    gemini_calls += 1
                    if gemini_calls == 1:
                        eng.name = "GeminiInitFail"
                        eng.initialize = AsyncMock(return_value=False)
                    else:
                        eng.name = "GeminiProbe"

                        async def slow_probe_init(**kw):
                            probe_started.set()
                            await release_probe.wait()
                            return True

                        eng.initialize = AsyncMock(side_effect=slow_probe_init)
                        probe_engines.append(eng)
                return eng

            shutdown_holder_b = {}

            def capture_shutdown_b(lp, ev, handler=None):
                shutdown_holder_b["ev"] = ev

            args = types.SimpleNamespace(
                config=str(Path(tmpdir) / "config.json"),
                engine=None,
                device_index=None,
                device_name=None,
                no_obs=True,
                no_overlay=False,
                caddy=False,
                tray=False,
                no_browser=True,
            )

            with patch("obs_captioner.main.load_config", return_value=cfg), \
                 patch("obs_captioner.main.WebOverlayServer", FakeWebServer), \
                 patch("obs_captioner.main.AudioCapture", FakeAudioCapture), \
                 patch("obs_captioner.main.create_engine", side_effect=fake_create_engine), \
                 patch("obs_captioner.main.register_shutdown_handlers", side_effect=capture_shutdown_b), \
                 patch("obs_captioner.hardware.release_stt_memory", return_value=0.0), \
                 patch("obs_captioner.main.asyncio.sleep", side_effect=fast_sleep), \
                 patch("obs_captioner.main.CaptionScheduler") as mock_sched, \
                 patch("obs_captioner.main.ProPresenterClient") as mock_pp, \
                 patch("obs_captioner.hardware.send_os_notification"):
                mock_sched.return_value = MagicMock()
                mock_pp.return_value.is_running = False
                mock_pp.return_value.start = AsyncMock()
                mock_pp.return_value.stop = AsyncMock()
                task = asyncio.create_task(main_async(args))

                await asyncio.wait_for(probe_started.wait(), timeout=2.0)

                switch_cfg = AppConfig()
                switch_cfg.general.engine = "local_whisper"
                switch_cfg.general.fallback_engine = "vosk"
                captured["on_config_updated"](switch_cfg)
                for _ in range(50):
                    if captured["get_app_status"]()["engine_name"] == "UserWhisper":
                        break
                    await real_sleep(0.02)
                self.assertEqual(captured["get_app_status"]()["engine_name"], "UserWhisper")

                # Unblock in-flight probe; it must NOT overwrite UserWhisper and must stop itself
                release_probe.set()
                await real_sleep(0.05)

                st = captured["get_app_status"]()
                self.assertEqual(st["engine_name"], "UserWhisper")
                self.assertFalse(st["fallback_active"])
                self.assertGreaterEqual(len(probe_engines), 1)
                probe_engines[0].stop.assert_awaited()

                shutdown_holder_b["ev"].set()
                await asyncio.wait_for(task, timeout=3.0)


class TestGeminiLiveRotationAndGoAway(unittest.IsolatedAsyncioTestCase):
    """R2.5: GeminiLiveEngine snapshots turn state before drain and resets _go_away_received."""

    async def test_rotation_snapshots_interim_and_spaced_pairs_before_reset(self):
        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        engine = GeminiLiveEngine(cfg)

        # Simulate active turn state right before rotation
        engine._finalized_turn_prefix = ""
        engine._latest_interim_text = "Grace and peace"
        engine._turn_spaced_pairs = {("grace", "and"), ("and", "peace")}

        snapshot_interim = engine._latest_interim_text
        snapshot_pairs = set(engine._turn_spaced_pairs)

        # Simulate reset + immediate new interim arriving on the new connection
        engine._reset_turn_state()
        engine._latest_interim_text = "New connection text"
        engine._turn_spaced_pairs = {("new", "connection")}

        # Old WS emits turnComplete with empty inputTranscription during drain
        msg_turn_complete = aiohttp.WSMessage(
            type=aiohttp.WSMsgType.TEXT,
            data=json.dumps({"serverContent": {"turnComplete": True}}),
            extra=None,
        )
        old_ws = MagicMock()
        old_ws.closed = False
        old_ws.send_str = AsyncMock()
        old_ws.close = AsyncMock()
        sent1 = False

        async def receive_side_effect(timeout=1.0):
            nonlocal sent1
            if not sent1:
                sent1 = True
                return msg_turn_complete
            old_ws.closed = True
            raise asyncio.TimeoutError()

        old_ws.receive = AsyncMock(side_effect=receive_side_effect)
        old_session = MagicMock()
        old_session.close = AsyncMock()

        received = []

        async def on_tx(seg_ev):
            received.append((seg_ev.text, seg_ev.is_final))

        await engine._drain_and_close(
            old_session,
            old_ws,
            on_transcript=on_tx,
            drain_turn_prefix="",
            send_stream_end=True,
            drain_interim_text=snapshot_interim,
            drain_spaced_pairs=snapshot_pairs,
        )

        self.assertEqual(len(received), 1)
        self.assertTrue(received[0][1])
        self.assertIn("Grace and peace", received[0][0])
        self.assertNotIn("New connection", received[0][0])
        # New connection turn state remained untouched
        self.assertEqual(engine._latest_interim_text, "New connection text")

        # Also verify snapshot_spaced_pairs restores glued final inputTranscription during drain
        msg_glued = aiohttp.WSMessage(
            type=aiohttp.WSMsgType.TEXT,
            data=json.dumps({"serverContent": {"inputTranscription": {"text": "Graceand peace"}, "turnComplete": True}}),
            extra=None,
        )
        old_ws2 = MagicMock()
        old_ws2.closed = False
        old_ws2.send_str = AsyncMock()
        old_ws2.close = AsyncMock()
        sent2 = False

        async def recv2(timeout=1.0):
            nonlocal sent2
            if not sent2:
                sent2 = True
                return msg_glued
            old_ws2.closed = True
            raise asyncio.TimeoutError()

        old_ws2.receive = AsyncMock(side_effect=recv2)
        received2 = []

        async def on_tx2(seg_ev):
            received2.append((seg_ev.text, seg_ev.is_final))

        await engine._drain_and_close(
            old_session,
            old_ws2,
            on_transcript=on_tx2,
            drain_turn_prefix="",
            send_stream_end=False,
            drain_interim_text="Grace and peace",
            drain_spaced_pairs={("grace", "and"), ("and", "peace")},
        )
        self.assertEqual(len(received2), 1)
        self.assertEqual(received2[0][0], "Grace and peace")

    async def test_go_away_received_resets_on_stop_and_stream_start(self):
        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        engine = GeminiLiveEngine(cfg)

        engine._go_away_received = True
        await engine.stop()
        self.assertFalse(engine._go_away_received)

        engine._go_away_received = True

        async def empty_audio():
            if False:
                yield b""

        with patch.object(engine, "_stream_from_queue", new_callable=AsyncMock) as mock_stream:
            await engine.start_streaming(empty_audio(), AsyncMock())
        self.assertFalse(engine._go_away_received)
        mock_stream.assert_awaited_once()

    async def test_stream_from_queue_end_to_end_hot_rotation(self):
        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        engine = GeminiLiveEngine(cfg)

        old_session = MagicMock()
        old_session.close = AsyncMock()
        new_session = MagicMock()
        new_session.close = AsyncMock()

        old_ws = MagicMock()
        old_ws.closed = False
        old_ws.send_str = AsyncMock()
        old_ws.close = AsyncMock()

        new_ws = MagicMock()
        new_ws.closed = False
        new_ws.send_str = AsyncMock()
        new_ws.close = AsyncMock()

        old_msgs = [
            aiohttp.WSMessage(
                type=aiohttp.WSMsgType.TEXT,
                data=json.dumps({"serverContent": {"interimInputTranscription": {"text": "Grace and peace"}}}),
                extra=None,
            ),
            aiohttp.WSMessage(
                type=aiohttp.WSMsgType.TEXT,
                data=json.dumps({"goAway": {"timeLeft": "5s"}}),
                extra=None,
            ),
        ]
        drain_sent = False

        async def old_aiter(self_ws=None):
            for m in old_msgs:
                yield m
                await asyncio.sleep(0)
            # Stay open until switch_receiver(new_ws) cancels old receive_loop
            await asyncio.Event().wait()

        async def old_receive(timeout=1.0):
            nonlocal drain_sent
            if not drain_sent:
                drain_sent = True
                return aiohttp.WSMessage(
                    type=aiohttp.WSMsgType.TEXT,
                    data=json.dumps({"serverContent": {"inputTranscription": {"text": "Graceand peace"}, "turnComplete": True}}),
                    extra=None,
                )
            old_ws.closed = True
            raise asyncio.TimeoutError()

        old_ws.__aiter__ = old_aiter
        old_ws.receive = AsyncMock(side_effect=old_receive)

        stop_new = asyncio.Event()

        async def new_aiter(self_ws=None):
            yield aiohttp.WSMessage(
                type=aiohttp.WSMsgType.TEXT,
                data=json.dumps({"serverContent": {"interimInputTranscription": {"text": "Fresh new turn"}}}),
                extra=None,
            )
            await stop_new.wait()
            new_ws.closed = True

        new_ws.__aiter__ = new_aiter

        connect_calls = 0

        async def fake_connect(ws_url, ssl_context, setup_payload):
            nonlocal connect_calls
            connect_calls += 1
            if connect_calls == 1:
                return old_session, old_ws, 10.0
            await asyncio.sleep(0.02)
            return new_session, new_ws, 12.0

        audio_q = asyncio.Queue()
        emitted = []

        async def on_tx(ev):
            emitted.append((ev.text, ev.is_final))

        with patch.object(engine, "_connect_and_setup", side_effect=fake_connect):
            stream_task = asyncio.create_task(engine._stream_from_queue(audio_q, on_tx))
            for _ in range(100):
                if engine.rotation_count >= 1 and any(t == "Fresh new turn" for t, _ in emitted) and any(f for _, f in emitted):
                    break
                await audio_q.put(b"\x00\x00" * 160)
                await asyncio.sleep(0.02)

            self.assertEqual(engine.rotation_count, 1)
            self.assertFalse(engine._go_away_received)
            self.assertIn(("Grace and peace", True), emitted)
            self.assertIn(("Fresh new turn", False), emitted)

            stop_new.set()
            engine.is_running = False
            await audio_q.put(None)
            await asyncio.wait_for(stream_task, timeout=3.0)

        old_ws.close.assert_awaited()
        old_session.close.assert_awaited()


class TestHistorySinkAndSharedTranslator(unittest.IsolatedAsyncioTestCase):
    """R2.6: HistoryEntry.translated_text separation, debounced rewrite, shared translator lifecycle."""

    def test_history_separates_translated_text_and_persists_jsonl(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            jsonl_path = Path(tmpdir) / "session.jsonl"
            h = TranscriptHistory(persist_path=jsonl_path, rewrite_debounce_sec=0.05)
            h.add_entry("Grace and peace.", 1.0, 2.0, translated_text="Gracia y paz.")

            entries = h.get_history()
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["text"], "Grace and peace.")
            self.assertEqual(entries[0]["translated_text"], "Gracia y paz.")
            self.assertEqual(len(h.get_history(search="Gracia")), 1)
            h.close()

            h2 = TranscriptHistory(persist_path=jsonl_path)
            reloaded = h2.get_history()
            self.assertEqual(len(reloaded), 1)
            self.assertEqual(reloaded[0]["text"], "Grace and peace.")
            self.assertEqual(reloaded[0]["translated_text"], "Gracia y paz.")
            h2.close()

    async def test_stitch_and_extension_edits_persist_via_debounced_rewrite_disk(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            jsonl_path = Path(tmpdir) / "session.jsonl"
            history = TranscriptHistory(persist_path=jsonl_path, rewrite_debounce_sec=0.05)
            cfg = AppConfig()
            cfg.translation.enabled = True
            cfg.translation.target_language = "es"
            cfg.translation.enable_disk_cache = False
            cfg.obs.enabled = False

            tr = SubtitleTranslator(
                cfg.translation,
                json_cache_path=Path(tmpdir) / "json_cache.json",
            )
            sink = CaptionSink(cfg, history=history, translator=tr)

            async def fake_translate(text, target_lang="es", **kw):
                return f"ES:{text}", True

            with patch.object(tr, "translate_with_status", side_effect=fake_translate):
                # Dangling tail followed by stitched continuation
                await sink.handle_transcript(TranscriptEvent("The yeast worked all through the.", is_final=True))
                await sink.handle_transcript(TranscriptEvent("Dough.", is_final=True))
                # Final extension updating the existing stitched entry in place
                await sink.handle_transcript(TranscriptEvent("The yeast worked all through the dough and rose.", is_final=True))

            await sink.stop()
            # Ensure clean text separation + persisted stitch & extension
            entries = history.get_history()
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["text"], "The yeast worked all through the dough and rose.")
            self.assertEqual(entries[0]["translated_text"], "ES:The yeast worked all through the dough and rose.")
            self.assertNotIn("(", entries[0]["text"])
            self.assertNotIn("/", entries[0]["text"])

            # Reload from disk to confirm debounced rewrite_disk flushed cleanly
            reloaded = TranscriptHistory(persist_path=jsonl_path)
            disk_entries = reloaded.get_history()
            self.assertEqual(len(disk_entries), 1)
            self.assertEqual(disk_entries[0]["text"], "The yeast worked all through the dough and rose.")
            self.assertEqual(disk_entries[0]["translated_text"], "ES:The yeast worked all through the dough and rose.")
            reloaded.close()
            tr.close()

    def test_history_update_entry_atomic_under_disk_lock(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            jsonl_path = Path(tmpdir) / "atomic.jsonl"
            h = TranscriptHistory(persist_path=jsonl_path, rewrite_debounce_sec=0.02)
            h.add_entry("Original text.", 1.0, 2.0, is_censored=False, translated_text="Texto original.")
            entry = h.entries[-1]

            errors = []
            stop_reader = threading.Event()

            def reader_loop():
                while not stop_reader.is_set():
                    snap = h.get_history()
                    if snap:
                        txt = snap[0]["text"]
                        trans = snap[0]["translated_text"]
                        cens = snap[0]["is_censored"]
                        # Never observe torn pairing of new text with old translation or vice versa
                        if txt == "Updated text." and (trans != "Texto actualizado." or not cens):
                            errors.append(("torn_update", txt, trans, cens))
                        if txt == "Original text." and (trans != "Texto original." or cens):
                            errors.append(("torn_orig", txt, trans, cens))

            t = threading.Thread(target=reader_loop, daemon=True)
            t.start()
            try:
                for i in range(100):
                    if i % 2 == 0:
                        h.update_entry(
                            entry,
                            text="Updated text.",
                            translated_text="Texto actualizado.",
                            end_time=3.0 + i,
                            is_censored=True,
                            schedule_rewrite=True,
                        )
                    else:
                        h.update_entry(
                            entry,
                            text="Original text.",
                            translated_text="Texto original.",
                            end_time=2.0 + i,
                            is_censored=False,
                            schedule_rewrite=True,
                        )
            finally:
                stop_reader.set()
                t.join(timeout=2.0)
                h.close()

            self.assertEqual(errors, [])

    def test_translator_close_flushes_and_closes_disk_cache(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "translations.db"
            json_path = Path(tmpdir) / "translation_cache.json"
            dc = TranslationDiskCache(db_path=db_path)
            dc.set("k1", "Hello", "Hola", "google_free", "en", "es")
            tr = SubtitleTranslator(
                TranslationConfig(enabled=True, enable_disk_cache=True),
                disk_cache=dc,
                json_cache_path=json_path,
            )
            tr.close()
            self.assertTrue(tr._closed)
            self.assertIsNone(tr.disk_cache)
            self.assertIsNone(dc._conn)
            self.assertFalse(json_path.exists())
            # Idempotent second close
            tr.close()

    async def test_disk_cache_does_not_reopen_after_close(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "translations.db"
            dc = TranslationDiskCache(db_path=db_path)
            dc.set("k1", "Hello", "Hola", "google_free", "en", "es")
            dc.close()

            self.assertTrue(dc._closed)
            self.assertIsNone(dc._conn)

            dc.set("k2", "World", "Mundo", "google_free", "en", "es")
            self.assertIsNone(dc.get("k1"))
            dc.flush()
            self.assertIsNone(dc._get_connection())
            await asyncio.to_thread(dc.set, "k3", "Bye", "Adios", "google_free", "en", "es")
            self.assertIsNone(await asyncio.to_thread(dc.get, "k1"))
            self.assertIsNone(dc._conn)

            reopened = TranslationDiskCache(db_path=db_path)
            try:
                self.assertEqual(reopened.get("k1"), "Hola")
                self.assertIsNone(reopened.get("k2"))
                self.assertIsNone(reopened.get("k3"))
            finally:
                reopened.close()

    async def test_caption_sink_injected_translator_shared_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = AppConfig()
            cfg.translation.enable_disk_cache = False
            shared_tr = SubtitleTranslator(
                cfg.translation,
                json_cache_path=Path(tmpdir) / "shared.json",
            )
            shared_tr.close = MagicMock(wraps=shared_tr.close)

            sink = CaptionSink(cfg, translator=shared_tr)
            self.assertFalse(sink._owns_translator)
            new_cfg = AppConfig()
            new_cfg.translation.target_language = "fr"
            sink.update_config(new_cfg)
            self.assertEqual(shared_tr.config.target_language, "fr")
            shared_tr.close.assert_not_called()

            await sink.stop()
            shared_tr.close.assert_not_called()
            shared_tr.close()

            # Owned translator IS closed on update_config and stop
            owned_sink = CaptionSink(cfg)
            self.assertTrue(owned_sink._owns_translator)
            first_owned = owned_sink.translator
            first_owned.close = MagicMock(wraps=first_owned.close)
            owned_sink.update_config(new_cfg)
            first_owned.close.assert_called_once()
            second_owned = owned_sink.translator
            second_owned.close = MagicMock(wraps=second_owned.close)
            await owned_sink.stop()
            second_owned.close.assert_called_once()

    async def test_main_shares_one_translator_and_closes_in_cleanup_resources(self):
        from obs_captioner.main import cleanup_resources, main_async

        # 1. Pre-M2 WebOverlayServer (without translator= param) & M2 WebOverlayServer (with translator= param)
        for supports_translator_kwarg in (False, True):
            with tempfile.TemporaryDirectory() as tmpdir:
                cfg = AppConfig()
                cfg.general.persist_session_transcript = False
                cfg.obs.enabled = False
                cfg.overlay.enabled = True
                cfg.twitch.enabled = False
                cfg.propresenter.enabled = False
                cfg.translation.enable_disk_cache = False

                seen = {"events": []}

                class ServerPreM2:
                    def __init__(
                        self,
                        config,
                        history,
                        on_config_updated,
                        on_start_requested,
                        on_stop_requested,
                        on_restart_requested,
                        on_shutdown_requested,
                        get_app_status,
                        obs_client=None,
                        audio_capture=None,
                        updater=None,
                        subtitle_recorder=None,
                        on_trim_memory=None,
                    ):
                        self.translator = SubtitleTranslator(
                            config.translation,
                            json_cache_path=Path(tmpdir) / "redundant.json",
                        )
                        self.history = history
                        self.scheduler = None
                        self.propresenter_client = None
                        self.engine = None
                        seen["server"] = self

                    async def start(self):
                        pass

                    async def stop(self):
                        seen["events"].append("web_server.stop")

                    async def broadcast_control(self, payload):
                        pass

                    async def broadcast_vu_level(self, lvl):
                        pass

                    async def broadcast_translated_audio(self, *a, **kw):
                        pass

                class ServerPostM2:
                    def __init__(
                        self,
                        config,
                        history,
                        on_config_updated,
                        on_start_requested,
                        on_stop_requested,
                        on_restart_requested,
                        on_shutdown_requested,
                        get_app_status,
                        obs_client=None,
                        audio_capture=None,
                        updater=None,
                        subtitle_recorder=None,
                        on_trim_memory=None,
                        translator=None,
                    ):
                        self.translator = translator
                        self.history = history
                        self.scheduler = None
                        self.propresenter_client = None
                        self.engine = None
                        seen["server"] = self

                    async def start(self):
                        pass

                    async def stop(self):
                        seen["events"].append("web_server.stop")

                    async def broadcast_control(self, payload):
                        pass

                    async def broadcast_vu_level(self, lvl):
                        pass

                    async def broadcast_translated_audio(self, *a, **kw):
                        pass

                server_cls = ServerPostM2 if supports_translator_kwarg else ServerPreM2

                class FakeAudioCapture:
                    def __init__(self, audio_cfg):
                        self.config = audio_cfg
                        self._queue = MagicMock()
                        self.device_info = None
                        self.stream = object()
                        self.current_rms_db = -100.0
                        self.is_recovering = False
                        self.on_level_meter = None
                        self.on_recovery_status = None

                    def start(self, loop=None):
                        return True

                    def stop(self):
                        pass

                    async def stream_generator(self):
                        while False:
                            yield b""
                        await asyncio.sleep(0.05)

                eng = MagicMock()
                eng.name = "FakeEng"
                eng.initialize = AsyncMock(return_value=True)
                eng.stop = AsyncMock()

                async def _eng_stream(audio_stream=None, **kw):
                    if audio_stream is not None and hasattr(audio_stream, "aclose"):
                        await audio_stream.aclose()
                    await asyncio.sleep(0.05)

                eng.start_streaming = AsyncMock(side_effect=_eng_stream)

                shutdown_ev = asyncio.Event()
                args = types.SimpleNamespace(
                    config=str(Path(tmpdir) / "config.json"),
                    engine=None,
                    device_index=None,
                    device_name=None,
                    no_obs=True,
                    no_overlay=False,
                    caddy=False,
                    tray=False,
                    no_browser=True,
                )

                created_sinks = []
                real_caption_sink = CaptionSink

                def capture_sink(*a, **kw):
                    s = real_caption_sink(*a, **kw)
                    orig_stop = s.stop

                    async def wrapped_stop():
                        seen["events"].append("sink.stop")
                        await orig_stop()

                    s.stop = wrapped_stop
                    created_sinks.append(s)
                    return s

                created_translators = []
                real_translator_cls = SubtitleTranslator

                def make_shared_tr(*a, **kw):
                    kw.setdefault("json_cache_path", Path(tmpdir) / f"tr_{len(created_translators)}.json")
                    t = real_translator_cls(*a, **kw)
                    orig_close = t.close

                    def wrapped_close():
                        seen["events"].append("translator.close")
                        orig_close()

                    t.close = wrapped_close
                    created_translators.append(t)
                    return t

                with patch("obs_captioner.main.load_config", return_value=cfg), \
                     patch("obs_captioner.main.WebOverlayServer", server_cls), \
                     patch("obs_captioner.main.AudioCapture", FakeAudioCapture), \
                     patch("obs_captioner.main.CaptionSink", side_effect=capture_sink), \
                     patch("obs_captioner.main.SubtitleTranslator", side_effect=make_shared_tr), \
                     patch("obs_captioner.main.create_engine", return_value=eng), \
                     patch("obs_captioner.main.register_shutdown_handlers"), \
                     patch("obs_captioner.main.asyncio.Event", return_value=shutdown_ev), \
                     patch("obs_captioner.main.CaptionScheduler") as mock_sched, \
                     patch("obs_captioner.main.ProPresenterClient"):
                    mock_sched.return_value = MagicMock()
                    task = asyncio.create_task(main_async(args))
                    for _ in range(50):
                        if created_sinks:
                            break
                        await asyncio.sleep(0.02)
                    shutdown_ev.set()
                    await asyncio.wait_for(task, timeout=3.0)

                self.assertEqual(len(created_sinks), 1)
                self.assertIs(seen["server"].translator, created_sinks[0].translator)
                self.assertFalse(created_sinks[0]._owns_translator)
                # Shared translator closed ONCE, and only AFTER web_server.stop and sink.stop
                self.assertEqual(seen["events"].count("translator.close"), 1)
                self.assertLess(seen["events"].index("web_server.stop"), seen["events"].index("translator.close"))
                self.assertLess(seen["events"].index("sink.stop"), seen["events"].index("translator.close"))

        # 2. Direct cleanup_resources with web_server=None (--no-overlay) still closes translator & history
        mock_tr = MagicMock()
        mock_hist = MagicMock()
        await cleanup_resources(translator=mock_tr, history=mock_hist)
        mock_tr.close.assert_called_once()
        mock_hist.close.assert_called_once()


class TestMusicAnnotationsImport(unittest.TestCase):
    """R2.7a: music.py uses deferred annotations and imports cleanly without numpy."""

    def test_music_imports_and_evaluates_annotations_without_numpy(self):
        src = Path("obs_captioner/music.py").read_text(encoding="utf-8")
        self.assertIn("from __future__ import annotations", src.splitlines()[:20])

        code = (
            "import builtins\n"
            "real_import = builtins.__import__\n"
            "def blocked_import(name, *args, **kwargs):\n"
            "    if name == 'numpy' or name.startswith('numpy.'):\n"
            "        raise ImportError('numpy blocked for test')\n"
            "    return real_import(name, *args, **kwargs)\n"
            "builtins.__import__ = blocked_import\n"
            "import obs_captioner.music as m\n"
            "assert m.np is None\n"
            "assert m.is_music_text('[singing]') is True\n"
            "ann = m._get_hanning_window.__annotations__\n"
            "assert isinstance(ann.get('return'), str), ann\n"
            "print('OK')\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"Subprocess failed: {proc.stderr}")
        self.assertEqual(proc.stdout.strip(), "OK")


class TestFinalizedSentenceReturnAndScriptureRepeat(unittest.IsolatedAsyncioTestCase):
    """Regression: finalized sentences returning + scripture lookup repeating.

    Root causes covered:
    - Gemini: a same-message cumulative interim segmented *after* its
      ``inputTranscription`` final re-emitted the finalized sentence, because
      the final branch reset the turn prefix before the interim was stripped.
    - CaptionSink: a delayed authoritative re-emission differing only in
      terminal punctuation bypassed the exact-match recency dedup (history
      guard only covered <0.75s), so the sentence was recorded/broadcast again.
    - Scripture: (a) the sink combined the previous sentence into the lookup
      even when that sentence already carried a complete citation, and
      (b) ``trigger_scripture_lookup`` rebroadcast the same verse on every
      trigger with no dedup, so extensions/duplicates kept reshowing the card.
    """

    def _sink(self, bible=False):
        cfg = AppConfig()
        cfg.overlay.auto_hide_seconds = 0
        cfg.translation.enabled = False
        cfg.bible.enabled = bible
        if bible:
            cfg.bible.display_mode = "auto"
        sink = CaptionSink(cfg)
        mock_web = MagicMock()
        mock_web.broadcast_caption = AsyncMock()
        mock_web.trigger_scripture_lookup = AsyncMock()
        from obs_captioner.bible_engine import BibleEngine

        mock_web.bible_engine = BibleEngine()
        sink.web_server = mock_web
        return sink, mock_web

    @staticmethod
    def _age_finals(sink, seconds):
        import collections

        sink._recent_finals = collections.deque(
            [(t, ts - seconds) for t, ts in sink._recent_finals], maxlen=10
        )
        sink._last_final_time -= seconds
        for entry in sink.history.entries:
            entry.end_time -= seconds

    async def test_punctuation_variant_duplicate_final_after_1s_is_suppressed(self):
        sink, mock_web = self._sink()
        await sink.handle_transcript(TranscriptEvent(text="Praise the Lord", is_final=False))
        await sink.handle_transcript(TranscriptEvent(text="Praise the Lord.", is_final=True))
        self.assertEqual(len(sink.history.entries), 1)
        # Authoritative re-emission 1.2s later, only punctuation changed.
        self._age_finals(sink, 1.2)
        await sink.handle_transcript(TranscriptEvent(text="Praise the Lord!", is_final=True))
        self.assertEqual(len(sink.history.entries), 1)
        finals = [
            c[0][0]
            for c in mock_web.broadcast_caption.call_args_list
            if c[0][0].get("is_final") and (c[0][0].get("text") or "").strip()
        ]
        self.assertEqual(len(finals), 1)

    async def test_same_message_final_then_cumulative_interim_does_not_reemit(self):
        engine = GeminiLiveEngine(AppConfig())
        data = {
            "serverContent": {
                "inputTranscription": {"text": "The Lord is my shepherd today friend."},
                "interimInputTranscription": {
                    "text": "The Lord is my shepherd today friend. I shall not want at all."
                },
            }
        }
        parsed = engine.parse_server_message(data)
        # Parse contract is unchanged: extending interim is kept whole.
        self.assertEqual(
            parsed,
            [
                ("The Lord is my shepherd today friend.", True),
                ("The Lord is my shepherd today friend. I shall not want at all.", False),
            ],
        )
        emitted = []
        for text, is_final, _tr in parsed:
            emitted.extend(
                engine._segment_streaming_event(text, is_final=is_final, mono_now=100.0)
            )
        finals = [e.text for e in emitted if e.is_final]
        interims = [e.text for e in emitted if not e.is_final]
        self.assertEqual(finals, ["The Lord is my shepherd today friend."])
        self.assertEqual(interims, ["I shall not want at all."])
        # A replayed final of the just-completed turn is also dropped.
        replay = engine._segment_streaming_event(
            "The Lord is my shepherd today friend.", is_final=True, mono_now=101.0
        )
        self.assertEqual(replay, [])

    async def test_unrelated_sentence_after_citation_does_not_retrigger_it(self):
        sink, mock_web = self._sink(bible=True)
        await sink.handle_transcript(
            TranscriptEvent(text="Turn to John 3:16 in your Bibles.", is_final=True)
        )
        await asyncio.sleep(0)
        self.assertEqual(mock_web.trigger_scripture_lookup.call_count, 1)
        self.assertEqual(
            mock_web.trigger_scripture_lookup.call_args[0][0],
            "Turn to John 3:16 in your Bibles.",
        )
        mock_web.trigger_scripture_lookup.reset_mock()
        await sink.handle_transcript(
            TranscriptEvent(text="It says God so loved the world.", is_final=True)
        )
        await asyncio.sleep(0)
        # The following sentence triggers only with its own text (no verse),
        # never with the combined text that would resurface John 3:16.
        self.assertEqual(mock_web.trigger_scripture_lookup.call_count, 1)
        self.assertEqual(
            mock_web.trigger_scripture_lookup.call_args[0][0],
            "It says God so loved the world.",
        )

    async def test_split_citation_across_sentences_still_uses_combined_text(self):
        sink, mock_web = self._sink(bible=True)
        await sink.handle_transcript(
            TranscriptEvent(
                text="Hear the word of the Lord of Jesus from Luke's Gospel.",
                is_final=True,
            )
        )
        await sink.handle_transcript(TranscriptEvent(text="Chapter 15.", is_final=True))
        await asyncio.sleep(0)
        self.assertGreaterEqual(mock_web.trigger_scripture_lookup.call_count, 1)
        last_lookup = mock_web.trigger_scripture_lookup.call_args[0][0]
        self.assertIn("Luke's Gospel", last_lookup)
        self.assertIn("Chapter 15", last_lookup)

    async def test_server_auto_lookup_dedupes_same_citation_but_not_manual(self):
        from obs_captioner.web.server import WebOverlayServer

        cfg = AppConfig()
        cfg.translation.enable_disk_cache = False
        cfg.bible.enabled = True
        server = WebOverlayServer(cfg)
        broadcasts = []

        async def capture(res, duration_seconds=14.0):
            broadcasts.append(res.citation)

        server.broadcast_scripture = capture
        try:
            await server.trigger_scripture_lookup("Turn to John 3:16 in your Bibles.")
            await server.trigger_scripture_lookup("Turn to John 3:16 in your Bibles.")
            await server.trigger_scripture_lookup("It says in John 3:16 that God loved.")
            self.assertEqual(broadcasts, ["John 3:16"])
            # A different citation still shows.
            await server.trigger_scripture_lookup("Turn to Romans 8:28 in your Bibles.")
            self.assertEqual(broadcasts, ["John 3:16", "Romans 8:28"])
            # Manual broadcast bypasses the auto-lookup dedup entirely.
            res = server.bible_engine.parse_and_lookup_first("John 3:16")
            self.assertIsNotNone(res)
            await server.broadcast_scripture(res)
            self.assertEqual(broadcasts, ["John 3:16", "Romans 8:28", "John 3:16"])
        finally:
            await server.stop()


class TestGeminiLiveSessionCumulativeCheckpoints(unittest.IsolatedAsyncioTestCase):
    """Regression: session-cumulative inputTranscription checkpoints re-emit old sentences.

    On gemini-3.5-transcribe-live the server periodically sends cumulative
    ``inputTranscription`` checkpoints (session-cumulative from t=0 of the
    active WebSocket) followed by ``generationComplete``. The per-turn prefix
    resets on every final and the 5s last-turn guard expires, so without
    session-scoped tracking every checkpoint past the dedup window re-emits
    all previously finalized sentences in bulk.
    """

    S1 = "We put our hope in Godself completely today."
    S1_REVISED = "We put our hope in God itself completely today."
    S2 = "The pastor opened the scripture reading slowly."
    S3 = "Everyone listened quietly while the choir sang softly."
    S4 = "Then the congregation stood together in prayer."
    S5 = "A gentle silence filled the sanctuary afterward."
    S6 = "The message spoke about grace and forgiveness."
    S7 = "Afterward we shared bread with our neighbors in the fellowship hall together."
    S8 = "The benediction closed the morning worship service with a final hymn of praise."

    def test_cumulative_checkpoints_past_dedup_window_emit_only_new(self):
        engine = GeminiLiveEngine(AppConfig())
        gap = DISCONNECT_DEDUP_WINDOW_SEC + 6.0  # >10s, past the 5s guard
        t0 = 100.0

        # t=21s analogue: interims already finalized S1..S5 sentence-by-sentence.
        ev = engine._segment_streaming_event(
            " ".join([self.S1, self.S2, self.S3, self.S4, self.S5])
            + " Plus more trailing words here",
            is_final=False,
            mono_now=t0,
        )
        self.assertEqual(
            [e.text for e in ev if e.is_final],
            [self.S1, self.S2, self.S3, self.S4, self.S5],
        )

        # Cumulative checkpoint with nothing new: remaining_text == "" path that
        # returns before setting _last_final_turn_prefix.
        ev = engine._segment_streaming_event(
            " ".join([self.S1, self.S2, self.S3, self.S4, self.S5]),
            is_final=True,
            mono_now=t0 + 1.0,
        )
        self.assertEqual(ev, [])
        self.assertEqual(engine._finalized_turn_prefix, "")
        self.assertEqual(engine._last_final_turn_prefix, "")
        self.assertGreaterEqual(len(engine._session_finalized_tokens), 4)

        # S6 finalized via interim splitting in the next turn.
        ev = engine._segment_streaming_event(
            self.S6 + " Plus more trailing words here",
            is_final=False,
            mono_now=t0 + 2.0,
        )
        self.assertEqual([e.text for e in ev if e.is_final], [self.S6])

        # t=31s analogue: cumulative checkpoint >10s later with an early-token
        # ASR revision ("Godself" -> "God itself"). Only S7/S8 may be emitted.
        ev = engine._segment_streaming_event(
            " ".join(
                [
                    self.S1_REVISED,
                    self.S2,
                    self.S3,
                    self.S4,
                    self.S5,
                    self.S6,
                    self.S7,
                    self.S8,
                ]
            ),
            is_final=True,
            mono_now=t0 + 1.0 + gap,
        )
        finals = [e.text for e in ev if e.is_final]
        self.assertEqual(finals, [self.S7, self.S8])
        self.assertEqual(engine._finalized_turn_prefix, "")

    def test_fresh_short_repeat_and_disjoint_turn_not_swallowed(self):
        engine = GeminiLiveEngine(AppConfig())
        gap = DISCONNECT_DEDUP_WINDOW_SEC + 6.0
        t0 = 200.0
        seed = engine._segment_streaming_event(
            " ".join([self.S1, self.S2, self.S3, self.S4, self.S5, self.S6]),
            is_final=True,
            mono_now=t0,
        )
        self.assertTrue(any(e.is_final for e in seed))
        self.assertGreaterEqual(len(engine._session_finalized_tokens), 4)

        # Legitimate short-phrase repeats far outside the 5s guard window.
        ev = engine._segment_streaming_event("Amen.", is_final=True, mono_now=t0 + gap)
        self.assertEqual([e.text for e in ev if e.is_final], ["Amen."])
        ev = engine._segment_streaming_event(
            "Thank you.", is_final=True, mono_now=t0 + 2 * gap
        )
        self.assertEqual([e.text for e in ev if e.is_final], ["Thank you."])

        # Completely disjoint fresh turn is untouched.
        disjoint = "Quantum physics lectures begin promptly tomorrow morning."
        ev = engine._segment_streaming_event(
            disjoint, is_final=True, mono_now=t0 + 3 * gap
        )
        self.assertEqual([e.text for e in ev if e.is_final], [disjoint])

    async def test_session_prefix_reset_on_new_connection_and_stop(self):
        engine = GeminiLiveEngine(AppConfig())
        engine._segment_streaming_event(
            " ".join([self.S1, self.S2]), is_final=True, mono_now=300.0
        )
        self.assertTrue(engine._session_finalized_prefix)
        self.assertGreaterEqual(len(engine._session_finalized_tokens), 4)

        # Turn resets (every generationComplete) must NOT clear session tracking.
        engine._reset_turn_state()
        self.assertTrue(engine._session_finalized_prefix)
        self.assertGreaterEqual(len(engine._session_finalized_tokens), 4)

        # New WebSocket connection / rotation clears it cleanly.
        engine._reset_session_prefix_state()
        self.assertEqual(engine._session_finalized_prefix, "")
        self.assertEqual(engine._session_finalized_tokens, [])
        self.assertEqual(engine._session_finalized_sentences, [])
        self.assertEqual(engine._session_finalized_sentence_tokens, [])

        # stop() also clears it.
        engine._segment_streaming_event(
            " ".join([self.S1, self.S2]), is_final=True, mono_now=310.0
        )
        self.assertGreaterEqual(len(engine._session_finalized_tokens), 4)
        await engine.stop()
        self.assertEqual(engine._session_finalized_prefix, "")
        self.assertEqual(engine._session_finalized_tokens, [])
        self.assertEqual(engine._session_finalized_sentences, [])
        self.assertEqual(engine._session_finalized_sentence_tokens, [])

    def test_lagging_cumulative_checkpoint_emits_nothing(self):
        engine = GeminiLiveEngine(AppConfig())
        gap = DISCONNECT_DEDUP_WINDOW_SEC + 6.0
        t0 = 400.0

        s1 = "We gather here this morning with grateful hearts to reflect on patience and steadfast kindness."
        s2 = "The speaker opened the old leather notebook and read each carefully written line aloud."
        s3 = "Everyone in the front row leaned forward while the morning light crossed the wooden floor."
        s4 = "Then the entire choir stood together in harmony and sang the opening verse softly."
        s5 = "A calm quiet filled the hall while the last chord faded into the rafters."
        s6 = "The teacher spoke clearly about mercy, perseverance, and keeping promises to our neighbors."
        s7 = "Afterward we shared warm bread around the long tables in the courtyard outside."
        s_joy = (
            "Joy arrives unexpectedly whenever people choose generosity over fear and listen "
            "closely to one another across long seasons of doubt and waiting together."
        )

        # Turn 1: finalize S1..S5 via interims, then confirm cumulative checkpoint S1..S5.
        ev = engine._segment_streaming_event(
            " ".join([s1, s2, s3, s4, s5]) + " Trailing partial words",
            is_final=False,
            mono_now=t0,
        )
        self.assertEqual([e.text for e in ev if e.is_final], [s1, s2, s3, s4, s5])
        ev = engine._segment_streaming_event(
            " ".join([s1, s2, s3, s4, s5]),
            is_final=True,
            mono_now=t0 + 1.0,
        )
        self.assertEqual(ev, [])

        # Turn 2: interims advance ahead through S6, S7, and S_joy (~119+ tokens).
        ev = engine._segment_streaming_event(
            " ".join([s6, s7, s_joy]) + " Still speaking more words",
            is_final=False,
            mono_now=t0 + 2.0,
        )
        self.assertEqual([e.text for e in ev if e.is_final], [s6, s7, s_joy])
        sess_count_before = len(engine._session_finalized_tokens)
        self.assertGreater(sess_count_before, 110)

        # Delayed cumulative inputTranscription checkpoint sends only S1..S7 (~92 tokens < n_sess)
        # well past the 5s guard window. Must emit nothing and not bloat session tokens.
        lagging_s1_s7 = " ".join([s1, s2, s3, s4, s5, s6, s7])
        self.assertLess(len(lagging_s1_s7.split()), sess_count_before)
        ev = engine._segment_streaming_event(
            lagging_s1_s7,
            is_final=True,
            mono_now=t0 + 2.0 + gap,
        )
        self.assertEqual(ev, [])
        self.assertEqual(len(engine._session_finalized_tokens), sess_count_before)

        # Even a much earlier checkpoint (< 70% of n_sess) must emit nothing.
        ev = engine._segment_streaming_event(
            " ".join([s1, s2, s3, s4, s5]),
            is_final=True,
            mono_now=t0 + 3.0 + 2 * gap,
        )
        self.assertEqual(ev, [])
        self.assertEqual(len(engine._session_finalized_tokens), sess_count_before)

    def test_skipped_middle_interim_sentences_emits_only_new(self):
        engine = GeminiLiveEngine(AppConfig())
        gap = DISCONNECT_DEDUP_WINDOW_SEC + 6.0
        t0 = 500.0

        s_joy = "Joyfulness grows quietly when neighbors help each other carry heavy burdens."
        s_kit = "Every kitchen window glowed warmly as evening settled over the quiet street."
        s_acq = "Acquiring wisdom requires steady curiosity and honest conversation every single week."
        s_val = "Valleys eventually bloom again once spring rain returns to the dry hillside."

        # Turn 1: establish prior turn session history with S1..S5.
        ev = engine._segment_streaming_event(
            " ".join([self.S1, self.S2, self.S3, self.S4, self.S5])
            + " Plus more trailing words here",
            is_final=False,
            mono_now=t0,
        )
        self.assertEqual(
            [e.text for e in ev if e.is_final],
            [self.S1, self.S2, self.S3, self.S4, self.S5],
        )
        self.assertEqual(
            engine._segment_streaming_event(
                " ".join([self.S1, self.S2, self.S3, self.S4, self.S5]),
                is_final=True,
                mono_now=t0 + 1.0,
            ),
            [],
        )

        # Turn 2: interims finalize S6, S7, S_joy, S_kit, and S_acq.
        ev = engine._segment_streaming_event(
            " ".join([self.S6, self.S7, s_joy, s_kit, s_acq])
            + " Plus more trailing words here",
            is_final=False,
            mono_now=t0 + 2.0,
        )
        self.assertEqual(
            [e.text for e in ev if e.is_final],
            [self.S6, self.S7, s_joy, s_kit, s_acq],
        )
        sent_count_before = len(engine._session_finalized_sentences)

        # Cumulative inputTranscription omits [S_joy, S_kit] from the middle and sends
        # S1..S7 + S_acq + S_val. Must strip S1..S7, filter skipped-after S_acq, and emit ONLY [S_val].
        ev = engine._segment_streaming_event(
            " ".join(
                [
                    self.S1,
                    self.S2,
                    self.S3,
                    self.S4,
                    self.S5,
                    self.S6,
                    self.S7,
                    s_acq,
                    s_val,
                ]
            ),
            is_final=True,
            mono_now=t0 + 2.0 + gap,
        )
        finals = [e.text for e in ev if e.is_final]
        self.assertEqual(finals, [s_val])
        self.assertEqual(len(engine._session_finalized_sentences), sent_count_before + 1)
        self.assertEqual(engine._session_finalized_sentences[-1], s_val)

    async def test_drain_and_close_strips_session_cumulative_final_on_rotation(self):
        engine = GeminiLiveEngine(AppConfig())
        t0 = 600.0

        # Multi-turn session: S1..S5 finalized in Turn 1, S6 finalized in Turn 2.
        ev = engine._segment_streaming_event(
            " ".join([self.S1, self.S2, self.S3, self.S4, self.S5])
            + " Plus more trailing words here",
            is_final=False,
            mono_now=t0,
        )
        self.assertEqual(
            [e.text for e in ev if e.is_final],
            [self.S1, self.S2, self.S3, self.S4, self.S5],
        )
        self.assertEqual(
            engine._segment_streaming_event(
                " ".join([self.S1, self.S2, self.S3, self.S4, self.S5]),
                is_final=True,
                mono_now=t0 + 1.0,
            ),
            [],
        )
        ev = engine._segment_streaming_event(
            self.S6 + " Plus more trailing words here",
            is_final=False,
            mono_now=t0 + 2.0,
        )
        self.assertEqual([e.text for e in ev if e.is_final], [self.S6])
        self.assertTrue(engine._session_has_prior_turn)

        # Snapshot pre-rotation state and reset session state (simulating start_streaming rotation).
        turn_snapshot = _TurnStateSnapshot(
            finalized_turn_prefix=engine._finalized_turn_prefix,
            latest_interim_text=engine._latest_interim_text,
            turn_spaced_pairs=set(engine._turn_spaced_pairs),
            session_finalized_tokens=list(engine._session_finalized_tokens),
            session_finalized_sentence_tokens=[
                list(st) for st in engine._session_finalized_sentence_tokens
            ],
            session_has_prior_turn=bool(engine._session_has_prior_turn),
        )
        engine._reset_turn_state()
        engine._reset_session_prefix_state()

        cumulative_with_s7 = " ".join(
            [
                self.S1_REVISED,
                self.S2,
                self.S3,
                self.S4,
                self.S5,
                self.S6,
                self.S7,
            ]
        )
        msg_cumulative = aiohttp.WSMessage(
            type=aiohttp.WSMsgType.TEXT,
            data=json.dumps(
                {
                    "serverContent": {
                        "inputTranscription": {"text": cumulative_with_s7},
                    }
                }
            ),
            extra=None,
        )
        msg_cumulative_repeat = aiohttp.WSMessage(
            type=aiohttp.WSMsgType.TEXT,
            data=json.dumps(
                {
                    "serverContent": {
                        "inputTranscription": {"text": cumulative_with_s7},
                        "turnComplete": True,
                    }
                }
            ),
            extra=None,
        )

        old_ws = MagicMock()
        old_ws.closed = False
        old_ws.send_str = AsyncMock()
        old_ws.close = AsyncMock()
        queued = [msg_cumulative, msg_cumulative_repeat]

        async def recv_side_effect(timeout=1.0):
            if queued:
                return queued.pop(0)
            old_ws.closed = True
            raise asyncio.TimeoutError()

        old_ws.receive = AsyncMock(side_effect=recv_side_effect)
        old_session = MagicMock()
        old_session.close = AsyncMock()

        emitted: list[str] = []

        async def on_tx(seg_ev):
            if seg_ev.is_final:
                emitted.append(seg_ev.text)

        await engine._drain_and_close(
            old_session,
            old_ws,
            on_transcript=on_tx,
            drain_turn_prefix=turn_snapshot.finalized_turn_prefix,
            send_stream_end=True,
            drain_interim_text=turn_snapshot.latest_interim_text,
            drain_spaced_pairs=turn_snapshot.turn_spaced_pairs,
            drain_session_tokens=turn_snapshot.session_finalized_tokens,
            drain_session_sentence_tokens=turn_snapshot.session_finalized_sentence_tokens,
            drain_session_has_prior_turn=turn_snapshot.session_has_prior_turn,
        )

        old_ws.send_str.assert_awaited_once_with(
            json.dumps({"realtimeInput": {"audioStreamEnd": True}})
        )
        self.assertEqual(emitted, [self.S7])
        self.assertEqual(engine._last_final_turn_prefix, self.S7)
        self.assertNotIn("God itself", engine._last_final_turn_prefix)
        self.assertNotIn("Godself", engine._last_final_turn_prefix)

        # A cumulative inputTranscription with nothing new beyond the snapshot emits [].
        cumulative_only_prior = " ".join(
            [self.S1_REVISED, self.S2, self.S3, self.S4, self.S5, self.S6]
        )
        msg_nothing_new = aiohttp.WSMessage(
            type=aiohttp.WSMsgType.TEXT,
            data=json.dumps(
                {
                    "serverContent": {
                        "inputTranscription": {"text": cumulative_only_prior},
                        "turnComplete": True,
                    }
                }
            ),
            extra=None,
        )
        old_ws2 = MagicMock()
        old_ws2.closed = False
        old_ws2.send_str = AsyncMock()
        old_ws2.close = AsyncMock()
        sent2 = False

        async def recv2(timeout=1.0):
            nonlocal sent2
            if not sent2:
                sent2 = True
                return msg_nothing_new
            old_ws2.closed = True
            raise asyncio.TimeoutError()

        old_ws2.receive = AsyncMock(side_effect=recv2)
        emitted2: list[str] = []

        async def on_tx2(seg_ev):
            if seg_ev.is_final:
                emitted2.append(seg_ev.text)

        await engine._drain_and_close(
            old_session,
            old_ws2,
            on_transcript=on_tx2,
            drain_turn_prefix=turn_snapshot.finalized_turn_prefix,
            send_stream_end=True,
            drain_interim_text=turn_snapshot.latest_interim_text,
            drain_spaced_pairs=turn_snapshot.turn_spaced_pairs,
            drain_session_tokens=turn_snapshot.session_finalized_tokens,
            drain_session_sentence_tokens=turn_snapshot.session_finalized_sentence_tokens,
            drain_session_has_prior_turn=turn_snapshot.session_has_prior_turn,
        )
        self.assertEqual(emitted2, [])

    def test_sliding_window_session_prefix_emits_only_new(self):
        engine = GeminiLiveEngine(AppConfig())
        gap = DISCONNECT_DEDUP_WINDOW_SEC + 6.0
        t0 = 700.0
        s9 = "Grace transforms how we love and serve one another every single day."

        # Turn 1: finalize S1..S4 via interims, then confirm cumulative checkpoint.
        ev = engine._segment_streaming_event(
            " ".join([self.S1, self.S2, self.S3, self.S4])
            + " Plus more trailing words here",
            is_final=False,
            mono_now=t0,
        )
        self.assertEqual(
            [e.text for e in ev if e.is_final],
            [self.S1, self.S2, self.S3, self.S4],
        )
        self.assertEqual(
            engine._segment_streaming_event(
                " ".join([self.S1, self.S2, self.S3, self.S4]),
                is_final=True,
                mono_now=t0 + 1.0,
            ),
            [],
        )

        # Turn 2: finalize S5..S8 via interims.
        ev = engine._segment_streaming_event(
            " ".join([self.S5, self.S6, self.S7, self.S8])
            + " Plus more trailing words here",
            is_final=False,
            mono_now=t0 + 2.0,
        )
        self.assertEqual(
            [e.text for e in ev if e.is_final],
            [self.S5, self.S6, self.S7, self.S8],
        )
        self.assertTrue(engine._session_has_prior_turn)

        # Sliding-window inputTranscription drops S1..S3 and starts at S4..S8 + S9.
        ev = engine._segment_streaming_event(
            " ".join([self.S4, self.S5, self.S6, self.S7, self.S8, s9]),
            is_final=True,
            mono_now=t0 + 2.0 + gap,
        )
        finals = [e.text for e in ev if e.is_final]
        self.assertEqual(finals, [s9])

    def test_sliding_window_does_not_swallow_short_mid_session_repeat(self):
        engine = GeminiLiveEngine(AppConfig())
        gap = DISCONNECT_DEDUP_WINDOW_SEC + 6.0
        t0 = 800.0

        # Finalize S1..S3, then "Amen.", then S4..S5 across turns.
        engine._segment_streaming_event(
            " ".join([self.S1, self.S2, self.S3, "Amen."])
            + " Plus more trailing words here",
            is_final=False,
            mono_now=t0,
        )
        engine._segment_streaming_event(
            " ".join([self.S1, self.S2, self.S3, "Amen."]),
            is_final=True,
            mono_now=t0 + 1.0,
        )
        engine._segment_streaming_event(
            " ".join([self.S4, self.S5]),
            is_final=True,
            mono_now=t0 + 2.0,
        )

        # A fresh short repeat "Amen." outside the dedup window must NOT be swallowed.
        ev = engine._segment_streaming_event(
            "Amen.",
            is_final=True,
            mono_now=t0 + 2.0 + gap,
        )
        self.assertEqual([e.text for e in ev if e.is_final], ["Amen."])


class TestHallucinatedCodeMathCotFilter(unittest.TestCase):
    """Regression: filter LLM code, LaTeX math, and CoT reasoning hallucinations."""

    def test_catches_code_math_and_cot_hallucinations(self):
        self.assertTrue(is_hallucinated_or_leaked_text("```Python\n import sys"))
        self.assertTrue(is_hallucinated_or_leaked_text("```Cpp\nios_base::sync_with_stdio(false);"))
        self.assertTrue(is_hallucinated_or_leaked_text("* *Step 1: Initial Check:* $n=1$"))
        self.assertTrue(is_hallucinated_or_leaked_text("**Step 2: Consider $n^2$"))
        self.assertTrue(is_hallucinated_or_leaked_text("1. **Understand the Goal:** Find all pairs."))
        self.assertTrue(is_hallucinated_or_leaked_text("cin.tie(nullptr);"))
        self.assertTrue(is_hallucinated_or_leaked_text("def solve():"))
        self.assertTrue(
            is_hallucinated_or_leaked_text(
                "Okay, let's break down the thought process for solving this problem."
            )
        )
        self.assertTrue(
            is_hallucinated_or_leaked_text(
                "The problem asks for the number of ways to partition the array."
            )
        )

    def test_allows_normal_sermon_speech_with_numbers_and_currency(self):
        self.assertFalse(
            is_hallucinated_or_leaked_text(
                "In Matthew 13:44, Jesus gave $500 worth of mercy."
            )
        )
        self.assertFalse(
            is_hallucinated_or_leaked_text(
                "1. First, remember he gave $5 and $10 to those in need."
            )
        )
        self.assertFalse(
            is_hallucinated_or_leaked_text(
                "Step 1: Open your Bibles to Psalm 23 and read verse 1."
            )
        )


if __name__ == "__main__":
    unittest.main()
