"""Dedicated M2 unit and integration tests for WebOverlayServer & security hardening."""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from obs_captioner.bible_engine import ScriptureLookupResult
from obs_captioner.config import AppConfig
from obs_captioner.engines.base import TranscriptEvent
from obs_captioner.history import TranscriptHistory
from obs_captioner.obs.caption_sink import CaptionSink
from obs_captioner.security import (
    extract_bearer_token,
    is_loopback_request,
    require_api_auth,
)
from obs_captioner.translator import SubtitleTranslator
from obs_captioner.web.server import WebOverlayServer


class _FakeWs:
    def __init__(self, block_send: bool = False, fail_send: bool = False):
        self.sent: list[str] = []
        self.closed = False
        self.block_send = block_send
        self.fail_send = fail_send
        self.send_gate = asyncio.Event()

    async def send_str(self, msg: str):
        if self.fail_send:
            raise ConnectionResetError("socket closed")
        if self.block_send:
            await self.send_gate.wait()
        self.sent.append(msg)

    async def close(self, *args, **kwargs):
        self.closed = True


class _FakeReq:
    def __init__(
        self,
        remote: str | None = "127.0.0.1",
        host: str = "127.0.0.1:8765",
        headers: dict | None = None,
        query: dict | None = None,
    ):
        self.remote = remote
        self.host = host
        self.headers = headers or {}
        self.query = query or {}


class TestM1ToM2TranslatorOwnership(unittest.IsolatedAsyncioTestCase):
    async def test_shared_translator_injection_and_close_semantics(self):
        cfg = AppConfig()
        cfg.translation.enable_disk_cache = False
        shared = SubtitleTranslator(cfg.translation)

        srv_shared = WebOverlayServer(cfg, translator=shared)
        self.assertIs(srv_shared.translator, shared)
        self.assertFalse(srv_shared._owns_translator)
        await srv_shared.stop()
        self.assertFalse(shared._closed)
        shared.close()

        srv_owned = WebOverlayServer(cfg)
        self.assertTrue(srv_owned._owns_translator)
        self.assertFalse(srv_owned.translator._closed)
        await srv_owned.stop()
        self.assertTrue(srv_owned.translator._closed)

    async def test_translate_with_status_compat_helper(self):
        cfg = AppConfig()
        cfg.translation.enable_disk_cache = False
        server = WebOverlayServer(cfg)
        try:
            with patch.object(
                server.translator,
                "_fetch_translation",
                new=AsyncMock(return_value="OK"),
            ):
                txt, did_tr = await server._translate_with_status("OK", target_lang="es")
                self.assertEqual((txt, did_tr), ("OK", True))

            with patch.object(
                server.translator,
                "_fetch_translation",
                new=AsyncMock(return_value=None),
            ):
                txt2, did_tr2 = await server._translate_with_status("Grace", target_lang="es")
                self.assertEqual((txt2, did_tr2), ("Grace", False))

            async def legacy_fake(text, target_lang="es"):
                return f"[{target_lang}]{text}"

            server.translator.translate_to_language = legacy_fake
            txt3, did_tr3 = await server._translate_with_status(
                "Amen", target_lang="fr", source_lang="en", provider_override="google_free"
            )
            self.assertEqual((txt3, did_tr3), ("[fr]Amen", True))
        finally:
            await server.stop()


class TestDisplayMetaAndDashboardCacheControl(unittest.IsolatedAsyncioTestCase):
    async def test_display_html_embeds_asset_version_meta_and_hashes_wake_lock(self):
        server = WebOverlayServer(AppConfig())
        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            expected_ver = server._get_display_asset_version()
            self.assertRegex(expected_ver, r"^[0-9a-f]{12}$")

            resp = await client.get("/display")
            self.assertEqual(resp.status, 200)
            self.assertEqual(
                resp.headers.get("Cache-Control"),
                "no-cache, no-store, must-revalidate",
            )
            html = await resp.text()
            match = re.search(
                r'<meta\s+name="voxstream-asset-version"\s+content="([^"]*)"',
                html,
            )
            self.assertIsNotNone(match)
            self.assertEqual(match.group(1), expected_ver)

            real_read_bytes = Path.read_bytes

            def patched_read_bytes(path_self):
                data = real_read_bytes(path_self)
                if path_self.name == "wake-lock.js":
                    return data + b"\n// wake-lock probe\n"
                return data

            with patch.object(Path, "read_bytes", patched_read_bytes):
                server._display_asset_version_cache = None
                after_ver = server._get_display_asset_version()
            self.assertNotEqual(expected_ver, after_ver)
        finally:
            await client.close()
            await server.stop()

    async def test_dashboard_cache_control_headers(self):
        server = WebOverlayServer(AppConfig())
        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            for path in ("/dashboard", "/dock", "/control"):
                resp = await client.get(path)
                self.assertEqual(resp.status, 200, path)
                self.assertEqual(
                    resp.headers.get("Cache-Control"),
                    "no-cache, no-store, must-revalidate",
                    path,
                )
        finally:
            await client.close()
            await server.stop()


class TestR12bStatusAndProxyClientIp(unittest.IsolatedAsyncioTestCase):
    async def test_ws_snapshot_includes_status_and_pushes_delta_to_display_only(self):
        running_state = {"is_running": False, "engine": "vosk"}
        cfg = AppConfig()
        server = WebOverlayServer(
            cfg,
            get_app_status=lambda: {
                "is_running": running_state["is_running"],
                "engine": running_state["engine"],
                "engine_name": "Vosk",
                "model_detail": "small",
                "is_switching_engine": False,
                "engine_switch_status": "",
            },
        )
        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            ws_display = await client.ws_connect("/ws?lang=en&role=display")
            ws_caption = await client.ws_connect("/ws?lang=en&role=caption")
            try:
                snap_disp = json.loads((await ws_display.receive(timeout=3.0)).data)
                snap_cap = json.loads((await ws_caption.receive(timeout=3.0)).data)

                self.assertEqual(snap_disp["type"], "snapshot")
                self.assertIn("status", snap_disp)
                status_obj = snap_disp["status"]
                expected_keys = {
                    "engine",
                    "engine_name",
                    "model_detail",
                    "is_running",
                    "is_switching_engine",
                    "engine_switch_status",
                    "instance_id",
                    "display_asset_version",
                    "display_url",
                }
                self.assertTrue(expected_keys.issubset(status_obj.keys()))
                self.assertFalse(status_obj["is_running"])
                self.assertIn("status", snap_cap)

                # Identical status emits no redundant status frame
                await server.broadcast_display_status_if_changed(force_refresh=True)
                with self.assertRaises(asyncio.TimeoutError):
                    await ws_display.receive(timeout=0.1)

                # Mutating running state emits status frame ONLY to role == "display"
                running_state["is_running"] = True
                await server.broadcast_display_status_if_changed(force_refresh=True)

                status_frame = json.loads((await ws_display.receive(timeout=2.0)).data)
                self.assertEqual(status_frame["type"], "status")
                self.assertTrue(status_frame["is_running"])
                self.assertEqual(status_frame["engine"], "vosk")

                with self.assertRaises(asyncio.TimeoutError):
                    await ws_caption.receive(timeout=0.15)
            finally:
                await ws_display.close()
                await ws_caption.close()
        finally:
            await client.close()
            await server.stop()

    def test_client_ip_rightmost_xff_prevents_spoofing_and_caddy_nat(self):
        cfg = AppConfig()
        cfg.caddy.enabled = True
        server = WebOverlayServer(cfg)

        req_multi = _FakeReq(
            remote="127.0.0.1",
            headers={"X-Forwarded-For": "1.2.3.4, 192.168.1.44"},
        )
        self.assertEqual(server._client_ip(req_multi), "192.168.1.44")

        req_trailing = _FakeReq(
            remote="127.0.0.1",
            headers={"X-Forwarded-For": "1.2.3.4, 192.168.1.44, "},
        )
        self.assertEqual(server._client_ip(req_trailing), "192.168.1.44")

        req_lan = _FakeReq(
            remote="192.168.1.99",
            headers={"X-Forwarded-For": "1.2.3.4"},
        )
        self.assertEqual(server._client_ip(req_lan), "192.168.1.99")

    async def test_status_offloaded_off_event_loop_and_cache_bounded(self):
        server = WebOverlayServer(AppConfig())
        loop_tid = threading.get_ident()
        probe_tids: list[int] = []

        def tracked_ip():
            probe_tids.append(threading.get_ident())
            return "127.0.0.1"

        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            with patch("obs_captioner.hardware.get_local_ip", side_effect=tracked_ip):
                resp = await client.get("/api/status")
                self.assertEqual(resp.status, 200)
                self.assertTrue(probe_tids)
                self.assertNotEqual(probe_tids[0], loop_tid)

            # Bounded cache cap at 64 hosts
            for idx in range(140):
                req = _FakeReq(host=f"host-{idx}:8765")
                await server._get_status_payload_async(req)
            self.assertLessEqual(len(server._status_cache), 64)
            server._status_cache.clear()
            self.assertEqual(len(server._status_cache), 0)
        finally:
            await client.close()
            await server.stop()


class TestR13ScriptureAndPanicQueues(unittest.IsolatedAsyncioTestCase):
    async def test_broadcast_and_dismiss_scripture_route_through_caption_queues(self):
        cfg = AppConfig()
        cfg.bible.show_on_stream_overlay = False
        cfg.bible.show_on_stage_display = True
        server = WebOverlayServer(cfg)

        slow_bible = _FakeWs(block_send=True)
        fast_display = _FakeWs()
        fast_caption = _FakeWs()
        dead_display = _FakeWs(fail_send=True)

        for ws, role in (
            (slow_bible, "bible"),
            (fast_display, "display"),
            (fast_caption, "caption"),
            (dead_display, "display"),
        ):
            server.caption_sockets[ws] = "en"
            server.socket_roles[ws] = role
            server._ensure_caption_queue(ws)

        verse = ScriptureLookupResult(
            citation="John 3:16",
            book="John",
            chapter=3,
            verse_start=16,
            verse_end=16,
            text="For God so loved the world...",
            version="bsb",
            version_name="Berean Standard Bible",
        )

        t0 = time.monotonic()
        await server.broadcast_scripture(verse, duration_seconds=12.0)
        self.assertLess(time.monotonic() - t0, 0.1)

        await asyncio.sleep(0.03)
        self.assertEqual(len(fast_display.sent), 1)
        self.assertEqual(json.loads(fast_display.sent[0])["type"], "scripture_verse")
        self.assertEqual(len(fast_caption.sent), 0)
        self.assertNotIn(dead_display, server.caption_sockets)
        self.assertNotIn(dead_display, server.caption_queues)
        self.assertNotIn(dead_display, server.caption_tasks)
        self.assertTrue(dead_display.closed)

        # Release slow bible socket and verify delivery
        slow_bible.send_gate.set()
        await asyncio.sleep(0.03)
        self.assertEqual(len(slow_bible.sent), 1)
        self.assertEqual(json.loads(slow_bible.sent[0])["citation"], "John 3:16")

        await server.dismiss_scripture()
        await asyncio.sleep(0.03)
        self.assertEqual(json.loads(fast_display.sent[-1])["type"], "scripture_dismiss")
        self.assertEqual(json.loads(fast_caption.sent[-1])["type"], "scripture_dismiss")

        # broadcast_control config_updated to role == "bible" also uses queue
        await server.broadcast_control({"type": "config_updated", "config": {}})
        await asyncio.sleep(0.02)
        self.assertEqual(json.loads(slow_bible.sent[-1])["type"], "config_updated")

        await server.stop()

    async def test_control_panic_routes_through_caption_queues_drains_interims_and_cancels_translations(self):
        cfg = AppConfig()
        cfg.translation.enable_disk_cache = False
        server = WebOverlayServer(cfg)

        slow_ws = _FakeWs(block_send=True)
        fast_es_ws = _FakeWs()
        dead_ws = _FakeWs(fail_send=True)
        server.caption_sockets[slow_ws] = "en"
        server.socket_roles[slow_ws] = "display"
        server.caption_sockets[fast_es_ws] = "es"
        server.socket_roles[fast_es_ws] = "display"
        server.caption_sockets[dead_ws] = "en"
        server.socket_roles[dead_ws] = "display"
        q_slow = server._ensure_caption_queue(slow_ws)
        server._ensure_caption_queue(fast_es_ws)
        server._ensure_caption_queue(dead_ws)

        # Block slow_ws on first final, then queue interims
        await server.broadcast_caption({"text": "Opening", "is_final": True})
        await asyncio.sleep(0.01)
        for i in range(5):
            await server.broadcast_caption({"text": f"Interim {i}", "is_final": False})
        self.assertEqual(q_slow.qsize(), 5)

        # Start slow in-flight translation on es
        started = asyncio.Event()
        release = asyncio.Event()

        async def slow_tr(text, target_lang="es"):
            started.set()
            await release.wait()
            return f"[{target_lang}] {text}"

        server.translator.translate_to_language = slow_tr
        await server.broadcast_caption({"text": "Bad phrase", "is_final": True})
        await started.wait()

        t0 = time.monotonic()
        resp = await server._handle_control_panic(_FakeReq(remote="127.0.0.1"))
        self.assertEqual(resp.status, 200)
        self.assertLess(time.monotonic() - t0, 0.1)

        # All 5 interims were drained, leaving only queued finals ("Bad phrase" + panic)
        self.assertEqual(q_slow.qsize(), 2)
        self.assertTrue(all(item[0] is True for item in list(q_slow._queue)))
        slow_ws.send_gate.set()
        release.set()
        await asyncio.sleep(0.04)

        self.assertTrue(json.loads(slow_ws.sent[-1]).get("panic"))
        self.assertTrue(json.loads(fast_es_ws.sent[-1]).get("panic"))
        self.assertFalse(any("Bad phrase" in m for m in fast_es_ws.sent))
        self.assertNotIn(dead_ws, server.caption_sockets)
        self.assertTrue(dead_ws.closed)

        await server.stop()


class TestR14bNonEnSnapshotHistoryAndChains(unittest.IsolatedAsyncioTestCase):
    async def test_non_english_ws_sends_single_translated_snapshot_and_empty_snapshot(self):
        cfg = AppConfig()
        cfg.translation.enable_disk_cache = False
        server = WebOverlayServer(cfg)
        server._recent_finals = [
            {"text": "Hello church", "is_final": True, "seq": 5, "utterance_id": 2},
        ]

        async def fake_tr(text, target_lang="es"):
            await asyncio.sleep(0.01)
            return f"Hola iglesia"

        server.translator.translate_to_language = fake_tr

        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            ws_es = await client.ws_connect("/ws?lang=es&role=display")
            try:
                msg = json.loads((await ws_es.receive(timeout=3.0)).data)
                self.assertEqual(msg["type"], "snapshot")
                self.assertIs(msg["translated"], True)
                self.assertEqual(msg["lines"][0]["text"], "Hola iglesia")
                self.assertEqual(msg["lines"][0]["original_text"], "Hello church")
                self.assertIs(msg["lines"][0]["translated"], True)
                self.assertIn("status", msg)

                with self.assertRaises(asyncio.TimeoutError):
                    await ws_es.receive(timeout=0.15)
            finally:
                await ws_es.close()

            # Empty history still sends 1 snapshot frame
            server._recent_finals = []
            ws_empty = await client.ws_connect("/ws?lang=es&role=display")
            try:
                msg_empty = json.loads((await ws_empty.receive(timeout=3.0)).data)
                self.assertEqual(msg_empty["type"], "snapshot")
                self.assertEqual(msg_empty["lines"], [])
                self.assertIs(msg_empty["translated"], False)
                self.assertIn("status", msg_empty)
            finally:
                await ws_empty.close()
        finally:
            await client.close()
            await server.stop()

    async def test_non_english_ws_snapshot_untranslated_fallback_sets_translated_false(self):
        cfg = AppConfig()
        cfg.translation.enable_disk_cache = False
        server = WebOverlayServer(cfg)
        server._recent_finals = [
            {"text": "Hello church", "is_final": True, "utterance_id": 1},
        ]

        async def fail_tr(text, target_lang="es"):
            raise RuntimeError("offline")

        server.translator.translate_to_language = fail_tr

        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            ws = await client.ws_connect("/ws?lang=es&role=display")
            try:
                msg = json.loads((await ws.receive(timeout=3.0)).data)
                self.assertEqual(msg["type"], "snapshot")
                self.assertIs(msg["translated"], False)
                self.assertEqual(msg["lines"][0]["text"], "Hello church")
                self.assertIs(msg["lines"][0]["translated"], False)
                self.assertNotIn("original_text", msg["lines"][0])
            finally:
                await ws.close()
        finally:
            await client.close()
            await server.stop()

    async def test_api_history_since_id_vs_since_ts_and_reuses_translated_text(self):
        cfg = AppConfig()
        cfg.translation.enabled = True
        cfg.translation.target_language = "es"
        cfg.translation.enable_disk_cache = False
        hist = TranscriptHistory()
        base_ts = 1_750_000_000.0
        for i in range(1, 6):
            tt = "Texto guardado" if i == 4 else None
            hist.add_entry(f"Sentence {i}", start_time=base_ts + i * 10, end_time=base_ts + i * 10 + 2, translated_text=tt)

        server = WebOverlayServer(cfg, history=hist)
        tr_calls: list[str] = []

        async def fake_tr(text, target_lang="es"):
            tr_calls.append(text)
            if "5" in text:
                return "Oración 5"
            return text  # failure/no-op for anything else

        server.translator.translate_to_language = fake_tr

        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            r_id = await client.get("/api/history?since_id=3&limit=300")
            self.assertEqual(r_id.status, 200)
            ids = [e["id"] for e in (await r_id.json())["history"]]
            self.assertEqual(ids, [5, 4])

            r_legacy = await client.get("/api/history?since=3&limit=300")
            self.assertEqual([e["id"] for e in (await r_legacy.json())["history"]], [5, 4])

            r_ts = await client.get(f"/api/history?since_ts={base_ts + 35}")
            self.assertEqual([e["id"] for e in (await r_ts.json())["history"]], [5, 4])

            r_es = await client.get("/api/history?since_id=3&lang=es")
            items = (await r_es.json())["history"]
            self.assertEqual(items[0]["text"], "Oración 5")
            self.assertIs(items[0]["translated"], True)
            self.assertEqual(items[0]["original_text"], "Sentence 5")
            self.assertEqual(items[1]["text"], "Texto guardado")
            self.assertIs(items[1]["translated"], True)
            self.assertEqual(tr_calls, ["Sentence 5"])
        finally:
            await client.close()
            await server.stop()

    async def test_broadcast_caption_per_lang_chain_sharding_and_fallback_flag(self):
        cfg = AppConfig()
        cfg.translation.enable_disk_cache = False
        server = WebOverlayServer(cfg)

        ws_es = _FakeWs()
        ws_fr = _FakeWs()
        server.caption_sockets[ws_es] = "es"
        server.caption_sockets[ws_fr] = "fr"
        server._ensure_caption_queue(ws_es)
        server._ensure_caption_queue(ws_fr)

        es_gate = asyncio.Event()
        delivery_order: list[str] = []

        async def sharded_tr(text, target_lang="es"):
            if target_lang == "es":
                await es_gate.wait()
                delivery_order.append("es")
                return text  # simulate fallback failure on es
            delivery_order.append("fr")
            return f"[fr]{text}"

        server.translator.translate_to_language = sharded_tr

        # Interim keeps original_text
        await server.broadcast_caption({"text": "Hello world", "is_final": False})
        await asyncio.sleep(0.02)
        interim_es = json.loads(ws_es.sent[0])
        self.assertEqual(interim_es["original_text"], "Hello world")

        await server.broadcast_caption({"text": "Grace and peace", "is_final": True})
        await asyncio.sleep(0.04)

        # Fast French delivered before slow Spanish completed
        self.assertEqual(delivery_order, ["fr"])
        fr_final = json.loads(ws_fr.sent[-1])
        self.assertIs(fr_final["translated"], True)
        self.assertEqual(fr_final["original_text"], "Grace and peace")
        self.assertEqual(fr_final["text"], "[fr]Grace and peace")

        es_gate.set()
        chains = list(server._caption_translate_chains.values())
        if chains:
            await asyncio.gather(*chains)
        await asyncio.sleep(0.02)

        es_final = json.loads(ws_es.sent[-1])
        self.assertIs(es_final["translated"], False)
        self.assertNotIn("original_text", es_final)
        self.assertEqual(es_final["text"], "Grace and peace")

        await server.stop()


class TestR15aSecurityAndLanBoundaries(unittest.IsolatedAsyncioTestCase):
    def test_is_loopback_request_proxy_hardening_and_mock_compat(self):
        self.assertTrue(is_loopback_request(_FakeReq(remote="127.0.0.1")))
        self.assertTrue(is_loopback_request(_FakeReq(remote="::1")))
        self.assertTrue(is_loopback_request(_FakeReq(remote="::ffff:127.0.0.1")))
        self.assertTrue(
            is_loopback_request(
                _FakeReq(
                    remote="127.0.0.1",
                    headers={"X-Forwarded-For": "127.0.0.1", "X-Forwarded-Host": "localhost:8765"},
                )
            )
        )
        self.assertTrue(is_loopback_request(SimpleNamespace(remote="127.0.0.1")))
        self.assertTrue(is_loopback_request(MagicMock()))

        self.assertFalse(is_loopback_request(_FakeReq(remote=None)))
        self.assertFalse(is_loopback_request(_FakeReq(remote="192.168.1.50")))
        self.assertFalse(
            is_loopback_request(
                _FakeReq(remote="127.0.0.1", headers={"X-Forwarded-For": "127.0.0.1, 192.168.1.50"})
            )
        )
        self.assertFalse(
            is_loopback_request(
                _FakeReq(remote="127.0.0.1", headers={"X-Real-IP": "192.168.1.50"})
            )
        )
        self.assertFalse(
            is_loopback_request(
                _FakeReq(remote="127.0.0.1", headers={"CF-Connecting-IP": "1.2.3.4"})
            )
        )
        self.assertFalse(
            is_loopback_request(
                _FakeReq(remote="127.0.0.1", headers={"Forwarded": "for=192.168.1.50;proto=https"})
            )
        )
        self.assertFalse(
            is_loopback_request(
                _FakeReq(remote="127.0.0.1", headers={"X-Forwarded-Host": "evil.example"})
            )
        )

    async def test_unset_api_key_restricts_admin_routes_to_loopback(self):
        for caddy_enabled in (False, True):
            cfg = AppConfig()
            cfg.api.api_key = ""
            cfg.caddy.enabled = caddy_enabled
            cfg.gemini_live.api_key = "gem-secret-123"
            server = WebOverlayServer(cfg)
            client = TestClient(TestServer(server.app))
            await client.start_server()
            try:
                xff_headers = {"X-Forwarded-For": "192.168.1.50"}
                for method, path, kw in (
                    ("GET", "/api/system/backup/export?include_secrets=1", {}),
                    ("POST", "/api/system/backup/import", {"json": {"config": {}}}),
                    ("GET", "/api/config?admin=1", {}),
                    ("POST", "/api/config", {"json": {"general": {"church_name": "Evil"}}}),
                    ("POST", "/api/updater/apply", {}),
                    ("POST", "/api/control/shutdown", {}),
                    ("POST", "/api/control/restart", {}),
                    ("POST", "/api/engine/reset_tokens", {}),
                    ("GET", "/api/gemini/models", {}),
                    ("GET", "/api/transcript/chapters?engine=gemini", {}),
                ):
                    r = await client.request(method, path, headers=xff_headers, **kw)
                    self.assertEqual(r.status, 401, f"caddy={caddy_enabled} {method} {path}")

                # Control WS fails handshake from proxied LAN
                with self.assertRaises(aiohttp.WSServerHandshakeError) as ctx:
                    await client.ws_connect("/api/control/ws", headers=xff_headers)
                self.assertEqual(ctx.exception.status, 401)

                # GET /api/config without ?admin=1 returns public config only
                pub_resp = await client.get("/api/config", headers=xff_headers)
                self.assertEqual(pub_resp.status, 200)
                pub_data = await pub_resp.json()
                self.assertNotIn("api", pub_data)
                self.assertNotIn("censor", pub_data)
                self.assertNotIn("gem-secret-123", json.dumps(pub_data))

                # Direct LAN IP without proxy headers also blocked via _check_auth
                self.assertFalse(server._check_auth(_FakeReq(remote="192.168.1.50")))
                # Spoofed XFF from LAN IP also rejected
                self.assertFalse(
                    server._check_auth(
                        _FakeReq(remote="192.168.1.50", headers={"X-Forwarded-For": "127.0.0.1"})
                    )
                )
                # Direct loopback succeeds
                ok_resp = await client.get("/api/config?admin=1")
                self.assertEqual(ok_resp.status, 200)
            finally:
                await client.close()
                await server.stop()

    async def test_cors_tightened_and_cross_origin_mutations_blocked(self):
        server = WebOverlayServer(AppConfig())
        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            evil_headers = {"Origin": "https://evil.example"}

            for method, path in (
                ("GET", "/api/config"),
                ("GET", "/api/system/backup/export"),
                ("OPTIONS", "/api/config"),
            ):
                r = await client.request(method, path, headers=evil_headers)
                self.assertIsNone(r.headers.get("Access-Control-Allow-Origin"), f"{method} {path}")

            for path in ("/api/control/shutdown", "/api/config", "/api/control/panic"):
                r_csrf = await client.post(path, headers=evil_headers, json={})
                self.assertEqual(r_csrf.status, 403, path)

            same_origin = f"http://127.0.0.1:{client.port}"
            r_same = await client.post(
                "/api/config",
                headers={"Origin": same_origin},
                json={"general": {"church_name": "Same Origin Chapel"}},
            )
            self.assertEqual(r_same.status, 200)

            for path in ("/api/status", "/api/public/config", "/api/history", "/static/display.css", "/sw.js"):
                r_pub = await client.get(path, headers=evil_headers)
                self.assertEqual(r_pub.headers.get("Access-Control-Allow-Origin"), "*", path)
        finally:
            await client.close()
            await server.stop()

    async def test_api_key_set_closes_chapters_reset_tokens_models_updater_and_control_ws(self):
        cfg = AppConfig()
        cfg.api.api_key = "secret-admin"
        cfg.summary.gemini_api_key = "gem-key"
        server = WebOverlayServer(cfg)
        server.updater = MagicMock()
        server.updater.check_update = AsyncMock(return_value={"update_available": False})

        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            for method, path in (
                ("GET", "/api/transcript/chapters?engine=gemini"),
                ("GET", "/api/transcript/chapters?engine=ai"),
                ("GET", "/api/transcript/chapters"),
                ("POST", "/api/engine/reset_tokens"),
                ("GET", "/api/gemini/models"),
                ("GET", "/api/updater/status?force=true"),
            ):
                r = await client.request(method, path)
                self.assertEqual(r.status, 401, f"{method} {path}")

            # Heuristic chapters & cached updater status remain accessible
            self.assertEqual((await client.get("/api/transcript/chapters?engine=heuristic")).status, 200)
            self.assertEqual((await client.get("/api/updater/status")).status, 200)

            with self.assertRaises(aiohttp.WSServerHandshakeError) as ctx:
                await client.ws_connect("/api/control/ws")
            self.assertEqual(ctx.exception.status, 401)

            auth_h = {"Authorization": "Bearer secret-admin"}
            self.assertEqual((await client.post("/api/engine/reset_tokens", headers=auth_h)).status, 200)
            self.assertEqual((await client.get("/api/updater/status?force=true", headers=auth_h)).status, 200)

            ws_admin = await client.ws_connect("/api/control/ws?api_key=secret-admin")
            await ws_admin.close()
        finally:
            await client.close()
            await server.stop()

    async def test_api_translate_forces_google_free_when_unauthenticated(self):
        cfg = AppConfig()
        cfg.api.api_key = "secret-admin"
        cfg.translation.provider = "gemini_live"
        cfg.translation.enable_disk_cache = False
        server = WebOverlayServer(cfg)

        calls: list[str | None] = []

        async def spy_translate(text, target_lang="es", source_lang="auto", provider_override=None):
            calls.append(provider_override)
            return f"tr:{text}"

        server.translator.translate_to_language = spy_translate

        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            for prov in ("gemini", "gemini_flash", "gemini_live", ""):
                q = f"?text=hello&target=es" + (f"&provider={prov}" if prov else "")
                r = await client.get(f"/api/translate{q}")
                self.assertEqual(r.status, 200)
            r_post = await client.post("/api/translate", json={"text": "hello", "target": "es", "provider": "gemini_live"})
            self.assertEqual(r_post.status, 200)
            self.assertEqual(calls, ["google_free"] * 5)

            calls.clear()
            r_auth = await client.post(
                "/api/translate",
                headers={"Authorization": "Bearer secret-admin"},
                json={"text": "hello", "target": "es", "provider": "gemini_flash"},
            )
            self.assertEqual(r_auth.status, 200)
            self.assertEqual(calls, ["gemini_flash"])
        finally:
            await client.close()
            await server.stop()

    async def test_masked_config_omits_api_key_and_operator_pin_previews(self):
        cfg = AppConfig()
        cfg.api.api_key = "super-secret-admin-key"
        cfg.api.operator_pin = "123456"
        cfg.gemini_live.api_key = "live-gemini-secret-1234"
        cfg.translation.gemini_api_key = "trans-gemini-secret-5678"
        cfg.bandwidth.api_key = "bw-secret-9999"
        server = WebOverlayServer(cfg)

        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            resp = await client.get("/api/config", headers={"Authorization": "Bearer super-secret-admin-key"})
            self.assertEqual(resp.status, 200)
            data = await resp.json()
            self.assertEqual(data["api"]["api_key"], "•••")
            self.assertEqual(data["api"]["operator_pin"], "•••")
            self.assertNotIn("api_key_preview", data["api"])
            self.assertNotIn("operator_pin_preview", data["api"])
            self.assertIn("api_key_preview", data["gemini_live"])
            self.assertIn("gemini_api_key_preview", data["translation"])
            self.assertIn("api_key_preview", data["bandwidth"])
        finally:
            await client.close()
            await server.stop()

    async def test_display_qr_url_and_host_validation(self):
        server = WebOverlayServer(AppConfig())
        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            for bad in (
                "/api/display/qr?url=https://evil.example/phish",
                "/api/display/qr?url=javascript:alert(1)",
                "/api/display/qr?url=//evil.example",
                "/api/display/qr?url=http://127.0.0.1:9999/display",
                "/api/display/qr?host=evil.example",
                "/api/display/qr?ip=8.8.8.8",
            ):
                r = await client.get(bad)
                self.assertEqual(r.status, 400, bad)

            for good in (
                "/api/display/qr",
                "/api/display/qr?type=operator",
                "/api/display/qr?url=/display?lang=es",
                "/api/display/qr?url=http://127.0.0.1:8765/display",
                "/api/display/qr?host=192.168.1.50",
            ):
                r = await client.get(good)
                self.assertEqual(r.status, 200, good)
                self.assertEqual(r.content_type, "image/svg+xml", good)
        finally:
            await client.close()
            await server.stop()

    async def test_operator_bearer_pin_bible_context_and_control_ws_split(self):
        cfg = AppConfig()
        cfg.api.api_key = "admin-key"
        cfg.api.operator_pin = "1234"
        start_calls: list[str] = []
        shutdown_calls: list[str] = []
        server = WebOverlayServer(
            cfg,
            on_start_requested=lambda: start_calls.append("start"),
            on_shutdown_requested=lambda: shutdown_calls.append("shutdown"),
        )
        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            self.assertEqual(extract_bearer_token(_FakeReq(headers={"Authorization": "Bearer 1234"})), "1234")
            bearer_pin = {"Authorization": "Bearer 1234"}
            bad_pin = {"Authorization": "Bearer 9999"}

            self.assertEqual((await client.post("/api/control/toggle", headers=bearer_pin)).status, 200)
            self.assertEqual((await client.post("/api/control/panic", headers=bearer_pin)).status, 200)
            self.assertEqual(
                (await client.post("/api/bible/display", headers=bearer_pin, json={"citation": "John 3:16"})).status,
                200,
            )
            self.assertEqual(
                (await client.post("/api/bible/context", headers=bearer_pin, json={"citation": "Romans 8"})).status,
                200,
            )
            self.assertEqual(
                (await client.post("/api/bible/context", headers=bearer_pin, json={"action": "clear"})).status,
                200,
            )
            self.assertEqual(
                (await client.post("/api/bible/context", headers=bad_pin, json={"citation": "John 3"})).status,
                401,
            )
            self.assertEqual(
                (await client.post("/api/config", headers=bearer_pin, json={"general": {"church_name": "X"}})).status,
                401,
            )
            self.assertEqual((await client.get("/api/system/backup/export", headers=bearer_pin)).status, 401)
            self.assertEqual((await client.post("/api/control/shutdown", headers=bearer_pin)).status, 401)
            start_calls.clear()

            # /api/control/ws allows operator PIN for start/stop but blocks restart/shutdown
            ws_op = await client.ws_connect("/api/control/ws?api_key=1234")
            try:
                initial = json.loads((await ws_op.receive(timeout=2.0)).data)
                self.assertEqual(initial["type"], "vu_meter")
                await ws_op.send_json({"action": "start"})
                await ws_op.send_json({"action": "shutdown"})
                err_msg = json.loads((await ws_op.receive(timeout=2.0)).data)
                self.assertEqual(err_msg["type"], "error")
                self.assertEqual(err_msg["message"], "Unauthorized")
                self.assertEqual(start_calls, ["start"])
                self.assertEqual(shutdown_calls, [])
            finally:
                await ws_op.close()

            ws_admin = await client.ws_connect("/api/control/ws?api_key=admin-key")
            try:
                await ws_admin.receive(timeout=2.0)
                await ws_admin.send_json({"action": "shutdown"})
                await asyncio.sleep(0.05)
                self.assertEqual(shutdown_calls, ["shutdown"])
            finally:
                await ws_admin.close()
        finally:
            await client.close()
            await server.stop()


class TestFinalDiffReviewRegressions(unittest.IsolatedAsyncioTestCase):
    """Regression coverage for final adversarial diff review fixes 1, 2, and 5."""

    async def test_fix1_history_id_separated_from_utterance_id_across_restart(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            persist_path = Path(tmpdir) / "session.jsonl"
            hist1 = TranscriptHistory(persist_path=persist_path, rewrite_debounce_sec=0.01)
            for idx in range(1, 51):
                entry = hist1.add_entry(f"Seed sentence {idx}.", start_time=1_750_000_000.0 + idx, end_time=1_750_000_000.5 + idx)
                self.assertIsNotNone(entry)
                self.assertEqual(entry.id, idx)
            hist1.close()

            # Simulate same-day restart: disk history resumes at id=51 while CaptionSink starts at utterance_id=0
            hist2 = TranscriptHistory(persist_path=persist_path, rewrite_debounce_sec=0.01)
            cfg = AppConfig()
            cfg.translation.enable_disk_cache = False
            server = WebOverlayServer(cfg, history=hist2)
            sink = CaptionSink(cfg, web_server=server, history=hist2)

            client = TestClient(TestServer(server.app))
            await client.start_server()
            try:
                ws_disp = await client.ws_connect("/ws?lang=en&role=display")
                try:
                    snap = json.loads((await ws_disp.receive(timeout=3.0)).data)
                    self.assertEqual(snap["type"], "snapshot")
                    self.assertEqual(len(snap["lines"]), 10)
                    for line in snap["lines"]:
                        self.assertIn("history_id", line)
                        self.assertNotIn("utterance_id", line)
                    self.assertEqual([l["history_id"] for l in snap["lines"]], list(range(41, 51)))

                    # New utterance after restart: utterance_id starts at 1, history_id continues at 51
                    await sink.handle_transcript(TranscriptEvent(text="grace and peace", is_final=False))
                    interim_msg = json.loads((await ws_disp.receive(timeout=2.0)).data)
                    self.assertFalse(interim_msg["is_final"])
                    self.assertEqual(interim_msg["utterance_id"], 1)
                    self.assertNotIn("history_id", interim_msg)

                    await sink.handle_transcript(TranscriptEvent(text="Grace and peace.", is_final=True))
                    final_msg = json.loads((await ws_disp.receive(timeout=2.0)).data)
                    self.assertTrue(final_msg["is_final"])
                    self.assertEqual(final_msg["utterance_id"], 1)
                    self.assertEqual(final_msg["history_id"], 51)

                    # In-place extension sets replace_last=True and keeps history_id=51
                    await sink.handle_transcript(TranscriptEvent(text="Grace and peace to you all.", is_final=True))
                    ext_msg = json.loads((await ws_disp.receive(timeout=2.0)).data)
                    self.assertTrue(ext_msg["replace_last"])
                    self.assertEqual(ext_msg["utterance_id"], 2)
                    self.assertEqual(ext_msg["history_id"], 51)
                    self.assertEqual(server._recent_finals[-1]["history_id"], 51)
                    self.assertEqual(server._recent_finals[-1]["utterance_id"], 2)
                finally:
                    await ws_disp.close()
            finally:
                await sink.stop()
                await client.close()
                await server.stop()
                hist2.close()

    async def test_fix2_broadcast_control_delivers_public_config_only_to_bible_and_caption(self):
        cfg = AppConfig()
        cfg.api.api_key = "super-secret-admin-key"
        cfg.api.operator_pin = "1234"
        cfg.gemini_live.api_key = "gem-live-secret-9999"
        cfg.translation.gemini_api_key = "gem-trans-secret-8888"
        cfg.censor.custom_words = ["forbiddenword"]
        cfg.overlay.font_size = "58px"
        cfg.bible.show_on_stream_overlay = True
        server = WebOverlayServer(cfg)

        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            ws_control = await client.ws_connect("/api/control/ws?api_key=super-secret-admin-key")
            ws_bible = await client.ws_connect("/ws?role=bible")
            ws_caption = await client.ws_connect("/ws?lang=en&role=caption")
            ws_display = await client.ws_connect("/ws?lang=en&role=display")
            try:
                # Drain initial messages (vu_meter on control, snapshot on caption sockets)
                await ws_control.receive(timeout=2.0)
                await ws_bible.receive(timeout=2.0)
                await ws_caption.receive(timeout=2.0)
                await ws_display.receive(timeout=2.0)

                await server.broadcast_control(
                    {"type": "config_updated", "config": server.get_masked_config_dict()}
                )

                ctrl_msg = json.loads((await ws_control.receive(timeout=2.0)).data)
                self.assertEqual(ctrl_msg["type"], "config_updated")
                self.assertIn("api", ctrl_msg["config"])
                self.assertIn("censor", ctrl_msg["config"])
                self.assertIn("api_key_preview", ctrl_msg["config"]["gemini_live"])

                for role_name, ws_pub in (("bible", ws_bible), ("caption", ws_caption)):
                    pub_msg = json.loads((await ws_pub.receive(timeout=2.0)).data)
                    self.assertEqual(pub_msg["type"], "config_updated", role_name)
                    pub_cfg = pub_msg["config"]
                    self.assertEqual(pub_cfg["overlay"]["font_size"], "58px", role_name)
                    self.assertIs(pub_cfg["bible"]["show_on_stream_overlay"], True, role_name)
                    for private_sec in ("api", "censor", "gemini_live", "propresenter", "bandwidth"):
                        self.assertNotIn(private_sec, pub_cfg, role_name)
                    raw_blob = json.dumps(pub_msg)
                    self.assertNotIn("_preview", raw_blob, role_name)
                    self.assertNotIn("forbiddenword", raw_blob, role_name)
                    self.assertNotIn("super-secret-admin-key", raw_blob, role_name)
                    self.assertNotIn("gem-live-secret-9999", raw_blob, role_name)
                    self.assertNotIn("gem-trans-secret-8888", raw_blob, role_name)

                with self.assertRaises(asyncio.TimeoutError):
                    await ws_display.receive(timeout=0.15)
            finally:
                await ws_control.close()
                await ws_bible.close()
                await ws_caption.close()
                await ws_display.close()
        finally:
            await client.close()
            await server.stop()

    async def test_fix5_history_cold_cache_batch_and_per_request_timeout_inside_semaphore(self):
        cfg = AppConfig()
        cfg.translation.enable_disk_cache = False
        hist = TranscriptHistory(max_entries=100)
        for i in range(1, 25):
            hist.add_entry(f"Cold sentence {i}", start_time=1_750_000_000.0 + i)

        # 1. Direct SubtitleTranslator: per_request_timeout counts inside Semaphore(8), not queue wait
        translator = SubtitleTranslator(cfg.translation)
        try:
            async def slow_fetch(text, source_lang="auto", target_lang="es"):
                await asyncio.sleep(0.15)
                return f"[es]{text}"

            with patch.object(translator, "_fetch_translation", side_effect=slow_fetch):
                # 24 uncached concurrent calls -> 3 waves of 8 * 0.15s = ~0.45s > per_request_timeout=0.25s
                # Queue wait (~0.30s for wave 3) must NOT cause timeout inside Semaphore(8).
                results = await asyncio.gather(
                    *[
                        translator.translate_with_status(
                            f"Batch line {i}",
                            target_lang="es",
                            per_request_timeout=0.25,
                        )
                        for i in range(24)
                    ]
                )
            self.assertEqual(len(results), 24)
            self.assertTrue(all(did_tr and txt.startswith("[es]") for txt, did_tr in results))

            async def hung_fetch(text, source_lang="auto", target_lang="es"):
                await asyncio.sleep(1.0)
                return f"[es]{text}"

            with patch.object(translator, "_fetch_translation", side_effect=hung_fetch):
                t0 = time.monotonic()
                res_txt, did_tr = await translator.translate_with_status(
                    "Hung line", target_lang="es", per_request_timeout=0.1
                )
                elapsed = time.monotonic() - t0
                self.assertEqual((res_txt, did_tr), ("Hung line", False))
                self.assertLess(elapsed, 0.5)
        finally:
            translator.close()

        # 2. /api/history?limit=300&lang=es forwards per_request_timeout=5.0 and completes all 24 entries
        server = WebOverlayServer(cfg, history=hist)
        seen_timeouts: list[float | None] = []
        orig_translate_with_status = server.translator.translate_with_status

        async def spy_translate_with_status(text, target_lang, source_lang="auto", provider_override=None, per_request_timeout=None):
            seen_timeouts.append(per_request_timeout)
            return await orig_translate_with_status(
                text,
                target_lang=target_lang,
                source_lang=source_lang,
                provider_override=provider_override,
                per_request_timeout=per_request_timeout,
            )

        async def batch_fetch(text, source_lang="auto", target_lang="es"):
            await asyncio.sleep(0.05)
            return f"[es]{text}"

        server.translator.translate_with_status = spy_translate_with_status
        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            with patch.object(server.translator, "_fetch_translation", side_effect=batch_fetch):
                resp = await client.get("/api/history?limit=300&lang=es")
            self.assertEqual(resp.status, 200)
            payload = await resp.json()
            items = payload["history"]
            self.assertEqual(len(items), 24)
            self.assertTrue(all(item.get("translated") is True and item["text"].startswith("[es]") for item in items))
            self.assertEqual(len(seen_timeouts), 24)
            self.assertTrue(all(t == 5.0 for t in seen_timeouts))
        finally:
            await client.close()
            await server.stop()
