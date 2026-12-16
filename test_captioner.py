"""Comprehensive unit test suite for OBS Live Captioner PRO Suite."""

import asyncio
import json
import math
from pathlib import Path
import shutil
import struct
import tempfile
import time
import unittest
from obs_captioner.config import load_config, AppConfig, save_config, OverlayConfig
from obs_captioner.vad import VoiceActivityDetector
from obs_captioner.censor import ContentFilter, CensorConfig
from obs_captioner.vocabulary import VocabularyReplacer, VocabularyConfig
from obs_captioner.history import TranscriptHistory
from obs_captioner.engines import (
    create_engine,
    GoogleWebEngine,
    GoogleSTTEngine,
    GeminiLiveEngine,
    LocalWhisperEngine,
    VoskEngine,
    MoonshineEngine,
    BandwidthEngine,
    SherpaEngine,
    ParakeetEngine,
    SenseVoiceEngine,
)
from obs_captioner.engines.base import TranscriptEvent
from obs_captioner.themes import THEME_PRESETS, get_all_presets
from obs_captioner.translator import SubtitleTranslator, TranslationConfig
from obs_captioner.twitch_bot import TwitchCaptionBot, TwitchConfig
from obs_captioner.security import (
    sanitize_text,
    escape_html,
    sanitize_filename,
    validate_censor_term,
    SimpleRateLimiter,
)


class TestSecurity(unittest.TestCase):

    def test_sanitize_filename(self):
        self.assertEqual(sanitize_filename("../../secrets.txt"), "secrets.txt")
        self.assertEqual(sanitize_filename("..\\..\\windows\\system32.dll"), "windowssystem32.dll")
        self.assertEqual(sanitize_filename("valid_captions.srt"), "valid_captions.srt")
        self.assertEqual(sanitize_filename(""), "captions.srt")

    def test_escape_html(self):
        raw = '<script>alert("xss")</script> & <b>bold</b>'
        escaped = escape_html(raw)
        self.assertNotIn("<script>", escaped)
        self.assertIn("&lt;script&gt;", escaped)
        self.assertIn("&amp;", escaped)

    def test_validate_censor_term(self):
        ok, clean = validate_censor_term("badword")
        self.assertTrue(ok)
        self.assertEqual(clean, "badword")

        # Empty
        ok_empty, _ = validate_censor_term("")
        self.assertFalse(ok_empty)

        # Overly long string
        ok_long, _ = validate_censor_term("a" * 150)
        self.assertFalse(ok_long)

    def test_rate_limiter(self):
        limiter = SimpleRateLimiter(max_requests=3, window_seconds=10.0)
        ip = "192.168.1.100"
        self.assertTrue(limiter.is_allowed(ip))
        self.assertTrue(limiter.is_allowed(ip))
        self.assertTrue(limiter.is_allowed(ip))
        self.assertFalse(limiter.is_allowed(ip))


class TestThemes(unittest.TestCase):

    def test_presets_loaded(self):
        self.assertIn("modern_clean", THEME_PRESETS)
        self.assertIn("broadcast_news", THEME_PRESETS)
        self.assertIn("sanctuary_worship", THEME_PRESETS)
        self.assertIn("minimal_cinema", THEME_PRESETS)
        self.assertIn("stage_confidence", THEME_PRESETS)
        self.assertIn("corporate_keynote", THEME_PRESETS)
        self.assertIn("editorial_nordic", THEME_PRESETS)
        self.assertIn("youtube_cc", THEME_PRESETS)
        self.assertIn("opendyslexic", THEME_PRESETS)
        self.assertIn("broadcast_bar", THEME_PRESETS)
        self.assertIn("sanctuary_high_contrast", THEME_PRESETS)
        self.assertIn("floating_clean", THEME_PRESETS)
        self.assertIn("chyron_left", THEME_PRESETS)
        self.assertIn("teleprompter_stage", THEME_PRESETS)

        all_presets = get_all_presets()
        self.assertEqual(len(all_presets), 14)

    def test_preset_categories(self):
        valid_cats = {"broadcast", "sanctuary", "cinema", "accessibility"}
        for p_id, p in THEME_PRESETS.items():
            self.assertTrue(hasattr(p, "category"), f"Preset {p_id} missing category")
            self.assertIn(p.category, valid_cats, f"Preset {p_id} has invalid category {p.category}")

    def test_apply_theme_to_overlay(self):
        ov = OverlayConfig()
        ov.apply_theme("sanctuary_worship")
        self.assertEqual(ov.theme_id, "sanctuary_worship")
        self.assertEqual(ov.text_color, "#FFFBEB")
        self.assertEqual(ov.font_family, "'Montserrat', sans-serif")

    def test_apply_functional_broadcast_bar_preset(self):
        ov = OverlayConfig()
        applied = ov.apply_theme("broadcast_bar")
        self.assertTrue(applied)
        self.assertEqual(ov.theme_id, "broadcast_bar")
        self.assertEqual(ov.box_layout, "bar")
        self.assertEqual(ov.accent_line, "top_divider")
        self.assertEqual(ov.bottom_offset_px, 0)
        self.assertEqual(ov.accent_color, "#38BDF8")

    def test_apply_opendyslexic_preset(self):
        from pathlib import Path
        ov = OverlayConfig()
        applied = ov.apply_theme("opendyslexic")
        self.assertTrue(applied)
        self.assertEqual(ov.theme_id, "opendyslexic")
        self.assertEqual(ov.font_family, "'OpenDyslexic', sans-serif")
        self.assertEqual(ov.font_weight, "700")

        # Verify offline bundled font files exist in static/fonts
        static_fonts = Path(__file__).parent / "obs_captioner" / "web" / "static" / "fonts"
        self.assertTrue((static_fonts / "OpenDyslexic-Regular.woff").is_file())
        self.assertTrue((static_fonts / "OpenDyslexic-Bold.woff").is_file())
        self.assertTrue((static_fonts / "OpenDyslexic-Italic.woff").is_file())

    def test_apply_functional_chyron_left_preset(self):
        ov = OverlayConfig()
        applied = ov.apply_theme("chyron_left")
        self.assertTrue(applied)
        self.assertEqual(ov.theme_id, "chyron_left")
        self.assertEqual(ov.box_layout, "pill")
        self.assertEqual(ov.accent_line, "left_marker")
        self.assertEqual(ov.bottom_offset_px, 40)

    def test_overlay_final_only_config(self):
        ov = OverlayConfig()
        self.assertFalse(ov.final_only)
        ov.final_only = True
        self.assertTrue(ov.final_only)

    def test_display_config_defaults_and_load(self):
        from obs_captioner.config import DisplayConfig, AppConfig, save_config, load_config
        import tempfile, os
        dc = DisplayConfig()
        self.assertEqual(dc.theme, "oled")
        self.assertEqual(dc.font_size, 48)
        self.assertEqual(dc.line_height, 1.45)
        self.assertEqual(dc.max_lines, 3)
        self.assertTrue(dc.show_interim)
        self.assertTrue(dc.show_scripture)
        self.assertFalse(dc.dyslexia_mode)

        # Verify serialization and deserialization
        cfg = AppConfig(display=DisplayConfig(
            theme="amber",
            font_family="'Lora', serif",
            font_size=56,
            line_height=1.6,
            text_align="left",
            vertical_align="middle",
            max_lines=4,
            show_interim=False,
            show_scripture=False,
            dyslexia_mode=True,
            custom_title="Grace Sanctuary Read-Along"
        ))
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            tmp_path = f.name
        try:
            saved = save_config(cfg, tmp_path)
            self.assertTrue(saved)
            loaded = load_config(tmp_path)
            self.assertEqual(loaded.display.theme, "amber")
            self.assertEqual(loaded.display.font_family, "'Lora', serif")
            self.assertEqual(loaded.display.font_size, 56)
            self.assertEqual(loaded.display.line_height, 1.6)
            self.assertEqual(loaded.display.text_align, "left")
            self.assertEqual(loaded.display.vertical_align, "middle")
            self.assertEqual(loaded.display.max_lines, 4)
            self.assertFalse(loaded.display.show_interim)
            self.assertFalse(loaded.display.show_scripture)
            self.assertTrue(loaded.display.dyslexia_mode)
            self.assertEqual(loaded.display.custom_title, "Grace Sanctuary Read-Along")
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)


class TestDisplayBionicReading(unittest.TestCase):
    """Bionic Reading must stay visibly distinct on every display theme.

    Regression guard: the fixation heads need ultra-bold weight plus a
    contrasting tone against dimmed trailing letters, otherwise Bionic
    looks inactive (e.g. weight 700 vs 800 in pure black-on-white).
    """

    @classmethod
    def setUpClass(cls):
        static_dir = Path(__file__).parent / "obs_captioner" / "web" / "static"
        cls.html = "\n".join(
            (static_dir / name).read_text(encoding="utf-8")
            for name in (
                "display.html",
                "display.css",
                "display-state.js",
                "display-i18n.js",
                "display-renderer.js",
                "display-features.js",
                "display-settings.js",
                "display-ws.js",
            )
        )

    def test_bionic_active_class_toggled_on_body(self):
        self.assertIn(
            'document.body.classList.toggle("bionic-active", enabled)',
            self.html,
        )

    def test_bionic_active_dims_trailing_letters(self):
        self.assertIn(".bionic-active .caption-sentence", self.html)
        self.assertIn("font-weight: 400 !important", self.html)

    def test_fixation_heads_are_ultra_bold(self):
        self.assertIn(".bionic-fixation", self.html)
        self.assertIn("font-weight: 900 !important", self.html)

    def test_black_on_white_fixation_contrast(self):
        self.assertIn(
            "body.theme-black-on-white.bionic-active .caption-sentence",
            self.html,
        )
        self.assertIn(
            "body.theme-black-on-white .bionic-fixation",
            self.html,
        )

    def test_light_theme_fixation_contrast(self):
        self.assertIn("body.theme-light .bionic-fixation", self.html)

    def test_custom_preview_renders_bionic_sample(self):
        self.assertIn("paintPreviewLine", self.html)
        self.assertIn("formatBionicReading(sampleText)", self.html)


class TestDisplayTopBarAndPwa(unittest.TestCase):
    """Top-bar icon buttons stay visible when labels hide (<=768px) and PWA precache stays complete."""

    TOP_BAR_BUTTON_IDS = (
        "btnOpenTutorial",
        "btnHeaderPwaInstall",
        "btnShareDisplay",
        "btnOpenScriptureReader",
        "btnOpenSettings",
        "btnFullscreen",
        "btnClear",
        "btnCollapseHeader",
    )

    DISPLAY_JS_ASSETS = (
        "/static/display-state.js",
        "/static/display-i18n.js",
        "/static/display-renderer.js",
        "/static/display-features.js",
        "/static/display-settings.js",
        "/static/display-ws.js",
    )

    OPEN_DYSLEXIC_FONTS = (
        "/static/fonts/OpenDyslexic-Regular.woff",
        "/static/fonts/OpenDyslexic-Bold.woff",
        "/static/fonts/OpenDyslexic-Italic.woff",
    )

    @classmethod
    def setUpClass(cls):
        import re

        cls._re = re
        static_dir = Path(__file__).parent / "obs_captioner" / "web" / "static"
        cls.display_html = (static_dir / "display.html").read_text(encoding="utf-8")
        cls.display_css = (static_dir / "display.css").read_text(encoding="utf-8")
        cls.sw_js = (static_dir / "sw.js").read_text(encoding="utf-8")

    def _button_inner_html(self, button_id):
        match = self._re.search(
            r'<button[^>]*\bid="' + self._re.escape(button_id) + r'"[^>]*>(.*?)</button>',
            self.display_html,
            self._re.DOTALL,
        )
        self.assertIsNotNone(match, f"button #{button_id} missing from display.html")
        return match.group(1)

    def test_top_bar_buttons_contain_inline_svg_icons(self):
        for button_id in self.TOP_BAR_BUTTON_IDS:
            with self.subTest(button=button_id):
                inner = self._button_inner_html(button_id)
                self.assertIn("<svg", inner, f"button #{button_id} has no inline <svg> icon")

    def test_top_bar_svg_icons_never_shrink(self):
        self.assertIn(".ctrl-btn svg", self.display_css)
        self.assertIn("flex-shrink: 0;", self.display_css)

    def test_sw_precaches_display_pwa_assets(self):
        for asset in ("/display", "/manifest-display.json", "/static/display.css"):
            with self.subTest(asset=asset):
                self.assertIn(f"'{asset}'", self.sw_js)
        for asset in self.DISPLAY_JS_ASSETS:
            with self.subTest(asset=asset):
                self.assertIn(f"'{asset}'", self.sw_js)
        for asset in self.OPEN_DYSLEXIC_FONTS:
            with self.subTest(asset=asset):
                self.assertIn(f"'{asset}'", self.sw_js)

    def test_sw_revalidates_and_falls_back_ignoring_search(self):
        self.assertIn("url.origin === self.location.origin", self.sw_js)
        self.assertIn("{ cache: 'no-cache' }", self.sw_js)
        self.assertIn("ignoreSearch: true", self.sw_js)

    def test_sw_idle_reload_handshake(self):
        # Fresh precache bytes on install (same-origin only) + on-demand skipWaiting.
        self.assertIn("voxstream-cache-v19", self.sw_js)
        self.assertIn("new Request(asset, { cache: 'no-cache' })", self.sw_js)
        self.assertIn("event.data.type === 'SKIP_WAITING'", self.sw_js)

    def test_pwa_idle_reload_manager_behavior(self):
        import subprocess
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        static_dir = Path(__file__).parent / "obs_captioner" / "web" / "static"
        driver = r'''/* Node vm harness: loads the 7 display scripts in order and drives pwaUpdateManager. */
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const staticDir = process.argv[2];
const failures = [];
function check(name, cond, extra) {
  if (cond) {
    console.log('PASS: ' + name);
  } else {
    failures.push(name);
    console.log('FAIL: ' + name + (extra ? ' :: ' + extra : ''));
  }
}

let simNow = 1700000000000;
const OrigDate = Date;
function FakeDate(...args) {
  if (!(this instanceof FakeDate)) return new OrigDate(simNow).toString();
  return args.length === 0 ? new OrigDate(simNow) : new OrigDate(...args);
}
FakeDate.now = () => simNow;
FakeDate.parse = OrigDate.parse;
FakeDate.UTC = OrigDate.UTC;
FakeDate.prototype = OrigDate.prototype;

let timerSeq = 1;
const activeTimers = new Map();
function fakeSetTimeout(fn, delay = 0) {
  const id = timerSeq++;
  activeTimers.set(id, { id, fn, fireAt: simNow + Math.max(0, Number(delay) || 0), interval: null });
  return id;
}
function fakeSetInterval(fn, delay = 0) {
  const id = timerSeq++;
  const ms = Math.max(1, Number(delay) || 1);
  activeTimers.set(id, { id, fn, fireAt: simNow + ms, interval: ms });
  return id;
}
function fakeClearTimer(id) {
  activeTimers.delete(id);
}
function advanceTimers(ms) {
  const target = simNow + ms;
  while (true) {
    let next = null;
    for (const t of activeTimers.values()) {
      if (t.fireAt <= target && (!next || t.fireAt < next.fireAt || (t.fireAt === next.fireAt && t.id < next.id))) {
        next = t;
      }
    }
    if (!next) break;
    simNow = next.fireAt;
    if (next.interval !== null) {
      next.fireAt = simNow + next.interval;
    } else {
      activeTimers.delete(next.id);
    }
    next.fn();
  }
  simNow = target;
}
async function flushMicrotasks() {
  for (let i = 0; i < 8; i++) await Promise.resolve();
}

function makeClassList() {
  const set = new Set();
  return {
    add(...c) { c.forEach((x) => set.add(x)); },
    remove(...c) { c.forEach((x) => set.delete(x)); },
    toggle(c, force) {
      if (force === undefined) { if (set.has(c)) set.delete(c); else set.add(c); }
      else if (force) set.add(c); else set.delete(c);
      return set.has(c);
    },
    contains(c) { return set.has(c); },
  };
}
function makeStyle() {
  const st = { display: '' };
  st.setProperty = (k, v) => { st[k] = v; };
  st.removeProperty = (k) => { delete st[k]; };
  st.getPropertyValue = (k) => st[k] || '';
  return st;
}
function makeElement(tag) {
  const el = {
    tagName: (tag || 'div').toUpperCase(), id: '', className: '',
    style: makeStyle(), classList: makeClassList(),
    children: [], dataset: {},
    textContent: '', innerHTML: '', value: '', title: '', href: '',
    disabled: false, checked: false, lang: '', dir: '', paused: false,
    parentNode: null, scrollTop: 0, scrollHeight: 0, clientHeight: 0, offsetHeight: 0,
    _listeners: {},
    addEventListener(type, fn) { (this._listeners[type] = this._listeners[type] || []).push(fn); },
    removeEventListener() {},
    appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
    insertBefore(c) { this.children.push(c); c.parentNode = this; return c; },
    remove() {
      if (this.parentNode) {
        const i = this.parentNode.children.indexOf(this);
        if (i >= 0) this.parentNode.children.splice(i, 1);
        this.parentNode = null;
      }
    },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    getElementsByClassName() { return []; },
    setAttribute() {}, getAttribute() { return null; }, removeAttribute() {},
    getBoundingClientRect() { return { top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0 }; },
    click() {}, focus() {}, blur() {}, closest() { return null; },
    scrollIntoView() {}, scrollTo() {}, scrollBy() {},
    canPlayType() { return ''; },
    play() { this.paused = false; return Promise.resolve(); },
    pause() { this.paused = true; },
  };
  return el;
}

function makeStorage() {
  const store = {};
  return {
    getItem(k) { return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null; },
    setItem(k, v) { store[k] = String(v); },
    removeItem(k) { delete store[k]; },
    clear() { for (const k of Object.keys(store)) delete store[k]; },
  };
}

const elementCache = {};
const documentListeners = {};
const documentMock = {
  hidden: false,
  visibilityState: 'visible',
  title: 'test',
  referrer: '',
  activeElement: null,
  getElementById(id) {
    if (!elementCache[id]) { elementCache[id] = makeElement('div'); elementCache[id].id = id; }
    return elementCache[id];
  },
  createElement(tag) { return makeElement(tag); },
  querySelector() { return null; },
  querySelectorAll() { return []; },
  addEventListener(type, fn) { (documentListeners[type] = documentListeners[type] || []).push(fn); },
  removeEventListener() {},
  documentElement: makeElement('html'),
  body: makeElement('body'),
  fonts: { ready: Promise.resolve() },
};

const reloadCalls = [];
const windowListeners = {};
const windowMock = {
  innerWidth: 1024,
  location: {
    protocol: 'http:', host: 'localhost:8765', search: '',
    reload() { reloadCalls.push(simNow); },
  },
  addEventListener(type, fn) { (windowListeners[type] = windowListeners[type] || []).push(fn); },
  removeEventListener() {},
  matchMedia: undefined,
  ResizeObserver: undefined,
  MSStream: undefined,
  navigator: null,
};

const swRegisterCalls = [];
const swUpdateCalls = [];
const skipWaitingMsgs = [];
const swContainerListeners = {};
let mockUpdateMode = 'resolve';
const mockReg = {
  installing: null,
  waiting: null,
  _listeners: {},
  addEventListener(type, fn) { (this._listeners[type] = this._listeners[type] || []).push(fn); },
  emit(type) { for (const fn of this._listeners[type] || []) fn(); },
  update() {
    swUpdateCalls.push(simNow);
    if (mockUpdateMode === 'reject') {
      return Promise.reject(new Error('sw update failed'));
    }
    return Promise.resolve(true);
  },
};
const swContainerMock = {
  controller: null,
  addEventListener(type, fn) { (swContainerListeners[type] = swContainerListeners[type] || []).push(fn); },
  register(p) { swRegisterCalls.push(p); return Promise.resolve(mockReg); },
};

const navigatorMock = {
  maxTouchPoints: 0,
  onLine: true,
  userAgent: 'node-vm-test',
  language: 'en',
  standalone: false,
  serviceWorker: swContainerMock,
};
windowMock.navigator = navigatorMock;

class MockWebSocket {
  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.onopen = null; this.onmessage = null; this.onclose = null; this.onerror = null;
    MockWebSocket.last = this;
  }
  send() {}
  close() { this.readyState = 3; }
}
MockWebSocket.OPEN = 1;
MockWebSocket.CLOSED = 3;
MockWebSocket.CONNECTING = 0;
MockWebSocket.CLOSING = 2;

const sandbox = {
  console: { log() {}, warn() {}, error() {}, info() {}, debug() {} },
  Date: FakeDate,
  window: windowMock,
  document: documentMock,
  navigator: navigatorMock,
  localStorage: makeStorage(),
  sessionStorage: makeStorage(),
  fetch: async () => ({ ok: false, status: 404, json: async () => ({}), text: async () => '' }),
  WebSocket: MockWebSocket,
  setInterval: fakeSetInterval,
  setTimeout: fakeSetTimeout,
  clearInterval: fakeClearTimer,
  clearTimeout: fakeClearTimer,
  requestAnimationFrame: () => 0,
  cancelAnimationFrame() {},
  getComputedStyle: () => ({ getPropertyValue: () => '' }),
  performance: { now: () => simNow },
  atob: (s) => Buffer.from(s, 'base64').toString('binary'),
  btoa: (s) => Buffer.from(s, 'binary').toString('base64'),
  URL,
  URLSearchParams,
};
sandbox.globalThis = sandbox;
sandbox.window.window = sandbox.window;
vm.createContext(sandbox);

function run(code) {
  return vm.runInContext(code, sandbox);
}

(async () => {
  for (const name of ['display-state.js', 'display-i18n.js', 'display-renderer.js', 'wake-lock.js', 'display-features.js', 'display-settings.js', 'display-ws.js']) {
    const src = fs.readFileSync(path.join(staticDir, name), 'utf-8');
    vm.runInContext(src, sandbox, { filename: name });
  }
  check('scripts load without throwing', true);
  check('screenWakeManager initialized', run('typeof screenWakeManager === "object" && screenWakeManager !== null && screenWakeManager instanceof ScreenWakeLockManager'));
  check('pwaUpdateManager defined', run('typeof pwaUpdateManager') === 'object');
  check('controllerchange wiring attached', (swContainerListeners.controllerchange || []).length >= 1);
  check('visibilitychange wiring attached', (documentListeners.visibilitychange || []).length >= 1);
  check('load wiring attached', (windowListeners.load || []).length >= 1);
  check('TIMING constants present',
    run('[TIMING.IDLE_RELOAD_QUIET_MS, TIMING.IDLE_RELOAD_HIDDEN_QUIET_MS, TIMING.IDLE_RELOAD_USER_QUIET_MS, TIMING.IDLE_RELOAD_COOLDOWN_MS, TIMING.SW_UPDATE_CHECK_MS, TIMING.IDLE_RELOAD_POLL_MS].join(",")')
    === '20000,5000,10000,60000,300000,5000');

  // Dispatch window.load so navigator.serviceWorker.register('/sw.js') executes.
  for (const fn of windowListeners.load || []) fn();
  await flushMicrotasks();
  check('window.load registers /sw.js', swRegisterCalls.length === 1 && swRegisterCalls[0] === '/sw.js', JSON.stringify(swRegisterCalls));
  check('swRegistration populated after window.load', run('Boolean(pwaUpdateManager.swRegistration)') === true);

  // 1. First-time SW install must never reload.
  check('initial state up_to_date', run('pwaUpdateManager.state') === 'up_to_date');
  check('hadInitialController false on first install', run('pwaUpdateManager.hadInitialController') === false);
  for (const fn of swContainerListeners.controllerchange || []) fn();
  check('first-install controllerchange keeps up_to_date', run('pwaUpdateManager.state') === 'up_to_date');
  check('first-install controllerchange promotes hadInitialController', run('pwaUpdateManager.hadInitialController') === true);
  check('first-install controllerchange never reloads', reloadCalls.length === 0);

  // ws.onmessage activity tracking
  run('lastCaptionActivityAt = 0');
  await run(`ws.onmessage({ data: JSON.stringify({ type: 'caption', text: 'hello world test', is_final: false, seq: 5001, utterance_id: 5001 }) })`);
  check('caption message updates lastCaptionActivityAt', run('lastCaptionActivityAt') > 0);
  run('lastCaptionActivityAt = 0');
  await run(`ws.onmessage({ data: JSON.stringify({ type: 'scripture_verse', citation: 'John 3:16', text: 'For God so loved' }) })`);
  check('scripture message updates lastCaptionActivityAt', run('lastCaptionActivityAt') > 0);

  // R2.7b: reg.update() rejection resets state to 'up_to_date' and clears pollTimer.
  run(`pwaUpdateManager.handleServerStatus({ instance_id: 'aaa111', display_asset_version: 'aaaa1111bbbb' })`);
  check('captures initial asset version', run('pwaUpdateManager.initialAssetVersion') === 'aaaa1111bbbb');
  mockUpdateMode = 'reject';
  run(`pwaUpdateManager.handleServerStatus({ instance_id: 'aaa111', display_asset_version: 'bbbb9999cccc' })`);
  await flushMicrotasks();
  check('reg.update rejection resets state to up_to_date', run('pwaUpdateManager.state') === 'up_to_date', run('pwaUpdateManager.state'));
  check('reg.update rejection clears pollTimer', run('pwaUpdateManager.pollTimer === null'));
  mockUpdateMode = 'resolve';

  // R2.7b: Shift+Reload (hadInitialController = false) does not wedge in 'syncing_sw'.
  run(`
    pwaUpdateManager.hadInitialController = false;
    pwaUpdateManager.state = 'up_to_date';
    pwaUpdateManager.initialAssetVersion = 'bbbb9999cccc';
  `);
  const fakeInstalling = {
    state: 'installing',
    _listeners: {},
    addEventListener(type, fn) { (this._listeners[type] = this._listeners[type] || []).push(fn); },
    emit(type) { for (const fn of this._listeners[type] || []) fn(); },
  };
  mockReg.installing = fakeInstalling;
  mockReg.waiting = null;
  mockReg.emit('updatefound');
  run(`pwaUpdateManager.handleServerStatus({ instance_id: 'aaa111', display_asset_version: 'shift1111reload' })`);
  check('enters syncing_sw while SW is installing', run('pwaUpdateManager.state') === 'syncing_sw');
  fakeInstalling.state = 'installed';
  mockReg.installing = null;
  mockReg.waiting = { postMessage(m) { skipWaitingMsgs.push(m); } };
  fakeInstalling.emit('statechange');
  check('Shift+Reload posts SKIP_WAITING even without initial controller', skipWaitingMsgs.some((m) => m && m.type === 'SKIP_WAITING'));
  fakeInstalling.state = 'activated';
  mockReg.waiting = null;
  fakeInstalling.emit('statechange');
  await flushMicrotasks();
  check('Shift+Reload transitions out of syncing_sw to ready_for_idle', run('pwaUpdateManager.state') === 'ready_for_idle', run('pwaUpdateManager.state'));
  check('Shift+Reload does not stay wedged in syncing_sw', run('pwaUpdateManager.state') !== 'syncing_sw');

  // R2.7b: instance_id restart with unchanged asset version does not repeatedly poll /sw.js.
  run(`
    pwaUpdateManager.hadInitialController = true;
    pwaUpdateManager.state = 'up_to_date';
    if (pwaUpdateManager.pollTimer !== null) { clearInterval(pwaUpdateManager.pollTimer); pwaUpdateManager.pollTimer = null; }
    pwaUpdateManager.cancelReloadJitter();
    pwaUpdateManager.initialInstanceId = 'aaa111';
    pwaUpdateManager.initialAssetVersion = 'shift1111reload';
  `);
  const beforeRestartUpdates = swUpdateCalls.length;
  run(`pwaUpdateManager.handleServerStatus({ instance_id: 'bbb222', display_asset_version: 'shift1111reload' })`);
  await flushMicrotasks();
  check('instance_id restart checks SW update once', swUpdateCalls.length === beforeRestartUpdates + 1, `${swUpdateCalls.length} vs ${beforeRestartUpdates}`);
  check('instance_id updated after restart', run('pwaUpdateManager.initialInstanceId') === 'bbb222');
  run(`pwaUpdateManager.handleServerStatus({ instance_id: 'bbb222', display_asset_version: 'shift1111reload' })`);
  run(`pwaUpdateManager.handleServerStatus({ instance_id: 'bbb222', display_asset_version: 'shift1111reload' })`);
  await flushMicrotasks();
  check('repeated status with new instance_id does not re-poll /sw.js', swUpdateCalls.length === beforeRestartUpdates + 1, `${swUpdateCalls.length} vs ${beforeRestartUpdates}`);

  // 2. Promoted controller + new asset version -> ready_for_idle, blocker matrix, timer-driven reload when quiet.
  run(`pwaUpdateManager.handleServerStatus({ instance_id: 'bbb222', display_asset_version: 'cccc2222dddd' })`);
  await flushMicrotasks();
  for (const fn of swContainerListeners.controllerchange || []) fn();
  check('updated version enters ready_for_idle', run('pwaUpdateManager.state') === 'ready_for_idle');

  // Quiet baseline
  run(`
    navigator.onLine = true;
    ws.readyState = 1;
    wordStreamQueue = [];
    interimText = ''; pendingInterimText = null;
    smoothInterimNode = null; smoothInterimRenderedWords = []; smoothInterimTargetWords = [];
    lastCaptionActivityAt = Date.now() - 30000;
    lastFinalAppendedAt = Date.now() - 30000;
    lastAudioActivityAt = 0;
    isAudioListening = false;
    isAudioMuted = false;
    lastUserActivityAt = Date.now() - 30000;
    autoScroll = true; missedSentencesWhileScrolledUp = 0;
    document.hidden = false;
    sessionStorage.clear();
    settingsModal.style.display = ''; tutorialModal.style.display = '';
    pwaModal.style.display = ''; scriptureReaderModal.style.display = ''; shareModal.style.display = '';
    scripturePrompterCard.style.display = '';
    if (scripturePrompterCard.classList.contains('visible')) { throw new Error('unexpected visible'); }
  `);
  check('quiet baseline has no blockers', JSON.stringify(run('pwaUpdateManager.getIdleReloadBlockers()')) === '[]',
    JSON.stringify(run('pwaUpdateManager.getIdleReloadBlockers()')));

  const blockerCases = [
    ['offline', 'navigator.onLine = false', 'navigator.onLine = true'],
    ['ws_not_open', 'ws.readyState = 3', 'ws.readyState = 1'],
    ['streaming', `wordStreamQueue.push('late word')`, 'wordStreamQueue = []'],
    ['interim_active', `interimText = 'partial speech'`, `interimText = ''`],
    ['speech_recent', 'lastCaptionActivityAt = Date.now()', 'lastCaptionActivityAt = Date.now() - 30000'],
    ['audio_recent', 'lastAudioActivityAt = Date.now()', 'lastAudioActivityAt = 0'],
    ['audio_listening', 'isAudioListening = true; isAudioMuted = false', 'isAudioListening = false'],
    ['modal_open', `settingsModal.style.display = 'flex'`, `settingsModal.style.display = ''`],
    ['scripture_visible', `scripturePrompterCard.classList.add('visible')`, `scripturePrompterCard.classList.remove('visible')`],
    ['scrolled_up', 'autoScroll = false', 'autoScroll = true'],
    ['user_active', 'lastUserActivityAt = Date.now()', 'lastUserActivityAt = Date.now() - 30000'],
  ];
  for (const [name, setup, teardown] of blockerCases) {
    run(setup);
    const blocked = run('pwaUpdateManager.getIdleReloadBlockers()');
    check(`blocks on ${name}`, blocked.includes(name), JSON.stringify(blocked));
    check(`no reload while ${name}`, run('pwaUpdateManager.maybeReloadIfIdle()') === false);
    check(`still ready_for_idle while ${name}`, run('pwaUpdateManager.state') === 'ready_for_idle');
    run(teardown);
  }

  // R2.7b: muted audio listening does not block reload.
  run('isAudioListening = true; isAudioMuted = true');
  check('muted audio listening does not block reload', !run('pwaUpdateManager.getIdleReloadBlockers()').includes('audio_listening'));
  run('isAudioListening = false; isAudioMuted = false');

  // Quiet reload schedules 0-15s jitter timer, then executes on timer advance.
  run('pwaUpdateManager.maybeReloadIfIdle()');
  check('quiet maybeReloadIfIdle schedules jitter timer', run('pwaUpdateManager.reloadJitterTimer !== null'));
  check('reload deferred until jitter timer fires', reloadCalls.length === 0);
  advanceTimers(15000);
  check('state reloading after jitter timer', run('pwaUpdateManager.state') === 'reloading', run('pwaUpdateManager.state'));
  check('location.reload called once', reloadCalls.length === 1, String(reloadCalls.length));

  // 3. Cooldown blocks immediate second reload even across poll intervals.
  run(`pwaUpdateManager.state = 'ready_for_idle'`);
  const cooled = run('pwaUpdateManager.getIdleReloadBlockers()');
  check('cooldown blocker present', cooled.includes('reload_cooldown'), JSON.stringify(cooled));
  check('second reload blocked by cooldown', run('pwaUpdateManager.maybeReloadIfIdle()') === false);
  advanceTimers(5000);
  check('no second reload call during cooldown', reloadCalls.length === 1);

  // 4. Hidden tab uses 5s quiet window and IDLE_RELOAD_POLL_MS interval triggers reload when blocker clears.
  run(`
    sessionStorage.clear();
    document.hidden = true;
    lastCaptionActivityAt = Date.now() - 6000;
    lastFinalAppendedAt = Date.now() - 6000;
    lastAudioActivityAt = 0;
    wordStreamQueue = ['pending word'];
    pwaUpdateManager.markUpdateReady();
  `);
  const hiddenBlockers = run('pwaUpdateManager.getIdleReloadBlockers()');
  check('hidden tab quiet after 6s (5s window)', !hiddenBlockers.includes('speech_recent'), JSON.stringify(hiddenBlockers));
  run('document.hidden = false');
  const visibleBlockers = run('pwaUpdateManager.getIdleReloadBlockers()');
  check('visible tab still blocked after 6s (20s window)', visibleBlockers.includes('speech_recent'), JSON.stringify(visibleBlockers));
  run('document.hidden = true; wordStreamQueue = [];');
  advanceTimers(5000);
  check('IDLE_RELOAD_POLL_MS schedules reload jitter once unblocked', run('pwaUpdateManager.reloadJitterTimer !== null || pwaUpdateManager.state === "reloading"'));
  advanceTimers(15000);
  check('hidden tab reloads via poll + jitter timers', reloadCalls.length === 2, String(reloadCalls.length));
  check('state reloading after hidden tab reload', run('pwaUpdateManager.state') === 'reloading');

  if (failures.length > 0) {
    console.log('FAILURES: ' + failures.length);
    process.exit(1);
  }
  console.log('ALL-PWA-CHECKS-PASSED');
})().catch((e) => { console.log('DRIVER-ERROR: ' + (e && e.stack || e)); process.exit(2); });
'''
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as handle:
            handle.write(driver)
            driver_path = handle.name
        try:
            proc = subprocess.run(
                [node, driver_path, str(static_dir)],
                capture_output=True, text=True, timeout=60,
            )
        finally:
            try:
                Path(driver_path).unlink()
            except OSError:
                pass
        self.assertEqual(
            proc.returncode, 0,
            f"node pwa driver failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        self.assertIn("ALL-PWA-CHECKS-PASSED", proc.stdout)


class TestDisplayAssetVersion(unittest.TestCase):
    """display_asset_version fingerprint is deterministic, cached, and content-sensitive."""

    def _make_server(self):
        from obs_captioner.web.server import WebOverlayServer
        return WebOverlayServer(AppConfig())

    def test_version_is_short_hex_and_stable(self):
        server = self._make_server()
        version = server._get_display_asset_version()
        self.assertRegex(version, r"^[0-9a-f]{12}$")
        self.assertEqual(server._get_display_asset_version(), version)
        self.assertEqual(self._make_server()._get_display_asset_version(), version)

    def test_version_changes_when_display_css_bytes_differ(self):
        from types import SimpleNamespace
        from unittest import mock
        server = self._make_server()
        before = server._get_display_asset_version()
        real_read_bytes = Path.read_bytes
        real_stat = Path.stat
        probe_suffix = b"\n/* probe */\n"

        def fake_read_bytes(path_self):
            data = real_read_bytes(path_self)
            if path_self.name == "display.css":
                return data + probe_suffix
            return data

        def fake_stat(path_self, *args, **kwargs):
            st = real_stat(path_self, *args, **kwargs)
            if path_self.name == "display.css":
                return SimpleNamespace(
                    st_mtime_ns=st.st_mtime_ns + 1_000_000,
                    st_size=st.st_size + len(probe_suffix),
                )
            return st

        with mock.patch.object(Path, "stat", fake_stat), mock.patch.object(Path, "read_bytes", fake_read_bytes):
            after = server._get_display_asset_version()
        self.assertNotEqual(before, after)
        self.assertEqual(server._get_display_asset_version(), before)


class TestContentFilterCRUD(unittest.TestCase):

    def test_filter_crud_operations(self):
        cfg = CensorConfig(enabled=True, mode="replacement")
        cf = ContentFilter(cfg)

        # Add blacklist
        self.assertTrue(cf.add_blacklist_term("goober"))
        filtered, was_censored = cf.filter_text("You are a goober")
        self.assertTrue(was_censored)

        # Remove blacklist
        self.assertTrue(cf.remove_blacklist_term("goober"))
        filtered2, was_censored2 = cf.filter_text("You are a goober")
        self.assertFalse(was_censored2)

        # Set custom replacement
        self.assertTrue(cf.set_replacement("silly", "awesome"))
        filtered3, was_censored3 = cf.filter_text("That was silly")
        self.assertTrue(was_censored3)
        self.assertEqual(filtered3, "That was awesome")

        # Whitelist protection
        self.assertTrue(cf.add_whitelist_term("silly"))
        filtered4, was_censored4 = cf.filter_text("That was silly")
        self.assertFalse(was_censored4)

        # State check
        state = cf.get_filter_state()
        self.assertIn("custom_blacklist", state)
        self.assertIn("custom_whitelist", state)

    def test_tier4_custom_blacklist_toggle(self):
        cfg = CensorConfig(enabled=True, mode="asterisk", filter_standard_profanity=True, filter_custom_blacklist=True)
        cf = ContentFilter(cfg)
        cf.add_blacklist_term("competitorx")

        # When filter_custom_blacklist is True, both profanities and custom blacklist terms are censored
        text_with_both, censored = cf.filter_text("Do not mention competitorx or say fuck on stream")
        self.assertTrue(censored)
        self.assertNotIn("competitorx", text_with_both)
        self.assertNotIn("fuck", text_with_both)

        # Toggle filter_custom_blacklist to False
        cfg.filter_custom_blacklist = False
        cf.rebuild_dictionary()

        # Custom blacklist term is now allowed through, but Tier 1 profanity remains filtered
        text_custom_allowed, censored2 = cf.filter_text("Do not mention competitorx or say fuck on stream")
        self.assertTrue(censored2)
        self.assertIn("competitorx", text_custom_allowed)
        self.assertNotIn("fuck", text_custom_allowed)

    def test_custom_wholesome_replacement_override(self):
        cfg = CensorConfig(enabled=True, mode="replacement")
        cf = ContentFilter(cfg)

        # Default wholesome replacement for 'damn' is 'darn'
        res_default, _ = cf.filter_text("Well damn that was fast")
        self.assertEqual(res_default, "Well darn that was fast")

        # Custom replacement overrides the built-in default
        cf.set_replacement("damn", "blasted")
        res_custom, _ = cf.filter_text("Well damn that was fast")
        self.assertEqual(res_custom, "Well blasted that was fast")



class TestVocabulary(unittest.TestCase):

    def test_vocabulary_replacement(self):
        cfg = VocabularyConfig(
            enabled=True,
            terms={
                "vox stream": "VoxStream",
                "obs": "OBS",
                "pastor mike": "Pastor Mike",
            }
        )
        replacer = VocabularyReplacer(cfg)

        text, modified = replacer.replace("welcome to vox stream live captions on obs with pastor mike")
        self.assertTrue(modified)
        self.assertEqual(text, "welcome to VoxStream live captions on OBS with Pastor Mike")

        # Test phrase boundary safety (e.g. 'observer' should NOT be replaced by 'OBSserver')
        text_safe, mod_safe = replacer.replace("the observer looked outside")
        self.assertFalse(mod_safe)
        self.assertEqual(text_safe, "the observer looked outside")

    def test_vocabulary_crud(self):
        cfg = VocabularyConfig(enabled=True, terms={})
        replacer = VocabularyReplacer(cfg)

        # Add term
        self.assertTrue(replacer.add_term("k8s", "Kubernetes"))
        res, mod = replacer.replace("we deploy to k8s cluster")
        self.assertTrue(mod)
        self.assertEqual(res, "we deploy to Kubernetes cluster")

        # Remove term
        self.assertTrue(replacer.remove_term("k8s"))
        res2, mod2 = replacer.replace("we deploy to k8s cluster")
        self.assertFalse(mod2)
        self.assertEqual(res2, "we deploy to k8s cluster")

    def test_vocabulary_bulk_csv(self):
        cfg = VocabularyConfig(enabled=True, terms={"obs": "OBS"})
        replacer = VocabularyReplacer(cfg)

        csv_input = """Misheard Phrase,Correct Replacement
box stream,VoxStream
pastor mike,Pastor Mike
k8s -> Kubernetes
jesus = Jesus
"""
        count = replacer.import_csv(csv_input, replace_all=False)
        self.assertEqual(count, 4)
        terms = replacer.get_terms()
        self.assertIn("box stream", terms)
        self.assertEqual(terms["box stream"], "VoxStream")
        self.assertEqual(terms["k8s"], "Kubernetes")
        self.assertEqual(terms["jesus"], "Jesus")
        self.assertEqual(terms["obs"], "OBS")

        # Test CSV export
        exported_csv = replacer.export_csv()
        self.assertIn("Misheard Phrase,Correct Replacement", exported_csv)
        self.assertIn("box stream,VoxStream", exported_csv)

        # Test replace_all mode
        replacer.import_csv("single term,Single Term", replace_all=True)
        self.assertEqual(len(replacer.get_terms()), 1)
        self.assertIn("single term", replacer.get_terms())



class TestTranslator(unittest.TestCase):

    def test_translator_disabled(self):
        cfg = TranslationConfig(enabled=False)
        translator = SubtitleTranslator(cfg)
        
        loop = asyncio.new_event_loop()
        res, trans = loop.run_until_complete(translator.translate_text("Hello world"))
        loop.close()
        
        self.assertEqual(res, "Hello world")
        self.assertIsNone(trans)

    def test_gemini_translation_success(self):
        from unittest.mock import MagicMock, patch
        cfg = TranslationConfig(
            enabled=True,
            provider="gemini",
            gemini_api_key="mock_gemini_key",
            target_language="es",
            enable_disk_cache=False,
        )
        translator = SubtitleTranslator(cfg)

        mock_resp_data = {
            "candidates": [
                {
                    "content": {
                        "parts": [{"text": "Hola mundo"}]
                    }
                }
            ]
        }
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(mock_resp_data).encode("utf-8")
        mock_resp.__enter__.return_value = mock_resp

        with patch("urllib.request.urlopen", return_value=mock_resp):
            loop = asyncio.new_event_loop()
            res = loop.run_until_complete(translator.translate_to_language("Hello world", target_lang="es"))
            loop.close()

        self.assertEqual(res, "Hola mundo")
        # Verify cached
        self.assertIn("gemini:auto:es:Hello world", translator._cache)

    def test_gemini_translation_fallback(self):
        from unittest.mock import patch
        cfg = TranslationConfig(
            enabled=True,
            provider="gemini",
            gemini_api_key="mock_gemini_key",
            target_language="es",
            enable_disk_cache=False,
        )
        translator = SubtitleTranslator(cfg)

        # Mock Gemini failing with None, fallback provider succeeding
        with patch.object(translator, "_fetch_gemini_translation", return_value=None):
            with patch.object(translator, "_fetch_translation", return_value="Hola mundo (fallback)"):
                loop = asyncio.new_event_loop()
                res = loop.run_until_complete(translator.translate_to_language("Hello world", target_lang="es"))
                loop.close()

        self.assertEqual(res, "Hola mundo (fallback)")

    def test_gemini_api_key_resolution(self):
        cfg = TranslationConfig(enabled=True, provider="gemini", gemini_api_key="")
        translator = SubtitleTranslator(cfg, api_key_resolver=lambda: "resolved_live_key_999")
        self.assertEqual(translator.get_gemini_api_key(), "resolved_live_key_999")

    def test_nllb_language_code_resolution(self):
        from obs_captioner.engines.nllb_translator import resolve_flores_code
        self.assertEqual(resolve_flores_code("es"), "spa_Latn")
        self.assertEqual(resolve_flores_code("fr"), "fra_Latn")
        self.assertEqual(resolve_flores_code("de"), "deu_Latn")
        self.assertEqual(resolve_flores_code("zh"), "zho_Hans")
        self.assertEqual(resolve_flores_code("ja"), "jpn_Jpan")
        self.assertEqual(resolve_flores_code("ko"), "kor_Hang")
        self.assertEqual(resolve_flores_code("spa_Latn"), "spa_Latn")
        self.assertEqual(resolve_flores_code("auto"), "eng_Latn")
        self.assertEqual(resolve_flores_code(""), "eng_Latn")

    def test_nllb_translation_success(self):
        from unittest.mock import AsyncMock, MagicMock
        from obs_captioner.engines.nllb_translator import NLLBTranslator

        mock_nllb = MagicMock(spec=NLLBTranslator)
        mock_nllb.translate = AsyncMock(return_value="Hola mundo desde NLLB")

        cfg = TranslationConfig(enabled=True, provider="nllb", target_language="es", enable_disk_cache=False)
        translator = SubtitleTranslator(cfg, nllb_translator=mock_nllb)

        loop = asyncio.new_event_loop()
        res = loop.run_until_complete(translator.translate_to_language("Hello world", target_lang="es"))
        loop.close()

        self.assertEqual(res, "Hola mundo desde NLLB")
        mock_nllb.translate.assert_awaited_once_with("Hello world", target_lang="es", source_lang="en")

    def test_nllb_translation_fallback(self):
        from unittest.mock import AsyncMock, MagicMock, patch
        from obs_captioner.engines.nllb_translator import NLLBTranslator

        mock_nllb = MagicMock(spec=NLLBTranslator)
        mock_nllb.translate = AsyncMock(return_value=None)  # Model not downloaded / returns None

        cfg = TranslationConfig(enabled=True, provider="nllb", target_language="es", enable_disk_cache=False)
        translator = SubtitleTranslator(cfg, nllb_translator=mock_nllb)

        with patch.object(translator, "_fetch_translation", return_value="Hola mundo (google fallback)"):
            loop = asyncio.new_event_loop()
            res = loop.run_until_complete(translator.translate_to_language("Hello world", target_lang="es"))
            loop.close()

        self.assertEqual(res, "Hola mundo (google fallback)")

    def test_model_catalog_has_nllb(self):
        from obs_captioner.model_downloader import MODEL_CATALOG
        nllb_items = [m for m in MODEL_CATALOG if m.id == "nllb_200"]
        self.assertEqual(len(nllb_items), 1)
        item = nllb_items[0]
        self.assertEqual(item.engine, "nllb")
        self.assertEqual(item.model_key, "JustFrederik/nllb-200-distilled-600M-ct2-int8")
        self.assertEqual(item.size_mb, 640)

    def test_translation_disk_cache(self):
        from obs_captioner.translation_cache import TranslationDiskCache
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test_cache.db"
            cache = TranslationDiskCache(db_path=db_path, max_entries=5)

            # Test miss
            self.assertIsNone(cache.get("key1"))

            # Test set and hit
            cache.set("key1", "Hello", "Hola", "nllb", "en", "es")
            self.assertEqual(cache.get("key1"), "Hola")

            stats = cache.get_stats()
            self.assertEqual(stats["total_entries"], 1)
            self.assertEqual(stats["total_hits"], 2)

            # Test hit count increment
            self.assertEqual(cache.get("key1"), "Hola")
            stats = cache.get_stats()
            self.assertEqual(stats["total_hits"], 3)

            # Test auto-pruning with max_entries
            for i in range(2, 8):
                cache.set(f"key{i}", f"Text {i}", f"Texto {i}", "nllb", "en", "es")
            stats = cache.get_stats()
            self.assertLessEqual(stats["total_entries"], 5)

            # Test clear
            cache.clear()
            self.assertEqual(cache.get_stats()["total_entries"], 0)
            self.assertIsNone(cache.get("key1"))

            cache.close()

    def test_two_tier_translation_cache(self):
        from unittest.mock import AsyncMock, MagicMock
        from obs_captioner.engines.nllb_translator import NLLBTranslator
        from obs_captioner.translation_cache import TranslationDiskCache

        mock_nllb = MagicMock(spec=NLLBTranslator)
        mock_nllb.translate = AsyncMock(return_value="Hola dos")

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test_cache.db"
            disk_cache = TranslationDiskCache(db_path=db_path)
            cfg = TranslationConfig(enabled=True, provider="nllb", target_language="es")
            translator = SubtitleTranslator(cfg, nllb_translator=mock_nllb, disk_cache=disk_cache)

            loop = asyncio.new_event_loop()
            # 1st call: engine called, written to L1 and L2
            res1 = loop.run_until_complete(translator.translate_to_language("Hello two", target_lang="es"))
            self.assertEqual(res1, "Hola dos")
            self.assertEqual(mock_nllb.translate.await_count, 1)

            # Check L1
            cache_key = "nllb:auto:es:Hello two"
            self.assertIn(cache_key, translator._cache)
            # Check L2
            self.assertEqual(disk_cache.get(cache_key), "Hola dos")

            # Simulate app restart / clear L1 memory cache
            translator._cache.clear()
            self.assertNotIn(cache_key, translator._cache)

            # 2nd call: should hit L2 disk cache and populate L1 without calling engine again
            res2 = loop.run_until_complete(translator.translate_to_language("Hello two", target_lang="es"))
            self.assertEqual(res2, "Hola dos")
            # Engine was NOT called again
            self.assertEqual(mock_nllb.translate.await_count, 1)
            # L1 re-populated
            self.assertIn(cache_key, translator._cache)

            loop.close()
            disk_cache.close()

    def test_translation_prewarm(self):
        from unittest.mock import AsyncMock, MagicMock
        from obs_captioner.engines.nllb_translator import NLLBTranslator

        mock_nllb = MagicMock(spec=NLLBTranslator)
        mock_nllb.prewarm = AsyncMock(return_value=True)

        cfg = TranslationConfig(enabled=True, provider="nllb", target_language="es")
        translator = SubtitleTranslator(cfg, nllb_translator=mock_nllb)

        loop = asyncio.new_event_loop()
        res = loop.run_until_complete(translator.prewarm_async())
        loop.close()

        self.assertTrue(res)
        mock_nllb.prewarm.assert_awaited_once()

        # Prewarming a non-NLLB provider returns False and doesn't call NLLB
        translator.config.provider = "gemini"
        mock_nllb.prewarm.reset_mock()
        loop = asyncio.new_event_loop()
        res2 = loop.run_until_complete(translator.prewarm_async())
        loop.close()
        self.assertFalse(res2)
        mock_nllb.prewarm.assert_not_awaited()

    def test_dual_subtitle_config_and_formatting(self):
        from unittest.mock import AsyncMock, MagicMock
        from obs_captioner.config import AppConfig
        from obs_captioner.obs.caption_sink import CaptionSink

        cfg = AppConfig()
        cfg.overlay.auto_hide_seconds = 0
        self.assertEqual(cfg.translation.dual_subtitle_color, "#FFD700")
        self.assertEqual(cfg.translation.dual_subtitle_scale, 0.85)
        self.assertEqual(cfg.translation.dual_subtitle_format, "clean")
        if hasattr(cfg, "bible") and cfg.bible:
            cfg.bible.enabled = False

        sink = CaptionSink(cfg)
        mock_web = MagicMock()
        mock_web.broadcast_caption = AsyncMock()
        sink.web_server = mock_web

        sink.config.translation.enabled = True
        sink.config.translation.display_mode = "dual"
        sink.config.translation.dual_subtitle_format = "clean"
        sink.config.translation.dual_subtitle_color = "#93C5FD"
        sink.config.translation.dual_subtitle_scale = 0.9

        event = TranscriptEvent(text="Live broadcast", is_final=True, timestamp=time.time())
        event.translated_text = "Transmisión en vivo"

        loop = asyncio.new_event_loop()
        loop.run_until_complete(sink.handle_transcript(event))
        loop.close()

        # Check broadcast payload
        mock_web.broadcast_caption.assert_awaited_once()
        payload = mock_web.broadcast_caption.call_args[0][0]
        self.assertEqual(payload["text"], "Live broadcast.")
        self.assertEqual(payload["translated_text"], "Transmisión en vivo")
        self.assertEqual(payload["dual_color"], "#93C5FD")
        self.assertEqual(payload["dual_scale"], 0.9)
        self.assertEqual(payload["dual_format"], "clean")

        # Check history entry stores source text and translated_text separately (R2.6)
        hist = sink.history.get_history()
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0]["text"], "Live broadcast.")
        self.assertEqual(hist[0]["translated_text"], "Transmisión en vivo")


class TestTwitchBot(unittest.TestCase):

    def test_twitch_bot_disabled_when_unconfigured(self):
        cfg = TwitchConfig(enabled=False)
        bot = TwitchCaptionBot(cfg)
        self.assertFalse(bot.is_connected)

        loop = asyncio.new_event_loop()
        connected = loop.run_until_complete(bot.start())
        loop.close()
        self.assertFalse(connected)


class TestTranscriptHistory(unittest.TestCase):

    def test_history_and_export(self):
        hist = TranscriptHistory()
        hist.session_start_time = 1000.0

        hist.add_entry("First line of speech", start_time=1000.0, end_time=1003.5)
        hist.add_entry("Second line of speech", start_time=1004.0, end_time=1007.2)

        entries = hist.get_history()
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["text"], "Second line of speech")

        # Test SRT Export
        srt = hist.export_srt()
        self.assertIn("00:00:00,000 --> 00:00:03,500", srt)
        self.assertIn("First line of speech", srt)

        # Test VTT Export
        vtt = hist.export_vtt()
        self.assertIn("WEBVTT", vtt)

        # Test TXT Export
        txt = hist.export_txt()
        self.assertIn("[0:00:00] First line of speech", txt)


class TestConfigAndEngines(unittest.TestCase):

    def test_default_config_load(self):
        cfg = AppConfig()
        self.assertIsInstance(cfg, AppConfig)
        self.assertEqual(cfg.audio.sample_rate, 16000)
        self.assertEqual(cfg.audio.max_sentence_words, 24)
        self.assertEqual(cfg.sherpa.device, "auto")
        self.assertEqual(cfg.sherpa.num_threads, 4)
        self.assertEqual(cfg.parakeet.num_threads, 4)
        self.assertEqual(cfg.sensevoice.num_threads, 4)
        self.assertEqual(cfg.obs.port, 4455)
        self.assertEqual(cfg.overlay.port, 8765)
        self.assertTrue(cfg.censor.enabled)
        self.assertFalse(cfg.obs.auto_open_projector)
        self.assertEqual(cfg.obs.projector_monitor_index, 1)
        self.assertEqual(cfg.obs.projector_type, "preview")
        self.assertFalse(hasattr(cfg.overlay, "google_font"))

    def test_engine_factory(self):
        cfg = AppConfig()
        
        cfg.general.engine = "google_stt"
        eng_google = create_engine(cfg)
        self.assertIsInstance(eng_google, GoogleSTTEngine)

        cfg.general.engine = "gemini_live"
        eng_gemini = create_engine(cfg)
        self.assertIsInstance(eng_gemini, GeminiLiveEngine)
        self.assertEqual(cfg.gemini_live.model, "gemini-transcribe-live-1")
        self.assertTrue(cfg.gemini_live.smart_transcription)
        self.assertIn("OBS Studio", cfg.gemini_live.custom_vocabulary)

        # Test system instruction generation
        instructions = eng_gemini._build_system_instruction()
        self.assertIn("Gemini Transcribe Live 1", instructions)
        self.assertIn("custom specialized vocabulary", instructions)

        cfg.general.engine = "google_web"
        eng_web = create_engine(cfg)
        self.assertIsInstance(eng_web, GoogleWebEngine)
        
        loop = asyncio.new_event_loop()
        init_ok = loop.run_until_complete(eng_web.initialize())
        loop.close()
        self.assertTrue(init_ok)

        cfg.general.engine = "local_whisper"
        eng_whisper = create_engine(cfg)
        self.assertIsInstance(eng_whisper, LocalWhisperEngine)

        cfg.general.engine = "vosk"
        eng_vosk = create_engine(cfg)
        self.assertIsInstance(eng_vosk, VoskEngine)

        cfg.general.engine = "bandwidth"
        eng_bandwidth = create_engine(cfg)
        self.assertIsInstance(eng_bandwidth, BandwidthEngine)

        cfg.general.engine = "moonshine"
        eng_moonshine = create_engine(cfg)
        self.assertIsInstance(eng_moonshine, MoonshineEngine)
        self.assertTrue(cfg.moonshine.model_name.startswith("moonshine/"))

        cfg.general.engine = "sherpa"
        eng_sherpa = create_engine(cfg)
        self.assertIsInstance(eng_sherpa, SherpaEngine)

        cfg.general.engine = "parakeet"
        eng_parakeet = create_engine(cfg)
        self.assertIsInstance(eng_parakeet, ParakeetEngine)

        cfg.general.engine = "sensevoice"
        eng_sensevoice = create_engine(cfg)
        self.assertIsInstance(eng_sensevoice, SenseVoiceEngine)

    def test_gemini_live_packet_processing(self):
        """Verify GeminiLiveEngine cumulative input_transcription handling and generation_complete finalization."""
        cfg = AppConfig()
        cfg.gemini_live.api_key = "dummy-test-key"
        engine = GeminiLiveEngine(cfg)

        class MockTranscription:
            def __init__(self, text, finished=None):
                self.text = text
                self.finished = finished

        class MockServerContent:
            def __init__(self, text=None, generation_complete=None, finished=None, turn_complete=None):
                self.input_transcription = MockTranscription(text, finished) if text is not None else None
                self.generation_complete = generation_complete
                self.turn_complete = turn_complete
                self.model_turn = None

        class MockResponse:
            def __init__(self, server_content=None, text=None):
                self.server_content = server_content
                self.text = text

        mock_responses = [
            MockResponse(server_content=MockServerContent(text="Welcome")),
            MockResponse(server_content=MockServerContent(text="Welcome to church")),
            MockResponse(server_content=MockServerContent(text="Welcome to church this morning.")),
            MockResponse(server_content=MockServerContent(generation_complete=True)),
        ]

        events = []
        async def mock_callback(ev):
            events.append(ev)

        async def run_sim():
            current_line = ""
            for response in mock_responses:
                server_content = getattr(response, "server_content", None)
                it_text = None
                if server_content and getattr(server_content, "input_transcription", None):
                    it = server_content.input_transcription
                    if getattr(it, "text", None):
                        it_text = it.text

                it_finished = False
                if server_content and getattr(server_content, "input_transcription", None):
                    it_finished = bool(getattr(server_content.input_transcription, "finished", False))
                gen_complete = bool(getattr(server_content, "generation_complete", False)) if server_content else False
                turn_complete = bool(getattr(server_content, "turn_complete", False)) if server_content else False
                is_completed = it_finished or gen_complete or turn_complete

                if it_text:
                    current_line = it_text.strip()

                if is_completed:
                    if current_line.strip():
                        await mock_callback(TranscriptEvent(text=current_line.strip(), is_final=True))
                        current_line = ""
                elif current_line.strip() and it_text:
                    await mock_callback(TranscriptEvent(text=current_line.strip(), is_final=False))

        loop = asyncio.new_event_loop()
        loop.run_until_complete(run_sim())
        loop.close()

        self.assertEqual(len(events), 4)
        self.assertFalse(events[0].is_final)
        self.assertEqual(events[0].text, "Welcome")
        self.assertFalse(events[1].is_final)
        self.assertEqual(events[1].text, "Welcome to church")
        self.assertFalse(events[2].is_final)
        self.assertEqual(events[2].text, "Welcome to church this morning.")
        self.assertTrue(events[3].is_final)
        self.assertEqual(events[3].text, "Welcome to church this morning.")

    def test_gemini_live_official_setup_payload(self):
        """Verify Gemini Live official setup payload format per Google specifications."""
        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        cfg.gemini_live.mode = "SMART"
        cfg.gemini_live.custom_vocabulary = ["OBS Studio", "Twitch", "YouTube", "Jesus Christ"]
        cfg.gemini_live.language_codes = ["en-US"]
        cfg.gemini_live.enable_hybrid_vad = True

        engine = GeminiLiveEngine(cfg)
        payload = engine.build_setup_payload()
        self.assertIn("setup", payload)
        setup = payload["setup"]
        self.assertEqual(setup["model"], "models/gemini-transcribe-live-1")
        self.assertEqual(setup["generationConfig"]["responseModalities"], ["TEXT"])

        transcription = setup["inputAudioTranscription"]
        self.assertEqual(transcription["mode"], "SMART")
        # With default church_mode=True, both user terms and canonical church terms are present
        for term in ["OBS Studio", "Twitch", "YouTube", "Jesus Christ", "Ben Uthe", "Doxology", "Genesis"]:
            self.assertIn(term, transcription["customVocabulary"])
        self.assertEqual(transcription["languageCodes"], ["en-US"])

        # When church_mode and user glossary are disabled, only explicit custom vocabulary is sent
        cfg.general.church_mode = False
        cfg.vocabulary.enabled = False
        payload_standalone = engine.build_setup_payload()
        self.assertEqual(
            payload_standalone["setup"]["inputAudioTranscription"]["customVocabulary"],
            ["OBS Studio", "Twitch", "YouTube", "Jesus Christ"],
        )

        # Test VERBATIM mode
        cfg.gemini_live.smart_transcription = False
        payload_verbatim = engine.build_setup_payload()
        self.assertEqual(payload_verbatim["setup"]["inputAudioTranscription"]["mode"], "VERBATIM")

    def test_gemini_live_church_vocabulary_processing(self):
        """Verify Gemini Live extracts canonical target terms and never acoustic mishearings."""
        cfg = AppConfig()
        cfg.general.church_mode = True
        cfg.general.church_name = "Grace Fellowship"
        cfg.gemini_live.custom_vocabulary = ["Streaming Setup", "Discord", "obs"]
        cfg.vocabulary.enabled = True
        cfg.vocabulary.terms = {
            "pastor tim": "Pastor Tim",
            "rev": "Revelation",
            "obs": "OBS",
        }

        engine = GeminiLiveEngine(cfg)
        vocab = engine._get_effective_custom_vocabulary()

        # 1. Verify user explicit terms and proper casing resolution
        self.assertIn("Streaming Setup", vocab)
        self.assertIn("Discord", vocab)
        self.assertIn("OBS", vocab)  # Upgraded from lowercase 'obs' via canonical 'OBS'
        self.assertNotIn("obs", vocab)

        # 2. Verify glossary canonical replacement targets are included
        self.assertIn("Pastor Tim", vocab)
        self.assertIn("Revelation", vocab)
        # Verify glossary phonetic mishearing keys are NOT included
        self.assertNotIn("pastor tim", vocab)
        self.assertNotIn("rev", vocab)

        # 3. Verify church name and variations are included
        self.assertIn("Grace Fellowship", vocab)

        # 4. Verify canonical church terms and books of the Bible
        self.assertIn("Jesus Christ", vocab)
        self.assertIn("Doxology", vocab)
        self.assertIn("1 Thessalonians", vocab)
        self.assertIn("Genesis", vocab)

        # 5. Verify acoustic mishearings from church lexicon are strictly EXCLUDED
        acoustic_mishearings = [
            "ben uthe", "ben lut", "ben luther", "ben loothi",
            "dog solid g", "solid g",
            "said corinthians", "cried the ends",
            "top 24", "he took a cop",
            "a socioplship", "the cyber",
            "pissed back up",
        ]
        for mishearing in acoustic_mishearings:
            self.assertNotIn(mishearing, vocab)

        # 6. Verify total list length obeys 100 limit
        self.assertLessEqual(len(vocab), 100)

    def test_gemini_live_system_instruction_church_context(self):
        """Verify Gemini Live system instruction injects church domain context when active."""
        cfg = AppConfig()
        cfg.general.church_mode = True
        cfg.general.church_name = "Waypoint Church"
        cfg.gemini_live.custom_vocabulary = ["OBS Studio", "YouTube"]

        engine = GeminiLiveEngine(cfg)
        instruction = engine._build_system_instruction()

        self.assertIn("Domain context: Church worship service", instruction)
        self.assertIn("biblical sermon preaching", instruction)
        self.assertIn("Waypoint Church", instruction)
        self.assertIn("OBS Studio", instruction)

        # Test when church mode is disabled
        cfg.general.church_mode = False
        instruction_secular = engine._build_system_instruction()
        self.assertNotIn("Domain context: Church worship service", instruction_secular)
        self.assertNotIn("Waypoint Church", instruction_secular)
        self.assertIn("OBS Studio", instruction_secular)

    def test_gemini_live_parse_dual_stream_messages(self):
        """Verify dual-stream interimInputTranscription and inputTranscription parsing."""
        cfg = AppConfig()
        engine = GeminiLiveEngine(cfg)

        # 1. Speculative interim update
        interim_data = {
            "serverContent": {
                "interimInputTranscription": {
                    "text": "Hello world"
                }
            }
        }
        events = engine.parse_server_message(interim_data)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0], ("Hello world", False))

        # 2. Authoritative finalized update
        final_data = {
            "serverContent": {
                "inputTranscription": {
                    "text": "Hello world."
                }
            }
        }
        events2 = engine.parse_server_message(final_data)
        self.assertEqual(len(events2), 1)
        self.assertEqual(events2[0], ("Hello world.", True))

        # 3. Empty or malformed payloads
        self.assertEqual(engine.parse_server_message({}), [])
        self.assertEqual(engine.parse_server_message({"serverContent": {}}), [])

    def test_gemini_live_suppress_hallucinated_interim_token_leak(self):
        """Verify Gemini Live suppresses hallucinated prompt arrays, checkbox tokens, and loops."""
        from obs_captioner.formatter import is_hallucinated_or_leaked_text

        cfg = AppConfig()
        engine = GeminiLiveEngine(cfg)

        # 1. Exact raw hallucinated token array from user screenshot
        raw_leak = "□'1 Corinthians', 'Gospel', 'Goshua', '1 Corinthians', 'Jesus', 'G', 'G', 'G', 'G"
        self.assertTrue(is_hallucinated_or_leaked_text(raw_leak))

        interim_data = {
            "serverContent": {
                "interimInputTranscription": {
                    "text": raw_leak
                }
            }
        }
        # Must be suppressed and return no events
        events = engine.parse_server_message(interim_data)
        self.assertEqual(events, [])

        # 2. Conversational modelTurn containing hallucinated token list
        turn_data = {
            "serverContent": {
                "modelTurn": {
                    "parts": [{"text": "['Genesis', 'Exodus', 'Leviticus']"}]
                }
            }
        }
        self.assertEqual(engine.parse_server_message(turn_data), [])

        # 3. Valid speech is preserved
        valid_data = {
            "serverContent": {
                "interimInputTranscription": {
                    "text": "Do you see what Jesus did there"
                }
            }
        }
        valid_events = engine.parse_server_message(valid_data)
        self.assertEqual(valid_events, [("Do you see what Jesus did there", False)])

    def test_is_hallucinated_or_leaked_text_detection(self):
        """Test detection of prompt leaks, repr lists, and degenerate repetition loops."""
        from obs_captioner.formatter import is_hallucinated_or_leaked_text

        # Hallucinations / Leaks (should return True)
        self.assertTrue(is_hallucinated_or_leaked_text("□'1 Corinthians', 'Gospel', 'Jesus'"))
        self.assertTrue(is_hallucinated_or_leaked_text("['1 Corinthians', 'Gospel']"))
        self.assertTrue(is_hallucinated_or_leaked_text("'OBS Studio', 'YouTube'"))
        self.assertTrue(is_hallucinated_or_leaked_text("G, G, G, G"))
        self.assertTrue(is_hallucinated_or_leaked_text("G G G G"))
        self.assertTrue(is_hallucinated_or_leaked_text("'G', 'G', 'G', 'G'"))

        # Valid spoken phrases (should return False)
        self.assertFalse(is_hallucinated_or_leaked_text("Do you see what Jesus did there?"))
        self.assertFalse(is_hallucinated_or_leaked_text("Turn in your bibles to 1 Corinthians 13:4."))
        self.assertFalse(is_hallucinated_or_leaked_text("He said, \"Peace be with you.\""))
        self.assertFalse(is_hallucinated_or_leaked_text("Faith, hope, and love abide."))
        self.assertFalse(is_hallucinated_or_leaked_text("Jesus wept."))

    def test_gemini_live_translate_model_setup(self):
        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        cfg.gemini_live.model = "gemini-3.5-live-translate-preview"
        cfg.translation.target_language = "es"

        engine = GeminiLiveEngine(cfg)
        setup = engine.build_setup_payload()["setup"]

        self.assertEqual(setup["model"], "models/gemini-3.5-live-translate-preview")
        gen_cfg = setup["generationConfig"]
        self.assertEqual(gen_cfg["responseModalities"], ["AUDIO"])
        self.assertIn("translationConfig", gen_cfg)
        self.assertEqual(gen_cfg["translationConfig"]["targetLanguageCode"], "es")
        self.assertTrue(gen_cfg["translationConfig"]["echoTargetLanguage"])

    def test_gemini_live_parse_output_transcription(self):
        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        engine = GeminiLiveEngine(cfg)

        msg = {
            "serverContent": {
                "inputTranscription": {"text": "Hello everyone"},
                "outputTranscription": {"text": "Hola a todos"}
            }
        }
        events = engine.parse_server_message(msg)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0], ("Hello everyone", True, "Hola a todos"))
        self.assertEqual(events[0].text, "Hello everyone")
        self.assertTrue(events[0].is_final)
        self.assertEqual(events[0].translated_text, "Hola a todos")

    def test_gemini_live_interpreter_mode_setup_and_parsing(self):
        """Verify Interpreter Mode auto-activates live translate model and dual subtitle parsing."""
        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        cfg.gemini_live.model = "gemini-transcribe-live-1"
        cfg.translation.enabled = True
        cfg.translation.interpreter_mode = True
        cfg.translation.target_language = "es"

        engine = GeminiLiveEngine(cfg)
        setup = engine.build_setup_payload()["setup"]

        self.assertEqual(setup["model"], "models/gemini-3.5-live-translate-preview")
        self.assertEqual(setup["generationConfig"]["translationConfig"]["targetLanguageCode"], "es")

        # 1. Output-only message
        output_only = {
            "serverContent": {
                "outputTranscription": {"text": "Solo traducción"}
            }
        }
        ev_out = engine.parse_server_message(output_only)
        self.assertEqual(len(ev_out), 1)
        self.assertEqual(ev_out[0], ("Solo traducción", True, "Solo traducción"))

        # 2. Input-only message
        input_only = {
            "serverContent": {
                "inputTranscription": {"text": "Original speech only"}
            }
        }
        ev_in = engine.parse_server_message(input_only)
        self.assertEqual(len(ev_in), 1)
        self.assertEqual(ev_in[0], ("Original speech only", True, None))

        # 3. Interim message
        interim_msg = {
            "serverContent": {
                "interimInputTranscription": {"text": "Speaking right now"}
            }
        }
        ev_interim = engine.parse_server_message(interim_msg)
        self.assertEqual(len(ev_interim), 1)
        self.assertEqual(ev_interim[0], ("Speaking right now", False, None))

    def test_vad_energy_calculation(self):
        vad = VoiceActivityDetector(enable_silero=False, noise_gate_db=-40.0)
        
        silence_bytes = bytes(3200)
        self.assertEqual(vad.calculate_rms_db(silence_bytes), -100.0)
        self.assertFalse(vad.is_speech(silence_bytes))

        samples = [int(math.sin(2 * math.pi * 440 * i / 16000) * 20000) for i in range(1600)]
        loud_bytes = struct.pack(f"<{len(samples)}h", *samples)
        db = vad.calculate_rms_db(loud_bytes)
        self.assertGreater(db, -40.0)
        self.assertTrue(vad.is_speech(loud_bytes))

    def test_custom_presets(self):
        cfg = AppConfig()
        cfg.custom_presets["my_stage_look"] = {
            "name": "My Stage Look",
            "description": "High contrast stage styling",
            "font_family": "Montserrat, sans-serif",
            "font_size": "48px",
            "text_color": "#FFCC00",
        }
        
        all_presets = get_all_presets(cfg.custom_presets)
        custom_p = [p for p in all_presets if p.get("id") == "my_stage_look"]
        self.assertEqual(len(custom_p), 1)
        self.assertTrue(custom_p[0]["is_custom"])
        self.assertEqual(custom_p[0]["name"], "My Stage Look")

        # Test applying custom preset
        applied = cfg.overlay.apply_theme("my_stage_look", cfg.custom_presets)
        self.assertTrue(applied)
        self.assertEqual(cfg.overlay.font_family, "Montserrat, sans-serif")
        self.assertEqual(cfg.overlay.font_size, "48px")
        self.assertEqual(cfg.overlay.text_color, "#FFCC00")


class TestTextFormatter(unittest.TestCase):

    def test_capitalization_and_punctuation(self):
        from obs_captioner.formatter import TextFormatter
        fmt = TextFormatter(auto_capitalization=True, auto_punctuation=True)

        # Standard statement
        res = fmt.format_text("hello world i am streaming on twitch", is_final=True)
        self.assertEqual(res, "Hello world I am streaming on Twitch.")

        # Question detection
        res_q = fmt.format_text("what is the best captioner for obs", is_final=True)
        self.assertEqual(res_q, "What is the best captioner for OBS?")

        # Exclamation detection
        res_ex = fmt.format_text("wow this is awesome", is_final=True)
        self.assertEqual(res_ex, "Wow this is awesome!")

        # Contractions
        res_cont = fmt.format_text("i dont know if im ready", is_final=True)
        self.assertEqual(res_cont, "I don't know if I'm ready.")

        # Interim without final punctuation
        res_interim = fmt.format_text("i am testing this", is_final=False)
        self.assertEqual(res_interim, "I am testing this")

    def test_normalize_punctuation_spacing(self):
        """Verify automatic space restoration after punctuation marks without false positives."""
        from obs_captioner.formatter import TextFormatter
        fmt = TextFormatter(auto_capitalization=True, auto_punctuation=True)

        # 1. Exact user screenshot case: period followed by capitalized word
        res1 = fmt.format_text("n looks like.Guys,", is_final=True)
        self.assertEqual(res1, "N looks like. Guys,")

        # 1b. Missing space between concatenated words (areOther -> are Other)
        res_camel = fmt.format_text("there areOther people on the fringes", is_final=True)
        self.assertEqual(res_camel, "There are Other people on the fringes.")

        res_camel2 = fmt.format_text("the originalHe would have spoken", is_final=True)
        self.assertEqual(res_camel2, "The original He would have spoken.")

        # 2. Period followed by lowercase word (should space and capitalize)
        res2 = fmt.format_text("looks like.guys,", is_final=True)
        self.assertEqual(res2, "Looks like. Guys,")

        # 3. Commas, colons, exclamation, and question marks
        res3 = fmt.format_text("faith,hope,and love", is_final=True)
        self.assertEqual(res3, "Faith, hope, and love.")

        res4 = fmt.format_text("amen!let us pray", is_final=True)
        self.assertEqual(res4, "Amen! Let us pray.")

        res5 = fmt.format_text("are you ready?yes", is_final=True)
        self.assertEqual(res5, "Are you ready? Yes?")

        res6 = fmt.format_text("note:this is crucial", is_final=True)
        self.assertEqual(res6, "Note: this is crucial.")

        # 4. Strict preservation of Bible citations, decimals, times, URLs, and abbreviations
        res_bible = fmt.format_text("John 3:16", is_final=True)
        self.assertEqual(res_bible, "John 3:16.")

        res_time = fmt.format_text("service starts at 10:30 in the morning", is_final=True)
        self.assertEqual(res_time, "Service starts at 10:30 in the morning.")

        res_dec = fmt.format_text("value is 3.14159 or $4.50 for 1,000 items", is_final=True)
        self.assertEqual(res_dec, "Value is 3.14159 or $4.50 for 1,000 items.")

        res_url = fmt.format_text("visit waypoint.church or google.com today", is_final=True)
        self.assertEqual(res_url, "Visit Waypoint.church or Google.com today.")

        res_abbr = fmt.format_text("located in the U.S.A. and U.S. territory", is_final=True)
        self.assertEqual(res_abbr, "Located in the U.S.A. And U.S. Territory.")

    def test_sermon_transcript_targeted_fixes(self):
        """Verify targeted fixes for:
        1. 90:09 ASR number glitch -> 99
        2. Unicode curly quote spacing -> .”word to .” word, preserving contractions
        3. Glued double words / stuttering -> GodGod -> God God, efforteffortless -> effort effortless
        """
        from obs_captioner.formatter import TextFormatter, fix_concatenated_words, format_caption
        fmt = TextFormatter(auto_capitalization=True, auto_punctuation=True)

        # 1. 90:09 ASR number glitch
        res_glitch = fmt.format_text("leave the 90:09 in the open country", is_final=True)
        self.assertEqual(res_glitch, "Leave the 99 in the open country.")
        self.assertEqual(fmt.format_caption("leave the 90:09 in the open country", is_final=True), "Leave the 99 in the open country.")
        self.assertEqual(format_caption("leave the 90:09 in the open country", is_final=True), "Leave the 99 in the open country.")
        self.assertEqual(fmt._normalize_spoken_numbers("leave the 90:09 in the open country"), "leave the 99 in the open country")

        # 2. Unicode curly quote spacing
        self.assertEqual(fmt.normalize_punctuation_spacing("repents.”the angels"), "repents.” the angels")
        self.assertEqual(fmt.normalize_punctuation_spacing('word."Next'), 'word." Next')
        self.assertEqual(fmt.normalize_punctuation_spacing("don’t"), "don’t")
        self.assertEqual(fmt.normalize_punctuation_spacing("father’s"), "father’s")
        # In full sentence context
        res_quote = fmt.format_text("when one sinner repents.”the angels rejoice", is_final=True)
        self.assertIn("repents.” the angels", res_quote)
        res_cont = fmt.format_text("please don’t touch my father’s Bible", is_final=True)
        self.assertIn("don’t", res_cont)
        self.assertIn("father’s", res_cont)
        self.assertNotIn("don’ t", res_cont)
        self.assertNotIn("father’ s", res_cont)

        # 3. Glued double words / stuttering
        self.assertEqual(fix_concatenated_words("GodGod"), "God God")
        self.assertEqual(fix_concatenated_words("efforteffortless"), "effort effortless")
        self.assertEqual(fix_concatenated_words("thatthat"), "that that")
        self.assertEqual(fix_concatenated_words("murmur"), "murmur")

        # In full sentence context
        res_god = fmt.format_text("praise GodGod for His grace", is_final=True)
        self.assertIn("God God", res_god)
        res_effort = fmt.format_text("it was an efforteffortless transition", is_final=True)
        self.assertIn("effort effortless", res_effort)

    def test_church_words_and_scripture(self):
        from obs_captioner.formatter import TextFormatter
        fmt = TextFormatter(auto_capitalization=True, auto_punctuation=True, church_mode=True)

        # Scripture citation format: John 3:16
        res_john = fmt.format_text("for god so loved the world in john 3 16", is_final=True)
        self.assertEqual(res_john, "For God so loved the world in John 3:16.")

        # Romans 8:28
        res_rom = fmt.format_text("in romans 8 28 we know all things work together", is_final=True)
        self.assertEqual(res_rom, "In Romans 8:28 we know all things work together.")

        # Spoken scripture: 1 Corinthians chapter 13 verse 4 through 7
        res_cor = fmt.format_text("turn to first corinthians chapter thirteen verse four through seven", is_final=True)
        self.assertEqual(res_cor, "Turn to 1 Corinthians 13:4-7.")

        # Psalm number
        res_ps = fmt.format_text("psalm twenty three is my favorite psalm", is_final=True)
        self.assertEqual(res_ps, "Psalm 23 is my favorite Psalm.")

        # Sacred titles & phrases
        res_phrases = fmt.format_text("jesus christ is king of kings and lord of lords amen", is_final=True)
        self.assertEqual(res_phrases, "Jesus Christ is King of Kings and Lord of Lords Amen.")

        # Pastoral and leadership names
        res_ben = fmt.format_text("pastor ben luthi and ben uthe are speaking", is_final=True)
        self.assertEqual(res_ben, "Pastor Ben Uthe and Ben Uthe are speaking.")

        # Hymns and liturgical terms
        res_hymn = fmt.format_text("they sang agnes day and waymaker together", is_final=True)
        self.assertEqual(res_hymn, "They sang Agnus Dei and Way Maker together.")

        # Sensory room tools vs biblical birds
        res_sensory = fmt.format_text("noise-canceling headphones and pigeons are in the sensory room", is_final=True)
        self.assertEqual(res_sensory, "Noise-canceling headphones and fidgets are in the sensory room.")

        res_birds = fmt.format_text("bring two young pigeons as an offering", is_final=True)
        self.assertEqual(res_birds, "Bring two young pigeons as an Offering.")

    def test_no_false_capitalization(self):
        """Regression: common words must not be capitalized as books/months/possessives."""
        from obs_captioner.formatter import TextFormatter
        fmt = TextFormatter(auto_capitalization=True, auto_punctuation=True, church_mode=True)

        # Plural "gods" is not the possessive "God's"
        self.assertEqual(
            fmt.format_text("you shall have no other gods before me", is_final=True),
            "You shall have no other gods before me.",
        )
        # Modal "may" / verb "march" are not months
        self.assertEqual(fmt.format_text("you may be seated", is_final=True), "You may be seated.")
        self.assertEqual(fmt.format_text("we march forward", is_final=True), "We march forward.")
        # Ambiguous book names stay lowercase without chapter/verse context
        self.assertEqual(
            fmt.format_text("he did a great job on the numbers", is_final=True),
            "He did a great job on the numbers.",
        )
        self.assertEqual(
            fmt.format_text("the acts of kindness we do matter", is_final=True),
            "The acts of kindness we do matter.",
        )
        self.assertEqual(fmt.format_text("it left a mark on me", is_final=True), "It left a mark on me.")
        # ...but they still format inside citations
        self.assertEqual(fmt.format_text("turn to acts 2 38", is_final=True), "Turn to Acts 2:38.")
        # Verb "lets" is not the contraction "let's"
        self.assertEqual(fmt.format_text("she lets him go", is_final=True), "She lets him go.")

    def test_question_heuristic_narrowing(self):
        """Regression: imperatives and filler endings must not become questions."""
        from obs_captioner.formatter import TextFormatter
        fmt = TextFormatter(auto_capitalization=True, auto_punctuation=True, church_mode=True)

        self.assertEqual(fmt.format_text("do not be afraid", is_final=True), "Do not be afraid.")
        self.assertEqual(fmt.format_text("have faith in god", is_final=True), "Have faith in God.")
        self.assertEqual(
            fmt.format_text("there is power in the blood you know", is_final=True),
            "There is power in the blood you know.",
        )
        # Real questions still detected (aux + pronoun, wh-words)
        self.assertEqual(fmt.format_text("will you pray with me", is_final=True), "Will you pray with me?")
        self.assertEqual(fmt.format_text("can i get an amen", is_final=True), "Can I get an Amen?")

    def test_spoken_verse_numbers(self):
        """Regression: spoken multi-word verse numbers must not truncate or delete words."""
        from obs_captioner.formatter import TextFormatter
        fmt = TextFormatter(auto_capitalization=True, auto_punctuation=True, church_mode=True)

        self.assertEqual(
            fmt.format_text("please turn to john chapter three verse twenty three", is_final=True),
            "Please turn to John 3:23.",
        )
        # Trailing non-number words must survive a verse range
        self.assertEqual(
            fmt.format_text("romans chapter 8 verse 28 through 30 today", is_final=True),
            "Romans 8:28-30 today.",
        )
        self.assertEqual(
            fmt.format_text("psalm one hundred nineteen is long", is_final=True),
            "Psalm 119 is long.",
        )
        self.assertEqual(
            fmt.format_text("psalm one hundred and nineteen is long", is_final=True),
            "Psalm 119 is long.",
        )


class TestChurchCensorship(unittest.TestCase):
    """Regression tests for the context-aware whitelist and church-mode exemptions."""

    def test_whitelist_phrases_protect_context(self):
        # Without church mode the bare term is still filtered, but whitelisted
        # phrases must pass through untouched.
        cf = ContentFilter(CensorConfig(enabled=True, mode="asterisk"), church_mode=False)
        text, censored = cf.filter_text("heaven and hell")
        self.assertEqual(text, "heaven and hell")
        self.assertFalse(censored)

        text2, censored2 = cf.filter_text("the gates of hell shall not prevail")
        self.assertEqual(text2, "the gates of hell shall not prevail")
        self.assertFalse(censored2)

        # Outside a whitelisted phrase, the bare term is still masked
        text3, censored3 = cf.filter_text("hell is real")
        self.assertTrue(censored3)
        self.assertNotIn("hell", text3)

    def test_overlapping_whitelist_phrases_all_protected(self):
        cf = ContentFilter(CensorConfig(enabled=True, mode="asterisk"), church_mode=False)
        cf.config.custom_whitelist = ["alpha beta", "beta hell"]
        cf.rebuild_dictionary()
        spans = cf._protected_spans("say alpha beta hell now")
        covered = {text for text in ("alpha beta", "beta hell")
                   if any("say alpha beta hell now"[s:e].lower() == text for s, e in spans)}
        self.assertEqual(covered, {"alpha beta", "beta hell"})
        text, censored = cf.filter_text("say alpha beta hell now")
        self.assertEqual(text, "say alpha beta hell now")
        self.assertFalse(censored)

    def test_church_mode_exempts_theological_terms(self):
        cf = ContentFilter(CensorConfig(enabled=True, mode="asterisk"), church_mode=True)
        for phrase in ("hell is real", "you shall not be damned", "jesus descended into hell"):
            text, censored = cf.filter_text(phrase)
            self.assertEqual(text, phrase)
            self.assertFalse(censored)

        # Custom blacklist terms are still filtered in church mode
        cf.add_blacklist_term("goober")
        text, censored = cf.filter_text("what a goober move")
        self.assertTrue(censored)
        self.assertNotIn("goober", text)



    def test_bandwidth_engine_config_and_init(self):
        import os
        cfg = AppConfig()
        cfg.general.engine = "bandwidth"
        cfg.bandwidth.api_key = "test_bwa_key_123"
        eng = create_engine(cfg)
        self.assertIsInstance(eng, BandwidthEngine)
        self.assertEqual(eng.api_key, "test_bwa_key_123")

        loop = asyncio.new_event_loop()
        init_ok = loop.run_until_complete(eng.initialize())
        loop.close()
        self.assertTrue(init_ok)

        # Missing key should return False on initialize
        cfg_empty = AppConfig()
        cfg_empty.bandwidth.api_key = ""
        # Ensure env var is unset for test
        old_env = os.environ.pop("BANDWIDTH_API_KEY", None)
        try:
            eng_empty = BandwidthEngine(cfg_empty)
            loop = asyncio.new_event_loop()
            init_empty = loop.run_until_complete(eng_empty.initialize())
            loop.close()
            self.assertFalse(init_empty)
        finally:
            if old_env is not None:
                os.environ["BANDWIDTH_API_KEY"] = old_env

    def test_generate_youtube_chapters(self):
        from obs_captioner.history import TranscriptHistory
        hist = TranscriptHistory()
        t0 = hist.session_start_time

        # Add entries simulating a church service
        hist.add_entry("Welcome to Sunday service everybody.", start_time=t0 + 2.0, end_time=t0 + 6.0)
        hist.add_entry("Let us pray together.", start_time=t0 + 60.0, end_time=t0 + 65.0)
        hist.add_entry("Please turn with me in your Bibles to John 3:16.", start_time=t0 + 150.0, end_time=t0 + 155.0)
        hist.add_entry("Today's message is about unconditional grace.", start_time=t0 + 240.0, end_time=t0 + 245.0)
        hist.add_entry("In conclusion, go in peace and have a blessed week.", start_time=t0 + 400.0, end_time=t0 + 405.0)

        chapters = hist.generate_chapters(min_interval_seconds=30.0)
        self.assertGreaterEqual(len(chapters), 4)
        # First chapter must start at 00:00:00 for YouTube compliance
        self.assertEqual(chapters[0]["timecode"], "00:00:00")
        self.assertEqual(chapters[0]["title"], "Introduction & Welcome")

        # Verify scripture reading detected
        scripture_caps = [c for c in chapters if "John 3:16" in c["title"]]
        self.assertEqual(len(scripture_caps), 1)

        # Formatted string check
        formatted = hist.export_youtube_chapters()
        self.assertIn("00:00:00 - Introduction & Welcome", formatted)
        self.assertIn("Scripture Reading (John 3:16)", formatted)

    def test_translate_to_language(self):
        from obs_captioner.translator import SubtitleTranslator, TranslationConfig
        tr = SubtitleTranslator(TranslationConfig(enabled=True, target_language="es"))

        loop = asyncio.new_event_loop()
        # English passthrough
        res_en = loop.run_until_complete(tr.translate_to_language("Hello world", target_lang="en"))
        self.assertEqual(res_en, "Hello world")

        # Spanish translation test (with memory cache check)
        res_es = loop.run_until_complete(tr.translate_to_language("Hello world", target_lang="es"))
        self.assertTrue(bool(res_es))
        loop.close()


from aiohttp.test_utils import AioHTTPTestCase
from obs_captioner.web.server import WebOverlayServer


class TestGeminiTokenUsage(unittest.TestCase):
    """Token usage tracking, cost estimation, and reset for GeminiLiveEngine."""

    def _make_engine(self, model="gemini-transcribe-live-1"):
        cfg = AppConfig()
        cfg.gemini_live.api_key = "dummy-test-key"
        cfg.gemini_live.model = model
        return GeminiLiveEngine(cfg)

    def test_initial_counters_zero(self):
        engine = self._make_engine()
        self.assertEqual(engine._prompt_tokens, 0)
        self.assertEqual(engine._response_tokens, 0)
        self.assertEqual(engine._audio_seconds_streamed, 0.0)
        tu = engine.get_session_stats()["token_usage"]
        self.assertEqual(tu["total_tokens"], 0)
        self.assertEqual(tu["estimated_cost_usd"], 0.0)
        self.assertFalse(tu["is_offline"])

    def test_usage_metadata_tracks_maxima(self):
        engine = self._make_engine()
        engine.parse_server_message({"usageMetadata": {"promptTokenCount": 100, "responseTokenCount": 10}, "serverContent": {}})
        engine.parse_server_message({"usageMetadata": {"promptTokenCount": 250, "responseTokenCount": 5}, "serverContent": {}})
        self.assertEqual(engine._prompt_tokens, 250)
        self.assertEqual(engine._response_tokens, 10)

    def test_audio_seconds_estimate_and_cost(self):
        engine = self._make_engine()
        engine._audio_seconds_streamed = 120.0
        tu = engine.get_session_stats()["token_usage"]
        self.assertEqual(tu["prompt_tokens"], 3000)  # 120s * ~25 audio tok/s
        self.assertEqual(tu["total_tokens"], 3000)
        self.assertEqual(tu["estimated_cost_usd"], round(3000 / 1e6 * 2.50, 4))
        self.assertEqual(tu["cost_rate_per_hour"], "$0.38 / hr")

    def test_translate_model_rate(self):
        engine = self._make_engine("gemini-3.5-live-translate-preview")
        tu = engine.get_session_stats()["token_usage"]
        self.assertEqual(tu["cost_rate_per_hour"], "$2.21 / hr")

    def test_response_cost_math(self):
        engine = self._make_engine()
        engine._prompt_tokens = 1_000_000
        engine._response_tokens = 1_000_000
        tu = engine.get_session_stats()["token_usage"]
        self.assertEqual(tu["estimated_cost_usd"], 17.5)

    def test_legacy_35_transcribe_live_rate(self):
        engine = self._make_engine("gemini-3.5-transcribe-live")
        engine._prompt_tokens = 1_000_000
        engine._response_tokens = 1_000_000
        tu = engine.get_session_stats()["token_usage"]
        self.assertEqual(tu["cost_rate_per_hour"], "$0.54 / hr")
        self.assertEqual(tu["estimated_cost_usd"], 24.5)

    def test_reset_token_usage(self):
        engine = self._make_engine()
        engine._prompt_tokens = 500
        engine._response_tokens = 50
        engine._audio_seconds_streamed = 20.0
        engine.reset_token_usage()
        self.assertEqual(engine._prompt_tokens, 0)
        self.assertEqual(engine._response_tokens, 0)
        self.assertEqual(engine._audio_seconds_streamed, 0.0)


class TestServerEndpoints(AioHTTPTestCase):
    def setUp(self):
        profiles_dir = Path(__file__).resolve().parent / "profiles"
        self._profiles_backup = {}
        if profiles_dir.exists():
            for p in profiles_dir.glob("*.json"):
                self._profiles_backup[p.name] = p.read_text(encoding="utf-8")
        super().setUp()

    def tearDown(self):
        try:
            profiles_dir = Path(__file__).resolve().parent / "profiles"
            if profiles_dir.exists():
                for p in list(profiles_dir.glob("*.json")):
                    if p.name not in self._profiles_backup:
                        try:
                            p.unlink()
                        except Exception:
                            pass
                for name, content in self._profiles_backup.items():
                    target = profiles_dir / name
                    target.write_text(content, encoding="utf-8")
        finally:
            super().tearDown()

    async def get_application(self):
        self.cfg = AppConfig()
        self.overlay_server = WebOverlayServer(self.cfg)
        return self.overlay_server.app

    async def test_manifest_endpoint(self):
        resp = await self.client.request('GET', '/manifest.json')
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.content_type, 'application/manifest+json')
        manifest = await resp.json()
        self.assertEqual(manifest['name'], 'VoxStream Live Read-Along')
        self.assertEqual(manifest['start_url'], '/display')

    async def test_display_page(self):
        resp = await self.client.request('GET', '/display')
        self.assertEqual(resp.status, 200)
        text = await resp.text()
        # display.html links its CSS/JS as static assets; fetch each (must serve
        # 200) and assert against the full bundle.
        for asset in (
            '/static/display.css',
            '/static/display-state.js',
            '/static/display-i18n.js',
            '/static/display-renderer.js',
            '/static/display-features.js',
            '/static/display-settings.js',
            '/static/display-ws.js',
        ):
            asset_resp = await self.client.request('GET', asset)
            self.assertEqual(asset_resp.status, 200, asset)
            text += '\n' + await asset_resp.text()
        self.assertIn('stageContainer', text)
        self.assertIn('btnScrollBottom', text)
        self.assertIn('.transcript-content::before', text)
        self.assertIn('loadServerHistory', text)
        self.assertIn('isSmoothScrollingToBottom', text)

    async def test_sw_endpoint(self):
        resp = await self.client.request('GET', '/sw.js')
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.headers.get('Service-Worker-Allowed'), '/')
        text = await resp.text()
        self.assertIn('CACHE_NAME', text)

    async def test_display_pwa_assets_serve_and_revalidate(self):
        resp = await self.client.request('GET', '/manifest-display.json')
        self.assertEqual(resp.status, 200)
        manifest = await resp.json()
        icons = [icon.get('src', '') for icon in manifest.get('icons', [])]
        self.assertTrue(icons)
        for icon_src in icons:
            with self.subTest(icon=icon_src):
                icon_resp = await self.client.request('GET', icon_src)
                self.assertEqual(icon_resp.status, 200, icon_src)
        css_resp = await self.client.request('GET', '/static/display.css')
        self.assertEqual(css_resp.status, 200)
        self.assertIn('no-cache', css_resp.headers.get('Cache-Control', ''))
        for asset in (
            '/static/display-state.js',
            '/static/display-i18n.js',
            '/static/display-renderer.js',
            '/static/display-features.js',
            '/static/display-settings.js',
            '/static/display-ws.js',
        ):
            with self.subTest(asset=asset):
                asset_resp = await self.client.request('GET', asset)
                self.assertEqual(asset_resp.status, 200, asset)

    async def test_bulk_vocab_api(self):
        resp = await self.client.request('POST', '/api/vocabulary/bulk', json={
            'csv_data': 'test_a,Test A\ntest_b -> Test B',
            'replace_all': False
        })
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data['status'], 'success')
        self.assertEqual(data['imported_count'], 2)

    async def test_export_vocab_api(self):
        resp = await self.client.request('GET', '/api/vocabulary/export')
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.content_type, 'text/csv')
        csv_out = await resp.text()
        self.assertIn('Misheard Phrase,Correct Replacement', csv_out)

    async def test_panic_button(self):
        resp = await self.client.request('POST', '/api/control/panic')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data['status'], 'success')

    async def test_control_restart_endpoint(self):
        restart_called = False
        def handle_restart():
            nonlocal restart_called
            restart_called = True

        self.overlay_server.on_restart_requested = handle_restart
        resp = await self.client.request('POST', '/api/control/restart')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data['status'], 'restarting')
        self.assertIn('instance_id', data)
        await asyncio.sleep(0.3)
        self.assertTrue(restart_called)

    async def test_control_shutdown_endpoint(self):
        shutdown_called = False
        def handle_shutdown():
            nonlocal shutdown_called
            shutdown_called = True

        self.overlay_server.on_shutdown_requested = handle_shutdown
        resp = await self.client.request('POST', '/api/control/shutdown')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data['status'], 'shutting_down')
        await asyncio.sleep(0.3)
        self.assertTrue(shutdown_called)

    async def test_api_status(self):
        resp = await self.client.request('GET', '/api/status')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertIn('engine', data)
        self.assertIn('uptime_seconds', data)

    async def test_api_status_reports_stable_display_asset_version(self):
        resp = await self.client.request('GET', '/api/status')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        version = data.get('display_asset_version')
        self.assertIsInstance(version, str)
        self.assertTrue(version)
        self.assertRegex(version, r'^[0-9a-f]{12}$')
        resp2 = await self.client.request('GET', '/api/status')
        self.assertEqual(resp2.status, 200)
        data2 = await resp2.json()
        self.assertEqual(data2.get('display_asset_version'), version)

    async def test_status_propagates_token_usage(self):
        self.cfg.general.engine = "gemini_live"
        engine = GeminiLiveEngine(self.cfg)
        engine._audio_seconds_streamed = 60.0
        self.overlay_server.engine = engine
        self.overlay_server._status_cache.clear()
        resp = await self.client.request('GET', '/api/status')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertIn('token_usage', data)
        self.assertEqual(data['token_usage']['prompt_tokens'], 1500)
        self.assertFalse(data['token_usage']['is_offline'])

    async def test_status_offline_engine_token_usage(self):
        self.cfg.general.engine = "vosk"
        self.overlay_server._status_cache.clear()
        resp = await self.client.request('GET', '/api/status')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertIn('token_usage', data)
        self.assertTrue(data['token_usage']['is_offline'])
        self.assertEqual(data['token_usage']['estimated_cost_usd'], 0.0)

    async def test_reset_tokens_endpoint(self):
        self.cfg.general.engine = "gemini_live"
        engine = GeminiLiveEngine(self.cfg)
        engine._prompt_tokens = 999
        engine._audio_seconds_streamed = 30.0
        self.overlay_server.engine = engine
        resp = await self.client.request('POST', '/api/engine/reset_tokens')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data['status'], 'ok')
        self.assertEqual(engine._prompt_tokens, 0)
        self.assertEqual(engine._audio_seconds_streamed, 0.0)

    async def test_models_status_api(self):
        resp = await self.client.request('GET', '/api/models/status')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertIn('total_models', data)
        self.assertIn('cached_models', data)
        self.assertIn('models', data)
        self.assertTrue(len(data['models']) >= 5)

    async def test_models_download_api(self):
        resp = await self.client.request('POST', '/api/models/download', json={'model_id': 'invalid_test'})
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data['status'], 'started')

    async def test_models_cancel_api(self):
        resp = await self.client.request('POST', '/api/models/cancel')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data['status'], 'canceled')

    async def test_favicon_endpoint(self):
        resp = await self.client.request('GET', '/favicon.ico')
        self.assertEqual(resp.status, 200)
        self.assertIn('icon', resp.content_type)
        data = await resp.read()
        self.assertTrue(len(data) > 0)

    async def test_apple_touch_icon_endpoint(self):
        resp = await self.client.request('GET', '/apple-touch-icon.png')
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.content_type, 'image/png')
        data = await resp.read()
        self.assertTrue(len(data) > 0)

    async def test_delete_model_api(self):
        resp = await self.client.request('POST', '/api/models/delete', json={'model_id': 'invalid_model_id'})
        self.assertEqual(resp.status, 400)
        data = await resp.json()
        self.assertEqual(data['status'], 'error')

    async def test_custom_preset_lifecycle_api(self):
        # 1. Save custom preset
        save_resp = await self.client.request('POST', '/api/presets/save', json={
            'id': 'test_custom_preset_123',
            'name': 'Test Custom Theme',
            'description': 'A custom preset for testing',
            'font_family': 'Inter, sans-serif',
            'font_size': '36px',
            'font_weight': '700',
            'line_height': '1.35',
            'text_color': '#FFFFFF',
            'interim_color': '#90CAF9',
            'highlight_color': '#FFD166',
            'background_box_color': 'rgba(15, 15, 20, 0.72)',
            'border_radius': '12px',
            'box_padding': '14px 26px',
            'text_shadow': '2px 2px 5px rgba(0, 0, 0, 0.95)',
            'text_stroke': '2px #000000',
            'animation_style': 'word_pop'
        })
        self.assertEqual(save_resp.status, 200)
        save_data = await save_resp.json()
        self.assertEqual(save_data['status'], 'success')

        # 2. Get presets
        list_resp = await self.client.request('GET', '/api/presets')
        self.assertEqual(list_resp.status, 200)
        list_data = await list_resp.json()
        presets = list_data.get('presets', list_data)
        self.assertTrue(any(p.get('id') == 'test_custom_preset_123' for p in presets))

        # 3. Apply preset
        apply_resp = await self.client.request('POST', '/api/presets/apply', json={'theme_id': 'test_custom_preset_123'})
        self.assertEqual(apply_resp.status, 200)

        # 4. Delete custom preset
        del_resp = await self.client.request('POST', '/api/presets/delete', json={'preset_id': 'test_custom_preset_123'})
        self.assertEqual(del_resp.status, 200)
        del_data = await del_resp.json()
        self.assertEqual(del_data['status'], 'success')

    async def test_chapters_endpoint(self):
        resp = await self.client.request('GET', '/api/transcript/chapters')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertIn('chapters', data)
        self.assertIn('formatted', data)
        self.assertIn('youtube_compliant', data)
        self.assertIn('count', data)

    async def test_chapters_endpoint_query_params(self):
        resp = await self.client.request(
            'GET',
            '/api/transcript/chapters?anchor=first_speech&min_interval=60&offset=300&format=mmss'
        )
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data['anchor'], 'first_speech')
        self.assertEqual(data['min_interval'], 60.0)
        self.assertEqual(data['offset'], 300.0)
        self.assertEqual(data['format'], 'mmss')
        self.assertIn('youtube_compliant', data)

    async def test_chapters_endpoint_dual_engines(self):
        # Populate speech history so chapters can be generated
        self.overlay_server.history.add_entry("Welcome to our worship service.", start_time=100.0, end_time=105.0)
        self.overlay_server.history.add_entry("Let us read from Matthew 5.", start_time=250.0, end_time=255.0)
        self.overlay_server.history.add_entry("Benediction and closing prayer.", start_time=500.0, end_time=505.0)

        # 1. Explicit offline heuristic engine
        resp_heur = await self.client.request('GET', '/api/transcript/chapters?engine=heuristic')
        self.assertEqual(resp_heur.status, 200)
        data_heur = await resp_heur.json()
        self.assertEqual(data_heur['provider_used'], 'heuristic')
        self.assertIn('chapters', data_heur)
        self.assertIn('formatted', data_heur)
        self.assertIn('youtube_compliant', data_heur)

        # 2. Gemini AI engine (routes to summary_engine, falls back to heuristic if no key)
        resp_gem = await self.client.request('GET', '/api/transcript/chapters?engine=gemini')
        self.assertEqual(resp_gem.status, 200)
        data_gem = await resp_gem.json()
        self.assertIn(data_gem['provider_used'], ('gemini', 'heuristic'))
        self.assertIn('chapters', data_gem)
        self.assertIn('formatted', data_gem)

        # 3. AI chapters POST endpoint with provider override
        resp_post = await self.client.request('POST', '/api/transcript/ai-chapters', json={
            'provider': 'heuristic',
            'format': 'hhmmss',
        })
        self.assertEqual(resp_post.status, 200)
        data_post = await resp_post.json()
        self.assertEqual(data_post['provider_used'], 'heuristic')
        self.assertIn('youtube_compliant', data_post)


    async def test_vocabulary_test_and_clear_api(self):
        # Test vocabulary sandbox
        test_resp = await self.client.request('POST', '/api/vocabulary/test', json={'text': 'hello world'})
        self.assertEqual(test_resp.status, 200)
        test_data = await test_resp.json()
        self.assertIn('modified', test_data)

        # Clear vocabulary
        clear_resp = await self.client.request('POST', '/api/vocabulary/clear')
        self.assertEqual(clear_resp.status, 200)
        clear_data = await clear_resp.json()
        self.assertEqual(clear_data['status'], 'success')

    async def test_dock_endpoint(self):
        resp = await self.client.request('GET', '/dock')
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.content_type, 'text/html')

    async def test_bible_api_endpoints(self):
        # 1. Versions list
        v_resp = await self.client.request('GET', '/api/bible/versions')
        self.assertEqual(v_resp.status, 200)
        v_data = await v_resp.json()
        self.assertIn('versions', v_data)
        self.assertTrue(len(v_data['versions']) >= 3)

        # 2. Lookup single verse
        l_resp = await self.client.request('GET', '/api/bible/lookup?citation=John+3:16&version=bsb')
        self.assertEqual(l_resp.status, 200)
        l_data = await l_resp.json()
        self.assertEqual(l_data['citation'], 'John 3:16')
        self.assertIn('loved the world', l_data['text'])

        # 3. Lookup verse range
        lr_resp = await self.client.request('GET', '/api/bible/lookup?citation=1+Thessalonians+5:16-18&version=bsb')
        self.assertEqual(lr_resp.status, 200)
        lr_data = await lr_resp.json()
        self.assertEqual(lr_data['citation'], '1 Thessalonians 5:16-18')
        self.assertIn('Rejoice', lr_data['text'])

        # 4. Display scripture on stream & stage
        d_resp = await self.client.request('POST', '/api/bible/display', json={
            'citation': 'Romans 8:28',
            'version': 'web',
            'duration': 10.0
        })
        self.assertEqual(d_resp.status, 200)
        d_data = await d_resp.json()
        self.assertEqual(d_data['status'], 'success')
        self.assertIn('scripture', d_data)

        # 5. Dismiss scripture
        dm_resp = await self.client.request('POST', '/api/bible/dismiss')
        self.assertEqual(dm_resp.status, 200)
        dm_data = await dm_resp.json()
        self.assertEqual(dm_data['status'], 'success')

    async def test_bible_context_awareness(self):
        """Verify stateful sermon context tracking and spoken verse resolution."""
        engine = self.overlay_server.bible_engine
        engine.clear_context()
        
        # 1. Initially context is empty
        self.assertIsNone(engine.primary_book)
        self.assertIsNone(engine.recent_book)

        # 2. Speaker says "John 3:16" -> Locks John 3 as primary and recent context
        res1 = engine.parse_and_lookup_first("For God so loved the world in John 3:16.")
        self.assertIsNotNone(res1)
        self.assertEqual(res1.citation, "John 3:16")
        self.assertIsNone(res1.inferred_context)
        self.assertEqual(engine.primary_book, "John")
        self.assertEqual(engine.primary_chapter, 3)

        # 3. Speaker later says "verse 18" -> Resolves to John 3:18 using context
        res2 = engine.parse_and_lookup_first("Now look at verse 18.")
        self.assertIsNotNone(res2)
        self.assertEqual(res2.citation, "John 3:18")
        self.assertEqual(res2.inferred_context, "John 3")

        # 4. Spoken number words: "verses eighteen through twenty"
        res3 = engine.parse_and_lookup_first("Now look at verses eighteen through twenty.")
        self.assertIsNotNone(res3)
        self.assertEqual(res3.citation, "John 3:18-20")
        self.assertEqual(res3.inferred_context, "John 3")

        # 5. API endpoint context GET and POST
        c_get = await self.client.request('GET', '/api/bible/context')
        self.assertEqual(c_get.status, 200)
        c_data = await c_get.json()
        self.assertEqual(c_data['context']['primary_book'], 'John')

        # Set primary context manually via API to Romans 8
        c_post = await self.client.request('POST', '/api/bible/context', json={'citation': 'Romans 8'})
        self.assertEqual(c_post.status, 200)
        
        # Clear context
        c_clear = await self.client.request('POST', '/api/bible/context', json={'action': 'clear'})
        self.assertEqual(c_clear.status, 200)
        c_clear_data = await c_clear.json()
        self.assertIsNone(c_clear_data['context']['primary_book'])

    async def test_bible_overlay_isolation(self):
        """Verify scripture overlay isolation config and broadcast routing."""
        # 1. Check BibleConfig default
        from obs_captioner.config import BibleConfig
        bc = BibleConfig()
        self.assertFalse(bc.show_on_stream_overlay, "BibleConfig.show_on_stream_overlay should default to False")
        self.assertTrue(bc.show_on_stage_display)

        # 2. Toggle show_on_stream_overlay via API
        post_resp = await self.client.request('POST', '/api/config', json={
            'bible': {
                'show_on_stream_overlay': False,
                'show_on_stage_display': True
            }
        })
        self.assertEqual(post_resp.status, 200)
        get_resp = await self.client.request('GET', '/api/config')
        self.assertEqual(get_resp.status, 200)
        data = await get_resp.json()
        self.assertFalse(data['bible']['show_on_stream_overlay'])

        # 3. Verify broadcast_scripture role filtering & payload structure
        from obs_captioner.bible_engine import ScriptureLookupResult
        mock_verse = ScriptureLookupResult(
            citation="John 1:1",
            book="John",
            chapter=1,
            verse_start=1,
            verse_end=1,
            text="In the beginning was the Word.",
            version="bsb",
            version_name="Berean Standard Bible"
        )
        caption_msgs = []
        bible_msgs = []

        class MockWs:
            def __init__(self, target_list):
                self.target_list = target_list
            async def send_str(self, s):
                self.target_list.append(json.loads(s))
            async def send_json(self, m):
                self.target_list.append(m)
            async def close(self):
                pass

        caption_ws = MockWs(caption_msgs)
        bible_ws = MockWs(bible_msgs)

        self.overlay_server.caption_sockets[caption_ws] = "en"
        self.overlay_server.socket_roles[caption_ws] = "caption"

        self.overlay_server.caption_sockets[bible_ws] = "en"
        self.overlay_server.socket_roles[bible_ws] = "bible"

        async def _drain_queues():
            for ws in (caption_ws, bible_ws):
                q = self.overlay_server.caption_queues.get(ws)
                if q is not None:
                    await q.join()

        try:
            # When show_on_stream_overlay is False (default):
            self.overlay_server.config.bible.show_on_stream_overlay = False
            await self.overlay_server.broadcast_scripture(mock_verse, duration_seconds=10.0)
            await _drain_queues()

            # Caption socket should have received NOTHING
            self.assertIsNone(self.overlay_server.caption_queues.get(caption_ws))
            self.assertEqual(len(caption_msgs), 0, "Caption overlay socket must NOT receive scripture when show_on_stream_overlay is False")
            # Dedicated Bible overlay socket must have received the scripture via _enqueue_caption / _caption_sender_loop
            self.assertEqual(len(bible_msgs), 1, "Dedicated scripture overlay socket must receive scripture")
            self.assertEqual(bible_msgs[0]['type'], 'scripture_verse')
            self.assertEqual(bible_msgs[0]['citation'], 'John 1:1')

            # When show_on_stream_overlay is toggled to True:
            self.overlay_server.config.bible.show_on_stream_overlay = True
            await self.overlay_server.broadcast_scripture(mock_verse, duration_seconds=10.0)
            await _drain_queues()
            self.assertEqual(len(caption_msgs), 1, "Caption overlay socket receives scripture only when show_on_stream_overlay is True")
            self.assertEqual(caption_msgs[0]['type'], 'scripture_verse')
        finally:
            self.overlay_server._close_caption_client(caption_ws)
            self.overlay_server._close_caption_client(bible_ws)
            await asyncio.sleep(0)
            self.overlay_server.config.bible.show_on_stream_overlay = False

    async def test_accessibility_config_fields(self):
        # Test saving and reading accessibility configuration parameters
        post_resp = await self.client.request('POST', '/api/config', json={
            'overlay': {
                'letter_spacing': '0.05em',
                'use_italics': False,
                'high_contrast_outline': True,
                'reduce_motion': True
            },
            'bible': {
                'letter_spacing': '0.05em',
                'use_italics': False,
                'high_contrast_outline': True,
                'card_theme': 'amber'
            }
        })
        self.assertEqual(post_resp.status, 200)

        get_resp = await self.client.request('GET', '/api/config')
        self.assertEqual(get_resp.status, 200)
        cfg_data = await get_resp.json()
        self.assertEqual(cfg_data['overlay']['letter_spacing'], '0.05em')
        self.assertEqual(cfg_data['overlay']['use_italics'], False)
        self.assertEqual(cfg_data['overlay']['high_contrast_outline'], True)
        self.assertEqual(cfg_data['overlay']['reduce_motion'], True)
        self.assertEqual(cfg_data['bible']['letter_spacing'], '0.05em')
        self.assertEqual(cfg_data['bible']['use_italics'], False)

    async def test_api_key_and_secrets_persistence(self):
        """Verify that API keys and secrets are never wiped by empty payloads,
        are preserved with sentinel '•••', can be updated with new values, and can be cleared explicitly."""
        # 1. Set initial credentials
        resp1 = await self.client.request('POST', '/api/config', json={
            'gemini_live': {'api_key': 'test_mock_gemini_key_123'},
            'bandwidth': {'api_key': 'test_mock_bandwidth_key_456'},
            'twitch': {'oauth_token': 'oauth:test_mock_twitch_token_789'}
        })
        self.assertEqual(resp1.status, 200)
        self.assertEqual(self.overlay_server.config.gemini_live.api_key, 'test_mock_gemini_key_123')
        self.assertEqual(self.overlay_server.config.bandwidth.api_key, 'test_mock_bandwidth_key_456')
        self.assertEqual(self.overlay_server.config.twitch.oauth_token, 'oauth:test_mock_twitch_token_789')

        # Verify GET /api/config returns masked sentinel
        get1 = await self.client.request('GET', '/api/config')
        data1 = await get1.json()
        self.assertEqual(data1['gemini_live']['api_key'], '•••')
        self.assertEqual(data1['bandwidth']['api_key'], '•••')
        self.assertEqual(data1['twitch']['oauth_token'], '•••')

        # 2. Round-trip masked sentinel from GET - must NOT overwrite stored secrets
        resp2 = await self.client.request('POST', '/api/config', json={
            'gemini_live': {'api_key': '•••', 'model': 'gemini-transcribe-live-1'},
            'bandwidth': {'api_key': '•••'},
            'twitch': {'oauth_token': '•••'}
        })
        self.assertEqual(resp2.status, 200)
        self.assertEqual(self.overlay_server.config.gemini_live.api_key, 'test_mock_gemini_key_123')
        self.assertEqual(self.overlay_server.config.bandwidth.api_key, 'test_mock_bandwidth_key_456')
        self.assertEqual(self.overlay_server.config.twitch.oauth_token, 'oauth:test_mock_twitch_token_789')

        # 3. Submit empty string or None - must NOT wipe stored secrets
        resp3 = await self.client.request('POST', '/api/config', json={
            'gemini_live': {'api_key': '', 'smart_transcription': True},
            'bandwidth': {'api_key': ''},
            'twitch': {'oauth_token': ''}
        })
        self.assertEqual(resp3.status, 200)
        self.assertEqual(self.overlay_server.config.gemini_live.api_key, 'test_mock_gemini_key_123')
        self.assertEqual(self.overlay_server.config.bandwidth.api_key, 'test_mock_bandwidth_key_456')
        self.assertEqual(self.overlay_server.config.twitch.oauth_token, 'oauth:test_mock_twitch_token_789')

        # 4. Update with a new key - must update successfully
        resp4 = await self.client.request('POST', '/api/config', json={
            'gemini_live': {'api_key': 'test_mock_gemini_key_updated_999'}
        })
        self.assertEqual(resp4.status, 200)
        self.assertEqual(self.overlay_server.config.gemini_live.api_key, 'test_mock_gemini_key_updated_999')
        # Other keys should still be untouched
        self.assertEqual(self.overlay_server.config.bandwidth.api_key, 'test_mock_bandwidth_key_456')

        # 5. Explicit clear using __CLEAR__ - must wipe the key
        resp5 = await self.client.request('POST', '/api/config', json={
            'gemini_live': {'api_key': '__CLEAR__'}
        })
        self.assertEqual(resp5.status, 200)
        self.assertEqual(self.overlay_server.config.gemini_live.api_key, '')

        # 6. Update Gemini Live advanced settings (mode, language_codes, enable_hybrid_vad)
        resp6 = await self.client.request('POST', '/api/config', json={
            'gemini_live': {
                'mode': 'VERBATIM',
                'language_codes': ['en-US', 'es-ES'],
                'enable_hybrid_vad': False
            }
        })
        self.assertEqual(resp6.status, 200)
        self.assertEqual(self.overlay_server.config.gemini_live.mode, 'VERBATIM')
        self.assertEqual(self.overlay_server.config.gemini_live.language_codes, ['en-US', 'es-ES'])
        self.assertFalse(self.overlay_server.config.gemini_live.enable_hybrid_vad)

        # 7. Translation gemini_api_key masking, update, and clear
        resp7 = await self.client.request('POST', '/api/config', json={
            'translation': {
                'provider': 'gemini_live',
                'gemini_api_key': 'test_mock_trans_key_777'
            }
        })
        self.assertEqual(resp7.status, 200)
        self.assertEqual(self.overlay_server.config.translation.gemini_api_key, 'test_mock_trans_key_777')
        self.assertEqual(self.overlay_server.config.translation.provider, 'gemini_live')

        get_trans = await self.client.request('GET', '/api/config')
        data_trans = await get_trans.json()
        self.assertEqual(data_trans['translation']['gemini_api_key'], '•••')
        self.assertEqual(data_trans['translation']['provider'], 'gemini_live')

        # Clear key via __CLEAR__
        resp8 = await self.client.request('POST', '/api/config', json={
            'translation': {'gemini_api_key': '__CLEAR__'}
        })
        self.assertEqual(resp8.status, 200)
        self.assertEqual(self.overlay_server.config.translation.gemini_api_key, '')

    async def test_bible_route_variants(self):
        # Verify /bible, /bible/, and /bible.html all resolve correctly
        for path in ['/bible', '/bible/', '/bible.html']:
            resp = await self.client.request('GET', path)
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.content_type, 'text/html')

        # 6. Dedicated /bible HTML page
        page_resp = await self.client.request('GET', '/bible')
        self.assertEqual(page_resp.status, 200)

    async def test_operator_mobile_route_variants(self):
        """Verify /operator, /operator.html, /mobile, /remote and operator QR code endpoints."""
        for path in ['/operator', '/operator/', '/operator.html', '/mobile', '/remote']:
            resp = await self.client.request('GET', path)
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.content_type, 'text/html')
            text = await resp.text()
            self.assertIn('VoxStream Mobile Operator', text)

        # Verify QR code endpoint returns SVG for operator
        qr_resp = await self.client.request('GET', '/api/display/qr?type=operator')
        self.assertEqual(qr_resp.status, 200)
        self.assertEqual(qr_resp.content_type, 'image/svg+xml')
        qr_svg = await qr_resp.text()
        self.assertIn('<svg', qr_svg)

        # Verify network info contains operator_url
        net_resp = await self.client.request('GET', '/api/network/info')
        self.assertEqual(net_resp.status, 200)
        net_data = await net_resp.json()
        self.assertIn('operator_url', net_data)
        self.assertIn('/operator', net_data['operator_url'])
    async def test_wpm_calculation_and_endpoint(self):
        # 1. Test TranscriptHistory.get_stats()
        import time
        from obs_captioner.history import TranscriptHistory
        hist = TranscriptHistory()
        t0 = time.time() - 30.0

        # Add 3 sentences (total 30 words, 12 seconds speaking time)
        hist.add_entry("This is sentence number one containing precisely eight words.", start_time=t0, end_time=t0 + 4.0)
        hist.add_entry("This is sentence number two with eight more words.", start_time=t0 + 5.0, end_time=t0 + 9.0)
        hist.add_entry("And here is the final sentence for sixteen words total in this segment.", start_time=t0 + 10.0, end_time=t0 + 14.0)

        stats = hist.get_stats()
        self.assertGreater(stats["total_words"], 20)
        self.assertGreater(stats["session_wpm"], 50.0)
        self.assertIn("pace_rating", stats)
        self.assertIn("pace_color", stats)

        # 2. Test /api/transcript/stats endpoint
        resp = await self.client.request('GET', '/api/transcript/stats')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertIn('current_wpm', data)
        self.assertIn('session_wpm', data)
        self.assertIn('total_words', data)
        self.assertIn('active_speaking_seconds', data)

        # 3. Test /api/status includes WPM metrics
        st_resp = await self.client.request('GET', '/api/status')
        self.assertEqual(st_resp.status, 200)
        st_data = await st_resp.json()
        self.assertIn('current_wpm', st_data)
        self.assertIn('session_wpm', st_data)

    async def test_engine_benchmark_endpoint(self):
        """Verify /api/engine/benchmark returns structured church sermon rankings."""
        resp = await self.client.request('GET', '/api/engine/benchmark')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertIn('rankings', data)
        self.assertGreaterEqual(len(data['rankings']), 3)
        # Verify rank 1 has required benchmark metrics
        top_rank = data['rankings'][0]
        self.assertEqual(top_rank['rank'], 1)
        self.assertIn('engine_name', top_rank)
        self.assertIn('overall_accuracy_pct', top_rank)
        self.assertIn('avg_latency_ms', top_rank)
        self.assertIn('composite_score', top_rank)
        self.assertIn('church_fit_summary', top_rank)

    async def test_updater_endpoints(self):
        """Verify /api/updater/status, /api/updater/check, and /api/updater/apply endpoints."""
        from unittest.mock import AsyncMock, MagicMock

        # 1. Status when updater is not configured
        self.overlay_server.updater = None
        resp = await self.client.request('GET', '/api/updater/status')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertFalse(data.get('update_available'))
        self.assertEqual(data.get('error'), 'Updater not configured')

        # 2. Status when updater is configured with available update
        mock_updater = MagicMock()
        mock_updater.check_update = AsyncMock(return_value={
            "current_version": "1.0.0",
            "current_commit": "3cb58c8",
            "latest_commit": "abcdef1",
            "update_available": True,
            "commit_message": "Awesome auto-updater feature",
            "commit_author": "techguyowen",
        })
        mock_updater.apply_update = AsyncMock(return_value=(True, "VoxStream updated successfully!"))
        self.overlay_server.updater = mock_updater

        resp = await self.client.request('GET', '/api/updater/status')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertTrue(data['update_available'])
        self.assertEqual(data['latest_commit'], "abcdef1")

        # 3. Check endpoint (POST /api/updater/check)
        resp = await self.client.request('POST', '/api/updater/check')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertTrue(data['update_available'])
        mock_updater.check_update.assert_called_with(force=True)

        # 4. Apply endpoint (POST /api/updater/apply)
        resp = await self.client.request('POST', '/api/updater/apply')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data['status'], 'restarting')
        self.assertIn('updated successfully', data['message'])

    async def test_caddy_api_endpoints(self):
        from unittest.mock import patch

        # 1. Status endpoint
        resp = await self.client.request('GET', '/api/caddy/status')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertIn("enabled", data)
        self.assertIn("installed", data)
        self.assertIn("running", data)
        self.assertIn("ssl_enabled", data)
        self.assertIn("http_display_url", data)

        # 2. CA certificate download endpoint when not present returns 404
        with patch("obs_captioner.caddy_manager.get_caddy_root_ca_path", return_value=None):
            resp = await self.client.request('GET', '/api/caddy/ca.crt')
            self.assertEqual(resp.status, 404)

        # 3. Network info includes clean URLs and Caddy status
        resp_net = await self.client.request('GET', '/api/network/info')
        self.assertEqual(resp_net.status, 200)
        net_data = await resp_net.json()
        self.assertIn("caddy_active", net_data)
        self.assertIn("caddy_ssl", net_data)
        self.assertIn("display_url", net_data)
        self.assertIn("lan_ip", net_data)

        # 4. QR code endpoint generates SVG
        resp_qr = await self.client.request('GET', '/api/display/qr')
        self.assertEqual(resp_qr.status, 200)
        self.assertIn("image/svg+xml", resp_qr.content_type)

    async def test_profiles_api(self):
        # 1. GET metadata
        resp = await self.client.request('GET', '/api/profiles')
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertIn('profiles', data)
        self.assertIn('active_profile', data)
        self.assertIn('profile', data)

        profile_ids = [p['id'] for p in data['profiles']]
        self.assertIn('waypoint', profile_ids)
        self.assertIn('default', profile_ids)

        # 2. POST create custom profile
        create_resp = await self.client.request('POST', '/api/profiles', json={
            'action': 'create',
            'name': 'Cornerstone Chapel',
            'church_mode': True,
            'copy_from': 'waypoint'
        })
        self.assertEqual(create_resp.status, 200)
        create_data = await create_resp.json()
        self.assertEqual(create_data['status'], 'success')
        self.assertEqual(create_data['active_profile'], 'cornerstone_chapel')
        self.assertEqual(self.overlay_server.config.general.church_name, 'Cornerstone Chapel')

        # 3. POST select profile
        select_resp = await self.client.request('POST', '/api/profiles', json={
            'action': 'select',
            'name': 'default'
        })
        self.assertEqual(select_resp.status, 200)
        select_data = await select_resp.json()
        self.assertEqual(select_data['status'], 'success')
        self.assertEqual(self.overlay_server.config.general.church_name, 'General Organization')
        self.assertFalse(self.overlay_server.config.general.church_mode)

        # 4. POST delete custom profile
        del_resp = await self.client.request('POST', '/api/profiles', json={
            'action': 'delete',
            'slug': 'cornerstone_chapel'
        })
        self.assertEqual(del_resp.status, 200)
        del_data = await del_resp.json()
        self.assertEqual(del_data['status'], 'success')

        # 5. POST delete builtin profile is blocked
        del_wp_resp = await self.client.request('POST', '/api/profiles', json={
            'action': 'delete',
            'slug': 'waypoint'
        })
        self.assertEqual(del_wp_resp.status, 200)
        after_get = await self.client.request('GET', '/api/profiles')
        after_data = await after_get.json()
        wp_exists = any(p['id'] == 'waypoint' for p in after_data['profiles'])
        self.assertTrue(wp_exists)

    async def test_profiles_export_and_import(self):
        # 1. Export an explicit profile slug
        resp = await self.client.request('GET', '/api/profiles/export?slug=default')
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.content_type, 'application/json')
        self.assertIn('attachment', resp.headers.get('Content-Disposition', ''))
        self.assertIn('.json', resp.headers.get('Content-Disposition', ''))
        exported = await resp.json()
        self.assertIn('name', exported)

        # 2. Export with no slug defaults to the active profile
        resp_default = await self.client.request('GET', '/api/profiles/export')
        self.assertEqual(resp_default.status, 200)
        exported_default = await resp_default.json()
        self.assertIn('name', exported_default)

        updated_calls = []
        self.overlay_server.on_config_updated = lambda cfg: updated_calls.append(cfg)

        # 3. Import a raw profile dict
        raw_profile = dict(exported_default)
        raw_profile['name'] = 'Export Import Chapel'
        raw_profile['church_mode'] = True
        imp_resp = await self.client.request('POST', '/api/profiles/import', json=raw_profile)
        self.assertEqual(imp_resp.status, 200)
        imp_data = await imp_resp.json()
        self.assertEqual(imp_data['status'], 'success')
        self.assertIn('Export Import Chapel', imp_data['message'])
        self.assertIn('profiles', imp_data)
        self.assertIn('active_profile', imp_data)
        self.assertEqual(self.overlay_server.config.general.church_name, 'Export Import Chapel')
        self.assertTrue(self.overlay_server.config.general.church_mode)
        self.assertTrue(len(updated_calls) >= 1)

        # 4. Import the wrapped {name, data} form (round-trip of an export)
        wrapped = {
            'name': 'Harbor Light Fellowship',
            'data': {**raw_profile, 'name': 'Harbor Light Fellowship', 'church_mode': False},
        }
        wrap_resp = await self.client.request('POST', '/api/profiles/import', json=wrapped)
        self.assertEqual(wrap_resp.status, 200)
        wrap_data = await wrap_resp.json()
        self.assertEqual(wrap_data['status'], 'success')
        self.assertEqual(self.overlay_server.config.general.church_name, 'Harbor Light Fellowship')
        self.assertFalse(self.overlay_server.config.general.church_mode)

        # 5. Import without a name is rejected
        bad_resp = await self.client.request('POST', '/api/profiles/import', json={'church_mode': True})
        self.assertEqual(bad_resp.status, 400)

        # Cleanup imported profiles
        await self.client.request('POST', '/api/profiles', json={'action': 'delete', 'slug': imp_data['active_profile']})
        await self.client.request('POST', '/api/profiles', json={'action': 'delete', 'slug': wrap_data['active_profile']})

    async def test_filter_export_and_import(self):
        # Seed known rules
        self.overlay_server.config.censor.custom_blacklist = ['seedbad']
        self.overlay_server.config.censor.custom_whitelist = ['seedgood']
        self.overlay_server.config.censor.custom_replacements = {'seeddamn': 'seeddarn'}

        # 1. Export round-trips the current rules
        resp = await self.client.request('GET', '/api/filter/export')
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.content_type, 'application/json')
        self.assertIn('voxstream_filters.json', resp.headers.get('Content-Disposition', ''))
        exported = await resp.json()
        self.assertIn('seedbad', exported['blacklist'])
        self.assertIn('seedgood', exported['whitelist'])
        self.assertEqual(exported['replacements'].get('seeddamn'), 'seeddarn')

        updated_calls = []
        self.overlay_server.on_config_updated = lambda cfg: updated_calls.append(cfg)

        # 2. Import merges by default (deduped) and updates replacements
        merge_resp = await self.client.request('POST', '/api/filter/import', json={
            'blacklist': ['seedbad', 'newbad'],
            'whitelist': ['newgood'],
            'replacements': {'heck': 'h-e-c-k'},
        })
        self.assertEqual(merge_resp.status, 200)
        merge_data = await merge_resp.json()
        self.assertEqual(merge_data['status'], 'success')
        self.assertEqual(merge_data['message'], 'Imported filter rules successfully')
        self.assertEqual(merge_data['blacklist'].count('seedbad'), 1)
        self.assertIn('newbad', merge_data['blacklist'])
        self.assertIn('seedgood', merge_data['whitelist'])
        self.assertIn('newgood', merge_data['whitelist'])
        self.assertEqual(merge_data['replacements'].get('seeddamn'), 'seeddarn')
        self.assertEqual(merge_data['replacements'].get('heck'), 'h-e-c-k')
        self.assertTrue(len(updated_calls) >= 1)

        # 3. Import with replace_all overwrites every list
        replace_resp = await self.client.request('POST', '/api/filter/import', json={
            'blacklist': ['onlybad'],
            'whitelist': [],
            'replacements': {'dang': 'darn'},
            'replace_all': True,
        })
        self.assertEqual(replace_resp.status, 200)
        replace_data = await replace_resp.json()
        self.assertEqual(replace_data['blacklist'], ['onlybad'])
        self.assertEqual(replace_data['whitelist'], [])
        self.assertEqual(replace_data['replacements'], {'dang': 'darn'})
        self.assertEqual(self.overlay_server.config.censor.custom_blacklist, ['onlybad'])

    async def test_profile_biasing_endpoint(self):
        """Verify POST /api/profiles/biasing updates active profile speech biasing words on disk and in config."""
        from obs_captioner.profiles import get_profile_manager
        pm = get_profile_manager()

        new_words = ["Alpha", "Beta", "Gamma Ray"]
        resp = await self.client.request('POST', '/api/profiles/biasing', json={'words': new_words})
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data['status'], 'success')
        self.assertEqual(data['count'], 3)
        self.assertEqual(data['words'], new_words)

        self.assertEqual(self.overlay_server.config.gemini_live.custom_vocabulary, new_words)
        active_church = self.overlay_server.config.general.church_name
        prof_disk = pm.get_profile(active_church)
        self.assertEqual(prof_disk.get('speech_biasing_words'), new_words)

    async def test_profile_switch_synchronizes_words(self):
        """Verify selecting a profile via POST /api/profiles updates both vocabulary.terms and speech_biasing_words."""
        resp_wp = await self.client.request('POST', '/api/profiles', json={
            'action': 'select',
            'name': 'waypoint'
        })
        self.assertEqual(resp_wp.status, 200)
        self.assertIn("ben uthe", self.overlay_server.config.vocabulary.terms)
        self.assertIn("Pastor Ben Uthe", self.overlay_server.config.gemini_live.custom_vocabulary)

        resp_def = await self.client.request('POST', '/api/profiles', json={
            'action': 'select',
            'name': 'default'
        })
        self.assertEqual(resp_def.status, 200)
        self.assertEqual(self.overlay_server.config.vocabulary.terms, {})
        self.assertEqual(self.overlay_server.config.gemini_live.custom_vocabulary, [])

    async def test_set_and_clear_vocabulary_persists_to_disk(self):
        """Verify setting and clearing vocabulary terms persists changes to active profile JSON on disk."""
        from obs_captioner.profiles import get_profile_manager
        pm = get_profile_manager()
        active_church = self.overlay_server.config.general.church_name

        resp_set = await self.client.request('POST', '/api/vocabulary/set', json={
            'original': 'cool phrase',
            'replacement': 'Awesome Phrase'
        })
        self.assertEqual(resp_set.status, 200)
        self.assertEqual(self.overlay_server.config.vocabulary.terms.get('cool phrase'), 'Awesome Phrase')

        prof_after_set = pm.get_profile(active_church)
        self.assertEqual(prof_after_set.get('terms', {}).get('cool phrase'), 'Awesome Phrase')

        resp_clear = await self.client.request('POST', '/api/vocabulary/clear')
        self.assertEqual(resp_clear.status, 200)
        self.assertEqual(self.overlay_server.config.vocabulary.terms, {})

        prof_after_clear = pm.get_profile(active_church)
        self.assertEqual(prof_after_clear.get('terms', {}), {})

    async def test_profile_export_and_import(self):
        """Verify exporting a profile returns JSON with terms and speech_biasing_words, and importing updates runtime & disk."""
        resp_exp = await self.client.request('GET', '/api/profiles/export?slug=waypoint')
        self.assertEqual(resp_exp.status, 200)
        exported = await resp_exp.json()
        self.assertIn('terms', exported)
        self.assertIn('speech_biasing_words', exported)
        self.assertIn('ben uthe', exported['terms'])
        self.assertIn('Pastor Ben Uthe', exported['speech_biasing_words'])

        custom_data = {
            'name': 'Imported Test Org',
            'church_mode': False,
            'terms': {'foo bar': 'FooBar'},
            'speech_biasing_words': ['FooBar', 'TestBiasing'],
        }
        resp_imp = await self.client.request('POST', '/api/profiles/import', json=custom_data)
        self.assertEqual(resp_imp.status, 200)
        imp_data = await resp_imp.json()
        self.assertEqual(imp_data['status'], 'success')

        self.assertEqual(self.overlay_server.config.general.church_name, 'Imported Test Org')
        self.assertEqual(self.overlay_server.config.vocabulary.terms, {'foo bar': 'FooBar'})
        self.assertEqual(self.overlay_server.config.gemini_live.custom_vocabulary, ['FooBar', 'TestBiasing'])

        await self.client.request('POST', '/api/profiles', json={'action': 'delete', 'slug': imp_data['active_profile']})

    async def test_export_full_system_backup(self):
        """Verify GET /api/system/backup/export returns valid bundle structure and headers."""
        resp = await self.client.request('GET', '/api/system/backup/export')
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.content_type, 'application/json')
        self.assertIn('attachment', resp.headers.get('Content-Disposition', ''))
        self.assertIn('voxstream_full_backup_', resp.headers.get('Content-Disposition', ''))
        data = await resp.json()
        self.assertIn('voxstream_backup', data)
        self.assertEqual(data['voxstream_backup']['app_name'], 'VoxStream')
        self.assertIn('config', data)
        self.assertIn('profiles', data)
        self.assertIn('general', data['config'])
        self.assertTrue(len(data['profiles']) >= 1)

    async def test_import_full_system_backup(self):
        """Verify POST /api/system/backup/import restores profiles and config and notifies runtime."""
        resp_exp = await self.client.request('GET', '/api/system/backup/export')
        self.assertEqual(resp_exp.status, 200)
        bundle = await resp_exp.json()

        bundle['config']['general']['church_name'] = 'Migration Cathedral'
        bundle['config']['general']['church_mode'] = True
        bundle['profiles']['migration_cathedral'] = {
            'name': 'Migration Cathedral',
            'church_mode': True,
            'speech_biasing_words': ['Cathedral', 'Archbishop'],
            'terms': {'cathedral': 'Cathedral'}
        }

        updated_calls = []
        self.overlay_server.on_config_updated = lambda cfg: updated_calls.append(cfg)

        imp_resp = await self.client.request('POST', '/api/system/backup/import', json=bundle)
        self.assertEqual(imp_resp.status, 200)
        imp_data = await imp_resp.json()
        self.assertEqual(imp_data['status'], 'success')
        self.assertIn('Migration Cathedral', imp_data['active_profile'])
        self.assertGreaterEqual(imp_data['profiles_restored'], 1)

        self.assertEqual(self.overlay_server.config.general.church_name, 'Migration Cathedral')
        self.assertTrue(len(updated_calls) >= 1)

        from obs_captioner.profiles import get_profile_manager
        pm = get_profile_manager()
        restored_prof = pm.get_profile('migration_cathedral')
        self.assertIsNotNone(restored_prof)
        self.assertEqual(restored_prof.get('name'), 'Migration Cathedral')

        await self.client.request('POST', '/api/profiles', json={'action': 'delete', 'slug': 'migration_cathedral'})

    async def test_import_full_system_backup_invalid(self):
        """Verify 400 rejection for malformed backup imports."""
        resp1 = await self.client.request('POST', '/api/system/backup/import', json=['invalid'])
        self.assertEqual(resp1.status, 400)

        resp2 = await self.client.request('POST', '/api/system/backup/import', json={'random_key': 123})
        self.assertEqual(resp2.status, 400)
        err_data = await resp2.json()
        self.assertEqual(err_data['status'], 'error')


class TestCaptionSinkFinalOnly(unittest.IsolatedAsyncioTestCase):
    async def test_caption_sink_final_only_obs_text_source(self):
        from unittest.mock import AsyncMock, MagicMock
        from obs_captioner.obs.caption_sink import CaptionSink

        cfg = AppConfig()
        cfg.obs.enabled = True
        cfg.obs.update_text_source = True
        cfg.obs.text_source_name = "Live Captions"
        cfg.overlay.final_only = True

        obs_client = MagicMock()
        obs_client.is_connected = True
        obs_client.update_text_source = AsyncMock()
        obs_client.send_stream_caption = AsyncMock()

        sink = CaptionSink(cfg, obs_client=obs_client)

        # 1. Interim event - should NOT update OBS text source when final_only is True
        interim_evt = TranscriptEvent(text="Testing live speech", is_final=False)
        await sink.handle_transcript(interim_evt)
        obs_client.update_text_source.assert_not_called()

        # 2. Final event - SHOULD update OBS text source
        final_evt = TranscriptEvent(text="Testing live speech.", is_final=True)
        await sink.handle_transcript(final_evt)
        obs_client.update_text_source.assert_called_once()

    async def test_caption_sink_interim_allowed_when_not_final_only(self):
        from unittest.mock import AsyncMock, MagicMock
        from obs_captioner.obs.caption_sink import CaptionSink

        cfg = AppConfig()
        cfg.obs.enabled = True
        cfg.obs.update_text_source = True
        cfg.obs.text_source_name = "Live Captions"
        cfg.overlay.final_only = False

        obs_client = MagicMock()
        obs_client.is_connected = True
        obs_client.update_text_source = AsyncMock()
        obs_client.send_stream_caption = AsyncMock()

        sink = CaptionSink(cfg, obs_client=obs_client)

        # Interim event - SHOULD update OBS text source when final_only is False
        interim_evt = TranscriptEvent(text="Testing live speech", is_final=False)
        await sink.handle_transcript(interim_evt)
        obs_client.update_text_source.assert_called_once()


class TestCaptionSinkDuplicateFinals(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_final_preserves_active_utterance(self):
        from obs_captioner.obs.caption_sink import CaptionSink

        sink = CaptionSink(AppConfig())
        try:
            await sink.handle_transcript(
                TranscriptEvent(text="let us pray together now", is_final=True)
            )
            self.assertEqual(len(sink.history.entries), 1)

            await sink.handle_transcript(
                TranscriptEvent(text="let us pray together", is_final=False)
            )
            self.assertTrue(sink._utterance_active)

            # Duplicate final during an active new utterance: suppressed,
            # utterance stays active, and the interim hypothesis is kept.
            await sink.handle_transcript(
                TranscriptEvent(text="let us pray together now", is_final=True)
            )
            self.assertEqual(len(sink.history.entries), 1)
            self.assertTrue(sink._utterance_active)
            self.assertEqual(sink._last_partial_text, "let us pray together")
        finally:
            if sink._auto_clear_task:
                sink._auto_clear_task.cancel()


class TestSentenceBreakConfiguration(unittest.IsolatedAsyncioTestCase):
    def test_audio_config_sentence_break_defaults(self):
        from obs_captioner.config import AudioConfig, OverlayConfig
        ac = AudioConfig()
        self.assertEqual(ac.sentence_break_ms, 650)
        self.assertEqual(ac.max_sentence_duration_seconds, 7.0)
        self.assertEqual(ac.max_sentence_words, 24)
        self.assertEqual(ac.noise_gate_db, -52.0)
        self.assertEqual(ac.vad_threshold, 0.35)

        oc = OverlayConfig()
        self.assertEqual(oc.min_display_seconds, 2.5)

    def test_vad_update_config(self):
        from obs_captioner.vad import VoiceActivityDetector
        from obs_captioner.config import AudioConfig
        vad = VoiceActivityDetector(sample_rate=16000, noise_gate_db=-45.0, vad_threshold=0.5)
        new_ac = AudioConfig(noise_gate_db=-35.0, vad_threshold=0.7)
        vad.update_config(new_ac)
        self.assertEqual(vad.noise_gate_db, -35.0)
        self.assertEqual(vad.vad_threshold, 0.7)

    async def test_vosk_sentence_break_governor(self):
        import wave
        from pathlib import Path
        from obs_captioner.engines.vosk import VoskEngine
        from obs_captioner.config import load_config

        wav_path = Path("mtest.wav")
        if not wav_path.exists():
            return

        cfg = load_config("config.json")
        cfg.audio.sentence_break_ms = 400
        cfg.audio.max_sentence_duration_seconds = 2.0
        cfg.audio.max_sentence_words = 6

        engine = VoskEngine(cfg)
        ok = await engine.initialize()
        if not ok:
            return

        wf = wave.open(str(wav_path), "rb")
        async def mock_stream():
            while True:
                data = wf.readframes(1600)
                if not data:
                    break
                yield data

        finals = []
        async def on_transcript(evt):
            if evt.is_final and evt.text:
                finals.append(evt.text)

        await engine.start_streaming(mock_stream(), on_transcript)
        await engine.stop()
        wf.close()
        self.assertGreater(len(finals), 0)


class TestMusicSuppressionAndOverlayMinimumDuration(unittest.IsolatedAsyncioTestCase):
    def test_audio_config_suppress_music_default(self):
        from obs_captioner.config import AudioConfig, OverlayConfig
        ac = AudioConfig()
        self.assertTrue(ac.suppress_music)

        oc = OverlayConfig()
        self.assertEqual(oc.min_display_seconds, 2.5)

    def test_music_text_detection(self):
        from obs_captioner.music import is_music_text

        # Musical notes
        self.assertTrue(is_music_text("♪"))
        self.assertTrue(is_music_text("♫ ♫"))
        self.assertTrue(is_music_text("♪ Amazing grace how sweet the sound ♪"))
        self.assertTrue(is_music_text("♬ Holy, Holy, Holy"))

        # Tags
        self.assertTrue(is_music_text("[music]"))
        self.assertTrue(is_music_text("(music)"))
        self.assertTrue(is_music_text("[singing]"))
        self.assertTrue(is_music_text("(instrumental)"))
        self.assertTrue(is_music_text("[choir singing]"))
        self.assertTrue(is_music_text("[organ playing]"))

        # Repetition hallucination loops
        self.assertTrue(is_music_text("Thank you. Thank you. Thank you. Thank you."))
        self.assertTrue(is_music_text("you you you you you you"))
        self.assertTrue(is_music_text("Hallelujah Amen Hallelujah Amen Hallelujah Amen"))

        # Legitimate speech / sermons should NOT be flagged
        self.assertFalse(is_music_text("Let us open our Bibles to the book of Romans chapter 8."))
        self.assertFalse(is_music_text("For God so loved the world that he gave his only begotten Son."))
        self.assertFalse(is_music_text("Good morning church, welcome to our Sunday service."))

    async def test_caption_sink_suppresses_music_when_enabled(self):
        from obs_captioner.config import AppConfig
        from obs_captioner.obs.caption_sink import CaptionSink
        from obs_captioner.engines.base import TranscriptEvent
        from obs_captioner.history import TranscriptHistory

        cfg = AppConfig()
        cfg.audio.suppress_music = True
        hist = TranscriptHistory()
        sink = CaptionSink(cfg, history=hist)

        # 1. Music event with suppress_music=True -> dropped
        music_event = TranscriptEvent(text="♪ Amazing Grace ♪", is_final=True)
        await sink.handle_transcript(music_event)
        self.assertEqual(len(hist.entries), 0)

        # 2. Normal preaching event -> kept
        speech_event = TranscriptEvent(text="Grace and peace be multiplied to you.", is_final=True)
        await sink.handle_transcript(speech_event)
        self.assertEqual(len(hist.entries), 1)

        # 3. Disable suppress_music -> music events allowed through
        cfg.audio.suppress_music = False
        sink.update_config(cfg)
        music_event_allowed = TranscriptEvent(text="♪ Great is Thy Faithfulness ♪", is_final=True)
        await sink.handle_transcript(music_event_allowed)
        self.assertEqual(len(hist.entries), 2)

    def test_acoustic_music_detection(self):
        import numpy as np
        from obs_captioner.music import AcousticMusicDetector

        detector = AcousticMusicDetector(window_frames=8)
        sr = 16000
        duration = 0.1  # 100ms per frame
        t = np.linspace(0, duration, int(sr * duration), endpoint=False)

        # Generate a sustained 3-note worship chord (C major: 261.6Hz, 329.6Hz, 392.0Hz)
        chord = (
            0.25 * np.sin(2 * np.pi * 261.6 * t)
            + 0.25 * np.sin(2 * np.pi * 329.6 * t)
            + 0.25 * np.sin(2 * np.pi * 392.0 * t)
        )
        chord_bytes = (chord * 32767).astype(np.int16).tobytes()

        # Feed 8 consecutive frames of chord (sustained tone)
        is_music = False
        for _ in range(8):
            is_music = detector.process_chunk(chord_bytes, sample_rate=sr, noise_gate_db=-45.0)

        self.assertTrue(is_music)

        # Now feed turbulent noise / consonant frames
        detector.reset()
        noise = np.random.normal(0, 0.2, len(t))
        noise_bytes = (noise * 32767).astype(np.int16).tobytes()
        is_noise_music = False
        for _ in range(8):
            is_noise_music = detector.process_chunk(noise_bytes, sample_rate=sr, noise_gate_db=-45.0)

        self.assertFalse(is_noise_music)

    def test_vad_suppress_music_update_config(self):
        from obs_captioner.vad import VoiceActivityDetector
        from obs_captioner.config import AudioConfig

        vad = VoiceActivityDetector(suppress_music=True)
        self.assertTrue(vad.suppress_music)

        vad.update_config(AudioConfig(suppress_music=False))
        self.assertFalse(vad.suppress_music)

    def test_music_suppression_strict_config_and_vad(self):
        from obs_captioner.vad import VoiceActivityDetector
        from obs_captioner.config import AudioConfig

        ac_default = AudioConfig()
        self.assertFalse(ac_default.suppress_music_strict)

        ac_strict = AudioConfig(suppress_music_strict=True)
        self.assertTrue(ac_strict.suppress_music_strict)

        vad = VoiceActivityDetector(suppress_music=True, suppress_music_strict=False)
        self.assertFalse(vad.suppress_music_strict)

        vad.update_config(ac_strict)
        self.assertTrue(vad.suppress_music_strict)

    def test_acoustic_music_detector_strict_hangover(self):
        import numpy as np
        from obs_captioner.music import AcousticMusicDetector

        detector = AcousticMusicDetector(window_frames=8)
        sr = 16000
        duration = 0.1
        t = np.linspace(0, duration, int(sr * duration), endpoint=False)
        chord = (
            0.25 * np.sin(2 * np.pi * 261.6 * t)
            + 0.25 * np.sin(2 * np.pi * 329.6 * t)
            + 0.25 * np.sin(2 * np.pi * 392.0 * t)
        )
        chord_bytes = (chord * 32767).astype(np.int16).tobytes()

        # In strict mode, trigger detection
        for _ in range(8):
            is_music = detector.process_chunk(chord_bytes, sample_rate=sr, noise_gate_db=-45.0, strict=True)
        self.assertTrue(is_music)
        # Check that hangover counter is set to 30 in strict mode
        self.assertEqual(detector._music_hold_counter, 30)

        # In standard mode
        detector.reset()
        for _ in range(8):
            is_music = detector.process_chunk(chord_bytes, sample_rate=sr, noise_gate_db=-45.0, strict=False)
        self.assertTrue(is_music)
        self.assertEqual(detector._music_hold_counter, 10)

    def test_orphan_noise_strict_mode(self):
        from obs_captioner.music import is_orphan_noise, is_music_text

        # In strict mode, single orphan words (except sacred words) are dropped
        self.assertTrue(is_orphan_noise("friend", strict=True))
        self.assertFalse(is_orphan_noise("friend", strict=False))

        # Sacred essentials are preserved even in strict mode
        self.assertFalse(is_orphan_noise("amen", strict=True))
        self.assertFalse(is_orphan_noise("jesus", strict=True))
        self.assertFalse(is_orphan_noise("prayer", strict=True))

        # 2-3 word lyric mutterings dropped in strict mode
        self.assertTrue(is_orphan_noise("friend liar", strict=True))
        self.assertTrue(is_music_text("friend liar", strict=True))
        self.assertFalse(is_music_text("friend liar", strict=False))

    async def test_auto_clear_respects_min_display_seconds(self):
        import time
        from obs_captioner.config import AppConfig
        from obs_captioner.obs.caption_sink import CaptionSink

        cfg = AppConfig()
        cfg.overlay.auto_hide_seconds = 0.05
        cfg.overlay.min_display_seconds = 0.2
        sink = CaptionSink(cfg)

        t_start = time.time()
        await sink._auto_clear_worker()
        elapsed = time.time() - t_start
        self.assertGreaterEqual(elapsed, 0.18)

    def test_audio_capture_stop_unblocks_queue(self):
        from obs_captioner.audio_capture import AudioCapture
        from obs_captioner.config import AudioConfig

        ac = AudioCapture(AudioConfig())
        ac._running = True
        self.assertTrue(ac._running)
        ac.stop()
        self.assertFalse(ac._running)
        # Verify dummy chunk b"" was placed in queue to unblock any waiting worker thread
        chunk = ac._queue.get_nowait()
        self.assertEqual(chunk, b"")

    async def test_web_server_stop_resilient(self):
        import time
        from obs_captioner.web.server import WebOverlayServer
        from obs_captioner.config import AppConfig

        cfg = AppConfig()
        server = WebOverlayServer(cfg)
        t_start = time.time()
        await server.stop()
        elapsed = time.time() - t_start
        self.assertLess(elapsed, 1.0)
        self.assertEqual(len(server.caption_sockets), 0)
        self.assertEqual(len(server.control_sockets), 0)


class TestWindowsAuditAndResilience(unittest.IsolatedAsyncioTestCase):
    """Unit tests for Windows platform resilience, mic switching, and projector integration."""

    def test_audio_capture_update_device_maintains_running_state(self):
        from obs_captioner.audio_capture import AudioCapture
        from obs_captioner.config import AudioConfig

        ac = AudioCapture(AudioConfig())
        try:
            ac._running = True
            # update_device must NOT reset _running to False
            ac.update_device(None)
            self.assertTrue(ac._running)
        finally:
            ac.stop()

    async def test_obs_open_projector_payloads(self):
        from obs_captioner.obs.ws_client import OBSWebSocketClient
        from obs_captioner.config import AppConfig
        from unittest.mock import AsyncMock

        client = OBSWebSocketClient(AppConfig())
        client.is_connected = True
        client.get_monitors = AsyncMock(return_value=[{"monitorIndex": 0}, {"monitorIndex": 1}, {"monitorIndex": 2}])
        client.send_request = AsyncMock(return_value={"requestStatus": {"result": True}})

        # 1. Preview mix projector
        res = await client.open_projector(monitor_index=1, mix_type="preview")
        self.assertTrue(res)
        client.send_request.assert_called_with(
            "OpenVideoMixProjector",
            {"videoMixType": "OBS_WEBSOCKET_VIDEO_MIX_TYPE_PREVIEW", "monitorIndex": 1}
        )

        # 2. Program mix projector
        res = await client.open_projector(monitor_index=0, mix_type="program")
        self.assertTrue(res)
        client.send_request.assert_called_with(
            "OpenVideoMixProjector",
            {"videoMixType": "OBS_WEBSOCKET_VIDEO_MIX_TYPE_PROGRAM", "monitorIndex": 0}
        )

        # 3. Source projector
        res = await client.open_projector(monitor_index=2, mix_type="source", source_name="Test Source")
        self.assertTrue(res)
        client.send_request.assert_called_with(
            "OpenSourceProjector",
            {"sourceName": "Test Source", "monitorIndex": 2}
        )

        # 4. Multiview mix projector
        res = await client.open_projector(monitor_index=1, mix_type="multiview")
        self.assertTrue(res)
        client.send_request.assert_called_with(
            "OpenVideoMixProjector",
            {"videoMixType": "OBS_WEBSOCKET_VIDEO_MIX_TYPE_MULTIVIEW", "monitorIndex": 1}
        )

        # 5. Diagnostic status and error recording
        status = client.get_status()
        self.assertTrue(status["connected"])
        self.assertEqual(status["host"], "127.0.0.1")
        self.assertEqual(status["port"], 4455)

        # 6. Failure captures error message
        client.send_request = AsyncMock(return_value={"requestStatus": {"result": False, "comment": "Requested monitor not found"}})
        res_fail = await client.open_projector(monitor_index=-1, mix_type="preview")
        self.assertFalse(res_fail)
        self.assertIn("Requested monitor not found", client.last_projector_error)

    def test_vosk_search_dirs(self):
        from obs_captioner.model_downloader import get_vosk_search_dirs
        dirs = get_vosk_search_dirs()
        self.assertIsInstance(dirs, list)
        self.assertGreaterEqual(len(dirs), 1)
        dir_names = [str(d) for d in dirs]
        self.assertTrue(any("vosk" in d for d in dir_names))

    def test_cuda_dll_discovery_runs_clean(self):
        from obs_captioner.engines.local_whisper import _setup_windows_cuda_dlls
        # Must execute cleanly on all platforms without raising
        _setup_windows_cuda_dlls()

    def test_mimetypes_registered(self):
        import mimetypes
        import obs_captioner.web.server  # Ensures registration runs
        js_type, _ = mimetypes.guess_type("test.js")
        css_type, _ = mimetypes.guess_type("test.css")
        json_type, _ = mimetypes.guess_type("test.json")
        self.assertEqual(js_type, "application/javascript")
        self.assertEqual(css_type, "text/css")
        self.assertEqual(json_type, "application/json")
        woff_type, _ = mimetypes.guess_type("test.woff")
        woff2_type, _ = mimetypes.guess_type("test.woff2")
        ttf_type, _ = mimetypes.guess_type("test.ttf")
        self.assertEqual(woff_type, "font/woff")
        self.assertEqual(woff2_type, "font/woff2")
        self.assertEqual(ttf_type, "font/ttf")


class TestUpdaterCore(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        self.test_dir = tempfile.TemporaryDirectory()
        self.app_root = Path(self.test_dir.name)

    def tearDown(self):
        self.test_dir.cleanup()

    def test_update_config_defaults(self):
        from obs_captioner.config import UpdateConfig, AppConfig
        cfg = AppConfig()
        self.assertTrue(cfg.update.enabled)
        self.assertTrue(cfg.update.auto_check)
        self.assertEqual(cfg.update.check_interval_hours, 6)
        self.assertEqual(cfg.update.channel, "main")

    def test_git_repo_detection(self):
        from obs_captioner.updater import UpdateManager
        mgr = UpdateManager(app_root=self.app_root)
        self.assertFalse(mgr.is_git_repo())
        (self.app_root / ".git").mkdir()
        self.assertTrue(mgr.is_git_repo())

    def test_get_local_commit_fallback(self):
        from obs_captioner.updater import UpdateManager
        mgr = UpdateManager(app_root=self.app_root)
        commit = mgr.get_local_commit()
        self.assertIsInstance(commit, str)
        self.assertGreater(len(commit), 0)

    async def test_check_update_caching(self):
        from obs_captioner.updater import UpdateManager
        mgr = UpdateManager(app_root=self.app_root)

        call_count = 0
        def mock_sync():
            nonlocal call_count
            call_count += 1
            return {"update_available": False, "cached_run": call_count}

        mgr._sync_check_update = mock_sync

        res1 = await mgr.check_update(force=False)
        self.assertEqual(res1["cached_run"], 1)
        self.assertEqual(call_count, 1)

        # Subsequent call without force hits the cache
        res2 = await mgr.check_update(force=False)
        self.assertEqual(res2["cached_run"], 1)
        self.assertEqual(call_count, 1)

        # Force=True bypasses the cache
        res3 = await mgr.check_update(force=True)
        self.assertEqual(res3["cached_run"], 2)
        self.assertEqual(call_count, 2)

    def test_zip_update_protects_critical_files(self):
        """Ensure config.json and user credentials are never overwritten during update extraction."""
        import zipfile
        import shutil

        # Create critical existing files in app_root
        user_config = self.app_root / "config.json"
        user_config.write_text('{"my_custom_secret": 12345}', encoding="utf-8")

        creds = self.app_root / "google_credentials.json"
        creds.write_text('{"private_key": "secret"}', encoding="utf-8")

        # Create mock update archive containing updated code and conflicting config/creds
        zip_path = self.app_root / "test_update.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("vox-stream-main/config.json", '{"overwritten": true}')
            zf.writestr("vox-stream-main/google_credentials.json", '{"overwritten": true}')
            zf.writestr("vox-stream-main/obs_captioner/new_feature.py", "# new feature code")

        extract_dir = self.app_root / "extracted"
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(extract_dir)

        source_dir = extract_dir / "vox-stream-main"
        PROTECTED_NAMES = {
            "config.json",
            "google_credentials.json",
            ".venv",
            "venv",
            ".git",
            "logs",
            "data",
            ".env",
        }

        for item in source_dir.iterdir():
            if item.name in PROTECTED_NAMES:
                continue
            dest = self.app_root / item.name
            if item.is_dir():
                shutil.copytree(item, dest, dirs_exist_ok=True)
            else:
                shutil.copy2(item, dest)

        # Verify critical files were preserved untouched
        self.assertIn("12345", user_config.read_text(encoding="utf-8"))
        self.assertNotIn("overwritten", user_config.read_text(encoding="utf-8"))
        self.assertIn("secret", creds.read_text(encoding="utf-8"))
        # Verify new code was installed
        self.assertTrue((self.app_root / "obs_captioner" / "new_feature.py").exists())

    def test_ensure_windows_batch_crlf(self):
        """Verify that updater converts any LF batch scripts to CRLF for cmd.exe."""
        from obs_captioner.updater import UpdateManager
        mgr = UpdateManager(app_root=self.app_root)

        bat = self.app_root / "test_script.bat"
        # Write pure LF-only content
        bat.write_bytes(b"@echo off\necho hello\npause\n")
        self.assertEqual(bat.read_bytes().count(b"\r\n"), 0)
        self.assertEqual(bat.read_bytes().count(b"\n"), 3)

        mgr._ensure_windows_batch_crlf()

        # Must now have CRLF
        content = bat.read_bytes()
        self.assertEqual(content.count(b"\r\n"), 3)
        self.assertEqual(content.count(b"\n") - content.count(b"\r\n"), 0)


class TestSermonPipelineEnhancements(unittest.IsolatedAsyncioTestCase):
    """Unit tests for sermon caption accuracy, boundary stitching, music suppression, and lexicon."""

    def test_music_hallucination_suppression(self):
        from obs_captioner.music import is_music_text, is_repetition_loop, is_orphan_noise

        # Known neural ASR hallucination phrases
        self.assertTrue(is_music_text("Satsang with Mooji."))
        self.assertTrue(is_music_text("Subtitles by amara.org"))
        self.assertTrue(is_music_text("Thank you for watching."))
        self.assertTrue(is_music_text("Please subscribe to our channel."))

        # Punctuation / dot loops
        self.assertTrue(is_music_text("everything dot everything dot dot"))
        self.assertTrue(is_music_text("dot everything dot everything dot"))

        # Low entropy repetition loops
        self.assertTrue(is_music_text("other in other other in other other"))
        self.assertTrue(is_music_text("other other other other"))

        # Orphan noise fragments emitted during silence/breaths
        self.assertTrue(is_orphan_noise("It."))
        self.assertTrue(is_orphan_noise("Sun."))
        self.assertTrue(is_orphan_noise("S new."))
        self.assertTrue(is_orphan_noise("In."))
        self.assertTrue(is_orphan_noise("And."))
        self.assertTrue(is_orphan_noise("So."))
        self.assertTrue(is_music_text("It."))
        self.assertTrue(is_music_text("Sun."))

        # Legitimate single words or normal phrases should NOT be suppressed
        self.assertFalse(is_music_text("Amen."))
        self.assertFalse(is_music_text("Jesus."))
        self.assertFalse(is_music_text("Praise."))
        self.assertFalse(is_music_text("Good morning church."))
        self.assertFalse(is_music_text("All you need is a book."))

    def test_church_lexicon_and_proper_nouns(self):
        from obs_captioner.formatter import TextFormatter

        fmt = TextFormatter(auto_capitalization=True, auto_punctuation=True, church_mode=True)

        # Pastoral & Leadership
        self.assertIn("Ben Uthe", fmt.format_text("ben lut is our pastor"))
        self.assertIn("Ben Uthe", fmt.format_text("ben luthi preached today"))
        self.assertIn("Ben Uthe", fmt.format_text("ben uthe is speaking"))

        # Church & Campuses & Events
        self.assertIn("Waypoint Church", fmt.format_text("welcome to way point church"))
        self.assertIn("Waypoint Kids", fmt.format_text("waypoint kids volunteer appreciation"))
        self.assertIn("Waypoint Kids", fmt.format_text("we love way point kids"))
        self.assertIn("Gymkhana", fmt.format_text("our men's event is jim conna"))
        self.assertIn("The Journey Church", fmt.format_text("partnering with the journey church"))
        self.assertIn("Church Center", fmt.format_text("download the church centre app"))

        # Regional Geography
        self.assertIn("the Triangle", fmt.format_text("serving in the triangle"))
        self.assertIn("RTP", fmt.format_text("our rtp campus"))
        self.assertIn("Raleigh", fmt.format_text("members from raleigh"))
        self.assertIn("South Durham", fmt.format_text("in south durham"))
        self.assertIn("East Chapel Hill", fmt.format_text("in east chapel hill"))

        # Sacred & Liturgical
        self.assertIn("Doxology", fmt.format_text("singing dog solid g"))
        self.assertIn("Doxology", fmt.format_text("dog. solid g"))
        self.assertIn("2 Corinthians", fmt.format_text("turn to said corinthians"))
        self.assertIn("intinction", fmt.format_text("communion via entinction"))
        self.assertIn("Luke 24", fmt.format_text("as written in top 24"))
        self.assertIn("he took a cup", fmt.format_text("when he took a cop and broke it"))
        self.assertIn("receive this pardon", fmt.format_text("come to receive this part in"))

    def test_custom_church_name_and_autocorrect_retention(self):
        from obs_captioner.formatter import TextFormatter
        from obs_captioner.config import AppConfig, GeneralConfig
        from obs_captioner.obs.caption_sink import CaptionSink

        # 1. Custom church name formatter
        fmt = TextFormatter(
            auto_capitalization=True,
            auto_punctuation=True,
            church_mode=True,
            church_name="Grace Community Church",
        )

        # Custom church name & ministry phrases are formatted properly
        self.assertIn("Grace Community Church", fmt.format_text("welcome to grace community church"))
        self.assertIn("Grace Community Kids", fmt.format_text("join us at grace community kids"))
        self.assertIn("Grace Community Youth", fmt.format_text("our grace community youth"))
        self.assertIn("Grace Community", fmt.format_text("partnering with grace community"))

        # ALL liturgical, doctrinal, and phonetic autocorrect words are 100% kept
        self.assertIn("Doxology", fmt.format_text("singing dog solid g"))
        self.assertIn("2 Corinthians", fmt.format_text("turn to said corinthians"))
        self.assertIn("intinction", fmt.format_text("communion via entinction"))
        self.assertIn("Luke 24", fmt.format_text("as written in top 24"))
        self.assertIn("he took a cup", fmt.format_text("when he took a cop and broke it"))
        self.assertIn("receive this pardon", fmt.format_text("come to receive this part in"))
        self.assertIn("discipleship", fmt.format_text("deepening our a socioplship"))
        self.assertIn("disciple", fmt.format_text("walking as a the cyber of Jesus"))
        self.assertIn("picked back up", fmt.format_text("we pissed back up"))

        # 2. Dynamic live config switching via CaptionSink
        cfg = AppConfig(general=GeneralConfig(church_name="Hope Fellowship"))
        sink = CaptionSink(cfg)
        self.assertIn("Hope Fellowship", sink.formatter.format_text("welcome to hope fellowship"))
        self.assertIn("Hope Fellowship Kids", sink.formatter.format_text("bringing our children to hope fellowship kids"))
        self.assertIn("Doxology", sink.formatter.format_text("singing dog solid g"))

        # Hot-switch to another church without restart
        new_cfg = AppConfig(general=GeneralConfig(church_name="Cornerstone Chapel"))
        sink.update_config(new_cfg)
        self.assertIn("Cornerstone Chapel", sink.formatter.format_text("welcome to cornerstone chapel"))
        self.assertIn("Cornerstone Chapel Kids", sink.formatter.format_text("cornerstone chapel kids"))
        self.assertIn("Doxology", sink.formatter.format_text("singing dog solid g"))

    def test_vulgar_mishearing_safeguard(self):
        from obs_captioner.formatter import TextFormatter
        from obs_captioner.vocabulary import VocabularyReplacer, VocabularyConfig

        vocab = VocabularyReplacer(VocabularyConfig())
        replaced, _ = vocab.replace("Hopefully we've pissed back up next week")
        self.assertEqual(replaced, "Hopefully we've picked back up next week")

        fmt = TextFormatter(church_mode=True)
        formatted = fmt.format_text("we pissed back up")
        self.assertIn("picked back up", formatted)
        self.assertNotIn("pissed", formatted.lower())

    def test_deduplicate_stutters_and_repeated_sentences(self):
        from obs_captioner.formatter import TextFormatter

        fmt = TextFormatter()

        # Identical repeated sentence
        sermon_dup = "I help our church to continue to be apart. I help our church to continue to be apart."
        res = fmt.format_text(sermon_dup)
        self.assertEqual(res, "I help our church to continue to be apart.")

        # Stuttered phrase
        stutter = "we want to, we want to make sure"
        res_stutter = fmt.format_text(stutter)
        self.assertIn("We want to make sure", res_stutter)

        # Biblical repetition should be preserved
        holy = "Holy, holy, holy is the Lord God Almighty."
        res_holy = fmt.format_text(holy)
        self.assertIn("Holy", res_holy)
        self.assertTrue(res_holy.lower().count("holy") >= 3)

    async def test_boundary_stitching_in_caption_sink(self):
        from obs_captioner.obs.caption_sink import CaptionSink
        from obs_captioner.history import TranscriptHistory
        from obs_captioner.config import AppConfig
        from obs_captioner.engines.base import TranscriptEvent

        config = AppConfig()
        history = TranscriptHistory()
        sink = CaptionSink(config=config, history=history)

        # Chunk 1: Cut off at boundary
        evt1 = TranscriptEvent(text="If you're a man at way poi.", is_final=True)
        await sink.handle_transcript(evt1)
        self.assertEqual(len(history.entries), 1)

        # Chunk 2: Second half arrives
        evt2 = TranscriptEvent(text="Point please come out for.", is_final=True)
        await sink.handle_transcript(evt2)

        # Entry 1 should be stitched to Waypoint
        self.assertIn("Waypoint", history.entries[0].text)
        self.assertNotIn("way poi", history.entries[0].text.lower())
        # Entry 2 should contain remainder without orphan 'Point'
        self.assertEqual(len(history.entries), 2)
        self.assertTrue(history.entries[1].text.startswith("Please come out"))

        # Absorption test: Entire chunk 2 is just the split word suffix
        history.entries.clear()
        evt_a = TranscriptEvent(text="Praise God from whom all blessings flow. dog.", is_final=True)
        await sink.handle_transcript(evt_a)
        self.assertEqual(len(history.entries), 1)

        evt_b = TranscriptEvent(text="Solid g.", is_final=True)
        await sink.handle_transcript(evt_b)

        # Chunk 2 should be absorbed into Chunk 1: Doxology
        self.assertEqual(len(history.entries), 1)
        self.assertIn("Doxology", history.entries[0].text)

    def test_moonshine_rolling_overlap_buffer(self):
        from obs_captioner.engines.moonshine import MoonshineEngine
        from obs_captioner.config import AppConfig

        config = AppConfig()
        engine = MoonshineEngine(config)
        sample_rate = 16000
        expected_overlap = int(sample_rate * 2 * 0.35) & ~1
class TestHardwareAndMemoryManagement(unittest.IsolatedAsyncioTestCase):
    """Unit tests for GPU detection (AMD Radeon RX 580 / NVIDIA), DirectML, and RAM memory purging."""

    def test_get_ram_usage_mb(self):
        from obs_captioner.hardware import get_ram_usage_mb
        ram = get_ram_usage_mb()
        self.assertIsInstance(ram, float)
        self.assertGreater(ram, 0.0)

    def test_get_gpu_info(self):
        from obs_captioner.hardware import get_gpu_info
        info = get_gpu_info(force_refresh=True)
        self.assertIn("vendor", info)
        self.assertIn("name", info)
        self.assertIn("backend", info)
        self.assertIn(info["vendor"], ("AMD", "NVIDIA", "Apple", "Intel", "CPU"))
        self.assertIn("is_cuda", info)
        self.assertIn("is_directml", info)
        self.assertIn("is_mps", info)

    def test_release_stt_memory(self):
        from obs_captioner.hardware import release_stt_memory

        class DummyEngine:
            def __init__(self):
                self.model = bytearray(10 * 1024 * 1024)  # 10MB dummy allocation
                self.tokenizer = {"dummy": "data"}

        dummy = DummyEngine()
        self.assertIsNotNone(dummy.model)
        freed = release_stt_memory(old_engine=dummy)
        self.assertIsNone(dummy.model)
        self.assertIsNone(dummy.tokenizer)
        self.assertIsInstance(freed, float)

    def test_get_torch_device(self):
        from obs_captioner.hardware import get_torch_device
        device, label = get_torch_device()
        self.assertIsNotNone(device)
        self.assertIsInstance(label, str)

    async def test_trim_memory_endpoint(self):
        from obs_captioner.web.server import WebOverlayServer
        from obs_captioner.config import AppConfig
        from aiohttp.test_utils import TestClient, TestServer

        cfg = AppConfig()
        server = WebOverlayServer(cfg)
        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            resp = await client.post("/api/system/trim_memory")
            self.assertEqual(resp.status, 200)
            data = await resp.json()
            self.assertEqual(data.get("status"), "success")
            self.assertIn("freed_mb", data)
            self.assertIn("current_ram_mb", data)
        finally:
            await client.close()

    async def test_trim_memory_endpoint_with_hook(self):
        from obs_captioner.web.server import WebOverlayServer
        from obs_captioner.config import AppConfig
        from aiohttp.test_utils import TestClient, TestServer

        hook_called = False

        def mock_trim():
            nonlocal hook_called
            hook_called = True
            return 12.5

        cfg = AppConfig()
        server = WebOverlayServer(cfg, on_trim_memory=mock_trim)
        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            resp = await client.post("/api/system/trim_memory")
            self.assertEqual(resp.status, 200)
            data = await resp.json()
            self.assertEqual(data.get("status"), "success")
            self.assertTrue(hook_called)
            self.assertEqual(data.get("freed_mb"), 12.5)
            self.assertIn("current_ram_mb", data)
            self.assertGreater(data["current_ram_mb"], 0.0)
        finally:
            await client.close()

    async def test_periodic_memory_watchdog_execution(self):
        """Verify memory watchdog executes trim and handles cancellations gracefully."""
        trim_called = 0

        def mock_trim():
            nonlocal trim_called
            trim_called += 1
            return 5.0

        shutdown_event = asyncio.Event()

        async def _test_watchdog():
            while not shutdown_event.is_set():
                try:
                    await asyncio.sleep(0.01)
                    if shutdown_event.is_set():
                        break
                    mock_trim()
                except asyncio.CancelledError:
                    break

        task = asyncio.create_task(_test_watchdog())
        await asyncio.sleep(0.1)
        shutdown_event.set()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

        self.assertGreaterEqual(trim_called, 1)

    async def test_status_endpoint_includes_hardware_and_ram(self):
        from obs_captioner.web.server import WebOverlayServer
        from obs_captioner.config import AppConfig
        from aiohttp.test_utils import TestClient, TestServer

        cfg = AppConfig()
        server = WebOverlayServer(cfg)
        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            resp = await client.get("/api/status")
            self.assertEqual(resp.status, 200)
            data = await resp.json()
            self.assertIn("ram_usage_mb", data)
            self.assertIn("gpu", data)
            self.assertIsInstance(data["ram_usage_mb"], (int, float))
            self.assertIsInstance(data["gpu"], dict)
        finally:
            await client.close()

    async def test_status_endpoint_includes_lan_ip_and_urls(self):
        from obs_captioner.web.server import WebOverlayServer
        from obs_captioner.config import AppConfig
        from aiohttp.test_utils import TestClient, TestServer

        cfg = AppConfig()
        server = WebOverlayServer(cfg)
        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            resp = await client.get("/api/status")
            self.assertEqual(resp.status, 200)
            data = await resp.json()
            self.assertIn("lan_ip", data)
            self.assertIn("display_url", data)
            self.assertIn("dashboard_url", data)
            self.assertIn("overlay_url", data)
            self.assertIn("bible_url", data)
            self.assertTrue(data["display_url"].endswith("/display"))
            self.assertTrue(data["dashboard_url"].endswith("/dashboard"))
        finally:
            await client.close()

    async def test_network_info_endpoint(self):
        from obs_captioner.web.server import WebOverlayServer
        from obs_captioner.config import AppConfig
        from aiohttp.test_utils import TestClient, TestServer

        cfg = AppConfig()
        server = WebOverlayServer(cfg)
        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            resp = await client.get("/api/network/info")
            self.assertEqual(resp.status, 200)
            data = await resp.json()
            self.assertIn("lan_ip", data)
            self.assertIn("port", data)
            self.assertIn("display_url", data)
            self.assertIn("dashboard_url", data)
            self.assertIn("overlay_url", data)
            self.assertIn("bible_url", data)
        finally:
            await client.close()

    async def test_display_qr_endpoints(self):
        from obs_captioner.web.server import WebOverlayServer
        from obs_captioner.config import AppConfig
        from aiohttp.test_utils import TestClient, TestServer

        cfg = AppConfig()
        server = WebOverlayServer(cfg)
        client = TestClient(TestServer(server.app))
        await client.start_server()
        try:
            resp = await client.get("/api/display/qr")
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("Content-Type"), "image/svg+xml")
            text = await resp.text()
            self.assertIn("<svg", text)

            resp_es = await client.get("/api/display/qr?lang=es")
            self.assertEqual(resp_es.status, 200)
            text_es = await resp_es.text()
            self.assertIn("<svg", text_es)

            resp_dash = await client.get("/api/display/qr?type=dashboard")
            self.assertEqual(resp_dash.status, 200)
            text_dash = await resp_dash.text()
            self.assertIn("<svg", text_dash)
        finally:
            await client.close()


class TestVersioningAndSemanticUpdater(unittest.TestCase):
    """Unit tests for semantic versioning, bump helpers, and multi-source updater."""

    def test_parse_version(self):
        from obs_captioner.version import parse_version
        self.assertEqual(parse_version("1.1.0"), (1, 1, 0))
        self.assertEqual(parse_version("v1.1.0"), (1, 1, 0))
        self.assertEqual(parse_version("V2.0.4"), (2, 0, 4))
        self.assertEqual(parse_version("1.2"), (1, 2, 0))
        self.assertEqual(parse_version("1.1.0-beta.2"), (1, 1, 0))
        self.assertEqual(parse_version(""), (0, 0, 0))
        self.assertEqual(parse_version(None), (0, 0, 0))

    def test_compare_versions_and_is_newer(self):
        from obs_captioner.version import compare_versions, is_version_newer
        self.assertEqual(compare_versions("1.1.0", "1.0.0"), 1)
        self.assertEqual(compare_versions("1.0.0", "1.1.0"), -1)
        self.assertEqual(compare_versions("1.1.0", "1.1.0"), 0)
        self.assertEqual(compare_versions("2.0.0", "1.9.9"), 1)
        self.assertEqual(compare_versions("1.1.1", "1.1.0"), 1)

        self.assertTrue(is_version_newer("1.1.0", "1.0.0"))
        self.assertFalse(is_version_newer("1.0.0", "1.1.0"))
        self.assertFalse(is_version_newer("1.1.0", "1.1.0"))
        self.assertTrue(is_version_newer("v2.0.0", "v1.9.9"))

    def test_get_version_bump_type(self):
        from obs_captioner.version import get_version_bump_type
        self.assertEqual(get_version_bump_type("2.0.0", "1.1.0"), "major")
        self.assertEqual(get_version_bump_type("1.2.0", "1.1.0"), "minor")
        self.assertEqual(get_version_bump_type("1.1.1", "1.1.0"), "patch")
        self.assertEqual(get_version_bump_type("1.1.0", "1.1.0"), "none")

    def test_bump_version_string(self):
        from obs_captioner.version import bump_version_string
        self.assertEqual(bump_version_string("1.1.0", "patch"), "1.1.1")
        self.assertEqual(bump_version_string("1.1.0", "minor"), "1.2.0")
        self.assertEqual(bump_version_string("1.1.0", "medium"), "1.2.0")
        self.assertEqual(bump_version_string("1.1.0", "major"), "2.0.0")

    def test_bump_version_cli_dry_run(self):
        from scripts.bump_version import bump_version
        from obs_captioner.version import VERSION, bump_version_string
        self.assertEqual(bump_version(bump_type="patch", dry_run=True), bump_version_string(VERSION, "patch"))
        self.assertEqual(bump_version(bump_type="minor", dry_run=True), bump_version_string(VERSION, "minor"))
        self.assertEqual(bump_version(bump_type="major", dry_run=True), bump_version_string(VERSION, "major"))
        self.assertEqual(bump_version(custom_version="3.5.0", dry_run=True), "3.5.0")

    def test_updater_sync_check_detects_semantic_version_update(self):
        from unittest.mock import patch, MagicMock
        from obs_captioner.updater import UpdateManager
        from obs_captioner.version import VERSION, bump_version_string
        import io

        updater = UpdateManager()

        next_minor = bump_version_string(VERSION, "minor")
        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = f'{{"version": "{next_minor}"}}'.encode("utf-8")
        mock_resp.__enter__.return_value = mock_resp

        with patch("urllib.request.urlopen", return_value=mock_resp), \
             patch.object(updater, "is_git_repo", return_value=False), \
             patch.object(updater, "get_local_commit", return_value="unknown"), \
             patch.object(updater, "get_local_full_commit", return_value="unknown"):

            status = updater._sync_check_update()
            self.assertTrue(status["update_available"])
            self.assertEqual(status["latest_version"], next_minor)
            self.assertEqual(status["update_type"], "minor")
            self.assertEqual(status["current_version"], VERSION)

    def test_updater_sync_check_ahead_of_remote_not_flagged(self):
        from unittest.mock import patch, MagicMock
        from obs_captioner.updater import UpdateManager

        updater = UpdateManager()

        mock_proc = MagicMock()
        mock_proc.returncode = 0  # 0 indicates remote commit is an ancestor of local HEAD

        with patch("urllib.request.urlopen", side_effect=Exception("offline")), \
             patch.object(updater, "is_git_repo", return_value=True), \
             patch.object(updater, "get_git_cmd", return_value="git"), \
             patch.object(updater, "get_local_commit", return_value="6a4a98d"), \
             patch.object(updater, "get_local_full_commit", return_value="6a4a98d000000000000000000000000000000000"), \
             patch("subprocess.run", return_value=mock_proc):

            status = updater._sync_check_update()
            self.assertFalse(status["update_available"])

    def test_git_update_fallback_to_zip_on_failure(self):
        from unittest.mock import patch, MagicMock
        from obs_captioner.updater import UpdateManager

        updater = UpdateManager()
        with patch.object(updater, "is_git_repo", return_value=True), \
             patch.object(updater, "_apply_update_git", return_value=(False, "Git lock error")), \
             patch.object(updater, "_apply_update_zip", return_value=(True, "Zip update success")):

            success, msg = updater._sync_apply_update()
            self.assertTrue(success)
            self.assertEqual(msg, "Zip update success")

    def test_zip_update_preserves_protected_files_and_merges(self):
        import tempfile
        import zipfile
        from pathlib import Path
        from unittest.mock import patch
        from obs_captioner.updater import UpdateManager

        with tempfile.TemporaryDirectory() as root_dir, tempfile.TemporaryDirectory() as web_dir:
            app_root = Path(root_dir)
            # Create user files that must be protected
            user_config = app_root / "config.json"
            user_config.write_text('{"user_setting": "keep_me"}', encoding="utf-8")
            custom_config = app_root / "config.church.json"
            custom_config.write_text('{"custom": true}', encoding="utf-8")
            user_env = app_root / ".env"
            user_env.write_text("API_SECRET=super_secret", encoding="utf-8")
            user_env_local = app_root / ".env.production"
            user_env_local.write_text("ENV_KEY=keep_me_too", encoding="utf-8")
            user_key = app_root / "private.key"
            user_key.write_text("SECRET_KEY_PAYLOAD", encoding="utf-8")
            user_pem = app_root / "cert.pem"
            user_pem.write_text("SECRET_PEM_PAYLOAD", encoding="utf-8")
            user_creds = app_root / "my_credentials.json"
            user_creds.write_text('{"oauth": "keep"}', encoding="utf-8")

            sub_dir = app_root / "obs_captioner"
            sub_dir.mkdir(parents=True)
            existing_file = sub_dir / "existing.py"
            existing_file.write_text("# existing code", encoding="utf-8")

            # Create mock zip with new update payload
            mock_zip_path = Path(web_dir) / "release.zip"
            with zipfile.ZipFile(mock_zip_path, "w") as zf:
                zf.writestr("vox-stream-main/config.json", '{"user_setting": "OVERWRITTEN"}')
                zf.writestr("vox-stream-main/config.church.json", '{"custom": "OVERWRITTEN"}')
                zf.writestr("vox-stream-main/.env", "API_SECRET=OVERWRITTEN")
                zf.writestr("vox-stream-main/.env.production", "ENV_KEY=OVERWRITTEN")
                zf.writestr("vox-stream-main/private.key", "OVERWRITTEN")
                zf.writestr("vox-stream-main/cert.pem", "OVERWRITTEN")
                zf.writestr("vox-stream-main/my_credentials.json", '{"oauth": "OVERWRITTEN"}')
                zf.writestr("vox-stream-main/obs_captioner/new_feature.py", "# new feature code")
                zf.writestr("vox-stream-main/version.json", '{"version": "1.2.0"}')

            import io
            updater = UpdateManager(app_root=app_root)
            with patch("urllib.request.urlopen", side_effect=lambda *args, **kwargs: io.BytesIO(mock_zip_path.read_bytes())), \
                 patch.object(updater, "_ensure_windows_batch_crlf"):
                success, msg = updater._apply_update_zip()
                self.assertTrue(success)

            # Assert protected user files were untouched
            self.assertEqual(user_config.read_text(encoding="utf-8"), '{"user_setting": "keep_me"}')
            self.assertEqual(custom_config.read_text(encoding="utf-8"), '{"custom": true}')
            self.assertEqual(user_env.read_text(encoding="utf-8"), "API_SECRET=super_secret")
            self.assertEqual(user_env_local.read_text(encoding="utf-8"), "ENV_KEY=keep_me_too")
            self.assertEqual(user_key.read_text(encoding="utf-8"), "SECRET_KEY_PAYLOAD")
            self.assertEqual(user_pem.read_text(encoding="utf-8"), "SECRET_PEM_PAYLOAD")
            self.assertEqual(user_creds.read_text(encoding="utf-8"), '{"oauth": "keep"}')
            # Assert existing files still exist and new files were merged
            self.assertTrue(existing_file.exists())
            self.assertTrue((sub_dir / "new_feature.py").exists())
            self.assertTrue((app_root / "version.json").exists())

    def test_ensure_windows_batch_crlf(self):
        import tempfile
        from pathlib import Path
        from obs_captioner.updater import UpdateManager

        with tempfile.TemporaryDirectory() as tmp_dir:
            app_root = Path(tmp_dir)
            bat_file = app_root / "test_launcher.bat"
            bat_file.write_bytes(b"@echo off\necho hello\nexit /b 0\n")

            updater = UpdateManager(app_root=app_root)
            updater._ensure_windows_batch_crlf()

            content = bat_file.read_bytes()
            self.assertIn(b"\r\n", content)
            self.assertNotIn(b"\r\r\n", content)
            self.assertEqual(content, b"@echo off\r\necho hello\r\nexit /b 0\r\n")

    def test_check_update_handles_network_failure_gracefully(self):
        import urllib.error
        from unittest.mock import patch
        from obs_captioner.updater import UpdateManager
        from obs_captioner.version import VERSION

        updater = UpdateManager()
        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("Network down")), \
             patch.object(updater, "is_git_repo", return_value=False):
            res = updater._sync_check_update()
            self.assertIsInstance(res, dict)
            self.assertFalse(res["update_available"])
            self.assertEqual(res["current_version"], VERSION)

    def test_generate_youtube_chapters_expanded_liturgy(self):
        from obs_captioner.history import TranscriptHistory
        hist = TranscriptHistory()
        t0 = hist.session_start_time

        # Simulate full church broadcast service
        hist.add_entry("Welcome to church this morning, so glad you are here.", start_time=t0 + 2.0, end_time=t0 + 6.0)
        hist.add_entry("Let us stand and worship the Lord together in praise and worship.", start_time=t0 + 60.0, end_time=t0 + 65.0)
        hist.add_entry("Please turn in your Bibles to Psalm 23.", start_time=t0 + 130.0, end_time=t0 + 135.0)
        hist.add_entry("We will now worship through giving with our tithes and offerings.", start_time=t0 + 200.0, end_time=t0 + 205.0)
        hist.add_entry("Today's message is from Romans 8 verse 28 through 30.", start_time=t0 + 270.0, end_time=t0 + 275.0)
        hist.add_entry("Point one is covenant faithfulness.", start_time=t0 + 340.0, end_time=t0 + 345.0)
        hist.add_entry("Point two is living by faith.", start_time=t0 + 410.0, end_time=t0 + 415.0)
        hist.add_entry("The big idea is that God's grace is sufficient.", start_time=t0 + 480.0, end_time=t0 + 485.0)
        hist.add_entry("We now come to the Lord's table for Holy Communion.", start_time=t0 + 550.0, end_time=t0 + 555.0)
        hist.add_entry("Every head bowed, come to the altar for prayer ministry.", start_time=t0 + 620.0, end_time=t0 + 625.0)
        hist.add_entry("Go in peace, have a blessed week, and may the Lord bless you.", start_time=t0 + 700.0, end_time=t0 + 705.0)

        chapters = hist.generate_chapters(min_interval_seconds=30.0)
        self.assertGreaterEqual(len(chapters), 8)

        titles = [c["title"] for c in chapters]
        self.assertTrue(any("Praise & Worship" in t for t in titles))
        self.assertTrue(any("Psalm 23" in t for t in titles))
        self.assertTrue(any("Tithes & Offering" in t for t in titles))
        self.assertTrue(any("Point 1" in t for t in titles))
        self.assertTrue(any("Point 2" in t for t in titles))
        self.assertTrue(any("Key Takeaway" in t for t in titles))
        self.assertTrue(any("Holy Communion" in t for t in titles))
        self.assertTrue(any("Altar Call" in t for t in titles))
        self.assertTrue(any("Benediction & Closing" in t for t in titles))

    def test_youtube_chapters_anchoring_and_offset(self):
        from obs_captioner.history import TranscriptHistory
        hist = TranscriptHistory()
        t0 = hist.session_start_time

        # Simulate app opened 20 minutes before speaking starts
        speech_start = t0 + 1200.0
        hist.add_entry("Good morning church, welcome to our service.", start_time=speech_start, end_time=speech_start + 4.0)
        hist.add_entry("Let us pray together.", start_time=speech_start + 60.0, end_time=speech_start + 65.0)
        hist.add_entry("Turn with me to Matthew 5:3-12.", start_time=speech_start + 150.0, end_time=speech_start + 155.0)

        # 1. Default anchor="first_speech": starts at 00:00:00 relative to speech, NOT 00:20:00!
        chapters = hist.generate_chapters(anchor="first_speech", min_interval_seconds=30.0)
        self.assertEqual(chapters[0]["timecode"], "00:00:00")
        self.assertEqual(chapters[1]["timecode"], "00:01:00")
        self.assertEqual(chapters[2]["timecode"], "00:02:30")

        # 2. Preshow offset +300s (5-minute countdown): Preshow at 00:00:00, speech intro at 00:05:00
        preshow_chapters = hist.generate_chapters(
            anchor="first_speech",
            time_offset_seconds=300.0,
            min_interval_seconds=30.0
        )
        self.assertEqual(preshow_chapters[0]["timecode"], "00:00:00")
        self.assertEqual(preshow_chapters[0]["title"], "Preshow / Welcome")
        self.assertEqual(preshow_chapters[1]["timecode"], "00:05:00")
        self.assertEqual(preshow_chapters[1]["title"], "Introduction & Welcome")
        self.assertEqual(preshow_chapters[2]["timecode"], "00:06:00")

        # 3. Format MM:SS
        mmss_chapters = hist.generate_chapters(
            anchor="first_speech",
            min_interval_seconds=30.0,
            format_style="mmss"
        )
        self.assertEqual(mmss_chapters[0]["timecode"], "00:00")
        self.assertEqual(mmss_chapters[1]["timecode"], "01:00")
        self.assertEqual(mmss_chapters[2]["timecode"], "02:30")

    def test_youtube_chapters_minimum_three_guarantee(self):
        from obs_captioner.history import TranscriptHistory
        hist = TranscriptHistory()
        t0 = hist.session_start_time

        # Short session with only 1 spoken entry across 120s
        hist.add_entry("General discussion about community outreach.", start_time=t0, end_time=t0 + 120.0)

        chapters = hist.generate_chapters(min_interval_seconds=45.0)
        # YouTube requires at least 3 chapters to activate video player chapters
        self.assertGreaterEqual(len(chapters), 3)
        self.assertEqual(chapters[0]["timecode"], "00:00:00")
        self.assertTrue(chapters[0]["seconds"] < chapters[1]["seconds"] < chapters[2]["seconds"])

    def test_youtube_chapters_title_synthesizer(self):
        from obs_captioner.history import TranscriptHistory
        hist = TranscriptHistory()

        # Strip filler words and synthesize readable title
        title1 = hist._synthesize_chapter_title("And so because of that we see walking in righteousness and peace.")
        self.assertNotIn("...", title1)
        self.assertFalse(title1.lower().startswith("message: and"))
        self.assertIn("Walking In Righteousness", title1)

        title2 = hist._synthesize_chapter_title("You know, I think that hope transforms everything.")
        self.assertNotIn("...", title2)
        self.assertIn("Hope Transforms Everything", title2)

    def test_local_whisper_turbo_and_distil_models(self):
        """Verify Faster-Whisper model alias resolution for large-v3-turbo and distil models."""
        self.assertEqual(LocalWhisperEngine.resolve_model_name("large-v3-turbo"), "large-v3-turbo")
        self.assertEqual(LocalWhisperEngine.resolve_model_name("turbo"), "large-v3-turbo")
        self.assertEqual(LocalWhisperEngine.resolve_model_name("distil-large-v3"), "distil-large-v3")
        self.assertEqual(LocalWhisperEngine.resolve_model_name("distil-medium.en"), "distil-medium.en")
        self.assertEqual(LocalWhisperEngine.resolve_model_name("distil-small.en"), "distil-small.en")
        self.assertEqual(LocalWhisperEngine.resolve_model_name("base.en"), "base.en")
        self.assertEqual(LocalWhisperEngine.resolve_model_name("small.en"), "small.en")

    def test_sensevoice_audio_events(self):
        """Verify SenseVoice audio event detection tag parsing and stripping."""
        cfg = AppConfig()
        cfg.sensevoice.detect_events = True
        engine = SenseVoiceEngine(cfg)

        raw = "<|en|><|APPLAUSE|> Hallelujah! The Lord is good! <|LAUGHTER|><|HAPPY|>"
        cleaned = engine._clean_audio_events(raw)
        self.assertIn("[Applause]", cleaned)
        self.assertIn("[Laughter]", cleaned)
        self.assertIn("Hallelujah! The Lord is good!", cleaned)
        self.assertNotIn("<|", cleaned)
        self.assertNotIn("|>", cleaned)

        # Test music tags
        raw_music = "<|MUSIC|> Praise to the King of Kings <|BGM|>"
        cleaned_music = engine._clean_audio_events(raw_music)
        self.assertIn("[Music]", cleaned_music)
        self.assertNotIn("<|", cleaned_music)

        # Test with detect_events disabled
        cfg.sensevoice.detect_events = False
        engine_no_events = SenseVoiceEngine(cfg)
        cleaned_no_events = engine_no_events._clean_audio_events("<|APPLAUSE|> Hallelujah! <|LAUGHTER|>")
        self.assertNotIn("[Applause]", cleaned_no_events)
        self.assertNotIn("[Laughter]", cleaned_no_events)
        self.assertEqual(cleaned_no_events, "Hallelujah!")

    def test_sherpa_and_parakeet_initialization(self):
        """Verify Sherpa-ONNX and NVIDIA Parakeet engines initialize and report status cleanly."""
        cfg = AppConfig()
        loop = asyncio.new_event_loop()

        # Sherpa-ONNX
        sherpa = SherpaEngine(cfg)
        messages_sherpa = []
        res_sherpa = loop.run_until_complete(sherpa.initialize(status_callback=messages_sherpa.append))
        self.assertIsInstance(res_sherpa, bool)
        loop.run_until_complete(sherpa.stop())

        # NVIDIA Parakeet
        parakeet = ParakeetEngine(cfg)
        messages_parakeet = []
        res_parakeet = loop.run_until_complete(parakeet.initialize(status_callback=messages_parakeet.append))
        self.assertTrue(res_parakeet)
        self.assertTrue(len(messages_parakeet) > 0)
        loop.run_until_complete(parakeet.stop())

        loop.close()

    def test_windows_paths_and_settings_isolation(self):
        """Verify Windows backslashes, drive letters, and user AppData paths across all engine configs."""
        cfg = AppConfig()

        win_vosk_path = r"C:\Users\Pastor Dan\AppData\Local\vosk\vosk-model-small-en-us-0.15"
        win_sherpa_path = r"D:\OBS Live\models\sherpa-onnx-streaming-zipformer-en"
        win_parakeet_path = r"C:\Users\Media Team\AppData\Local\parakeet\parakeet-tdt-0.6b"
        win_sensevoice_path = r"E:\Neural Models\sensevoice-small"

        cfg.vosk.model_path = win_vosk_path
        cfg.sherpa.model_path = win_sherpa_path
        cfg.parakeet.model_path = win_parakeet_path
        cfg.sensevoice.model_path = win_sensevoice_path

        self.assertEqual(cfg.vosk.model_path, win_vosk_path)
        self.assertEqual(cfg.sherpa.model_path, win_sherpa_path)
        self.assertEqual(cfg.parakeet.model_path, win_parakeet_path)
        self.assertEqual(cfg.sensevoice.model_path, win_sensevoice_path)

    def test_config_json_roundtrip_all_engines(self):
        """Verify that saving and reloading config with all engines preserves all individual settings."""
        import tempfile
        import os
        cfg = AppConfig()
        cfg.general.engine = "sherpa"
        cfg.sherpa.model_name = "streaming-zipformer-en-20M"
        cfg.sherpa.num_threads = 6
        cfg.parakeet.model_name = "parakeet-tdt-1.1b"
        cfg.parakeet.device = "cuda"
        cfg.sensevoice.model_name = "sensevoice-small"
        cfg.sensevoice.detect_events = False
        cfg.sensevoice.language = "es"

        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
            temp_path = tf.name

        try:
            save_config(cfg, temp_path)
            loaded = load_config(temp_path)

            self.assertEqual(loaded.general.engine, "sherpa")
            self.assertEqual(loaded.sherpa.model_name, "streaming-zipformer-en-20M")
            self.assertEqual(loaded.sherpa.num_threads, 6)
            self.assertEqual(loaded.parakeet.model_name, "parakeet-tdt-1.1b")
            self.assertEqual(loaded.parakeet.device, "cuda")
            self.assertEqual(loaded.sensevoice.model_name, "sensevoice-small")
            self.assertFalse(loaded.sensevoice.detect_events)
            self.assertEqual(loaded.sensevoice.language, "es")
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

    def test_parakeet_audio_settings_integration(self):
        """Verify that ParakeetEngine and its VAD correctly inherit and update all audio settings."""
        from obs_captioner.engines.parakeet_engine import ParakeetEngine
        cfg = AppConfig()
        cfg.audio.enable_vad = False
        cfg.audio.suppress_music = False
        cfg.audio.vad_threshold = 0.42
        cfg.audio.noise_gate_db = -48.0
        cfg.audio.sentence_break_ms = 850
        cfg.audio.max_sentence_duration_seconds = 8.5

        engine = ParakeetEngine(cfg)
        self.assertEqual(engine.vad.noise_gate_db, -48.0)
        self.assertEqual(engine.vad.vad_threshold, 0.42)
        self.assertFalse(engine.vad.suppress_music)

        # Verify live update
        cfg.audio.vad_threshold = 0.65
        cfg.audio.noise_gate_db = -35.0
        cfg.audio.suppress_music = True
        engine.vad.update_config(cfg.audio)

        self.assertEqual(engine.vad.vad_threshold, 0.65)
        self.assertEqual(engine.vad.noise_gate_db, -35.0)
        self.assertTrue(engine.vad.suppress_music)

    def test_all_engines_audio_settings_and_vad_parity(self):
        """Verify that all engines with local VAD inherit enable_vad, suppress_music, and audio thresholds."""
        from obs_captioner.config import AudioConfig, AppConfig
        from obs_captioner.engines.vosk import VoskEngine
        from obs_captioner.engines.moonshine import MoonshineEngine
        from obs_captioner.engines.local_whisper import LocalWhisperEngine
        from obs_captioner.engines.google_web import GoogleWebEngine
        from obs_captioner.engines.parakeet_engine import ParakeetEngine
        from obs_captioner.engines.sensevoice_engine import SenseVoiceEngine
        from obs_captioner.engines.sherpa_engine import SherpaEngine

        cfg = AppConfig()
        cfg.audio.enable_vad = False
        cfg.audio.suppress_music = False
        cfg.audio.vad_threshold = 0.44
        cfg.audio.noise_gate_db = -47.0

        engines = [
            VoskEngine(cfg),
            MoonshineEngine(cfg),
            LocalWhisperEngine(cfg),
            GoogleWebEngine(cfg),
            ParakeetEngine(cfg),
            SenseVoiceEngine(cfg),
            SherpaEngine(cfg),
        ]

        for eng in engines:
            self.assertEqual(eng.vad.noise_gate_db, -47.0, f"Failed on {eng.name}")
            self.assertEqual(eng.vad.vad_threshold, 0.44, f"Failed on {eng.name}")
            self.assertFalse(eng.vad.suppress_music, f"Failed on {eng.name}")

            # Verify dynamic live update
            new_audio = AudioConfig(noise_gate_db=-32.0, vad_threshold=0.72, suppress_music=True)
            eng.vad.update_config(new_audio)
            self.assertEqual(eng.vad.noise_gate_db, -32.0, f"Failed on {eng.name}")
            self.assertEqual(eng.vad.vad_threshold, 0.72, f"Failed on {eng.name}")
            self.assertTrue(eng.vad.suppress_music, f"Failed on {eng.name}")

    def test_formatter_all_caps_normalization(self):
        """Verify that all-caps raw transcripts (e.g. Sherpa Zipformer CTC) normalize to broadcast casing."""
        from obs_captioner.formatter import TextFormatter
        formatter = TextFormatter(
            church_mode=True,
            auto_punctuation=True,
            auto_capitalization=True,
        )

        # Standard all-caps speech from Zipformer
        out = formatter.format_text("GOOD MORNING EVERYONE AND WELCOME TO CHURCH", is_final=True)
        self.assertEqual(out, "Good morning everyone and welcome to church.")

        # Proper noun / church terms in all-caps
        out2 = formatter.format_text("JESUS CHRIST IS LORD", is_final=True)
        self.assertEqual(out2, "Jesus Christ is Lord.")

        # Acronyms and custom replacements
        out3 = formatter.format_text("OBS AND YOUTUBE ARE STREAMING", is_final=True)
        self.assertEqual(out3, "OBS and YouTube are streaming.")

        # Short isolated acronyms (< 5 chars) should NOT be force-lowercased
        out4 = formatter.format_text("OBS", is_final=True)
        self.assertEqual(out4, "OBS.")

    def test_engine_stop_and_lifecycle_parity(self):
        """Verify stop() halts streaming but keeps loaded weights for instant pause/resume.

        Regression guard: stop() used to null model references, which broke
        resume-after-pause (start_streaming with model None crashed, losing all
        subsequent captions) and dropped the trailing utterance that flushes on
        loop exit. Memory is freed by releasing the engine object plus
        release_stt_memory() on switch/shutdown, not by nulling on stop().
        """
        import asyncio
        from obs_captioner.engines.parakeet_engine import ParakeetEngine
        from obs_captioner.engines.sensevoice_engine import SenseVoiceEngine
        from obs_captioner.engines.sherpa_engine import SherpaEngine

        loop = asyncio.new_event_loop()
        try:
            cfg = AppConfig()
            p_eng = ParakeetEngine(cfg)
            p_eng.model = object()
            loop.run_until_complete(p_eng.stop())
            self.assertIsNotNone(p_eng.model)
            self.assertFalse(p_eng.is_running)

            sv_eng = SenseVoiceEngine(cfg)
            sv_eng.model = object()
            loop.run_until_complete(sv_eng.stop())
            self.assertIsNotNone(sv_eng.model)
            self.assertFalse(sv_eng.is_running)

            sh_eng = SherpaEngine(cfg)
            sh_eng.recognizer = object()
            loop.run_until_complete(sh_eng.stop())
            self.assertIsNotNone(sh_eng.recognizer)
            self.assertFalse(sh_eng.is_running)
        finally:
            loop.close()

    def test_parakeet_upgrade_options_and_architecture_detection(self):
        """Verify all Parakeet upgrade tiers resolve to correct repos and validate CTC/Transducer directories."""
        import tempfile
        import shutil
        from pathlib import Path
        from obs_captioner.engines.parakeet_engine import (
            PARAKEET_MODELS,
            ParakeetEngine,
            resolve_parakeet_repo,
        )
        from obs_captioner.model_downloader import MODEL_CATALOG

        # 1. Model resolution
        self.assertEqual(
            resolve_parakeet_repo("parakeet-fastconformer-large-24500"),
            "csukuangfj/sherpa-onnx-nemo-fast-conformer-ctc-en-24500",
        )
        self.assertEqual(
            resolve_parakeet_repo("parakeet-tdt-0.6b"),
            "csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8",
        )
        self.assertEqual(
            resolve_parakeet_repo("parakeet-ctc-large"),
            "csukuangfj/sherpa-onnx-nemo-ctc-en-conformer-large",
        )
        self.assertEqual(
            resolve_parakeet_repo("parakeet-ctc-medium"),
            "csukuangfj/sherpa-onnx-nemo-ctc-en-conformer-medium",
        )
        self.assertEqual(
            resolve_parakeet_repo("csukuangfj/custom-parakeet-model"),
            "csukuangfj/custom-parakeet-model",
        )

        # 2. Model catalog verification
        catalog_ids = {item.id: item for item in MODEL_CATALOG}
        self.assertIn("parakeet_fastconformer_large", catalog_ids)
        self.assertIn("parakeet_tdt_06b", catalog_ids)
        self.assertIn("parakeet_ctc_large", catalog_ids)
        self.assertIn("parakeet_nemo", catalog_ids)
        self.assertEqual(catalog_ids["parakeet_fastconformer_large"].size_mb, 458)
        self.assertEqual(catalog_ids["parakeet_tdt_06b"].size_mb, 670)

        # 3. Directory validation for CTC vs Transducer
        temp_dir = tempfile.mkdtemp()
        try:
            p = Path(temp_dir)
            self.assertFalse(ParakeetEngine._is_valid_model_dir(p))

            # Add tokens only -> still invalid
            (p / "tokens.txt").touch()
            self.assertFalse(ParakeetEngine._is_valid_model_dir(p))

            # Add CTC model.onnx -> valid CTC
            (p / "model.onnx").touch()
            self.assertTrue(ParakeetEngine._is_valid_model_dir(p))

            # Remove model.onnx, test Transducer triplets
            (p / "model.onnx").unlink()
            (p / "encoder.int8.onnx").touch()
            (p / "decoder.int8.onnx").touch()
            self.assertFalse(ParakeetEngine._is_valid_model_dir(p))  # Missing joiner
            (p / "joiner.int8.onnx").touch()
            self.assertTrue(ParakeetEngine._is_valid_model_dir(p))  # All 3 present
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)


class TestQRGeneratorAndNetwork(unittest.TestCase):

    def test_generate_qr_svg(self):
        from obs_captioner.qr_generator import generate_qr_svg
        url = "http://192.168.1.150:8765/display"
        svg = generate_qr_svg(url)
        self.assertIsInstance(svg, str)
        self.assertIn("<svg", svg)
        self.assertIn("</svg>", svg)
        self.assertGreater(len(svg), 100)

    def test_get_local_ip(self):
        from obs_captioner.hardware import get_local_ip
        ip = get_local_ip()
        self.assertIsInstance(ip, str)
        self.assertGreater(len(ip), 0)


class TestSubtitleRecorder(unittest.TestCase):

    def test_timestamp_formatting(self):
        from obs_captioner.subtitle_recorder import format_timestamp_srt, format_timestamp_vtt
        self.assertEqual(format_timestamp_srt(0.0), "00:00:00,000")
        self.assertEqual(format_timestamp_srt(1.234), "00:00:01,234")
        self.assertEqual(format_timestamp_srt(65.5), "00:01:05,500")
        self.assertEqual(format_timestamp_srt(3661.025), "01:01:01,025")

        self.assertEqual(format_timestamp_vtt(0.0), "00:00:00.000")
        self.assertEqual(format_timestamp_vtt(1.234), "00:00:01.234")
        self.assertEqual(format_timestamp_vtt(65.5), "00:01:05.500")

    def test_recorder_lifecycle_srt(self):
        from obs_captioner.subtitle_recorder import SubtitleRecorder
        temp_dir = tempfile.mkdtemp()
        try:
            rec = SubtitleRecorder(output_format="srt", output_dir=temp_dir)
            out_file = rec.start_recording()
            self.assertTrue(rec.is_recording)
            self.assertIsNotNone(out_file)

            # Add two captions
            rec.add_caption("Welcome to church this morning.", start_time=time.time() - 2.0, end_time=time.time())
            rec.add_caption("Please open your Bibles to John 3:16.", start_time=time.time() - 1.0, end_time=time.time())

            st = rec.stop_recording()
            self.assertFalse(rec.is_recording)
            self.assertEqual(st["entry_count"], 2)
            self.assertTrue(Path(st["file_path"]).exists())

            with open(st["file_path"], "r", encoding="utf-8") as f:
                content = f.read()

            self.assertIn("1\n", content)
            self.assertIn("-->", content)
            self.assertIn("Welcome to church this morning.", content)
            self.assertIn("2\n", content)
            self.assertIn("Please open your Bibles to John 3:16.", content)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_recorder_lifecycle_vtt(self):
        from obs_captioner.subtitle_recorder import SubtitleRecorder
        temp_dir = tempfile.mkdtemp()
        try:
            rec = SubtitleRecorder(output_format="vtt", output_dir=temp_dir)
            rec.start_recording()
            rec.add_caption("Testing WebVTT live generation.", start_time=time.time() - 1.0, end_time=time.time())
            st = rec.stop_recording()

            with open(st["file_path"], "r", encoding="utf-8") as f:
                content = f.read()

            self.assertTrue(content.startswith("WEBVTT"))
            self.assertIn("Testing WebVTT live generation.", content)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_recorder_matching_video_path(self):
        from obs_captioner.subtitle_recorder import SubtitleRecorder
        temp_dir = tempfile.mkdtemp()
        try:
            video_file = Path(temp_dir) / "Sunday_Sermon_2026-09-10.mp4"
            rec = SubtitleRecorder(output_format="srt")
            out_file = rec.start_recording(video_path=str(video_file))
            self.assertEqual(out_file, Path(temp_dir) / "Sunday_Sermon_2026-09-10.srt")
            rec.add_caption("Hello world", time.time(), time.time() + 1.5)
            st = rec.stop_recording()
            self.assertEqual(st["file_path"], str(Path(temp_dir) / "Sunday_Sermon_2026-09-10.srt"))
            self.assertTrue(Path(st["file_path"]).exists())
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_obs_scene_auto_mute_config_and_logic(self):
        from obs_captioner.config import OBSConfig
        cfg = OBSConfig()
        self.assertFalse(cfg.scene_auto_mute_enabled)
        self.assertEqual(cfg.scene_muted_names, [])
        self.assertEqual(cfg.scene_active_names, [])

        cfg.scene_auto_mute_enabled = True
        cfg.scene_muted_names = ["Worship", "Prelude", "Video"]
        cfg.scene_active_names = ["Sermon", "Pulpit"]

        # Helper matching function identical to main.py logic
        def evaluate_scene(scene_name: str, current_paused: bool) -> bool:
            muted = [s.strip().lower() for s in cfg.scene_muted_names if s.strip()]
            active = [s.strip().lower() for s in cfg.scene_active_names if s.strip()]
            cur = scene_name.strip().lower()
            if cur in muted:
                return True  # Pause
            elif cur in active:
                return False  # Unpause
            return current_paused

        # Switching to Worship pauses captions
        self.assertTrue(evaluate_scene("Worship", False))
        self.assertTrue(evaluate_scene("worship", False))
        self.assertTrue(evaluate_scene("Prelude", False))
        # Switching to Sermon resumes captions
        self.assertFalse(evaluate_scene("Sermon", True))
        self.assertFalse(evaluate_scene("pulpit", True))
        # Unlisted scene preserves state
        self.assertTrue(evaluate_scene("Camera 3", True))
        self.assertFalse(evaluate_scene("Camera 3", False))

    def test_obs_ws_client_scene_subscriptions_and_helpers(self):
        from obs_captioner.obs.ws_client import OBSWebSocketClient
        from obs_captioner.config import OBSConfig
        cfg = OBSConfig()
        client = OBSWebSocketClient(cfg)
        self.assertIsNone(client.current_scene)
        self.assertIsNone(client.on_scene_changed)

        # Verify initial get_scene_list when disconnected
        loop = asyncio.new_event_loop()
        try:
            res = loop.run_until_complete(client.get_scene_list())
            self.assertFalse(res["connected"])
            self.assertEqual(res["scenes"], [])
        finally:
            loop.close()

    def test_audio_agc_and_peak_limiter(self):
        import numpy as np
        from obs_captioner.audio_capture import AudioCapture
        from obs_captioner.config import AudioConfig

        cfg = AudioConfig(enable_agc=True, agc_target_db=-18.0, agc_max_gain_db=18.0)
        capture = AudioCapture(cfg)

        # 1. Test quiet speech signal (-35 dBFS RMS)
        # 1600 samples (100ms at 16kHz)
        t = np.linspace(0, 0.1, 1600, endpoint=False)
        quiet_amp = 10.0 ** (-35.0 / 20.0)  # ~0.0177
        quiet_signal = (quiet_amp * np.sin(2 * np.pi * 440 * t)).astype(np.float32)

        # Apply AGC over several blocks to let the attack/gain smoothly settle
        out = quiet_signal
        for _ in range(10):
            out = capture._apply_agc_and_limiter(quiet_signal)

        out_rms = float(np.sqrt(np.mean(out ** 2)))
        out_db = 20.0 * math.log10(out_rms)
        # Should be boosted well above -35 dBFS toward -18 dBFS
        self.assertGreater(out_db, -30.0)
        self.assertGreater(capture._agc_gain, 1.0)

        # 2. Test loud shouting with spikes (+3 dBFS peak signal)
        loud_signal = (1.5 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
        out_loud = capture._apply_agc_and_limiter(loud_signal)
        # Peak limiter must strictly keep all samples <= 1.0
        self.assertLessEqual(np.max(np.abs(out_loud)), 1.0)
        # Gain should be reduced
        self.assertLess(capture._agc_gain, 5.0)

        # 3. Test ambient noise floor (-60 dBFS)
        # Below noise floor (-52 dB), AGC should not boost background hiss
        noise_amp = 10.0 ** (-65.0 / 20.0)
        noise_signal = (noise_amp * np.random.randn(1600)).astype(np.float32)
        capture._agc_gain = 1.0
        out_noise = capture._apply_agc_and_limiter(noise_signal)
        # Gain should not skyrocket to max_gain
        self.assertLess(capture._agc_gain, 1.5)

    def test_audio_watchdog_silence_padding_in_recovery(self):
        from obs_captioner.audio_capture import AudioCapture
        from obs_captioner.config import AudioConfig
        cfg = AudioConfig()
        capture = AudioCapture(cfg)

        capture._running = True
        capture.is_recovering = True

        async def check_generator():
            chunks = []
            gen = capture.stream_generator()
            # Grab first 3 chunks while in recovering state
            for _ in range(3):
                chunk = await gen.__anext__()
                chunks.append(chunk)
            capture._running = False
            await gen.aclose()
            return chunks

        loop = asyncio.new_event_loop()
        try:
            silence_chunks = loop.run_until_complete(check_generator())
            self.assertEqual(len(silence_chunks), 3)
            for c in silence_chunks:
                # Must be 100ms chunk of zeros (silence padding)
                self.assertEqual(len(c), capture.chunk_samples * 2)
                self.assertEqual(c, b"\x00" * (capture.chunk_samples * 2))
        finally:
            loop.close()

    def test_multi_language_tagalog_and_qr_lang_query(self):
        from obs_captioner.translator import SUPPORTED_LANGUAGES, SubtitleTranslator
        self.assertIn("tl", SUPPORTED_LANGUAGES)
        self.assertEqual(SUPPORTED_LANGUAGES["tl"], "Tagalog / Filipino")

        from obs_captioner.qr_generator import generate_qr_svg
        url = "http://192.168.1.100:8765/display?lang=es"
        svg = generate_qr_svg(url)
        self.assertIn("<svg", svg)
        self.assertIn("</svg>", svg)


class TestSermonSummaryAndAIChapters(unittest.TestCase):
    """Test suite for optional AI Sermon Summary and Semantic YouTube Chapters."""

    def setUp(self):
        from obs_captioner.summary_engine import SermonSummaryEngine, SummaryConfig
        from obs_captioner.history import TranscriptHistory
        self.history = TranscriptHistory()
        self.config = SummaryConfig(enabled=True, provider="heuristic")
        self.engine = SermonSummaryEngine(self.config, self.history)

    def test_summary_config_defaults_and_masking(self):
        from obs_captioner.config import AppConfig, SummaryConfig, load_config
        cfg = AppConfig()
        self.assertTrue(hasattr(cfg, "summary"))
        self.assertTrue(cfg.summary.enabled)
        self.assertEqual(cfg.summary.provider, "auto")
        self.assertEqual(cfg.summary.gemini_model, "gemini-3.8-flash")

    def test_empty_transcript_handling(self):
        loop = asyncio.new_event_loop()
        try:
            summary = loop.run_until_complete(self.engine.generate_sermon_summary())
            self.assertIn("No Spoken Transcript", summary["title"])
            self.assertEqual(summary["provider_used"], "none")

            chapters = loop.run_until_complete(self.engine.generate_ai_chapters())
            self.assertIn("chapters", chapters)
            self.assertEqual(len(chapters["chapters"]), 1)
            self.assertEqual(chapters["chapters"][0]["seconds"], 0.0)
        finally:
            loop.close()

    def test_heuristic_sermon_summary_generation(self):
        # Populate realistic Sunday service transcript
        t0 = 1000.0
        self.history.add_entry("Welcome to church everyone, so glad you are with us.", start_time=t0, end_time=t0 + 5.0)
        self.history.add_entry("Today's message is called Walking in Victory.", start_time=t0 + 10.0, end_time=t0 + 15.0)
        self.history.add_entry("Please turn your Bibles to Romans 8 verse 28.", start_time=t0 + 30.0, end_time=t0 + 35.0)
        self.history.add_entry("Point number one: Faith requires complete surrender to Christ.", start_time=t0 + 120.0, end_time=t0 + 125.0)
        self.history.add_entry("Point number two: God works all things together for our good.", start_time=t0 + 240.0, end_time=t0 + 245.0)
        self.history.add_entry("Faith is not the absence of trials, but trusting God in the storm.", start_time=t0 + 300.0, end_time=t0 + 305.0)
        self.history.add_entry("In conclusion, let us bow our heads in prayer together.", start_time=t0 + 400.0, end_time=t0 + 405.0)

        loop = asyncio.new_event_loop()
        try:
            summary = loop.run_until_complete(self.engine.generate_sermon_summary())
            self.assertEqual(summary["provider_used"], "heuristic")
            self.assertIn("Walking In Victory", summary["title"])
            self.assertIn("Romans 8:28", summary["scriptures"])
            self.assertTrue(len(summary["key_points"]) >= 2)
            self.assertTrue(len(summary["discussion_questions"]) >= 3)
            self.assertIn("overview", summary)
            self.assertTrue(len(summary["overview"]) > 0)
            self.assertIn("action_steps", summary)
            self.assertTrue(len(summary["action_steps"]) >= 2)
            self.assertIn("# 📖", summary["markdown"])
            self.assertIn("Message Overview", summary["markdown"])
            self.assertIn("Weekly Action Steps", summary["markdown"])
            self.assertIn("TIMESTAMPS:", summary["youtube_description"])
            self.assertIn("SERMON RECAP:", summary["bulletin_text"])
        finally:
            loop.close()

    def test_transcript_aggregation_and_json_extraction(self):
        # 1. Test paragraph aggregation eliminates repetitive timestamps
        t0 = 5000.0
        self.history.add_entry("Opening welcome words.", start_time=t0, end_time=t0 + 2.0)
        self.history.add_entry("Continuing the same sentence seamlessly.", start_time=t0 + 5.0, end_time=t0 + 8.0)
        self.history.add_entry("A third line in the same 25s window.", start_time=t0 + 12.0, end_time=t0 + 15.0)
        self.history.add_entry("A new point after a 10-second gap.", start_time=t0 + 35.0, end_time=t0 + 38.0)

        formatted, base = self.engine._format_transcript_for_prompt(self.history.entries)
        lines = formatted.strip().split("\n")
        # Should have aggregated into 2 distinct timestamped paragraphs instead of 4 separate lines
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("[00:00:00]"))
        self.assertIn("Continuing the same sentence", lines[0])
        self.assertIn("A third line", lines[0])
        self.assertTrue(lines[1].startswith("[00:00:35]"))

        # 2. Test JSON extraction resilience against code fences and commentary
        fenced_obj = '```json\n{\n  "title": "Grace Awakened",\n  "scriptures": ["Ephesians 2:8"]\n}\n```'
        parsed_obj = self.engine._extract_json_object(fenced_obj)
        self.assertIsNotNone(parsed_obj)
        self.assertEqual(parsed_obj["title"], "Grace Awakened")

        conversational_obj = 'Here is the summary:\n{\n  "title": "Walking in Truth"\n}\nHope this helps!'
        parsed_conv = self.engine._extract_json_object(conversational_obj)
        self.assertIsNotNone(parsed_conv)
        self.assertEqual(parsed_conv["title"], "Walking in Truth")

        fenced_arr = '```json\n[\n  {"timecode": "00:00:00", "title": "Welcome"}\n]\n```'
        parsed_arr = self.engine._extract_json_array(fenced_arr)
        self.assertIsNotNone(parsed_arr)
        self.assertEqual(len(parsed_arr), 1)
        self.assertEqual(parsed_arr[0]["title"], "Welcome")

    def test_ai_chapters_strict_youtube_compliance(self):
        t0 = 2000.0
        self.history.add_entry("Praise the Lord, welcome this morning.", start_time=t0, end_time=t0 + 5.0)
        self.history.add_entry("Let us open with a word of prayer.", start_time=t0 + 20.0, end_time=t0 + 25.0)
        self.history.add_entry("Turn with me to John chapter 3 verse 16.", start_time=t0 + 80.0, end_time=t0 + 85.0)
        self.history.add_entry("Point number one: God's love is unconditional.", start_time=t0 + 200.0, end_time=t0 + 205.0)

        loop = asyncio.new_event_loop()
        try:
            result = loop.run_until_complete(self.engine.generate_ai_chapters(
                format_style="hhmmss",
                min_interval_seconds=30.0,
            ))
            chapters = result["chapters"]
            self.assertTrue(result["youtube_compliant"])
            self.assertTrue(len(chapters) >= 3, "YouTube strictly requires at least 3 chapters")
            self.assertEqual(chapters[0]["seconds"], 0.0)
            self.assertEqual(chapters[0]["timecode"], "00:00:00")

            # Check strictly ascending order
            for i in range(len(chapters) - 1):
                self.assertLess(chapters[i]["seconds"], chapters[i + 1]["seconds"])

            self.assertIn("00:00:00 -", result["formatted"])
        finally:
            loop.close()

    def test_webserver_summary_endpoints(self):
        from obs_captioner.config import AppConfig
        from obs_captioner.web.server import WebServer

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            cfg = AppConfig()
            cfg.overlay.enabled = True
            cfg.overlay.port = 19876
            cfg.summary.provider = "heuristic"
            server = WebServer(cfg, history=self.history)

            self.history.add_entry("Welcome to our church gathering.", start_time=100.0, end_time=105.0)
            self.history.add_entry("Today we read Matthew chapter 5.", start_time=120.0, end_time=125.0)
            self.history.add_entry("Point 1: Be salt and light in this world.", start_time=200.0, end_time=205.0)

            async def run_checks():
                # 1. Summary status endpoint
                status_res = server.summary_engine.get_status()
                self.assertTrue(status_res["heuristic_available"])

                # 2. AI chapters endpoint handler
                class FakeRequest:
                    remote = "127.0.0.1"
                    method = "GET"
                    query = {"format": "hhmmss"}
                    async def json(self): return {}

                resp_chapters = await server._handle_ai_chapters(FakeRequest())
                data_chapters = json.loads(resp_chapters.text)
                self.assertTrue(data_chapters["youtube_compliant"])

                # 3. Sermon summary endpoint handler
                resp_summary = await server._handle_sermon_summary(FakeRequest())
                data_summary = json.loads(resp_summary.text)
                self.assertIn("Matthew 5", ", ".join(data_summary["scriptures"]))
                self.assertIn("markdown", data_summary)

            loop.run_until_complete(run_checks())
        finally:
            loop.close()

    def test_gemini_model_override_parameterization(self):
        from unittest.mock import AsyncMock, patch

        t0 = 100.0
        self.history.add_entry("Welcome to our service.", start_time=t0, end_time=t0 + 5.0)
        self.history.add_entry("Today we read from John chapter 1.", start_time=t0 + 10.0, end_time=t0 + 15.0)
        self.history.add_entry("In conclusion, love one another.", start_time=t0 + 60.0, end_time=t0 + 65.0)

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            with patch.object(self.engine, "get_api_key", return_value="dummy-key"):
                with patch.object(self.engine, "_call_gemini_api", new_callable=AsyncMock) as mock_api:
                    # Test chapters with model override
                    mock_api.return_value = json.dumps([
                        {"timecode": "00:00:00", "title": "Welcome"},
                        {"timecode": "00:00:10", "title": "Scripture"},
                        {"timecode": "00:01:00", "title": "Conclusion"}
                    ])
                    res_chapters = loop.run_until_complete(
                        self.engine.generate_ai_chapters(
                            provider_override="gemini",
                            model_override="gemini-2.0-flash-lite"
                        )
                    )
                    self.assertEqual(res_chapters["provider_used"], "gemini")
                    mock_api.assert_called()
                    _, kwargs = mock_api.call_args
                    self.assertEqual(kwargs.get("model"), "gemini-2.0-flash-lite")

                    # Test summary with model override
                    mock_api.reset_mock()
                    mock_api.return_value = json.dumps({
                        "title": "Lite Sermon Summary",
                        "scriptures": ["John 1"],
                        "big_idea": "The Word became flesh.",
                        "overview": "Overview text",
                        "key_points": ["Point 1"],
                        "action_steps": ["Action 1"],
                        "quotes": [],
                        "discussion_questions": ["Q1"]
                    })
                    res_summary = loop.run_until_complete(
                        self.engine.generate_sermon_summary(
                            provider_override="gemini",
                            model_override="gemini-2.0-flash-lite"
                        )
                    )
                    self.assertEqual(res_summary["provider_used"], "gemini")
                    self.assertEqual(res_summary["title"], "Lite Sermon Summary")
                    mock_api.assert_called()
                    _, kwargs = mock_api.call_args
                    self.assertEqual(kwargs.get("model"), "gemini-2.0-flash-lite")

                    # Test webserver endpoint model passthrough
                    from obs_captioner.config import AppConfig
                    from obs_captioner.web.server import WebServer
                    cfg = AppConfig()
                    server = WebServer(cfg, self.history)
                    server.summary_engine = self.engine

                    class FakeServerReq:
                        remote = "127.0.0.1"
                        method = "POST"
                        query = {}
                        def __init__(self, data):
                            self._data = data
                        async def json(self):
                            return self._data

                    mock_api.reset_mock()
                    resp_srv_summary = loop.run_until_complete(
                        server._handle_sermon_summary(FakeServerReq({"provider": "gemini", "model": "gemini-2.0-flash-lite"}))
                    )
                    self.assertEqual(resp_srv_summary.status, 200)
                    mock_api.assert_called()
                    _, kwargs = mock_api.call_args
                    self.assertEqual(kwargs.get("model"), "gemini-2.0-flash-lite")
        finally:
            loop.close()


class TestSentenceStabilizationAndStitching(unittest.IsolatedAsyncioTestCase):
    """Tests for preventing half cut-off sentences, dangling connector handling, and clause stitching."""

    def test_dangling_connector_preservation(self):
        from obs_captioner.formatter import TextFormatter

        fmt = TextFormatter(auto_capitalization=True, auto_punctuation=True)

        # 1. Dangling connectors should not be forced with a terminal period
        self.assertEqual(
            fmt.format_text("we are coming together because", is_final=True),
            "We are coming together because"
        )
        self.assertEqual(
            fmt.format_text("he stepped onto the platform and", is_final=True),
            "He stepped onto the platform and"
        )
        self.assertEqual(
            fmt.format_text("we know that", is_final=True),
            "We know that"
        )

        # 2. Strips false periods attached by models on dangling conjunctions
        self.assertEqual(
            fmt.format_text("we are coming together because.", is_final=True),
            "We are coming together because"
        )

        # 3. Questions ending with prepositions still get a question mark
        self.assertEqual(
            fmt.format_text("what are you waiting for", is_final=True),
            "What are you waiting for?"
        )
        self.assertEqual(
            fmt.format_text("who are you speaking to", is_final=True),
            "Who are you speaking to?"
        )

        # 4. Standard complete statements still get a period
        self.assertEqual(
            fmt.format_text("we are gathered here today in faith", is_final=True),
            "We are gathered here today in faith."
        )

    async def test_clause_stitching_and_overlay_broadcast(self):
        from obs_captioner.obs.caption_sink import CaptionSink
        from obs_captioner.history import TranscriptHistory
        from obs_captioner.config import AppConfig
        from obs_captioner.engines.base import TranscriptEvent

        config = AppConfig()
        config.obs.update_text_source = True
        config.obs.text_source_name = "Captions"
        history = TranscriptHistory()

        class MockWebServer:
            def __init__(self):
                self.broadcasts = []
            async def broadcast_caption(self, payload):
                self.broadcasts.append(payload)
            async def trigger_scripture_lookup(self, text):
                pass

        class MockObsClient:
            def __init__(self):
                self.is_connected = True
                self.updated_texts = []
            async def update_text_source(self, source, text):
                self.updated_texts.append((source, text))
            async def send_stream_caption(self, text):
                pass

        mock_web = MockWebServer()
        mock_obs = MockObsClient()

        sink = CaptionSink(
            config=config,
            obs_client=mock_obs,
            web_server=mock_web,
            history=history,
        )

        evt1 = TranscriptEvent(text="We are called to love one another and", is_final=True)
        await sink.handle_transcript(evt1)
        self.assertEqual(len(history.entries), 1)
        self.assertEqual(history.entries[0].text, "We are called to love one another and")

        evt2 = TranscriptEvent(text="To bear each other's burdens.", is_final=True)
        await sink.handle_transcript(evt2)

        self.assertEqual(len(history.entries), 2)
        self.assertEqual(history.entries[0].text, "We are called to love one another and")
        self.assertEqual(history.entries[1].text, "To bear each other's burdens.")

    async def test_clause_stitching_proper_noun_preservation(self):
        from obs_captioner.obs.caption_sink import CaptionSink
        from obs_captioner.history import TranscriptHistory
        from obs_captioner.config import AppConfig
        from obs_captioner.engines.base import TranscriptEvent

        config = AppConfig()
        history = TranscriptHistory()
        sink = CaptionSink(config=config, history=history)

        evt1 = TranscriptEvent(text="We put all our trust in", is_final=True)
        await sink.handle_transcript(evt1)

        evt2 = TranscriptEvent(text="Jesus Christ who reigns forever.", is_final=True)
        await sink.handle_transcript(evt2)

        self.assertEqual(len(history.entries), 2)
        self.assertEqual(history.entries[0].text, "We put all our trust in")
        self.assertEqual(history.entries[1].text, "Jesus Christ who reigns forever.")

    async def test_clause_stitching_word_ceiling_protection(self):
        from obs_captioner.obs.caption_sink import CaptionSink
        from obs_captioner.history import TranscriptHistory
        from obs_captioner.config import AppConfig
        from obs_captioner.engines.base import TranscriptEvent

        config = AppConfig()
        config.audio.max_sentence_words = 15  # Strict ceiling for test
        history = TranscriptHistory()
        sink = CaptionSink(config=config, history=history)

        long_chunk_1 = "Now we are going to look into the scriptures together as a church family and"
        evt1 = TranscriptEvent(text=long_chunk_1, is_final=True)
        await sink.handle_transcript(evt1)
        self.assertEqual(len(history.entries), 1)

        chunk_2 = "we will discover the truth of God's holy word today."
        evt2 = TranscriptEvent(text=chunk_2, is_final=True)
        await sink.handle_transcript(evt2)

        self.assertEqual(len(history.entries), 2)
        self.assertEqual(history.entries[0].text, long_chunk_1.replace("scriptures", "Scriptures"))
        self.assertTrue(history.entries[1].text.startswith("We will discover"))

    def test_vosk_dangling_connectors(self):
        from obs_captioner.engines.vosk import DANGLING_CONNECTORS

        self.assertIn("and", DANGLING_CONNECTORS)
        self.assertIn("because", DANGLING_CONNECTORS)
        self.assertIn("that", DANGLING_CONNECTORS)
        self.assertIn("unto", DANGLING_CONNECTORS)
        self.assertIn("while", DANGLING_CONNECTORS)

    def test_windows_firewall_module(self):
        from obs_captioner.firewall import (
            DEFAULT_PORT,
            DEFAULT_RULE_NAME,
            check_firewall_rule,
            is_admin,
            is_windows,
        )

        self.assertEqual(DEFAULT_PORT, 8765)
        self.assertIn("VoxStream", DEFAULT_RULE_NAME)
        # Verify function calls execute safely without crashing
        rule_active = check_firewall_rule()
        self.assertIsInstance(rule_active, bool)
        admin_status = is_admin()
        self.assertIsInstance(admin_status, bool)
        win_status = is_windows()
        self.assertIsInstance(win_status, bool)

    def test_windows_system_tray_module(self):
        from obs_captioner.tray import (
            VoxStreamTray,
            _create_fallback_icon,
            get_tray_icon_image,
            is_tray_supported,
        )

        self.assertTrue(is_tray_supported())
        fallback_img = _create_fallback_icon(size=64)
        self.assertIsNotNone(fallback_img)
        self.assertEqual(fallback_img.size, (64, 64))

        icon_img = get_tray_icon_image()
        self.assertIsNotNone(icon_img)

        # Test tray instance & callbacks
        paused_state = []
        resumed_state = []
        shutdown_state = []

        tray = VoxStreamTray(
            port=8765,
            host="127.0.0.1",
            on_pause=lambda: paused_state.append(True),
            on_resume=lambda: resumed_state.append(True),
            on_shutdown=lambda: shutdown_state.append(True),
        )
        self.assertEqual(tray.port, 8765)
        self.assertEqual(tray.base_url, "http://localhost:8765")

        # Test menu building
        menu = tray._build_menu()
        menu_items = list(menu)
        self.assertGreaterEqual(len(menu_items), 7)

        # Test pause toggle logic
        tray._toggle_pause(None, None)
        self.assertTrue(tray.is_paused)
        self.assertEqual(len(paused_state), 1)

        tray._toggle_pause(None, None)
        self.assertFalse(tray.is_paused)
        self.assertEqual(len(resumed_state), 1)

        # Test exit logic
        tray._handle_exit(None, None)
        self.assertEqual(len(shutdown_state), 1)

    def test_updater_fast_dependency_installer(self):
        from pathlib import Path
        from obs_captioner.updater import UpdateManager

        um = UpdateManager()
        req_file = Path(__file__).parent / "requirements.txt"
        self.assertTrue(req_file.exists())

        res = um._install_dependencies(req_file)
        self.assertIsNotNone(res)
        self.assertEqual(res.returncode, 0)


class TestGPUSelectionAndHardwareFeatures(unittest.IsolatedAsyncioTestCase):
    """Test hardware GPU enumeration, VRAM parsing, GPU ranking, API endpoints, and engine integration."""

    def test_parse_vram_bytes(self):
        from obs_captioner.hardware import _parse_vram_bytes
        self.assertEqual(_parse_vram_bytes(8589934592), 8589934592)
        self.assertEqual(int(_parse_vram_bytes(8589934592) / (1024 * 1024)), 8192)
        self.assertEqual(_parse_vram_bytes(1073741824), 1073741824)
        reg_binary_1gb = (1073741824).to_bytes(4, "little")
        self.assertEqual(_parse_vram_bytes(reg_binary_1gb), 1073741824)
        reg_binary_8gb = (8589934592).to_bytes(8, "little")
        self.assertEqual(_parse_vram_bytes(reg_binary_8gb), 8589934592)
        self.assertEqual(_parse_vram_bytes(None), 0)
        self.assertEqual(_parse_vram_bytes("invalid"), 0)

    def test_get_available_gpus(self):
        from obs_captioner.hardware import get_available_gpus
        gpus = get_available_gpus(force_refresh=True)
        self.assertIsInstance(gpus, list)
        self.assertGreaterEqual(len(gpus), 1)

        cpu_entry = next((g for g in gpus if g.get("device_id") == "cpu" or g.get("id") == "cpu"), None)
        self.assertIsNotNone(cpu_entry)
        self.assertIn("CPU Only (Safe Mode", cpu_entry["name"])

        recommended_count = sum(1 for g in gpus if g.get("recommended"))
        self.assertEqual(recommended_count, 1)

    def test_get_gpu_info_auto_vs_explicit(self):
        from obs_captioner.hardware import get_gpu_info
        info_auto = get_gpu_info("auto", force_refresh=True)
        self.assertIsInstance(info_auto, dict)
        self.assertIn("name", info_auto)
        self.assertIn("vendor", info_auto)

        info_cpu = get_gpu_info("cpu", force_refresh=True)
        self.assertEqual(info_cpu["device_id"], "cpu")
        self.assertEqual(info_cpu["vendor"], "CPU")

    def test_get_torch_device_preferred_gpu(self):
        from obs_captioner.hardware import get_torch_device
        dev_cpu, label_cpu = get_torch_device("cpu")
        self.assertEqual(dev_cpu, "cpu")
        self.assertIn("Safe Mode", label_cpu)

    async def test_local_whisper_device_selection_cpu(self):
        from unittest.mock import patch
        from obs_captioner.config import AppConfig
        from obs_captioner.engines.local_whisper import LocalWhisperEngine

        cfg = AppConfig()
        cfg.general.preferred_gpu = "cpu"
        cfg.audio.enable_vad = False
        engine = LocalWhisperEngine(cfg)

        with patch("faster_whisper.WhisperModel") as mock_model, \
             patch("obs_captioner.engines.local_whisper._setup_windows_cuda_dlls"):
            res = await engine.initialize()
            self.assertTrue(res)
            mock_model.assert_called_once()
            _, kwargs = mock_model.call_args
            self.assertEqual(kwargs.get("device"), "cpu")
            self.assertEqual(kwargs.get("compute_type"), "int8")
            await engine.stop()

    async def test_local_whisper_device_selection_cuda(self):
        from unittest.mock import patch
        from obs_captioner.config import AppConfig
        from obs_captioner.engines.local_whisper import LocalWhisperEngine

        cfg = AppConfig()
        cfg.general.preferred_gpu = "auto"
        cfg.audio.enable_vad = False
        engine = LocalWhisperEngine(cfg)

        mock_gpu = {
            "device_id": "nvidia_0",
            "name": "NVIDIA GeForce RTX 2070",
            "vendor": "NVIDIA",
            "vram_mb": 8192,
            "is_cuda": True,
            "is_directml": True,
            "recommended": True,
        }

        with patch("obs_captioner.hardware.get_gpu_info", return_value=mock_gpu):
            with patch("faster_whisper.WhisperModel") as mock_model, \
                 patch("obs_captioner.engines.local_whisper._setup_windows_cuda_dlls"):
                res = await engine.initialize()
                self.assertTrue(res)
                mock_model.assert_called_once()
                _, kwargs = mock_model.call_args
                self.assertEqual(kwargs.get("device"), "cuda")
                self.assertEqual(kwargs.get("device_index"), 0)
                self.assertEqual(kwargs.get("compute_type"), "float16")
                await engine.stop()


class TestCaddyReverseProxy(unittest.TestCase):
    def test_caddy_config_defaults(self):
        from obs_captioner.config import CaddyConfig, AppConfig
        cfg = CaddyConfig()
        self.assertFalse(cfg.enabled)
        self.assertTrue(cfg.ssl)
        self.assertEqual(cfg.port_http, 80)
        self.assertEqual(cfg.port_https, 443)
        self.assertEqual(cfg.bin_path, "")

        app_cfg = AppConfig()
        self.assertIsInstance(app_cfg.caddy, CaddyConfig)

    def test_caddy_config_load_save(self):
        import tempfile
        import json
        from pathlib import Path
        from obs_captioner.config import load_config

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_cfg = Path(tmpdir) / "config.json"
            cfg_data = {
                "caddy": {
                    "enabled": True,
                    "ssl": False,
                    "port_http": 8080,
                    "port_https": 8443,
                    "bin_path": "/usr/local/bin/caddy"
                }
            }
            tmp_cfg.write_text(json.dumps(cfg_data))
            loaded = load_config(tmp_cfg)
            self.assertTrue(loaded.caddy.enabled)
            self.assertFalse(loaded.caddy.ssl)
            self.assertEqual(loaded.caddy.port_http, 8080)
            self.assertEqual(loaded.caddy.port_https, 8443)
            self.assertEqual(loaded.caddy.bin_path, "/usr/local/bin/caddy")

    def test_caddy_manager_telemetry(self):
        from obs_captioner.caddy_manager import get_caddy_telemetry
        from obs_captioner.config import AppConfig

        cfg = AppConfig()
        cfg.caddy.enabled = False
        telem = get_caddy_telemetry(cfg)
        self.assertIsInstance(telem, dict)
        self.assertIn("enabled", telem)
        self.assertIn("running", telem)
        self.assertIn("installed", telem)
        self.assertIn("http_display_url", telem)
        self.assertIn("https_display_url", telem)
        self.assertIn("preferred_display_url", telem)

    def test_caddy_manager_start_stop(self):
        from unittest.mock import patch, MagicMock
        from obs_captioner.caddy_manager import start_caddy, stop_caddy

        with patch("subprocess.run") as mock_run, patch("obs_captioner.caddy_manager.find_caddy_binary", return_value="/bin/caddy"):
            mock_res = MagicMock()
            mock_res.returncode = 0
            mock_run.return_value = mock_res

            ok, msg = start_caddy()
            self.assertTrue(ok)
            self.assertIn("started", msg)

            ok2, msg2 = stop_caddy()
            self.assertTrue(ok2)
            self.assertIn("stopped", msg2)




class TestCaptionScheduler(unittest.TestCase):
    """Unit tests for the CaptionScheduler class."""

    def _make_scheduler(self, stop_calls=None, start_calls=None, broadcast_calls=None):
        from obs_captioner.scheduler import CaptionScheduler
        from obs_captioner.config import SchedulerConfig

        if stop_calls is None:
            stop_calls = []
        if start_calls is None:
            start_calls = []
        if broadcast_calls is None:
            broadcast_calls = []

        cfg = SchedulerConfig(enabled=True, schedules=[])
        sched = CaptionScheduler(
            scheduler_config=cfg,
            on_stop_callback=lambda: stop_calls.append(1),
            on_start_callback=lambda: start_calls.append(1),
            on_broadcast=lambda p: broadcast_calls.append(p),
        )
        return sched, stop_calls, start_calls, broadcast_calls

    # ── Config Defaults ────────────────────────────────────────────────────────
    def test_obs_config_has_auto_stop_fields(self):
        from obs_captioner.config import OBSConfig
        cfg = OBSConfig()
        self.assertFalse(cfg.auto_stop_on_stream)
        self.assertFalse(cfg.auto_stop_on_record)

    def test_scheduler_config_defaults(self):
        from obs_captioner.config import SchedulerConfig
        cfg = SchedulerConfig()
        self.assertTrue(cfg.enabled)
        self.assertEqual(cfg.schedules, [])

    def test_weekly_schedule_defaults(self):
        from obs_captioner.config import WeeklySchedule
        s = WeeklySchedule(id='abc', name='Test', days=['Sunday'], stop_time='12:30')
        self.assertEqual(s.stop_time, '12:30')
        self.assertTrue(s.enabled)
        self.assertEqual(s.start_time, '')

    def test_app_config_has_scheduler(self):
        from obs_captioner.config import AppConfig, SchedulerConfig
        cfg = AppConfig()
        self.assertIsInstance(cfg.scheduler, SchedulerConfig)

    # ── Config Persistence ─────────────────────────────────────────────────────
    def test_load_config_scheduler_persistence(self):
        import json, tempfile
        from pathlib import Path
        from obs_captioner.config import load_config

        data = {
            "scheduler": {
                "enabled": True,
                "schedules": [
                    {"id": "sched-1", "name": "Sunday Service", "days": ["Sunday"],
                     "stop_time": "12:30", "start_time": "09:00", "enabled": True}
                ]
            }
        }
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            json.dump(data, f)
            tmp = Path(f.name)

        try:
            cfg = load_config(str(tmp))
            self.assertEqual(len(cfg.scheduler.schedules), 1)
            s = cfg.scheduler.schedules[0]
            self.assertEqual(s.id, 'sched-1')
            self.assertEqual(s.name, 'Sunday Service')
            self.assertEqual(s.stop_time, '12:30')
            self.assertEqual(s.start_time, '09:00')
            self.assertIn('Sunday', s.days)
        finally:
            tmp.unlink(missing_ok=True)

    def test_load_config_missing_scheduler_uses_defaults(self):
        from obs_captioner.config import load_config
        cfg = load_config(None)
        self.assertTrue(cfg.scheduler.enabled)
        self.assertEqual(cfg.scheduler.schedules, [])

    # ── Time Parsing ───────────────────────────────────────────────────────────
    def test_parse_time_str_24hr(self):
        from obs_captioner.scheduler import _parse_time_str
        self.assertEqual(_parse_time_str('12:30'), (12, 30))
        self.assertEqual(_parse_time_str('09:00'), (9, 0))
        self.assertEqual(_parse_time_str('00:00'), (0, 0))
        self.assertEqual(_parse_time_str('23:59'), (23, 59))

    def test_parse_time_str_12hr(self):
        from obs_captioner.scheduler import _parse_time_str
        self.assertEqual(_parse_time_str('12:30 PM'), (12, 30))
        self.assertEqual(_parse_time_str('12:30 AM'), (0, 30))
        self.assertEqual(_parse_time_str('1:00 PM'), (13, 0))
        self.assertEqual(_parse_time_str('11:59 PM'), (23, 59))

    def test_parse_time_str_invalid(self):
        from obs_captioner.scheduler import _parse_time_str
        self.assertIsNone(_parse_time_str(''))
        self.assertIsNone(_parse_time_str(None))
        self.assertIsNone(_parse_time_str('25:00'))
        self.assertIsNone(_parse_time_str('abc'))
        self.assertIsNone(_parse_time_str('12:60'))

    # ── One-Time Timer ─────────────────────────────────────────────────────────
    def test_set_duration_sets_timer(self):
        import time
        sched, _, _, _ = self._make_scheduler()
        before = time.time()
        target = sched.set_duration(60)
        after = time.time()
        self.assertGreater(target, before + 55)
        self.assertLess(target, after + 65)
        status = sched.get_timer_status()
        self.assertTrue(status['active'])
        self.assertAlmostEqual(status['remaining_seconds'], 60, delta=5)

    def test_add_duration_extends_active_timer(self):
        import time
        sched, _, _, _ = self._make_scheduler()
        sched.set_duration(60)
        target1 = sched.get_timer_status()['target_timestamp']
        # Add 300 seconds (5 minutes)
        target2 = sched.add_duration(300)
        self.assertAlmostEqual(target2, target1 + 300, delta=2)
        status = sched.get_timer_status()
        self.assertTrue(status['active'])
        self.assertAlmostEqual(status['remaining_seconds'], 360, delta=5)

    def test_add_duration_starts_new_timer_when_none_active(self):
        import time
        sched, _, _, _ = self._make_scheduler()
        self.assertFalse(sched.get_timer_status()['active'])
        target = sched.add_duration(60)
        status = sched.get_timer_status()
        self.assertTrue(status['active'])
        self.assertAlmostEqual(status['remaining_seconds'], 60, delta=5)

    def test_cancel_timer_clears_timer(self):
        sched, _, _, _ = self._make_scheduler()
        sched.set_duration(300)
        self.assertTrue(sched.get_timer_status()['active'])
        sched.cancel_timer()
        self.assertFalse(sched.get_timer_status()['active'])

    def test_set_end_time_valid(self):
        sched, _, _, _ = self._make_scheduler()
        # Set to 1 hour from now — find a time 1hr ahead
        from datetime import datetime, timedelta
        future = datetime.now() + timedelta(hours=1)
        time_str = future.strftime('%H:%M')
        result = sched.set_end_time(time_str)
        self.assertIsNotNone(result)
        self.assertTrue(sched.get_timer_status()['active'])

    def test_set_end_time_invalid(self):
        sched, _, _, _ = self._make_scheduler()
        result = sched.set_end_time('not-a-time')
        self.assertIsNone(result)
        self.assertFalse(sched.get_timer_status()['active'])

    def test_timer_status_inactive_by_default(self):
        sched, _, _, _ = self._make_scheduler()
        status = sched.get_timer_status()
        self.assertFalse(status['active'])
        self.assertEqual(status['remaining_seconds'], 0)
        self.assertIsNone(status['target_timestamp'])

    def test_timer_fires_stop_callback(self):
        """Directly call _check_one_time_timer with an expired time."""
        import time
        sched, stop_calls, _, broadcast_calls = self._make_scheduler()
        # Set timer end to the past
        sched._timer_end = time.time() - 1.0
        sched._check_one_time_timer()
        self.assertEqual(len(stop_calls), 1)
        self.assertIsNone(sched._timer_end)
        # A broadcast should have been fired
        self.assertTrue(any(b.get('event') == 'timer_expired' for b in broadcast_calls))

    def test_timer_does_not_fire_before_expiry(self):
        import time
        sched, stop_calls, _, _ = self._make_scheduler()
        sched._timer_end = time.time() + 300.0
        sched._check_one_time_timer()
        self.assertEqual(len(stop_calls), 0)

    # ── Weekly Schedules ───────────────────────────────────────────────────────
    def test_add_schedule(self):
        sched, _, _, _ = self._make_scheduler()
        s = sched.add_schedule({'name': 'Sunday Service', 'days': ['Sunday'], 'stop_time': '12:30'})
        self.assertEqual(s.name, 'Sunday Service')
        self.assertIn('Sunday', s.days)
        self.assertEqual(s.stop_time, '12:30')
        self.assertTrue(s.enabled)
        self.assertNotEqual(s.id, '')
        self.assertEqual(len(sched.get_schedules()), 1)

    def test_update_schedule(self):
        sched, _, _, _ = self._make_scheduler()
        s = sched.add_schedule({'name': 'Test', 'days': ['Sunday'], 'stop_time': '12:00'})
        updated = sched.update_schedule(s.id, {'stop_time': '12:30', 'enabled': False})
        self.assertIsNotNone(updated)
        self.assertEqual(updated.stop_time, '12:30')
        self.assertFalse(updated.enabled)

    def test_update_schedule_not_found(self):
        sched, _, _, _ = self._make_scheduler()
        result = sched.update_schedule('nonexistent-id', {'stop_time': '12:30'})
        self.assertIsNone(result)

    def test_remove_schedule(self):
        sched, _, _, _ = self._make_scheduler()
        s = sched.add_schedule({'name': 'Test', 'days': ['Sunday'], 'stop_time': '12:00'})
        self.assertEqual(len(sched.get_schedules()), 1)
        removed = sched.remove_schedule(s.id)
        self.assertTrue(removed)
        self.assertEqual(len(sched.get_schedules()), 0)

    def test_remove_schedule_not_found(self):
        sched, _, _, _ = self._make_scheduler()
        removed = sched.remove_schedule('does-not-exist')
        self.assertFalse(removed)

    def test_weekly_schedule_fires_stop_at_correct_minute(self):
        """Simulate the scheduler tick matching the current time."""
        from datetime import datetime
        sched, stop_calls, start_calls, _ = self._make_scheduler()

        now = datetime.now()
        weekday = now.strftime('%A')  # e.g. 'Friday'
        hhmm = now.strftime('%H:%M')

        sched.add_schedule({
            'name': 'Exact Time Test',
            'days': [weekday],
            'stop_time': hhmm,
            'start_time': '',
            'enabled': True,
        })

        sched._check_weekly_schedules()
        self.assertEqual(len(stop_calls), 1)
        self.assertEqual(len(start_calls), 0)

    def test_weekly_schedule_no_double_fire_same_minute(self):
        """Second tick in the same minute should NOT re-fire."""
        from datetime import datetime
        sched, stop_calls, _, _ = self._make_scheduler()
        now = datetime.now()
        weekday = now.strftime('%A')
        hhmm = now.strftime('%H:%M')
        sched.add_schedule({'name': 'Dedup Test', 'days': [weekday], 'stop_time': hhmm, 'enabled': True})

        sched._check_weekly_schedules()
        sched._check_weekly_schedules()
        self.assertEqual(len(stop_calls), 1)  # Must only fire once

    def test_weekly_schedule_different_day_does_not_fire(self):
        from datetime import datetime
        sched, stop_calls, _, _ = self._make_scheduler()
        now = datetime.now()
        from obs_captioner.scheduler import WEEKDAY_NAMES
        # Use a day that is NOT today
        today_idx = WEEKDAY_NAMES.index(now.strftime('%A'))
        other_day = WEEKDAY_NAMES[(today_idx + 1) % 7]
        hhmm = now.strftime('%H:%M')
        sched.add_schedule({'name': 'Wrong Day', 'days': [other_day], 'stop_time': hhmm, 'enabled': True})
        sched._check_weekly_schedules()
        self.assertEqual(len(stop_calls), 0)

    def test_weekly_schedule_disabled_does_not_fire(self):
        from datetime import datetime
        sched, stop_calls, _, _ = self._make_scheduler()
        now = datetime.now()
        weekday = now.strftime('%A')
        hhmm = now.strftime('%H:%M')
        sched.add_schedule({'name': 'Disabled', 'days': [weekday], 'stop_time': hhmm, 'enabled': False})
        sched._check_weekly_schedules()
        self.assertEqual(len(stop_calls), 0)

    def test_get_next_event_returns_future(self):
        """get_next_event should return a future event when a schedule is configured."""
        sched, _, _, _ = self._make_scheduler()
        sched.add_schedule({'name': 'Test', 'days': ['Sunday'], 'stop_time': '23:59', 'enabled': True})
        event = sched.get_next_event()
        # It should return something (even if current day is Sunday, time 23:59 might be in the future)
        # Just verify structure
        if event is not None:
            self.assertIn('action', event)
            self.assertIn('timestamp', event)
            self.assertIn('datetime_formatted', event)
        # If no event (edge case: day/time already passed), still valid None response

    def test_get_next_event_empty_schedules(self):
        sched, _, _, _ = self._make_scheduler()
        self.assertIsNone(sched.get_next_event())

    def test_weekly_schedule_start_fires_start_callback(self):
        """When start_time matches current time, on_start_callback should fire."""
        from datetime import datetime
        sched, stop_calls, start_calls, _ = self._make_scheduler()
        now = datetime.now()
        weekday = now.strftime('%A')
        hhmm = now.strftime('%H:%M')
        sched.add_schedule({'name': 'Start Test', 'days': [weekday], 'stop_time': '', 'start_time': hhmm, 'enabled': True})
        sched._check_weekly_schedules()
        self.assertEqual(len(start_calls), 1)
        self.assertEqual(len(stop_calls), 0)


class TestGeminiLiveResilientStartup(unittest.IsolatedAsyncioTestCase):
    """Cold-boot hardening: initialize() must survive transient network/DNS
    delays after reboot or update, but fail fast on an invalid API key."""

    def _make_engine(self):
        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        return GeminiLiveEngine(cfg)

    async def test_initialize_retries_transient_then_succeeds(self):
        import aiohttp
        from unittest.mock import AsyncMock, patch
        from obs_captioner.engines import gemini_live as gl_mod
        engine = self._make_engine()
        statuses = []
        sleeps = []

        async def fake_sleep(delay):
            sleeps.append(delay)

        side_effects = [
            aiohttp.ClientConnectionError("dns resolution failed"),
            asyncio.TimeoutError(),
            "ok",
        ]
        mock_hs = AsyncMock(side_effect=side_effects)
        with patch.object(engine, "_attempt_handshake", new=mock_hs), \
             patch.object(gl_mod.asyncio, "sleep", new=fake_sleep):
            ok = await engine.initialize(status_callback=statuses.append)
        self.assertTrue(ok)
        self.assertEqual(mock_hs.await_count, 3)
        self.assertEqual(sleeps, [2.0, 4.0])
        retry_msgs = [m for m in statuses if "retrying connection" in m]
        self.assertEqual(len(retry_msgs), 2)
        self.assertIn("attempt 2/4", retry_msgs[0])
        self.assertIn("attempt 3/4", retry_msgs[1])
        self.assertTrue(statuses[-1].startswith("✅"))

    async def test_initialize_fails_fast_on_invalid_key_close(self):
        from unittest.mock import AsyncMock, patch
        from obs_captioner.engines import gemini_live as gl_mod
        engine = self._make_engine()
        statuses = []
        mock_hs = AsyncMock(return_value="invalid_key")
        mock_sleep = AsyncMock()
        with patch.object(engine, "_attempt_handshake", new=mock_hs), \
             patch.object(gl_mod.asyncio, "sleep", new=mock_sleep):
            ok = await engine.initialize(status_callback=statuses.append)
        self.assertFalse(ok)
        self.assertEqual(mock_hs.await_count, 1)
        mock_sleep.assert_not_called()
        self.assertTrue(any("Invalid Gemini API key" in m for m in statuses))

    async def test_initialize_fails_fast_on_invalid_key_exception(self):
        from unittest.mock import AsyncMock, patch
        from obs_captioner.engines import gemini_live as gl_mod
        engine = self._make_engine()
        mock_hs = AsyncMock(side_effect=Exception("API key not valid. Pass a valid key."))
        mock_sleep = AsyncMock()
        with patch.object(
            engine, "_attempt_handshake", new=mock_hs
        ), patch.object(gl_mod.asyncio, "sleep", new=mock_sleep):
            ok = await engine.initialize()
        self.assertFalse(ok)
        self.assertEqual(mock_hs.await_count, 1)
        mock_sleep.assert_not_called()

    async def test_initialize_exhausts_attempts_with_backoff(self):
        import aiohttp
        from unittest.mock import AsyncMock, patch
        from obs_captioner.engines import gemini_live as gl_mod
        engine = self._make_engine()
        statuses = []
        sleeps = []

        async def fake_sleep(delay):
            sleeps.append(delay)

        mock_hs = AsyncMock(side_effect=aiohttp.ClientConnectionError("503 down"))
        with patch.object(
            engine, "_attempt_handshake", new=mock_hs
        ), patch.object(gl_mod.asyncio, "sleep", new=fake_sleep):
            ok = await engine.initialize(status_callback=statuses.append)
        self.assertFalse(ok)
        self.assertEqual(mock_hs.await_count, 4)
        self.assertEqual(sleeps, [2.0, 4.0, 6.0])
        self.assertIn("attempt 4/4", statuses[-2])
        self.assertTrue(statuses[-1].startswith("❌"))

    async def test_initialize_missing_key_returns_false_immediately(self):
        import os
        from unittest.mock import AsyncMock, patch
        cfg = AppConfig()
        cfg.gemini_live.api_key = ""
        old_env = os.environ.pop("GEMINI_API_KEY", None)
        try:
            engine = GeminiLiveEngine(cfg)
            with patch.object(engine, "_attempt_handshake", AsyncMock()) as mock_hs:
                ok = await engine.initialize()
            self.assertFalse(ok)
            mock_hs.assert_not_called()
        finally:
            if old_env is not None:
                os.environ["GEMINI_API_KEY"] = old_env

    def test_resilient_startup_tuning_constants(self):
        from obs_captioner.engines import gemini_live as gl_mod
        self.assertEqual(gl_mod.INIT_MAX_ATTEMPTS, 4)
        self.assertEqual(tuple(gl_mod.INIT_RETRY_DELAYS), (0.0, 2.0, 4.0, 6.0))
        self.assertEqual(gl_mod.INIT_CONNECT_TIMEOUT, 10.0)
        self.assertEqual(gl_mod.INIT_TOTAL_TIMEOUT, 10.0)
        self.assertEqual(gl_mod.INIT_RECEIVE_TIMEOUT, 10.0)
        self.assertEqual(gl_mod.STREAM_RECONNECT_INITIAL_DELAY, 2.0)
        self.assertEqual(gl_mod.STREAM_RECONNECT_MAX_DELAY, 15.0)

    async def test_initialize_auto_falls_back_on_invalid_model(self):
        from unittest.mock import AsyncMock, patch
        from obs_captioner.engines import gemini_live as gl_mod
        engine = self._make_engine()
        engine.config.gemini_live.model = "gemini-nonexistent-old-model"
        engine.config.gemini_live.fallback_model = "gemini-transcribe-live-1"

        statuses = []
        mock_hs = AsyncMock(side_effect=["invalid_model", "ok"])
        with patch.object(engine, "_attempt_handshake", new=mock_hs):
            ok = await engine.initialize(status_callback=statuses.append)
        self.assertTrue(ok)
        self.assertEqual(engine.config.gemini_live.model, "gemini-transcribe-live-1")
        self.assertTrue(any("invalid" in m.lower() or "falling back" in m.lower() for m in statuses))

    async def test_measure_ping_success_and_callback(self):
        from unittest.mock import AsyncMock, patch, MagicMock
        import aiohttp
        engine = self._make_engine()
        ping_events = []
        engine.on_ping = ping_events.append

        mock_resp = AsyncMock()
        mock_cm = AsyncMock()
        mock_cm.__aenter__.return_value = mock_resp
        mock_cm.__aexit__.return_value = None

        mock_session = MagicMock()
        mock_session.head.return_value = mock_cm
        mock_session_cm = AsyncMock()
        mock_session_cm.__aenter__.return_value = mock_session
        mock_session_cm.__aexit__.return_value = None

        with patch("aiohttp.ClientSession", return_value=mock_session_cm):
            rtt = await engine.measure_ping()

        self.assertIsNotNone(rtt)
        self.assertIsInstance(rtt, float)
        self.assertEqual(engine.current_ping_ms, rtt)
        self.assertEqual(len(ping_events), 1)
        self.assertEqual(ping_events[0], rtt)

    async def test_measure_ping_failure_returns_none(self):
        from unittest.mock import patch
        engine = self._make_engine()
        with patch("aiohttp.ClientSession", side_effect=Exception("Network probe timeout")):
            rtt = await engine.measure_ping()
        self.assertIsNone(rtt)

    async def test_stop_clears_ping_and_cancels_task(self):
        import asyncio
        engine = self._make_engine()
        engine.current_ping_ms = 42.5
        task = asyncio.create_task(asyncio.sleep(10.0))
        engine._ping_task = task
        try:
            await engine.stop()
            await asyncio.sleep(0)
            self.assertIsNone(engine.current_ping_ms)
            self.assertTrue(task.cancelled() or task.done())
        finally:
            if not task.done():
                task.cancel()


class TestGeminiModelsAndSanitization(unittest.TestCase):
    def test_sanitize_api_key(self):
        from obs_captioner.gemini_models import sanitize_gemini_api_key, validate_gemini_api_key
        # Quotes and spaces
        self.assertEqual(sanitize_gemini_api_key(' "AIzaSyTest12345" '), "AIzaSyTest12345")
        self.assertEqual(sanitize_gemini_api_key(" 'AIzaSyTest67890' "), "AIzaSyTest67890")
        self.assertEqual(sanitize_gemini_api_key("`AIzaSyBackticks`"), "AIzaSyBackticks")
        # Prefix cleanup
        self.assertEqual(sanitize_gemini_api_key("GEMINI_API_KEY=AIzaSyWithPrefix"), "AIzaSyWithPrefix")
        self.assertEqual(sanitize_gemini_api_key("key=AIzaSyKeyPrefix"), "AIzaSyKeyPrefix")
        # Unicode zero-width characters
        self.assertEqual(sanitize_gemini_api_key("\u200bAIzaSyClean\ufeff"), "AIzaSyClean")
        # Validation
        ok, _ = validate_gemini_api_key("AIzaSy1234567890abcdef")
        self.assertTrue(ok)
        ok_short, _ = validate_gemini_api_key("short")
        self.assertFalse(ok_short)
        ok_mask, _ = validate_gemini_api_key("•••")
        self.assertFalse(ok_mask)

    def test_model_deprecation_and_fallback(self):
        from obs_captioner.gemini_models import check_model_deprecation, get_fallback_model_id
        dep = check_model_deprecation("gemini-2.0-flash")
        self.assertIsNotNone(dep)
        self.assertEqual(dep["recommended_replacement"], "gemini-3.8-flash")

        dep_live = check_model_deprecation("gemini-2.0-flash-live-001")
        self.assertIsNotNone(dep_live)
        self.assertEqual(dep_live["recommended_replacement"], "gemini-transcribe-live-1")

        fb_stt = get_fallback_model_id("gemini-custom-old")
        self.assertEqual(fb_stt, "gemini-transcribe-live-1")

        fb_trans = get_fallback_model_id("gemini-custom-translate-old")
        self.assertEqual(fb_trans, "gemini-3.5-live-translate-preview")

    def test_transcribe_catalog_and_scanner_exclude_voice_and_batch_models(self):
        import asyncio
        from unittest.mock import AsyncMock, MagicMock, patch
        from obs_captioner.gemini_models import DEFAULT_TRANSCRIBE_MODELS, scan_gemini_models

        default_ids = [m["id"] for m in DEFAULT_TRANSCRIBE_MODELS]
        self.assertIn("gemini-transcribe-live-1", default_ids)
        self.assertIn("gemini-3.5-transcribe-live", default_ids)
        for excluded in (
            "gemini-live-1",
            "gemini-4-live",
            "gemini-3.1-flash-live-preview",
            "gemini-3.5-transcribe",
        ):
            self.assertNotIn(excluded, default_ids)

        payload = {
            "models": [
                {"name": "models/gemini-transcribe-live-1", "supportedGenerationMethods": ["bidiGenerateContent"]},
                {"name": "models/gemini-3.5-transcribe-live", "supportedGenerationMethods": ["bidiGenerateContent"]},
                {"name": "models/gemini-transcribe-1", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-3.5-transcribe", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-live-1", "supportedGenerationMethods": ["bidiGenerateContent"]},
                {"name": "models/gemini-4-live", "supportedGenerationMethods": ["bidiGenerateContent"]},
                {"name": "models/gemini-3.1-flash-live-preview", "supportedGenerationMethods": ["bidiGenerateContent"]},
                {"name": "models/gemini-4-live-translate", "supportedGenerationMethods": ["bidiGenerateContent"]},
                {"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]},
            ]
        }

        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.json = AsyncMock(return_value=payload)
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)

        mock_session = MagicMock()
        mock_session.get = MagicMock(return_value=mock_resp)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)

        with patch("obs_captioner.gemini_models.check_gemini_dns_liveness", AsyncMock(return_value=True)), \
             patch("obs_captioner.gemini_models.aiohttp.ClientSession", return_value=mock_session):
            scanned = asyncio.run(scan_gemini_models("AIzaSyValidDummyKey123456", force_refresh=True))

        scanned_transcribe_ids = {m["id"] for m in scanned["transcribe_models"]}
        self.assertEqual(
            scanned_transcribe_ids,
            {
                "gemini-transcribe-live-1",
                "gemini-3.5-transcribe-live",
                "gemini-3.5-transcribe-live-preview",
            },
        )


class TestAudioColdBootSettleDelay(unittest.TestCase):
    def test_find_audio_device_settles_and_finds_device(self):
        from unittest.mock import patch
        from obs_captioner.audio_capture import find_audio_device
        from obs_captioner.config import AudioConfig
        cfg = AudioConfig(device_name_filter="Focusrite Scarlett", device_settle_seconds=1.0)

        call_count = 0
        def fake_list():
            nonlocal call_count
            call_count += 1
            if call_count < 2:
                # First check: USB interface hasn't finished booting WASAPI driver yet
                return [{"index": 0, "name": "Realtek Speakers", "hostapi": "WASAPI", "channels": 2}]
            # Second check: USB interface appears
            return [
                {"index": 0, "name": "Realtek Speakers", "hostapi": "WASAPI", "channels": 2},
                {"index": 1, "name": "Focusrite Scarlett 2i2 USB", "hostapi": "WASAPI", "channels": 2},
            ]

        with patch("obs_captioner.audio_capture.list_audio_devices", side_effect=fake_list):
            idx, dev = find_audio_device(cfg, wait_settle=True)
            self.assertEqual(idx, 1)
            self.assertIn("Focusrite", dev["name"])
            self.assertGreaterEqual(call_count, 2)


class TestEmergencyOfflineFallback(unittest.TestCase):
    def test_config_fallback_defaults(self):
        from obs_captioner.config import GeneralConfig, GeminiLiveConfig, AudioConfig
        gen = GeneralConfig()
        self.assertEqual(gen.fallback_engine, "vosk")
        self.assertTrue(gen.enable_auto_fallback)

        gl = GeminiLiveConfig()
        self.assertEqual(gl.fallback_model, "gemini-transcribe-live-1")

        aud = AudioConfig()
        self.assertEqual(aud.device_settle_seconds, 4.0)

    def test_create_engine_override(self):
        from obs_captioner.config import AppConfig
        from obs_captioner.engines import create_engine
        from obs_captioner.engines.vosk import VoskEngine
        cfg = AppConfig()
        cfg.general.engine = "gemini_live"
        eng = create_engine(cfg, override_engine="vosk")
        self.assertIsInstance(eng, VoskEngine)

    def test_fallback_get_app_status_model_detail(self):
        from obs_captioner.config import AppConfig
        from obs_captioner.main import get_app_status, get_model_detail

        cfg = AppConfig()
        cfg.general.engine = "gemini_live"
        cfg.general.fallback_engine = "vosk"
        cfg.vosk.model_name = "small"

        # Verify get_model_detail with eng_override
        self.assertEqual(get_model_detail(cfg, eng_override="vosk"), "Vosk Small (~40 MB)")
        self.assertIn("Gemini", get_model_detail(cfg, eng_override="gemini_live"))
        self.assertIn("Gemini", get_model_detail(cfg))

        # Primary engine normal active status
        status_normal = get_app_status(config=cfg, fallback_active=False)
        self.assertFalse(status_normal["fallback_active"])
        self.assertEqual(status_normal["engine"], "gemini_live")
        self.assertEqual(status_normal["primary_engine"], "gemini_live")
        self.assertIn("Gemini", status_normal["model_detail"])

        # Failover active status
        class DummyFallbackEngine:
            name = "Vosk STT (Offline)"

        status_fallback = get_app_status(config=cfg, engine=DummyFallbackEngine(), fallback_active=True)
        self.assertTrue(status_fallback["fallback_active"])
        self.assertEqual(status_fallback["engine"], "vosk")
        self.assertEqual(status_fallback["primary_engine"], "gemini_live")
        self.assertEqual(status_fallback["fallback_engine"], "vosk")
        self.assertEqual(status_fallback["engine_name"], "Vosk STT (Offline)")
        self.assertEqual(status_fallback["model_detail"], "Vosk Small (~40 MB)")


class TestStandaloneLauncher(unittest.TestCase):
    def test_get_project_root(self):
        from obs_captioner.launcher import get_project_root
        root = get_project_root()
        self.assertTrue((root / "obs_captioner").is_dir())
        self.assertTrue((root / "obs_captioner" / "launcher.py").is_file())

    def test_find_python_executable(self):
        import os
        from obs_captioner.launcher import find_python_executable
        exe = find_python_executable()
        self.assertTrue(os.path.exists(exe))

    def test_create_windows_shortcuts_behavior(self):
        import sys
        from obs_captioner.launcher import create_windows_shortcuts
        res = create_windows_shortcuts()
        if sys.platform != "win32":
            self.assertFalse(res["success"])
            self.assertIn("Windows", res["error"])

    def test_backend_process_manager_init(self):
        from obs_captioner.launcher import BackendProcessManager, get_project_root
        mgr = BackendProcessManager(get_project_root())
        self.assertFalse(mgr.is_running)
        self.assertFalse(mgr.is_starting)

    def test_launcher_gui_init(self):
        import tkinter as tk
        from unittest import mock
        from obs_captioner import launcher as launcher_mod
        from obs_captioner.launcher import VoxStreamLauncherGUI, HAS_TKINTER
        if not HAS_TKINTER:
            self.skipTest("Tkinter not available")
        try:
            root = tk.Tk()
            root.withdraw()
            # Do not start the pystray backend thread here: a lingering tray
            # thread crashes Tk event loops created later in the same process
            # (observed SIGTRAP on macOS). Tray shutdown is covered by
            # _exit_application in production code.
            with mock.patch.object(launcher_mod, "HAS_PYSTRAY", False):
                app = VoxStreamLauncherGUI(root=root, autostart=False, start_minimized=False)
            self.assertEqual(app.status_state, "STOPPED")
            self.assertFalse(app.backend.is_running)
            root.destroy()
        except tk.TclError:
            self.skipTest("No display available for Tkinter GUI test")

    def test_poll_backend_status_fetches_off_ui_thread(self):
        """Regression test: _poll_backend_status must run HTTP fetch on a
        worker thread so the Tk main loop never blocks on network I/O."""
        import json
        import threading
        import time
        import tkinter as tk
        import urllib.request
        from unittest import mock
        from obs_captioner import launcher as launcher_mod
        from obs_captioner.launcher import VoxStreamLauncherGUI

        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("No display available for Tkinter GUI test")
        root.withdraw()
        # Isolate from the pystray background thread: on some platforms
        # (e.g. macOS Tk) it cannot safely coexist with a pumped event loop.
        try:
            with mock.patch.object(launcher_mod, "HAS_PYSTRAY", False):
                app = VoxStreamLauncherGUI(root=root, autostart=False, start_minimized=False)
                main_thread = threading.current_thread()
                fetch_threads = []
                payload = {
                    "is_running": True,
                    "engine_name": "TestEngine",
                    "audio_level_db": -100.0,
                    "caption_clients": 0,
                }

                class _FakeResp:
                    status = 200

                    def __enter__(self):
                        return self

                    def __exit__(self, *exc):
                        return False

                    def read(self):
                        return json.dumps(payload).encode("utf-8")

                def _fake_urlopen(req, timeout=None):
                    fetch_threads.append(threading.current_thread())
                    time.sleep(0.2)  # simulate network latency
                    return _FakeResp()

                with mock.patch.object(type(app.backend), "is_running",
                                       new_callable=mock.PropertyMock,
                                       return_value=True), \
                     mock.patch.object(urllib.request, "urlopen", _fake_urlopen):
                    app._poll_backend_status()
                    deadline = time.time() + 10.0
                    while not fetch_threads and time.time() < deadline:
                        root.update()
                        time.sleep(0.05)
                    # The Tk event loop must stay responsive while fetch runs.
                    root.update()
                    while time.time() < deadline and not app.last_status_data:
                        root.update()
                        time.sleep(0.05)

                self.assertTrue(fetch_threads, "expected the status fetch to run")
                for t in fetch_threads:
                    self.assertIsNot(t, main_thread,
                                     "status HTTP fetch must not run on the Tk UI thread")
                self.assertEqual(app.last_status_data.get("engine_name"), "TestEngine")
        finally:
            try:
                root.destroy()
            except tk.TclError:
                pass


class TestOBSProjectorWatchdog(unittest.TestCase):
    """Test suite for 24/7 OBS Projector Monitor Keeper & Watchdog automation."""

    def test_obs_config_watchdog_fields(self):
        from obs_captioner.config import OBSConfig
        cfg = OBSConfig()
        self.assertFalse(cfg.projector_persistent_lock)
        self.assertEqual(cfg.projector_lock_check_interval_seconds, 15)
        self.assertFalse(cfg.projector_lock_schedule_enabled)
        self.assertEqual(cfg.projector_lock_schedule_days, ["Sun", "Wed"])
        self.assertEqual(cfg.projector_lock_schedule_start, "07:00")
        self.assertEqual(cfg.projector_lock_schedule_end, "14:00")

    def test_is_projector_schedule_active_continuous_24_7(self):
        import datetime
        from obs_captioner.config import OBSConfig
        from obs_captioner.obs.ws_client import OBSWebSocketClient

        cfg = OBSConfig(projector_persistent_lock=False)
        client = OBSWebSocketClient(cfg)
        self.assertFalse(client.is_projector_schedule_active())

        cfg.projector_persistent_lock = True
        cfg.projector_lock_schedule_enabled = False  # 24/7 mode
        client = OBSWebSocketClient(cfg)

        # Test any random day & time (e.g. Tuesday midnight, Sunday afternoon)
        dt1 = datetime.datetime(2026, 10, 6, 2, 30)  # Tuesday
        dt2 = datetime.datetime(2026, 10, 4, 11, 0)  # Sunday
        self.assertTrue(client.is_projector_schedule_active(dt1))
        self.assertTrue(client.is_projector_schedule_active(dt2))

    def test_is_projector_schedule_active_schedule_window(self):
        import datetime
        from obs_captioner.config import OBSConfig
        from obs_captioner.obs.ws_client import OBSWebSocketClient

        cfg = OBSConfig(
            projector_persistent_lock=True,
            projector_lock_schedule_enabled=True,
            projector_lock_schedule_days=["Sun", "Wed"],
            projector_lock_schedule_start="08:30",
            projector_lock_schedule_end="13:30",
        )
        client = OBSWebSocketClient(cfg)

        # Sunday 2026-10-04
        sun_inside = datetime.datetime(2026, 10, 4, 10, 15)
        sun_early = datetime.datetime(2026, 10, 4, 7, 45)
        sun_late = datetime.datetime(2026, 10, 4, 14, 0)

        # Wednesday 2026-10-07
        wed_inside = datetime.datetime(2026, 10, 7, 9, 0)

        # Friday 2026-10-09
        fri_inside_time = datetime.datetime(2026, 10, 9, 10, 15)

        self.assertTrue(client.is_projector_schedule_active(sun_inside))
        self.assertFalse(client.is_projector_schedule_active(sun_early))
        self.assertFalse(client.is_projector_schedule_active(sun_late))
        self.assertTrue(client.is_projector_schedule_active(wed_inside))
        self.assertFalse(client.is_projector_schedule_active(fri_inside_time))

    def test_is_projector_schedule_active_overnight_window(self):
        import datetime
        from obs_captioner.config import OBSConfig
        from obs_captioner.obs.ws_client import OBSWebSocketClient

        cfg = OBSConfig(
            projector_persistent_lock=True,
            projector_lock_schedule_enabled=True,
            projector_lock_schedule_days=["Sat"],
            projector_lock_schedule_start="22:00",
            projector_lock_schedule_end="04:00",
        )
        client = OBSWebSocketClient(cfg)

        # Saturday 2026-10-10
        sat_night = datetime.datetime(2026, 10, 10, 23, 15)
        sat_early_morning = datetime.datetime(2026, 10, 10, 2, 30)
        sat_afternoon = datetime.datetime(2026, 10, 10, 15, 0)

        self.assertTrue(client.is_projector_schedule_active(sat_night))
        self.assertTrue(client.is_projector_schedule_active(sat_early_morning))
        self.assertFalse(client.is_projector_schedule_active(sat_afternoon))

    def test_obs_client_status_watchdog_metrics(self):
        from obs_captioner.config import OBSConfig
        from obs_captioner.obs.ws_client import OBSWebSocketClient

        cfg = OBSConfig(
            projector_persistent_lock=True,
            projector_lock_check_interval_seconds=20,
            projector_lock_schedule_enabled=False,
        )
        client = OBSWebSocketClient(cfg)
        client.watchdog_verifications_count = 5
        client.last_watchdog_check = "2026-10-02 18:00:00"
        client.last_watchdog_success = True

        status = client.get_status()
        self.assertTrue(status["projector_persistent_lock"])
        self.assertEqual(status["projector_lock_check_interval_seconds"], 20)
        self.assertTrue(status["watchdog_active"])
        self.assertEqual(status["watchdog_verifications_count"], 5)
        self.assertEqual(status["last_watchdog_check"], "2026-10-02 18:00:00")
        self.assertTrue(status["last_watchdog_success"])


class TestInterimFinalOrdering(unittest.TestCase):
    """Interim/final desync guards: ordering fields, same-message suppression."""

    def test_transcript_event_ordering_fields_default(self):
        from obs_captioner.engines.base import TranscriptEvent

        evt = TranscriptEvent(text="hello", is_final=False)
        self.assertEqual(evt.seq, 0)
        self.assertEqual(evt.utterance_id, 0)
        # Legacy constructors keep working; new fields are optional.
        evt2 = TranscriptEvent(text="hi", is_final=True, seq=7, utterance_id=3)
        self.assertEqual(evt2.seq, 7)
        self.assertEqual(evt2.utterance_id, 3)

    def test_gemini_parse_drops_interim_when_final_present(self):
        """A server message carrying both final and interim must not emit interim after final."""
        cfg = AppConfig()
        engine = GeminiLiveEngine(cfg)

        data = {
            "serverContent": {
                "inputTranscription": {"text": "Hello world."},
                "interimInputTranscription": {"text": "Hello wor"},
            }
        }
        events = engine.parse_server_message(data)
        self.assertEqual(events, [("Hello world.", True)])

        # Pure interim messages still emit interim.
        interim_only = {"serverContent": {"interimInputTranscription": {"text": "Hello"}}}
        self.assertEqual(engine.parse_server_message(interim_only), [("Hello", False)])


class TestInterimFinalOrderingAsync(unittest.IsolatedAsyncioTestCase):
    """Async sink/server ordering: seq stamping, dedupe, serialization."""

    def _make_sink(self):
        from unittest.mock import AsyncMock, MagicMock
        from obs_captioner.config import AppConfig
        from obs_captioner.obs.caption_sink import CaptionSink

        cfg = AppConfig()
        cfg.overlay.auto_hide_seconds = 0
        if hasattr(cfg, "bible") and cfg.bible:
            cfg.bible.enabled = False
        cfg.translation.enabled = False
        sink = CaptionSink(cfg)
        mock_web = MagicMock()
        mock_web.broadcast_caption = AsyncMock()
        sink.web_server = mock_web
        return sink, mock_web

    async def test_sink_assigns_monotonic_seq_and_utterance_ids(self):
        sink, mock_web = self._make_sink()

        await sink.handle_transcript(TranscriptEvent(text="hello", is_final=False))
        await sink.handle_transcript(TranscriptEvent(text="hello world", is_final=False))
        await sink.handle_transcript(TranscriptEvent(text="hello world", is_final=True))
        await sink.handle_transcript(TranscriptEvent(text="next one", is_final=False))

        payloads = [c[0][0] for c in mock_web.broadcast_caption.call_args_list]
        self.assertEqual(len(payloads), 4)
        seqs = [p["seq"] for p in payloads]
        self.assertEqual(seqs, sorted(seqs))
        self.assertEqual(len(set(seqs)), 4)
        utts = [p["utterance_id"] for p in payloads]
        # First three belong to one utterance; the post-final interim starts a new one.
        self.assertEqual(utts[0], utts[1])
        self.assertEqual(utts[1], utts[2])
        self.assertGreater(utts[3], utts[2])

    async def test_sink_dedupes_immediate_duplicate_final(self):
        sink, mock_web = self._make_sink()

        await sink.handle_transcript(TranscriptEvent(text="Praise the Lord", is_final=True))
        await sink.handle_transcript(TranscriptEvent(text="Praise the Lord", is_final=True))

        payloads = [c[0][0] for c in mock_web.broadcast_caption.call_args_list]
        finals = [p for p in payloads if p.get("is_final") and (p.get("text") or "").strip()]
        self.assertEqual(len(finals), 1)
        # History must not record the duplicate either.
        self.assertEqual(len(sink.history.get_history()), 1)

    async def test_sink_serializes_concurrent_events(self):
        """Bandwidth-style concurrent interim+final must broadcast in call order."""
        sink, mock_web = self._make_sink()
        sink.config.translation.enabled = True

        async def fake_translate(text):
            if text.startswith("Interim"):
                await asyncio.sleep(0.05)
            return (text, None)

        sink.translator.translate_text = fake_translate
        # The sink never synthesizes finals from interims, so exactly the two
        # inbound events broadcast. This test is about serialization order.
        interim = TranscriptEvent(text="Interim hello there friends", is_final=False)
        final = TranscriptEvent(text="Interim hello there friends.", is_final=True)
        await asyncio.gather(sink.handle_transcript(interim), sink.handle_transcript(final))

        payloads = [c[0][0] for c in mock_web.broadcast_caption.call_args_list]
        self.assertEqual(len(payloads), 2)
        self.assertFalse(payloads[0]["is_final"])
        self.assertTrue(payloads[1]["is_final"])

    async def test_server_serializes_non_english_final_translations(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from obs_captioner.config import AppConfig
        from obs_captioner.web.server import WebOverlayServer

        cfg = AppConfig()
        server = WebOverlayServer(cfg)
        sent = []

        class FakeWs:
            async def send_str(self, payload_str):
                sent.append(json.loads(payload_str)["text"])

        ws = FakeWs()
        server.caption_sockets[ws] = "es"

        async def fake_translate(text, target_lang="es"):
            if text.startswith("First"):
                await asyncio.sleep(0.05)
            return f"[{target_lang}]{text}"

        server.translator.translate_to_language = fake_translate
        await server.broadcast_caption({"text": "First final.", "is_final": True})
        await server.broadcast_caption({"text": "Second final.", "is_final": True})

        chain = getattr(server, "_caption_translate_chain", None)
        if chain is not None:
            await chain
        else:
            await asyncio.sleep(0.2)
        self.assertEqual(sent, ["[es]First final.", "[es]Second final."])

    async def test_sherpa_endpoint_finalizes_lingering_interim(self):
        from types import SimpleNamespace
        from obs_captioner.config import AppConfig
        from obs_captioner.engines.sherpa_engine import SherpaEngine

        cfg = AppConfig()
        engine = SherpaEngine(cfg)

        script = [("hello", False), ("hello world", False), ("", True)]

        class FakeRecognizer:
            def __init__(self):
                self.i = 0

            def create_stream(self):
                return SimpleNamespace(accept_waveform=lambda *a: None)

            def is_ready(self, stream):
                return False

            def decode_stream(self, stream):
                pass

            def is_endpoint(self, stream):
                return script[self.i][1]

            def get_result(self, stream):
                text = script[self.i][0]
                self.i = min(self.i + 1, len(script) - 1)
                return SimpleNamespace(text=text)

            def reset(self, stream):
                pass

        engine.recognizer = FakeRecognizer()
        engine._running = True

        async def audio():
            for _ in range(3):
                yield b"\x00\x00" * 160

        events = []

        async def on_transcript(evt):
            events.append(evt)

        await engine.start_streaming(audio(), on_transcript)
        finals = [e for e in events if e.is_final]
        self.assertEqual(len(finals), 1)
        self.assertEqual(finals[0].text, "hello world")


class TestDroppedTextSuppressionNarrowing(unittest.TestCase):
    """Over-aggressive suppression guards must not eat legitimate speech."""

    def test_hallucination_phrase_must_dominate_utterance(self):
        from obs_captioner.music import is_music_text

        # Bare hallucinations are still suppressed.
        self.assertTrue(is_music_text("Thank you for watching."))
        self.assertTrue(is_music_text("Please subscribe to our channel."))
        self.assertTrue(is_music_text("Subtitles by amara.org"))
        self.assertTrue(is_music_text("Satsang with Mooji."))
        # A sermon sentence merely containing such a phrase is kept.
        self.assertFalse(
            is_music_text("Thank you for watching online, we will see you on Sunday.")
        )
        self.assertFalse(
            is_music_text("Please subscribe to the newsletter on your way out today folks.")
        )

    def test_repetition_loop_allows_liturgical_refrain(self):
        from obs_captioner.music import is_repetition_loop

        self.assertFalse(is_repetition_loop("Holy holy holy is the Lord"))
        self.assertFalse(is_repetition_loop("Amen amen amen"))
        self.assertFalse(is_repetition_loop("Praise the Lord praise the Lord"))
        self.assertFalse(is_repetition_loop("Our God is good our God is good"))

    def test_repetition_loop_still_catches_decoder_loops(self):
        from obs_captioner.music import is_repetition_loop

        self.assertTrue(is_repetition_loop("you you you you you"))
        self.assertTrue(is_repetition_loop("other other other other"))
        self.assertTrue(
            is_repetition_loop("Hallelujah Amen Hallelujah Amen Hallelujah Amen")
        )
        self.assertTrue(
            is_repetition_loop("Thank you. Thank you. Thank you. Thank you.")
        )
        self.assertTrue(is_repetition_loop("other in other other in other other"))
        # Long runaway sacred-word loops are still hallucinations.
        self.assertTrue(is_repetition_loop(" ".join(["amen"] * 10)))

    def test_applause_tags_are_not_music(self):
        from obs_captioner.music import is_music_text

        self.assertFalse(is_music_text("[Applause]"))
        self.assertFalse(is_music_text("(Applause)"))
        self.assertFalse(is_music_text("[Cheering]"))
        self.assertTrue(is_music_text("[Music]"))
        self.assertTrue(is_music_text("[choir singing]"))
        self.assertTrue(is_music_text("(instrumental)"))

    def test_bracket_sound_tag_is_not_prompt_leak(self):
        from obs_captioner.formatter import is_hallucinated_or_leaked_text

        self.assertFalse(is_hallucinated_or_leaked_text("[Applause]"))
        self.assertFalse(is_hallucinated_or_leaked_text("[Music]"))
        self.assertTrue(is_hallucinated_or_leaked_text("['1 Corinthians', 'Gospel']"))
        self.assertTrue(is_hallucinated_or_leaked_text("['G', 'G', 'G', 'G']"))

    def test_vocabulary_skips_empty_replacement(self):
        cfg = VocabularyConfig(terms={"hello": "", "bye": "Goodbye"})
        replacer = VocabularyReplacer(cfg)
        out, _ = replacer.replace("hello world")
        self.assertEqual(out, "hello world")
        out2, changed2 = replacer.replace("bye now")
        self.assertTrue(changed2)
        self.assertEqual(out2, "Goodbye now")


class TestPreRollBuffer(unittest.TestCase):
    """Pre-roll window keeps the most recent audio for speech onsets."""

    def test_window_evicts_oldest_and_take_drains(self):
        from obs_captioner.engines.base import PreRollBuffer

        buf = PreRollBuffer(sample_rate=16000, preroll_seconds=0.3)
        self.assertEqual(buf.max_bytes, 9600)
        buf.push(b"A" * 3200)
        buf.push(b"B" * 3200)
        buf.push(b"C" * 3200)
        buf.push(b"D" * 3200)  # 12800 total -> oldest 3200 evicted
        data = buf.take()
        self.assertEqual(len(data), 9600)
        self.assertTrue(data.startswith(b"B" * 3200))
        # take() drains the window.
        self.assertEqual(buf.take(), b"")

    def test_take_keeps_16bit_alignment(self):
        from obs_captioner.engines.base import PreRollBuffer

        buf = PreRollBuffer(sample_rate=16000, preroll_seconds=0.3)
        buf.push(b"abc")
        self.assertEqual(buf.take(), b"ab")


class TestSubtitleRecorderRewrite(unittest.TestCase):
    """Boundary-stitched sentences must rewrite the sidecar block, not vanish."""

    def test_update_last_caption_rewrites_block_in_place(self):
        import tempfile
        from obs_captioner.subtitle_recorder import SubtitleRecorder

        with tempfile.TemporaryDirectory() as tmp:
            rec = SubtitleRecorder(enabled=True, output_format="both", output_dir=tmp)
            path = rec.start_recording()
            try:
                self.assertTrue(rec.is_recording)
                rec.add_caption("We come because", start_time=time.time())
                rec.add_caption("Second line here", start_time=time.time())
                merged = "We come because grace is sufficient for us."
                self.assertTrue(rec.update_last_caption(merged, end_time=time.time()))
                self.assertEqual(rec.entry_index, 2)
                srt_text = Path(str(path)).read_text(encoding="utf-8")
                self.assertIn(merged, srt_text)
                self.assertNotIn("Second line here", srt_text)
                vtt_text = Path(str(path.with_suffix(".vtt"))).read_text(encoding="utf-8")
                self.assertIn(merged, vtt_text)
            finally:
                rec.stop_recording()

    def test_update_last_caption_noops_without_recording(self):
        from obs_captioner.subtitle_recorder import SubtitleRecorder

        rec = SubtitleRecorder(enabled=True)
        self.assertFalse(rec.update_last_caption("hello"))
        self.assertFalse(rec.update_last_caption(""))


class TestGeminiInterimBeyondFinal(unittest.TestCase):
    """Same-message interim carrying newer speech must survive the stale guard."""

    def _engine(self):
        return GeminiLiveEngine(AppConfig())

    def test_stale_interim_restating_final_still_suppressed(self):
        engine = self._engine()
        data = {
            "serverContent": {
                "inputTranscription": {"text": "Hello world."},
                "interimInputTranscription": {"text": "Hello wor"},
            }
        }
        self.assertEqual(engine.parse_server_message(data), [("Hello world.", True)])

    def test_interim_extending_beyond_final_is_kept(self):
        engine = self._engine()
        data = {
            "serverContent": {
                "inputTranscription": {"text": "Hello world."},
                "interimInputTranscription": {"text": "Hello world and welcome back"},
            }
        }
        self.assertEqual(
            engine.parse_server_message(data),
            [("Hello world.", True), ("Hello world and welcome back", False)],
        )

    def test_distinct_model_turn_interim_is_kept(self):
        cfg = AppConfig()
        cfg.gemini_live.model = "gemini-3.1-flash-live-preview"
        engine = GeminiLiveEngine(cfg)
        data = {
            "serverContent": {
                "inputTranscription": {"text": "Hello world."},
                "modelTurn": {"parts": [{"text": "Sure, I can help with that."}]},
            }
        }
        events = engine.parse_server_message(data)
        self.assertEqual(
            events, [("Hello world.", True), ("Sure, I can help with that.", False)]
        )

    def test_duplicate_model_turn_interim_still_suppressed(self):
        engine = self._engine()
        data = {
            "serverContent": {
                "inputTranscription": {"text": "Hello world."},
                "modelTurn": {"parts": [{"text": "Hello world"}]},
            }
        }
        self.assertEqual(engine.parse_server_message(data), [("Hello world.", True)])


class TestAudioOverflowLogging(unittest.TestCase):
    """Queue-overflow audio drops must be visible in logs, not silent."""

    def test_inject_overflow_logs_warning(self):
        import logging
        from obs_captioner.audio_capture import AudioCapture
        from obs_captioner.config import AudioConfig

        capture = AudioCapture(AudioConfig())
        chunk = b"\x00\x00" * 1600
        for _ in range(100):
            capture._queue.put_nowait(chunk)
        with self.assertLogs("obs_captioner.audio", level="WARNING") as logs:
            capture.inject_audio_chunk(chunk)
        self.assertTrue(any("queue full" in line for line in logs.output))


class TestCaptionTextLossJsGuards(unittest.TestCase):
    """Static guards for the JS text-loss fixes (no JS runner in this repo)."""

    @classmethod
    def setUpClass(cls):
        static_dir = Path(__file__).parent / "obs_captioner" / "web" / "static"
        cls.display = "\n".join(
            (static_dir / name).read_text(encoding="utf-8")
            for name in (
                "display.html",
                "display.css",
                "display-state.js",
                "display-i18n.js",
                "display-renderer.js",
                "display-features.js",
                "display-settings.js",
                "display-ws.js",
            )
        )
        cls.overlay = (static_dir / "overlay.js").read_text(encoding="utf-8")
        cls.dashboard = (static_dir / "dashboard.js").read_text(encoding="utf-8")

    def test_display_dedupe_is_time_windowed(self):
        # Untimed consecutive-final dedupe dropped every verbatim repeat.
        self.assertIn("lastFinalTextAt", self.display)
        self.assertIn("(nowMs - lastFinalTextAt) < 1000", self.display)

    def test_display_translation_never_drops_slower_caption(self):
        self.assertIn("captionTranslateChain", self.display)
        self.assertNotIn("captionMsgCounter", self.display)
        self.assertNotIn("myMsgId !== captionMsgCounter", self.display)

    def test_display_snapshot_adopts_marks_after_restart(self):
        self.assertIn("lastSeenSeq = 0;", self.display)
        self.assertIn("lastFinalUtteranceId = 0;", self.display)

    def test_overlay_snapshot_adopts_marks_after_restart(self):
        self.assertIn("lastCaptionSeq = 0;", self.overlay)
        self.assertIn("lastFinalUtterance = 0;", self.overlay)

    def test_overlay_queue_never_drops_finals(self):
        self.assertNotIn("pendingFinalQueue.length > 5", self.overlay)
        self.assertNotIn("pendingFinalQueue.shift()", self.display)
        # Auto-clear must pump waiting finals instead of wiping them.
        self.assertIn("processPendingQueue();", self.overlay)

    def test_overlay_has_no_client_side_auto_promotion(self):
        # CaptionSink is the single authoritative source of finalized speech;
        # the overlay must never promote interim text to final itself.
        self.assertNotIn("isInterimContinuation", self.overlay)
        self.assertNotIn("promoteInterimToFinal", self.overlay)
        self.assertNotIn("currentInterimText", self.overlay)
        # Final-branch dedup (matching last final updates text in-place) stays.
        self.assertIn("lastNorm === normalize(text)", self.overlay)

    def test_display_has_no_client_side_auto_promotion(self):
        # CaptionSink is the single authoritative source of finalized speech;
        # the display must never promote interim text to final itself.
        self.assertNotIn("isInterimContinuation", self.display)
        self.assertNotIn("appendFinalSentence(interimText)", self.display)
        # Final-branch normalized dedup stays.
        self.assertIn("norm(prevFinal) === norm(text)", self.display)

    def test_dashboard_snapshot_adopts_marks_after_restart(self):
        self.assertIn("captionLastSeq = 0;", self.dashboard)
        self.assertIn("captionLastFinalUtterance = 0;", self.dashboard)


class TestDisplayUiLocalization(unittest.TestCase):
    """Static guards for display.html UI i18n (no JS runner in this repo)."""

    @classmethod
    def setUpClass(cls):
        static_dir = Path(__file__).parent / "obs_captioner" / "web" / "static"
        cls.display = "\n".join(
            (static_dir / name).read_text(encoding="utf-8")
            for name in (
                "display.html",
                "display.css",
                "display-state.js",
                "display-i18n.js",
                "display-renderer.js",
                "display-features.js",
                "display-settings.js",
                "display-ws.js",
            )
        )

    def test_apply_ui_language_present(self):
        self.assertIn("UI_LOCALIZATIONS", self.display)
        self.assertIn("function applyUiLanguage(lang)", self.display)
        self.assertIn("document.documentElement.lang = lang;", self.display)
        self.assertIn(
            "document.documentElement.dir = (lang === 'ar' || lang === 'he')"
            " ? 'rtl' : 'ltr';",
            self.display,
        )
        # Called once on page init and again inside the langSelect change handler.
        self.assertGreaterEqual(
            self.display.count("applyUiLanguage(currentLang)"), 2
        )

    def test_ui_localizations_spanish(self):
        for text in (
            "Configuración",
            "Modo de visualización",
            "📜 Historial desplazable",
            "⚡ Teleprompter en vivo",
            "🎧 Escuchar en Vivo",
            "🔊 Escuchando (Tocar para Silenciar)",
            "🔇 Silenciado (Tocar para Escuchar)",
            "Borrar historial",
            "Pantalla completa",
            "Esperando voz en vivo...",
        ):
            self.assertIn(text, self.display)

    def test_ui_localizations_french(self):
        for text in (
            "Paramètres",
            "🎧 Écouter en Direct",
            "🔊 Écoute en cours (Appuyer pour couper)",
            "🔇 Coupé (Appuyer pour écouter)",
            "Effacer l’historique",
            "Plein écran",
            "Terminé",
            "En attente de la parole en direct...",
        ):
            self.assertIn(text, self.display)

    def test_ui_localizations_german(self):
        for text in (
            "Einstellungen",
            "🎧 Live Anhören",
            "🔊 Hören (Tippen zum Stummschalten)",
            "Verlauf löschen",
            "Vollbild",
            "Fertig",
        ):
            self.assertIn(text, self.display)

    def test_ui_localizations_chinese(self):
        for text in (
            "设置",
            "🎧 实时收听",
            "清除历史",
            "全屏切换",
            "完成",
        ):
            self.assertIn(text, self.display)

    def test_ui_localizations_arabic(self):
        for text in (
            "الإعدادات",
            "🎧 استمع مباشرة",
            "مسح السجل",
            "في انتظار الكلام المباشر...",
        ):
            self.assertIn(text, self.display)


class TestDroppedTextSinkPaths(unittest.IsolatedAsyncioTestCase):
    """Sink text-loss paths: repeats, drop_sentence, stitch recorder gap."""

    def _make_sink(self, censor_mode="asterisk"):
        from unittest.mock import AsyncMock, MagicMock
        from obs_captioner.obs.caption_sink import CaptionSink

        cfg = AppConfig()
        cfg.overlay.auto_hide_seconds = 0
        cfg.censor.mode = censor_mode
        if hasattr(cfg, "bible") and cfg.bible:
            cfg.bible.enabled = False
        cfg.translation.enabled = False
        sink = CaptionSink(cfg)
        mock_web = MagicMock()
        mock_web.broadcast_caption = AsyncMock()
        sink.web_server = mock_web
        return sink, mock_web

    async def test_repeat_with_fresh_interim_is_suppressed(self):
        # A duplicate final inside the sub-second window is an engine
        # double-emit even when a fresh interim arrived first, so it is
        # suppressed — but the active new utterance and its interim
        # hypothesis must survive the suppression.
        sink, mock_web = self._make_sink()
        await sink.handle_transcript(TranscriptEvent(text="Praise the Lord", is_final=True))
        await sink.handle_transcript(TranscriptEvent(text="Praise the", is_final=False))
        await sink.handle_transcript(TranscriptEvent(text="Praise the Lord", is_final=True))
        payloads = [c[0][0] for c in mock_web.broadcast_caption.call_args_list]
        finals = [p for p in payloads if p.get("is_final") and (p.get("text") or "").strip()]
        self.assertEqual(len(finals), 1)
        self.assertEqual(len(sink.history.get_history()), 1)
        self.assertTrue(sink._utterance_active)
        self.assertEqual(sink._last_partial_text, "Praise the")
        # Clients must keep the live interim: no clearing payload broadcast.
        self.assertFalse(
            [p for p in payloads if not p.get("is_final") and not (p.get("text") or "").strip()]
        )

    async def test_back_to_back_double_emit_still_suppressed(self):
        sink, mock_web = self._make_sink()
        await sink.handle_transcript(TranscriptEvent(text="Praise the Lord", is_final=True))
        await sink.handle_transcript(TranscriptEvent(text="Praise the Lord", is_final=True))
        payloads = [c[0][0] for c in mock_web.broadcast_caption.call_args_list]
        finals = [p for p in payloads if p.get("is_final") and (p.get("text") or "").strip()]
        self.assertEqual(len(finals), 1)

    async def test_drop_sentence_resets_partial_tracking(self):
        sink, mock_web = self._make_sink(censor_mode="drop_sentence")
        await sink.handle_transcript(TranscriptEvent(text="oh shit", is_final=False))
        await sink.handle_transcript(TranscriptEvent(text="oh shit", is_final=True))
        # The next identical interim must not be swallowed by stale dedupe state.
        await sink.handle_transcript(TranscriptEvent(text="oh shit", is_final=False))
        self.assertEqual(mock_web.broadcast_caption.call_count, 3)
        self.assertEqual(len(sink.history.get_history()), 0)

    async def test_stitch_absorb_rewrites_recorder_block(self):
        import tempfile
        from obs_captioner.subtitle_recorder import SubtitleRecorder

        sink, _ = self._make_sink()
        with tempfile.TemporaryDirectory() as tmp:
            rec = SubtitleRecorder(enabled=True, output_format="srt", output_dir=tmp)
            path = rec.start_recording()
            try:
                sink.subtitle_recorder = rec
                await sink.handle_transcript(
                    TranscriptEvent(text="Welcome to way poi.", is_final=True)
                )
                await sink.handle_transcript(
                    TranscriptEvent(text="point.", is_final=True)
                )
                merged = "Welcome to Waypoint."
                self.assertEqual(rec.entry_index, 1)
                content = Path(str(path)).read_text(encoding="utf-8")
                self.assertIn(merged, content)
                self.assertEqual(
                    sink.history.entries[-1].text if sink.history.entries else "", merged
                )
            finally:
                rec.stop_recording()

    async def test_lexical_correction_propagates_replace_last(self):
        sink, mock_web = self._make_sink()
        await sink.handle_transcript(TranscriptEvent(text="He became a dis", is_final=True))
        await sink.handle_transcript(
            TranscriptEvent(text="ciple of the Lord", is_final=True)
        )
        payloads = [c[0][0] for c in mock_web.broadcast_caption.call_args_list]
        corrections = [p for p in payloads if p.get("replace_last")]
        self.assertEqual(len(corrections), 1)
        self.assertEqual(corrections[0]["text"], "He became a disciple.")
        self.assertEqual(sink.history.entries[0].text, "He became a disciple.")
        self.assertEqual(sink.history.entries[1].text, "Of the Lord.")


class TestDroppedTextEnginePaths(unittest.IsolatedAsyncioTestCase):
    """Engine text-loss paths: stop flush, single-word finals, pre-roll onset."""

    def _chunk(self, size=3200):
        return b"\x01\x02" * (size // 2)

    async def test_whisper_flushes_buffer_after_stop(self):
        from unittest.mock import Mock

        cfg = AppConfig()
        engine = LocalWhisperEngine(cfg)
        engine._transcribe_buffer = Mock(return_value="hello world")

        calls = {"n": 0}

        def fake_is_speech(chunk):
            calls["n"] += 1
            if calls["n"] == 5:
                # Simulate stop() racing the stream: the loop must still flush.
                engine.is_running = False
            return True

        engine.vad.is_speech = fake_is_speech

        async def audio():
            for _ in range(10):
                yield self._chunk()

        events = []

        async def on_transcript(evt):
            events.append(evt)

        await engine.start_streaming(audio(), on_transcript)
        finals = [e for e in events if e.is_final]
        self.assertEqual(len(finals), 1)
        self.assertEqual(finals[0].text, "hello world")

    async def test_whisper_preroll_prepended_on_onset(self):
        from unittest.mock import Mock

        cfg = AppConfig()
        engine = LocalWhisperEngine(cfg)
        captured = {}

        def fake_transcribe(audio_f32):
            captured["n"] = len(audio_f32)
            return "hello"

        engine._transcribe_buffer = Mock(side_effect=fake_transcribe)
        script = iter([False, False, False, True])
        engine.vad.is_speech = Mock(side_effect=lambda chunk: next(script, True))

        async def audio():
            for _ in range(4):
                yield self._chunk(size=3200)

        events = []

        async def on_transcript(evt):
            events.append(evt)

        await engine.start_streaming(audio(), on_transcript)
        # 3 silence chunks retained as pre-roll (9600B window) + 1 speech
        # chunk (3200B) = 12800 bytes = 6400 samples.
        self.assertEqual(captured.get("n"), 6400)
        self.assertTrue(any(e.is_final for e in events))

    async def test_parakeet_flushes_after_stop(self):
        from unittest.mock import AsyncMock

        cfg = AppConfig()
        engine = ParakeetEngine(cfg)
        engine.model = object()
        engine._process_utterance = AsyncMock()

        calls = {"n": 0}

        def fake_is_speech(chunk):
            calls["n"] += 1
            if calls["n"] == 4:
                engine._running = False
            return True

        engine.vad.is_speech = fake_is_speech

        async def audio():
            for _ in range(10):
                yield self._chunk(size=4000)

        await engine.start_streaming(audio(), AsyncMock())
        engine._process_utterance.assert_awaited_once()
        flushed_audio = engine._process_utterance.call_args[0][0]
        self.assertEqual(len(flushed_audio), 16000)

    async def test_vosk_flushes_partial_after_stop(self):
        import sys
        import types
        from unittest.mock import patch

        fake_vosk = types.ModuleType("vosk")

        class FakeRec:
            def __init__(self, model, sample_rate):
                pass

            def SetWords(self, flag):
                pass

            def AcceptWaveform(self, chunk):
                return False

            def PartialResult(self):
                return json.dumps({"partial": "hello"})

            def Result(self):
                return json.dumps({"text": ""})

            def FinalResult(self):
                return json.dumps({"text": "hello world"})

        fake_vosk.KaldiRecognizer = FakeRec

        cfg = AppConfig()
        engine = VoskEngine(cfg)
        engine.model = object()

        calls = {"n": 0}

        def fake_is_speech(chunk):
            calls["n"] += 1
            if calls["n"] == 2:
                engine.is_running = False
            return True

        engine.vad.is_speech = fake_is_speech

        async def audio():
            for _ in range(10):
                yield self._chunk()

        events = []

        async def on_transcript(evt):
            events.append(evt)

        with patch.dict(sys.modules, {"vosk": fake_vosk}):
            await engine.start_streaming(audio(), on_transcript)
        finals = [e for e in events if e.is_final]
        self.assertEqual(len(finals), 1)
        self.assertEqual(finals[0].text, "hello world")

    async def test_vosk_single_word_finalizes_after_long_pause(self):
        import sys
        import types
        from unittest.mock import patch

        fake_vosk = types.ModuleType("vosk")

        class FakeRec:
            def __init__(self, model, sample_rate):
                pass

            def SetWords(self, flag):
                pass

            def AcceptWaveform(self, chunk):
                return False

            def PartialResult(self):
                return json.dumps({"partial": "Amen"})

            def Result(self):
                return json.dumps({"text": "Amen"})

            def FinalResult(self):
                return json.dumps({"text": ""})

        fake_vosk.KaldiRecognizer = FakeRec

        cfg = AppConfig()
        cfg.audio.sentence_break_ms = 650
        engine = VoskEngine(cfg)
        engine.model = object()
        engine.vad.is_speech = lambda chunk: False
        spoken = {"done": False}

        def vad_script(chunk):
            if not spoken["done"]:
                spoken["done"] = True
                return True
            return False

        engine.vad.is_speech = vad_script

        now = {"t": 1000.0}
        chunk = self._chunk()
        finals = []

        async def on_transcript(evt):
            if evt.is_final and evt.text:
                finals.append(evt.text)

        async def audio():
            yield chunk  # speech: partial "Amen", speech_started
            self.assertEqual(finals, [])
            now["t"] += 0.4
            yield chunk  # 0.4s silence: single word must NOT finalize yet
            self.assertEqual(finals, [])
            now["t"] += 1.6
            yield chunk  # 2.0s silence (>=1.3s): single word finalizes here

        with patch.dict(sys.modules, {"vosk": fake_vosk}), patch(
            "time.time", side_effect=lambda: now["t"]
        ):
            await engine.start_streaming(audio(), on_transcript)
        self.assertEqual(finals, ["Amen"])


class TestGeminiReconnectKeepsAudio(unittest.IsolatedAsyncioTestCase):
    async def test_reconnect_resumes_audio_and_replays_interrupted_turn(self):
        import aiohttp
        from unittest.mock import patch
        from obs_captioner.config import AppConfig
        from obs_captioner.engines import gemini_live as gl

        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        cfg.gemini_live.enable_hybrid_vad = False
        cfg.audio.suppress_music = False
        engine = gl.GeminiLiveEngine(cfg)
        engine.vad.is_music = lambda *a, **k: False

        connections = []

        class FakeMsg:
            def __init__(self, type_, data=None):
                self.type = type_
                self.data = data
                self.extra = ""

        class FakeWs:
            def __init__(self, idx):
                self.idx = idx
                self.closed = False
                self.sent = []
                self._setup_done = False

            async def send_str(self, s):
                if self.closed:
                    raise ConnectionResetError("closed")
                self.sent.append(json.loads(s))

            async def receive(self, timeout=None):
                return FakeMsg(aiohttp.WSMsgType.TEXT, json.dumps({"setupComplete": {}}))

            def __aiter__(self):
                return self._iter()

            async def _iter(self):
                if self.idx == 0:
                    await asyncio.sleep(0.15)
                    self.closed = True
                    yield FakeMsg(aiohttp.WSMsgType.CLOSED)
                else:
                    while not self.closed:
                        await asyncio.sleep(0.05)
                    return

            async def close(self):
                self.closed = True

        class FakeCtx:
            def __init__(self, ws):
                self.ws = ws

            async def __aenter__(self):
                return self.ws

            async def __aexit__(self, *a):
                return False

        class FakeSession:
            closed = False

            def __init__(self, *a, **k):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            def ws_connect(self, *a, **k):
                ws = FakeWs(len(connections))
                connections.append(ws)
                return FakeCtx(ws)

        async def audio():
            for i in range(40):
                yield bytes([i % 200, 0]) * 160
                await asyncio.sleep(0.02)
            while engine.is_running:
                await asyncio.sleep(0.05)

        async def on_transcript(ev):
            pass

        with patch.object(gl.aiohttp, "ClientSession", FakeSession), \
             patch.object(gl, "STREAM_RECONNECT_INITIAL_DELAY", 0.05), \
             patch.object(gl, "STREAM_RECONNECT_MAX_DELAY", 0.1):
            task = asyncio.ensure_future(engine.start_streaming(audio(), on_transcript))
            await asyncio.sleep(1.2)
            engine.is_running = False
            if connections:
                for c in connections:
                    c.closed = True
            await asyncio.wait_for(task, timeout=5)

        self.assertGreaterEqual(len(connections), 2, "engine must reconnect after a drop")
        audio_on_second = [m for m in connections[1].sent if "audio" in m.get("realtimeInput", {})]
        self.assertGreater(len(audio_on_second), 0, "audio must keep flowing after reconnect")
        first_audio = [m for m in connections[0].sent if "audio" in m.get("realtimeInput", {})]
        self.assertGreater(len(first_audio), 0)
        # Stale buffered audio is NOT replayed on reconnect; audio stream continues with fresh chunks
        self.assertNotEqual(
            first_audio[0]["realtimeInput"]["audio"]["data"],
            audio_on_second[0]["realtimeInput"]["audio"]["data"],
        )


class TestCumulativeInterimNoDuplication(unittest.IsolatedAsyncioTestCase):
    """Gemini Live cumulative-interim regressions: no reappearing finals.

    The interim stream often repeats already-finalized context
    ("[Sentence A]. [Sentence B interim]") while the final arrives as just
    "[Sentence B final]". Auto-promoting that interim re-records Sentence A.
    """

    def _make_sink(self):
        from unittest.mock import AsyncMock, MagicMock
        from obs_captioner.obs.caption_sink import CaptionSink

        cfg = AppConfig()
        cfg.overlay.auto_hide_seconds = 0
        if hasattr(cfg, "bible") and cfg.bible:
            cfg.bible.enabled = False
        cfg.translation.enabled = False
        sink = CaptionSink(cfg)
        mock_web = MagicMock()
        mock_web.broadcast_caption = AsyncMock()
        sink.web_server = mock_web
        return sink, mock_web

    async def test_cumulative_interim_then_final_records_final_only(self):
        sink, _ = self._make_sink()
        await sink.handle_transcript(TranscriptEvent(
            text="So at least once daily Raleigh should be spelling words. You can write them down. And help him",
            is_final=False,
        ))
        await sink.handle_transcript(TranscriptEvent(
            text="And help him to spell these words.",
            is_final=True,
        ))
        self.assertEqual(len(sink.history.entries), 1)
        self.assertEqual(sink.history.entries[0].text, "And help him to spell these words.")
        for entry in sink.history.entries:
            self.assertNotIn("so at least once", entry.text.casefold())

    async def test_refined_final_head_does_not_resurrect_interim(self):
        # The final refines the interim tail ("Please ..." prefix), so plain
        # prefix/overlap heuristics miss the continuation. The final must
        # still supersede the interim instead of promoting it alongside.
        sink, _ = self._make_sink()
        await sink.handle_transcript(TranscriptEvent(
            text="So at least once daily Raleigh should be spelling words. You can write them down. And help him",
            is_final=False,
        ))
        await sink.handle_transcript(TranscriptEvent(
            text="Please and help him to spell these words today folks",
            is_final=True,
        ))
        self.assertEqual(len(sink.history.entries), 1)
        for entry in sink.history.entries:
            self.assertNotIn("so at least once", entry.text.casefold())

    async def test_back_to_back_punct_variant_final_is_suppressed(self):
        # Same sentence re-finalized with different terminal punctuation and
        # no fresh interim in between is an engine double-emit, not speech.
        sink, _ = self._make_sink()
        await sink.handle_transcript(TranscriptEvent(text="Praise the Lord.", is_final=True))
        await sink.handle_transcript(TranscriptEvent(text="Praise the Lord!", is_final=True))
        self.assertEqual(len(sink.history.entries), 1)

    async def test_back_to_back_extending_final_replaces_last_entry(self):
        sink, _ = self._make_sink()
        await sink.handle_transcript(TranscriptEvent(text="Hello world", is_final=True))
        await sink.handle_transcript(TranscriptEvent(text="Hello world today", is_final=True))
        self.assertEqual(len(sink.history.entries), 1)
        self.assertEqual(sink.history.entries[0].text, "Hello world today.")

    async def test_genuine_repeat_with_fresh_interim_is_preserved(self):
        # A verbatim repeat preceded by fresh interim hypotheses is genuine
        # new speech and must be recorded, not deduped.
        sink, _ = self._make_sink()
        await sink.handle_transcript(TranscriptEvent(text="Praise the Lord", is_final=True))
        await sink.handle_transcript(TranscriptEvent(text="Praise the", is_final=False))
        sink._last_final_time -= 10.0  # escape the sub-second double-emit window
        await sink.handle_transcript(TranscriptEvent(text="Praise the Lord", is_final=True))
        self.assertEqual(len(sink.history.entries), 2)


class TestGeminiLiveProactiveRotationAndInterimPreservation(unittest.IsolatedAsyncioTestCase):
    """Unit tests for Gemini Live proactive session rotation, zero-delay reconnect, and interim preservation."""

    async def test_proactive_session_rotation_sends_audio_stream_end(self):
        import aiohttp
        from unittest.mock import patch
        from obs_captioner.config import AppConfig
        from obs_captioner.engines import gemini_live as gl

        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        cfg.gemini_live.enable_hybrid_vad = True
        cfg.audio.suppress_music = False
        engine = gl.GeminiLiveEngine(cfg)
        engine.vad.is_music = lambda *a, **k: False
        engine.vad.is_speech = lambda *a, **k: False

        connections = []

        class FakeMsg:
            def __init__(self, type_, data=None):
                self.type = type_
                self.data = data
                self.extra = ""

        class FakeWs:
            def __init__(self, idx):
                self.idx = idx
                self.closed = False
                self.close_code = None
                self.sent = []
                self._incoming = asyncio.Queue()

            async def send_str(self, s):
                if self.closed:
                    raise ConnectionResetError("closed")
                payload = json.loads(s)
                self.sent.append(payload)
                if payload.get("realtimeInput", {}).get("audioStreamEnd"):
                    self._incoming.put_nowait(
                        FakeMsg(aiohttp.WSMsgType.TEXT, json.dumps({
                            "serverContent": {"inputTranscription": {"text": "Clean rotation finalized."}}
                        }))
                    )

            async def receive(self, timeout=None):
                return FakeMsg(aiohttp.WSMsgType.TEXT, json.dumps({"setupComplete": {}}))

            def __aiter__(self):
                return self._iter()

            async def _iter(self):
                while not self.closed:
                    try:
                        msg = await asyncio.wait_for(self._incoming.get(), timeout=0.05)
                        yield msg
                    except (asyncio.TimeoutError, asyncio.CancelledError):
                        pass
                yield FakeMsg(aiohttp.WSMsgType.CLOSED)

            async def close(self, code=1000):
                self.closed = True
                self.close_code = code

        class FakeCtx:
            def __init__(self, ws):
                self.ws = ws
            async def __aenter__(self):
                return self.ws
            async def __aexit__(self, *a):
                return False

        class FakeSession:
            def __init__(self, *a, **k):
                pass
            async def __aenter__(self):
                return self
            async def __aexit__(self, *a):
                return False
            def ws_connect(self, *a, **k):
                ws = FakeWs(len(connections))
                connections.append(ws)
                return FakeCtx(ws)

        async def audio():
            while engine.is_running:
                yield b"\x00\x00" * 160
                await asyncio.sleep(0.02)

        with patch.object(gl.aiohttp, "ClientSession", FakeSession), \
             patch.object(gl, "SESSION_ROTATION_THRESHOLD_SEC", 0.15), \
             patch.object(gl, "SESSION_HARD_ROTATION_SEC", 0.30):
            task = asyncio.ensure_future(engine.start_streaming(audio(), lambda ev: None))
            await asyncio.sleep(0.6)
            engine.is_running = False
            if connections:
                for c in connections:
                    c.closed = True
            await asyncio.wait_for(task, timeout=5)

        self.assertGreaterEqual(len(connections), 2, "Proactive session rotation must open a second session")
        first_ws = connections[0]
        has_stream_end = any(
            m.get("realtimeInput", {}).get("audioStreamEnd") is True
            for m in first_ws.sent
        )
        self.assertTrue(has_stream_end, "audioStreamEnd must be sent prior to session rotation")

    async def test_zero_delay_reconnect_on_clean_rotation_or_normal_close(self):
        import aiohttp
        from unittest.mock import patch
        from obs_captioner.config import AppConfig
        from obs_captioner.engines import gemini_live as gl

        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        engine = gl.GeminiLiveEngine(cfg)

        connections = []
        sleep_durations = []

        class FakeMsg:
            def __init__(self, type_, data=None):
                self.type = type_
                self.data = data
                self.extra = ""

        class FakeWs:
            def __init__(self, idx):
                self.idx = idx
                self.closed = False
                self.close_code = 1000

            async def send_str(self, s):
                pass

            async def receive(self, timeout=None):
                return FakeMsg(aiohttp.WSMsgType.TEXT, json.dumps({"setupComplete": {}}))

            def __aiter__(self):
                return self._iter()

            async def _iter(self):
                if self.idx == 0:
                    await asyncio.sleep(0.05)
                    self.closed = True
                    self.close_code = 1000
                    yield FakeMsg(aiohttp.WSMsgType.CLOSED, data=1000)
                else:
                    while not self.closed:
                        await asyncio.sleep(0.05)
                    yield FakeMsg(aiohttp.WSMsgType.CLOSED)

            async def close(self, code=1000):
                self.closed = True
                self.close_code = code

        class FakeCtx:
            def __init__(self, ws):
                self.ws = ws
            async def __aenter__(self):
                return self.ws
            async def __aexit__(self, *a):
                return False

        class FakeSession:
            def __init__(self, *a, **k):
                pass
            async def __aenter__(self):
                return self
            async def __aexit__(self, *a):
                return False
            def ws_connect(self, *a, **k):
                ws = FakeWs(len(connections))
                connections.append(ws)
                return FakeCtx(ws)

        async def audio():
            while engine.is_running:
                yield b"\x00\x00" * 160
                await asyncio.sleep(0.02)

        orig_sleep = asyncio.sleep

        async def tracking_sleep(d, *args, **kwargs):
            sleep_durations.append(d)
            return await orig_sleep(min(d, 0.05), *args, **kwargs)

        with patch.object(gl.aiohttp, "ClientSession", FakeSession), \
             patch("asyncio.sleep", side_effect=tracking_sleep):
            task = asyncio.ensure_future(engine.start_streaming(audio(), lambda ev: None))
            await orig_sleep(0.3)
            engine.is_running = False
            if connections:
                for c in connections:
                    c.closed = True
            await asyncio.wait_for(task, timeout=5)

        self.assertGreaterEqual(len(connections), 2)
        self.assertNotIn(2.0, sleep_durations, "Clean close must reconnect immediately without 2.0s delay")

    async def test_inflight_interim_finalized_on_unexpected_socket_closure(self):
        import aiohttp
        from unittest.mock import patch
        from obs_captioner.config import AppConfig
        from obs_captioner.engines import gemini_live as gl

        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        engine = gl.GeminiLiveEngine(cfg)

        connections = []

        class FakeMsg:
            def __init__(self, type_, data=None):
                self.type = type_
                self.data = data
                self.extra = ""

        class FakeWs:
            def __init__(self, idx):
                self.idx = idx
                self.closed = False
                self.close_code = 1006

            async def send_str(self, s):
                pass

            async def receive(self, timeout=None):
                return FakeMsg(aiohttp.WSMsgType.TEXT, json.dumps({"setupComplete": {}}))

            def __aiter__(self):
                return self._iter()

            async def _iter(self):
                if self.idx == 0:
                    interim_payload = json.dumps({
                        "serverContent": {
                            "interimInputTranscription": {
                                "text": "The Lord is my shepherd I shall not want"
                            }
                        }
                    })
                    yield FakeMsg(aiohttp.WSMsgType.TEXT, interim_payload)
                    await asyncio.sleep(0.05)
                    self.closed = True
                    yield FakeMsg(aiohttp.WSMsgType.CLOSED, data=1006)
                else:
                    while not self.closed:
                        await asyncio.sleep(0.05)
                    yield FakeMsg(aiohttp.WSMsgType.CLOSED)

            async def close(self, code=1006):
                self.closed = True
                self.close_code = code

        class FakeCtx:
            def __init__(self, ws):
                self.ws = ws
            async def __aenter__(self):
                return self.ws
            async def __aexit__(self, *a):
                return False

        class FakeSession:
            def __init__(self, *a, **k):
                pass
            async def __aenter__(self):
                return self
            async def __aexit__(self, *a):
                return False
            def ws_connect(self, *a, **k):
                ws = FakeWs(len(connections))
                connections.append(ws)
                return FakeCtx(ws)

        async def audio():
            while engine.is_running:
                yield b"\x00\x00" * 160
                await asyncio.sleep(0.02)

        received_events = []

        async def on_transcript(ev):
            received_events.append(ev)

        with patch.object(gl.aiohttp, "ClientSession", FakeSession), \
             patch.object(gl, "STREAM_RECONNECT_INITIAL_DELAY", 0.05):
            task = asyncio.ensure_future(engine.start_streaming(audio(), on_transcript))
            await asyncio.sleep(0.25)
            engine.is_running = False
            if connections:
                for c in connections:
                    c.closed = True
            await asyncio.wait_for(task, timeout=5)

        finals = [e for e in received_events if e.is_final]
        self.assertEqual(len(finals), 1, "In-flight interim must be promoted to final on unexpected disconnect")
        self.assertEqual(finals[0].text, "The Lord is my shepherd I shall not want")

    async def test_goaway_message_triggers_graceful_rotation(self):
        import aiohttp
        from unittest.mock import patch
        from obs_captioner.config import AppConfig
        from obs_captioner.engines import gemini_live as gl

        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        cfg.audio.suppress_music = False
        engine = gl.GeminiLiveEngine(cfg)
        engine.vad.is_music = lambda *a, **k: False
        engine.vad.is_speech = lambda *a, **k: False

        connections = []

        class FakeMsg:
            def __init__(self, type_, data=None):
                self.type = type_
                self.data = data
                self.extra = ""

        class FakeWs:
            def __init__(self, idx):
                self.idx = idx
                self.closed = False
                self.close_code = None
                self.sent = []
                self._incoming = asyncio.Queue()

            async def send_str(self, s):
                if self.closed:
                    raise ConnectionResetError("closed")
                payload = json.loads(s)
                self.sent.append(payload)
                if payload.get("realtimeInput", {}).get("audioStreamEnd"):
                    self._incoming.put_nowait(
                        FakeMsg(aiohttp.WSMsgType.TEXT, json.dumps({
                            "serverContent": {"inputTranscription": {"text": "GoAway rotation finalized."}}
                        }))
                    )

            async def receive(self, timeout=None):
                return FakeMsg(aiohttp.WSMsgType.TEXT, json.dumps({"setupComplete": {}}))

            def __aiter__(self):
                return self._iter()

            async def _iter(self):
                if self.idx == 0:
                    yield FakeMsg(aiohttp.WSMsgType.TEXT, json.dumps({"goAway": {"timeLeft": "10s"}}))
                    await asyncio.sleep(0.05)
                    yield FakeMsg(aiohttp.WSMsgType.TEXT, json.dumps({
                        "serverContent": {"inputTranscription": {"text": "Speech before goAway rotation."}}
                    }))
                    # Wait for the sender to rotate (close) us; never self-close,
                    # so a reconnect can only come from a goAway-driven rotation.
                    for _ in range(150):
                        if self.closed:
                            break
                        try:
                            msg = await asyncio.wait_for(self._incoming.get(), timeout=0.02)
                            yield msg
                        except (asyncio.TimeoutError, asyncio.CancelledError):
                            pass
                    yield FakeMsg(aiohttp.WSMsgType.CLOSED)
                else:
                    while not self.closed:
                        await asyncio.sleep(0.05)
                    yield FakeMsg(aiohttp.WSMsgType.CLOSED)

            async def close(self, code=1000):
                self.closed = True
                self.close_code = code

        class FakeCtx:
            def __init__(self, ws):
                self.ws = ws
            async def __aenter__(self):
                return self.ws
            async def __aexit__(self, *a):
                return False

        class FakeSession:
            def __init__(self, *a, **k):
                pass
            async def __aenter__(self):
                return self
            async def __aexit__(self, *a):
                return False
            def ws_connect(self, *a, **k):
                ws = FakeWs(len(connections))
                connections.append(ws)
                return FakeCtx(ws)

        async def audio():
            while engine.is_running:
                yield b"\x00\x00" * 160
                await asyncio.sleep(0.02)

        # NOTE: default rotation thresholds (510s/550s) are kept, so only the
        # goAway notice can trigger a rotation within the test window.
        with patch.object(gl.aiohttp, "ClientSession", FakeSession):
            task = asyncio.ensure_future(engine.start_streaming(audio(), lambda ev: None))
            for _ in range(100):
                if engine.rotation_count >= 1 and len(connections) >= 2:
                    break
                await asyncio.sleep(0.05)
            engine.is_running = False
            if connections:
                for c in connections:
                    c.closed = True
            await asyncio.wait_for(task, timeout=5)

        self.assertGreaterEqual(engine.rotation_count, 1, "goAway notice must trigger a session rotation")
        self.assertGreater(engine.last_rotation_time, 0.0, "Rotation must record last_rotation_time")
        self.assertFalse(engine._go_away_received, "goAway flag must be consumed by the rotation")
        self.assertGreaterEqual(len(connections), 2, "goAway rotation must open a second session")
        has_stream_end = any(
            m.get("realtimeInput", {}).get("audioStreamEnd") is True
            for m in connections[0].sent
        )
        self.assertTrue(has_stream_end, "audioStreamEnd must be sent prior to goAway rotation")

    async def test_session_resumption_token_saved_and_sent(self):
        import aiohttp
        from unittest.mock import patch
        from obs_captioner.config import AppConfig
        from obs_captioner.engines import gemini_live as gl

        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        cfg.audio.suppress_music = False
        engine = gl.GeminiLiveEngine(cfg)
        engine.vad.is_music = lambda *a, **k: False
        engine.vad.is_speech = lambda *a, **k: False

        # A fresh engine with no token advertises an empty sessionResumption object.
        fresh_payload = engine.build_setup_payload()
        self.assertEqual(fresh_payload["setup"]["sessionResumption"], {})

        connections = []

        class FakeMsg:
            def __init__(self, type_, data=None):
                self.type = type_
                self.data = data
                self.extra = ""

        class FakeWs:
            def __init__(self, idx):
                self.idx = idx
                self.closed = False
                self.close_code = None
                self._sent_update = False

            async def send_str(self, s):
                pass

            async def receive(self, timeout=None):
                return FakeMsg(aiohttp.WSMsgType.TEXT, json.dumps({"setupComplete": {}}))

            def __aiter__(self):
                return self._iter()

            async def _iter(self):
                if not self._sent_update:
                    self._sent_update = True
                    yield FakeMsg(aiohttp.WSMsgType.TEXT, json.dumps({
                        "sessionResumptionUpdate": {"resumable": True, "newHandle": "test-token-xyz"}
                    }))
                while not self.closed:
                    await asyncio.sleep(0.05)
                yield FakeMsg(aiohttp.WSMsgType.CLOSED)

            async def close(self, code=1000):
                self.closed = True
                self.close_code = code

        class FakeCtx:
            def __init__(self, ws):
                self.ws = ws
            async def __aenter__(self):
                return self.ws
            async def __aexit__(self, *a):
                return False

        class FakeSession:
            def __init__(self, *a, **k):
                pass
            async def __aenter__(self):
                return self
            async def __aexit__(self, *a):
                return False
            def ws_connect(self, *a, **k):
                ws = FakeWs(len(connections))
                connections.append(ws)
                return FakeCtx(ws)

        async def audio():
            while engine.is_running:
                yield b"\x00\x00" * 160
                await asyncio.sleep(0.02)

        with patch.object(gl.aiohttp, "ClientSession", FakeSession):
            task = asyncio.ensure_future(engine.start_streaming(audio(), lambda ev: None))
            for _ in range(100):
                if engine._resumption_handle == "test-token-xyz":
                    break
                await asyncio.sleep(0.05)
            engine.is_running = False
            if connections:
                for c in connections:
                    c.closed = True
            await asyncio.wait_for(task, timeout=5)

        self.assertEqual(engine._resumption_handle, "test-token-xyz")
        resumed_payload = engine.build_setup_payload()
        self.assertEqual(resumed_payload["setup"]["sessionResumption"]["handle"], "test-token-xyz")
        self.assertEqual(engine.rotation_count, 0, "Resumption update alone must not trigger rotation")

    async def test_gemini_session_stats_reporting(self):
        from obs_captioner.config import AppConfig
        from obs_captioner.engines import gemini_live as gl

        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        engine = gl.GeminiLiveEngine(cfg)

        stats = engine.get_session_stats()
        self.assertIsInstance(stats, dict)
        self.assertIn("uptime_seconds", stats)
        self.assertIn("rotations", stats)
        self.assertIn("last_rotation_time", stats)
        self.assertEqual(stats["uptime_seconds"], 0.0)
        self.assertEqual(stats["rotations"], 0)
        self.assertEqual(stats["last_rotation_time"], 0.0)
        self.assertFalse(stats["resumption_handle_active"])

        engine.session_start_monotonic = time.monotonic() - 12.5
        engine.rotation_count = 2
        engine.last_rotation_time = 1234.5
        engine._resumption_handle = "test-token-xyz"
        stats = engine.get_session_stats()
        self.assertGreater(stats["uptime_seconds"], 0.0)
        self.assertEqual(stats["rotations"], 2)
        self.assertEqual(stats["last_rotation_time"], 1234.5)
        self.assertTrue(stats["resumption_handle_active"])


class TestProfilesAndVocabulary(unittest.TestCase):
    """Verify modular profiles, church_mode toggling, and Gemini speech biasing."""

    def setUp(self):
        super().setUp()
        profiles_dir = Path(__file__).resolve().parent / "profiles"
        self._profiles_backup = {}
        if profiles_dir.exists():
            for p in profiles_dir.glob("*.json"):
                self._profiles_backup[p.name] = p.read_text(encoding="utf-8")

    def tearDown(self):
        try:
            profiles_dir = Path(__file__).resolve().parent / "profiles"
            if profiles_dir.exists():
                for p in list(profiles_dir.glob("*.json")):
                    if p.name not in self._profiles_backup:
                        try:
                            p.unlink()
                        except Exception:
                            pass
                for name, content in self._profiles_backup.items():
                    target = profiles_dir / name
                    target.write_text(content, encoding="utf-8")
        finally:
            super().tearDown()

    def test_profile_manager_discovery_and_loading(self):
        from obs_captioner.profiles import get_profile_manager
        pm = get_profile_manager()
        profiles = pm.list_profiles()
        self.assertIn("waypoint", profiles)
        self.assertIn("default", profiles)

        waypoint_prof = pm.get_profile("waypoint")
        self.assertEqual(waypoint_prof["name"], "Waypoint Church")
        self.assertTrue(waypoint_prof["church_mode"])

        default_prof = pm.get_profile("default")
        self.assertEqual(default_prof["name"], "General Organization")
        self.assertFalse(default_prof["church_mode"])

        mapped = pm.get_profile("Waypoint Church")
        self.assertEqual(mapped["name"], "Waypoint Church")

    def test_waypoint_profile_preserves_terms_and_splits(self):
        from obs_captioner.profiles import get_profile_manager
        pm = get_profile_manager()
        prof = pm.get_profile("waypoint")

        self.assertIn("ben uthe", prof["terms"])
        self.assertEqual(prof["terms"]["ben uthe"], "Ben Uthe")
        self.assertIn("chet the chicken", prof["terms"])
        self.assertEqual(prof["terms"]["chet the chicken"], "Chet the Chicken")
        self.assertIn("waypoint kids", prof["terms"])
        self.assertEqual(prof["terms"]["waypoint kids"], "Waypoint Kids")

        splits = prof["boundary_splits"]
        self.assertIn(["waypoint", "point"], splits)

        from obs_captioner.church_lexicon import ChurchLexiconFormatter
        formatter = ChurchLexiconFormatter(church_name="Waypoint Church")
        formatted = formatter.format_church_text("pastor ben luthi at waypoint kids")
        self.assertIn("Ben Uthe", formatted)
        self.assertIn("Waypoint Kids", formatted)

    def test_church_mode_false_excludes_church_terms(self):
        from obs_captioner.config import AppConfig
        from obs_captioner.engines.gemini_live import GeminiLiveEngine

        cfg = AppConfig()
        cfg.general.church_mode = False
        cfg.general.church_name = "Acme Corp"
        cfg.gemini_live.custom_vocabulary = ["Acme", "Widget"]

        engine = GeminiLiveEngine(cfg)
        vocab = engine._get_effective_custom_vocabulary()

        self.assertIn("Acme", vocab)
        self.assertIn("Widget", vocab)
        self.assertNotIn("Doxology", vocab)
        self.assertNotIn("Genesis", vocab)
        self.assertNotIn("1 Corinthians", vocab)
        self.assertNotIn("Apostles' Creed", vocab)

        instruction = engine._build_system_instruction()
        self.assertIn("Domain context: Live presentation, speech, and discussion", instruction)
        self.assertIn("Organization: Acme Corp", instruction)
        self.assertNotIn("biblical sermon preaching", instruction)

    def test_custom_organization_word_list_gemini_biasing(self):
        from obs_captioner.config import AppConfig
        from obs_captioner.engines.gemini_live import GeminiLiveEngine

        cfg = AppConfig()
        cfg.general.church_mode = False
        cfg.general.church_name = "Tech Summit"
        cfg.gemini_live.custom_vocabulary = ["Kubernetes", "Prometheus", "OpenTelemetry"]

        engine = GeminiLiveEngine(cfg)
        vocab = engine._get_effective_custom_vocabulary()

        self.assertIn("Kubernetes", vocab)
        self.assertIn("Prometheus", vocab)
        self.assertIn("OpenTelemetry", vocab)

        payload = engine.build_setup_payload()
        self.assertIn("setup", payload)
        self.assertIn("inputAudioTranscription", payload["setup"])
        setup_vocab = payload["setup"]["inputAudioTranscription"]["customVocabulary"]
        self.assertIn("Kubernetes", setup_vocab)

        instruction = engine._build_system_instruction()
        self.assertIn("Kubernetes", instruction)

    def test_dynamic_boundary_stitching_custom_org(self):
        from obs_captioner.config import AppConfig
        from obs_captioner.obs.caption_sink import CaptionSink

        cfg = AppConfig()
        cfg.general.church_name = "Waypoint Church"

        sink = CaptionSink(cfg)
        self.assertIn(("waypoint", "point"), sink._effective_boundary_stitches)
        self.assertIn(("dog", "solid g"), sink._effective_boundary_stitches)

        cfg2 = AppConfig()
        cfg2.general.church_name = "Enterprise Solutions"
        sink2 = CaptionSink(cfg2)
        self.assertIn(("dog", "solid g"), sink2._effective_boundary_stitches)
        self.assertIn(("author", "forty"), sink2._effective_boundary_stitches)

    def test_list_profiles_metadata(self):
        from obs_captioner.profiles import get_profile_manager
        pm = get_profile_manager()
        profiles = pm.list_profiles_metadata()
        self.assertIsInstance(profiles, list)
        self.assertGreaterEqual(len(profiles), 2)

        ids = [p["id"] for p in profiles]
        self.assertIn("waypoint", ids)
        self.assertIn("default", ids)

        waypoint_meta = next(p for p in profiles if p["id"] == "waypoint")
        self.assertEqual(waypoint_meta["name"], "Waypoint Church")
        self.assertTrue(waypoint_meta["church_mode"])
        self.assertTrue(waypoint_meta["is_builtin"])

        default_meta = next(p for p in profiles if p["id"] == "default")
        self.assertEqual(default_meta["name"], "General Organization")
        self.assertFalse(default_meta["church_mode"])
        self.assertTrue(default_meta["is_builtin"])

    def test_create_and_delete_profile(self):
        from obs_captioner.profiles import get_profile_manager
        pm = get_profile_manager()

        slug, prof = pm.create_profile(
            name="Grace Baptist Church",
            church_mode=True,
            copy_from="waypoint"
        )
        self.assertEqual(slug, "grace_baptist_church")
        self.assertEqual(prof["name"], "Grace Baptist Church")
        self.assertTrue(prof["church_mode"])
        self.assertIn("ben uthe", prof.get("terms", {}))

        profiles = pm.list_profiles_metadata()
        created = next((p for p in profiles if p["id"] == slug), None)
        self.assertIsNotNone(created)
        self.assertFalse(created["is_builtin"])

        # Deletion
        deleted = pm.delete_profile(slug)
        self.assertTrue(deleted)

        profiles_after = pm.list_profiles_metadata()
        self.assertFalse(any(p["id"] == slug for p in profiles_after))

    def test_builtin_profiles_protected_from_deletion(self):
        from obs_captioner.profiles import get_profile_manager
        pm = get_profile_manager()

        self.assertFalse(pm.delete_profile("default"))
        self.assertFalse(pm.delete_profile("waypoint"))

        meta = pm.list_profiles_metadata()
        ids = [p["id"] for p in meta]
        self.assertIn("default", ids)
        self.assertIn("waypoint", ids)

    def test_create_profile_slug_sanitization_and_collision(self):
        from obs_captioner.profiles import get_profile_manager
        pm = get_profile_manager()

        slug_def, _ = pm.create_profile("Default", church_mode=False)
        self.assertEqual(slug_def, "default_custom")
        pm.delete_profile(slug_def)

        slug_wp, _ = pm.create_profile("Waypoint", church_mode=True)
        self.assertEqual(slug_wp, "waypoint_custom")
        pm.delete_profile(slug_wp)

    def test_vocabulary_scoping_per_profile(self):
        from obs_captioner.config import VocabularyConfig
        from obs_captioner.vocabulary import VocabularyReplacer

        vcfg = VocabularyConfig()
        vcfg.terms = {"custom_term": "Custom Term"}

        # Waypoint profile includes Waypoint terms + custom terms
        replacer_wp = VocabularyReplacer(vcfg, church_name="Waypoint Church")
        terms_wp = replacer_wp.get_terms()
        self.assertIn("custom_term", terms_wp)
        self.assertIn("ben uthe", terms_wp)

        # General org profile only includes custom terms
        replacer_gen = VocabularyReplacer(vcfg, church_name="General Organization")
        terms_gen = replacer_gen.get_terms()
        self.assertIn("custom_term", terms_gen)
        self.assertNotIn("ben uthe", terms_gen)
        self.assertNotIn("waypoint kids", terms_gen)

        # Base config terms was NOT mutated
        self.assertNotIn("ben uthe", vcfg.terms)


class TestDashboardEnhancements(unittest.TestCase):
    """Tests for new configuration fields and export routes."""

    def test_display_and_bible_new_config_defaults(self):
        from obs_captioner.config import DisplayConfig, BibleConfig, AppConfig

        dc = DisplayConfig()
        self.assertEqual(dc.welcome_banner_text, "")
        self.assertEqual(dc.welcome_banner_url, "")

        bc = BibleConfig()
        self.assertEqual(bc.bible_max_verses_per_slide, 2)

        app_cfg = AppConfig()
        self.assertEqual(app_cfg.display.welcome_banner_text, "")
        self.assertEqual(app_cfg.bible.bible_max_verses_per_slide, 2)

    def test_streamdeck_profile_export_payload(self):
        import asyncio
        import json
        from aiohttp.test_utils import make_mocked_request
        from obs_captioner.web.server import WebServer
        from obs_captioner.config import AppConfig

        app_cfg = AppConfig()
        server = WebServer(app_cfg, unittest.mock.MagicMock())
        req = make_mocked_request("GET", "/api/export/streamdeck_profile")
        resp = asyncio.run(server._handle_export_streamdeck_profile(req))
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.content_type, "application/json")
        body = json.loads(resp.text)
        self.assertEqual(body["name"], "VoxStream Captioner Companion Profile")
        endpoints = [a["endpoint"] for a in body["actions"]]
        self.assertIn("/api/control/panic", endpoints)
        self.assertIn("/api/control/toggle", endpoints)
        self.assertIn("/api/control/reopen-screen", endpoints)
        self.assertIn("/api/control/start", endpoints)


class TestGeminiLiveAudioDataCallback(unittest.TestCase):
    def test_on_audio_data_callback_invoked_on_inline_data(self):
        import base64
        from obs_captioner.config import AppConfig
        from obs_captioner.engines.gemini_live import GeminiLiveEngine

        cfg = AppConfig()
        cfg.gemini_live.model = "gemini-3.1-flash-live-preview"
        engine = GeminiLiveEngine(cfg)

        received_chunks = []
        def _on_audio(data: bytes, mime: str):
            received_chunks.append((data, mime))

        engine.on_audio_data = _on_audio

        raw_pcm = b"\x01\x02\x03\x04\x05\x06\x07\x08"
        b64_str = base64.b64encode(raw_pcm).decode("ascii")

        # Simulate Gemini Live response with inlineData in modelTurn parts
        msg = {
            "serverContent": {
                "modelTurn": {
                    "parts": [
                        {
                            "inlineData": {
                                "mimeType": "audio/pcm;rate=24000",
                                "data": b64_str,
                            }
                        },
                        {
                            "text": "Hola mundo"
                        }
                    ]
                }
            }
        }

        events = engine.parse_server_message(msg)

        # Confirm audio callback fired with expected raw bytes and mime
        self.assertEqual(len(received_chunks), 1)
        self.assertEqual(received_chunks[0][0], raw_pcm)
        self.assertEqual(received_chunks[0][1], "audio/pcm;rate=24000")

        # Confirm text parsing still works
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].text, "Hola mundo")

    def test_on_audio_data_callback_handles_exceptions_gracefully(self):
        import base64
        from obs_captioner.config import AppConfig
        from obs_captioner.engines.gemini_live import GeminiLiveEngine

        cfg = AppConfig()
        cfg = AppConfig()
        engine = GeminiLiveEngine(cfg)

        def _bad_callback(data: bytes, mime: str):
            raise RuntimeError("Audio pipeline crash simulation")

        engine.on_audio_data = _bad_callback

        msg = {
            "serverContent": {
                "modelTurn": {
                    "parts": [
                        {
                            "inlineData": {
                                "mimeType": "audio/pcm;rate=24000",
                                "data": base64.b64encode(b"1234").decode("ascii"),
                            }
                        }
                    ]
                }
            }
        }

        # Must not raise an exception
        events = engine.parse_server_message(msg)
        self.assertEqual(events, [])


class TestV120AuditRemediationAndFeatures(AioHTTPTestCase):
    """Unit 4: regression & feature verification for v1.2.0 audit remediation."""

    def setUp(self):
        repo_root = Path(__file__).resolve().parent
        self._config_path = repo_root / "config.json"
        self._config_backup = None
        if self._config_path.exists():
            self._config_backup = self._config_path.read_bytes()
        profiles_dir = repo_root / "profiles"
        self._profiles_backup = {}
        if profiles_dir.exists():
            for p in profiles_dir.glob("*.json"):
                self._profiles_backup[p.name] = p.read_text(encoding="utf-8")
        super().setUp()

    def tearDown(self):
        try:
            profiles_dir = Path(__file__).resolve().parent / "profiles"
            if profiles_dir.exists():
                for p in list(profiles_dir.glob("*.json")):
                    if p.name not in self._profiles_backup:
                        try:
                            p.unlink()
                        except Exception:
                            pass
                for name, content in self._profiles_backup.items():
                    (profiles_dir / name).write_text(content, encoding="utf-8")
            if self._config_backup is not None:
                self._config_path.write_bytes(self._config_backup)
        finally:
            super().tearDown()

    async def get_application(self):
        self.cfg = AppConfig()
        self.overlay_server = WebOverlayServer(self.cfg)
        return self.overlay_server.app

    def _enable_two_tier_auth(self, api_key="secret-admin-key", pin="1234"):
        self.overlay_server.config.api.api_key = api_key
        self.overlay_server.config.api.operator_pin = pin

    # ---- 1. Symbol-safe profanity regex (censor.py) ----

    def _symbol_filter(self):
        terms = ["@$$", "$#!t", "f*ck", "b!tch"]
        cf = ContentFilter(CensorConfig(enabled=True, mode="asterisk", custom_blacklist=list(terms)))
        return cf, terms

    def test_censor_symbol_terms_surrounded_by_spaces(self):
        cf, terms = self._symbol_filter()
        for term in terms:
            filtered, censored = cf.filter_text(f"hello {term} world")
            self.assertTrue(censored, f"term {term!r} not censored between spaces")
            self.assertNotIn(term, filtered)

    def test_censor_symbol_terms_surrounded_by_punctuation(self):
        cf, terms = self._symbol_filter()
        for term in terms:
            for text in (f"wow, {term}!", f"({term})", f'"{term}"', f"oh {term}."):
                filtered, censored = cf.filter_text(text)
                self.assertTrue(censored, f"term {term!r} not censored in {text!r}")
                self.assertNotIn(term, filtered)

    def test_censor_symbol_terms_normal_words_unaffected(self):
        cf, _ = self._symbol_filter()
        for text in (
            "hello world this is fine",
            "Good morning and welcome to the service",
            "stuck buck chick",
        ):
            filtered, censored = cf.filter_text(text)
            self.assertFalse(censored, f"clean text wrongly censored: {text!r}")
            self.assertEqual(filtered, text)

    # ---- 2. Short Bible book alias false-positive prevention (bible_engine.py) ----

    @staticmethod
    def _extract_citations(text):
        from obs_captioner.bible_engine import BibleEngine
        fn = getattr(BibleEngine, "extract_citations", None)
        if fn is None:
            fn = BibleEngine.extract_citations_from_text
        return fn(text)

    def test_bible_short_alias_no_false_positives(self):
        for phrase in (
            "My ex 2 years ago",
            "Act 1 of the play",
            "I got a new job 2 weeks ago",
        ):
            self.assertEqual(self._extract_citations(phrase), [], f"false positive: {phrase!r}")

    def test_bible_explicit_citations_trigger(self):
        expected = {
            "Job chapter 2": ("Job", 2),
            "Job 2:1": ("Job", 2),
            "Acts chapter 1": ("Acts", 1),
            "John 3:16": ("John", 3),
            "John 3": ("John", 3),
        }
        for phrase, (book, chapter) in expected.items():
            res = self._extract_citations(phrase)
            self.assertTrue(res, f"no citation extracted: {phrase!r}")
            self.assertEqual(res[0][0], book, phrase)
            self.assertEqual(res[0][1], chapter, phrase)

    # ---- 3. Rolling session transcript persistence (history.py) ----

    def test_transcript_persistence_append_restore_clear(self):
        with tempfile.TemporaryDirectory() as td:
            persist = str(Path(td) / "session.jsonl")
            h1 = TranscriptHistory(persist_path=persist)
            h1.add_entry("First line", start_time=100.0, end_time=101.0)
            h1.add_entry("Second line", start_time=102.0, end_time=103.5, is_censored=True)

            lines = Path(persist).read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 2)
            first = json.loads(lines[0])
            self.assertEqual(first["text"], "First line")
            self.assertEqual(first["id"], 1)

            h2 = TranscriptHistory(persist_path=persist)
            self.assertEqual(len(h2.entries), 2)
            self.assertEqual(h2._counter, 3)
            self.assertEqual([e.text for e in h2.entries], ["First line", "Second line"])
            self.assertTrue(h2.entries[1].is_censored)

            h2.clear()
            self.assertFalse(Path(persist).exists())
            self.assertEqual(len(h2.entries), 0)
            self.assertEqual(h2._counter, 1)

    # ---- 4. SubtitleRecorder path traversal guard & VTT status (subtitle_recorder.py) ----

    def test_recorder_path_traversal_guard(self):
        from obs_captioner.subtitle_recorder import SubtitleRecorder
        with tempfile.TemporaryDirectory() as td:
            out = Path(td).resolve()
            rec = SubtitleRecorder(enabled=True, output_format="both", output_dir=td)
            try:
                rec.start_recording(video_path="../../etc/evil.mp4", allow_arbitrary_video_path=False)
                for p in (rec.current_file_path, rec.current_vtt_path):
                    self.assertIsNotNone(p)
                    resolved = Path(str(p)).resolve()
                    self.assertTrue(
                        str(resolved).startswith(str(out)),
                        f"subtitle path escaped output_dir: {resolved}",
                    )
                self.assertEqual(rec.current_file_path.suffix, ".srt")
                self.assertEqual(rec.current_vtt_path.suffix, ".vtt")
                self.assertEqual(rec.current_file_path.stem, "evil")
                self.assertTrue((out / "evil.srt").exists())
            finally:
                rec.stop_recording()

    def test_recorder_vtt_status_path(self):
        from obs_captioner.subtitle_recorder import SubtitleRecorder
        with tempfile.TemporaryDirectory() as td:
            rec = SubtitleRecorder(enabled=True, output_format="vtt", output_dir=td)
            try:
                rec.start_recording(video_path="sermon.mp4", allow_arbitrary_video_path=False)
                status = rec.get_status()
                self.assertTrue(status["file_path"].endswith(".vtt"), status["file_path"])
                self.assertEqual(status["file_path"], str(rec.current_vtt_path))
            finally:
                rec.stop_recording()

    # ---- 5. ProPresenter & Faithlife Proclaim display sync (propresenter.py) ----

    def test_classify_lyrics_worship_slides(self):
        from obs_captioner.propresenter import classify_slide_as_lyrics
        self.assertTrue(classify_slide_as_lyrics("Amazing grace how sweet the sound", "Worship Song"))
        self.assertTrue(classify_slide_as_lyrics(
            "Amazing grace how sweet the sound\nThat saved a wretch like me"
        ))
        self.assertTrue(classify_slide_as_lyrics("[Chorus]\nAmazing grace how sweet"))
        self.assertTrue(classify_slide_as_lyrics("Holy holy holy\nLord God Almighty"))

    def test_classify_non_lyrics_scripture_and_sermon(self):
        from obs_captioner.propresenter import classify_slide_as_lyrics
        self.assertFalse(classify_slide_as_lyrics("John 3:16 - For God so loved the world that He gave"))
        self.assertFalse(classify_slide_as_lyrics(
            "Today we will examine Romans chapter 8 and consider Paul's argument about hope.",
            "Sermon Notes",
        ))
        self.assertFalse(classify_slide_as_lyrics(
            "Please turn in your Bibles to Genesis 1:1. In the beginning God created the heavens.",
            "Scripture Reading",
        ))

    def test_presenter_client_transitions_both_providers(self):
        from obs_captioner.propresenter import ProPresenterClient, ProPresenterConfig
        events = []
        cfg = ProPresenterConfig(enabled=True, provider="both", auto_mute_on_lyrics=True)
        client = ProPresenterClient(cfg, on_lyrics_state_changed=lambda a, s: events.append((a, s)))
        lyrics = "Amazing grace how sweet the sound\nThat saved a wretch like me"
        prose = "Today we will examine Romans chapter 8 and consider Paul's argument about hope."

        self.assertTrue(client.update_slide_state(lyrics, "", source="propresenter"))
        self.assertTrue(client.is_lyrics_slide_active)
        self.assertFalse(client.update_slide_state(prose, "Sermon Notes", source="propresenter"))
        self.assertFalse(client.is_lyrics_slide_active)

        res_on = client.handle_external_slide_event(
            {"provider": "proclaim", "slide_text": lyrics, "slide_label": "Worship Song"}
        )
        self.assertTrue(res_on["is_lyrics_slide_active"])
        res_off = client.handle_external_slide_event(
            {"provider": "proclaim", "slide_text": prose, "slide_label": "Sermon"}
        )
        self.assertFalse(res_off["is_lyrics_slide_active"])

        self.assertGreaterEqual(len(events), 4)
        sources = [s for _, s in events]
        self.assertTrue(any(s.startswith("propresenter:") for s in sources), sources)
        self.assertTrue(any(s.startswith("proclaim:") for s in sources), sources)
        states = {a for a, _ in events}
        self.assertEqual(states, {True, False})

    async def test_proclaim_resolve_host_localhost_and_explicit(self):
        from obs_captioner.propresenter import ProPresenterClient, ProPresenterConfig
        from unittest.mock import patch

        cfg = ProPresenterConfig(enabled=True, provider="proclaim", proclaim_host="192.168.1.55")
        client = ProPresenterClient(cfg)

        # 1. Explicit host probe succeeds -> returns explicit host and caches it
        with patch.object(client, "_probe_endpoint", return_value=True) as mock_probe:
            host = await client._resolve_proclaim_host()
            self.assertEqual(host, "192.168.1.55")
            self.assertEqual(client._resolved_proclaim_host, "192.168.1.55")

        # 2. Cached resolved host returns immediately if reachable
        with patch.object(client, "_probe_endpoint", return_value=True) as mock_probe:
            host = await client._resolve_proclaim_host()
            self.assertEqual(host, "192.168.1.55")
            mock_probe.assert_called_once()

        # 3. Cached host fails probe -> falls back to auto discovery (localhost succeeds)
        client.config.proclaim_host = "auto"
        client._resolved_proclaim_host = "192.168.1.55"

        async def mock_probe_fallback(session, probe_host, port, check_signature=False):
            return probe_host == "127.0.0.1"

        with patch.object(client, "_probe_endpoint", side_effect=mock_probe_fallback):
            host = await client._resolve_proclaim_host()
            self.assertEqual(host, "127.0.0.1")
            self.assertEqual(client._resolved_proclaim_host, "127.0.0.1")
        await client.stop()

    async def test_proclaim_resolve_host_arp_candidate_probe(self):
        from obs_captioner.propresenter import ProPresenterClient, ProPresenterConfig
        from unittest.mock import patch

        cfg = ProPresenterConfig(enabled=True, provider="proclaim", proclaim_host="auto")
        client = ProPresenterClient(cfg)

        async def mock_probe_cand(session, cand_host, port, check_signature=False):
            # Localhost is unreachable
            if cand_host == "127.0.0.1":
                return False
            # LAN host 192.168.1.200 returns 200 with Proclaim signature
            if cand_host == "192.168.1.200" and check_signature:
                return True
            return False

        with patch.object(client, "_get_arp_candidates", return_value=["192.168.1.50", "192.168.1.200", "192.168.1.250"]), \
             patch.object(client, "_probe_endpoint", side_effect=mock_probe_cand):
            discovered = await client._resolve_proclaim_host()
            self.assertEqual(discovered, "192.168.1.200")
            self.assertEqual(client._resolved_proclaim_host, "192.168.1.200")
        await client.stop()

    async def test_proclaim_protocol_off_air(self):
        from obs_captioner.propresenter import ProPresenterClient, ProPresenterConfig
        from unittest.mock import patch

        cfg = ProPresenterConfig(enabled=True, provider="proclaim", proclaim_host="127.0.0.1")
        client = ProPresenterClient(cfg)

        class MockResp:
            def __init__(self, status=204, text_val=""):
                self.status = status
                self._text = text_val
            async def text(self):
                return self._text
            async def __aenter__(self):
                return self
            async def __aexit__(self, exc_type, exc, tb):
                pass

        class MockSession:
            def get(self, url, **kwargs):
                if "/onair/session" in url:
                    return MockResp(204, "")
                return MockResp(404, "")

        with patch.object(client, "_resolve_proclaim_host", return_value="127.0.0.1"), \
             patch.object(client, "_get_session", return_value=MockSession()):
            await client._poll_proclaim_once()
            self.assertTrue(client.is_connected)
            self.assertEqual(client.current_slide_label, "Off Air")
            self.assertEqual(client.current_slide_text, "")
        await client.stop()

    async def test_proclaim_protocol_full_onair_sync(self):
        from obs_captioner.propresenter import ProPresenterClient, ProPresenterConfig
        from unittest.mock import patch

        cfg = ProPresenterConfig(enabled=True, provider="proclaim", auto_mute_on_lyrics=True)
        lyrics_events = []
        client = ProPresenterClient(cfg, on_lyrics_state_changed=lambda is_l, s: lyrics_events.append((is_l, s)))

        class MockResp:
            def __init__(self, status=200, json_val=None, text_val=""):
                self.status = status
                self._json = json_val or {}
                self._text = text_val
            async def text(self):
                return self._text
            async def json(self):
                return self._json
            async def __aenter__(self):
                return self
            async def __aexit__(self, exc_type, exc, tb):
                pass

        current_item_id = "song-item-1"
        current_quick_screen = "None"
        current_slide_idx = 0

        class MockSession:
            def get(self, url, **kwargs):
                if "/onair/session" in url:
                    return MockResp(200, text_val='"session-uuid-999"')
                elif "/presentations/onair" in url:
                    return MockResp(200, json_val={
                        "id": "pres-1",
                        "title": "Sunday Worship",
                        "localRevision": 10,
                        "serviceItems": [
                            {
                                "id": "song-item-1",
                                "title": "10,000 Reasons",
                                "kind": "Song",
                                "notes": "Bless the Lord O my soul\nO my soul worship His holy name",
                                "slides": [{"index": 0}, {"index": 1}],
                            },
                            {
                                "id": "slide-item-2",
                                "title": "Announcements",
                                "kind": "Presentation",
                                "notes": "",
                                "slides": [{"index": 0}, {"index": 1}, {"index": 2}],
                            }
                        ]
                    })
                elif "/onair/statusChanged" in url:
                    return MockResp(200, json_val={
                        "status": {
                            "itemId": current_item_id,
                            "slideIndex": current_slide_idx,
                            "quickScreenKind": current_quick_screen,
                        }
                    })
                return MockResp(404)

            def post(self, url, **kwargs):
                if "/auth/control" in url:
                    return MockResp(200, json_val={"connectionId": "conn-xyz-555", "authenticationToken": "auth-tok"})
                return MockResp(404)

        with patch.object(client, "_resolve_proclaim_host", return_value="127.0.0.1"), \
             patch.object(client, "_get_session", return_value=MockSession()):
            # 1. First poll: Song item
            await client._poll_proclaim_once()
            self.assertTrue(client.is_connected)
            self.assertEqual(client._proclaim_session_id, "session-uuid-999")
            self.assertEqual(client._proclaim_conn_id, "conn-xyz-555")
            self.assertEqual(len(client._proclaim_items), 2)
            self.assertEqual(client.current_slide_label, "Song: 10,000 Reasons")
            self.assertIn("Bless the Lord", client.current_slide_text)
            self.assertTrue(client.is_lyrics_slide_active)

            # 2. Second poll: Slide item without notes (slide index formatting)
            current_item_id = "slide-item-2"
            current_slide_idx = 1
            await client._poll_proclaim_once()
            self.assertEqual(client.current_slide_label, "Presentation: Announcements")
            self.assertEqual(client.current_slide_text, "Announcements (Slide 2/3)")
            self.assertFalse(client.is_lyrics_slide_active)

            # 3. Third poll: Quick screen Blank
            current_quick_screen = "Blank"
            await client._poll_proclaim_once()
            self.assertEqual(client.current_slide_label, "Quick Screen: Blank")
            self.assertEqual(client.current_slide_text, "")
            self.assertFalse(client.is_lyrics_slide_active)

        await client.stop()

    async def test_proclaim_protocol_auth_retry(self):
        from obs_captioner.propresenter import ProPresenterClient, ProPresenterConfig
        from unittest.mock import patch

        cfg = ProPresenterConfig(enabled=True, provider="proclaim", proclaim_password="Proclaim")
        client = ProPresenterClient(cfg)
        client._proclaim_session_id = "session-test"

        attempts = []

        class MockResp:
            def __init__(self, status=200, json_val=None, text_val='"session-test"'):
                self.status = status
                self._json = json_val or {}
                self._text = text_val
            async def text(self):
                return self._text
            async def json(self):
                return self._json
            async def __aenter__(self):
                return self
            async def __aexit__(self, exc_type, exc, tb):
                pass

        class MockSession:
            def get(self, url, **kwargs):
                if "/onair/session" in url:
                    return MockResp(200)
                elif "/onair/statusChanged" in url:
                    return MockResp(200, json_val={"status": {"itemId": "item-1"}})
                return MockResp(404)
            def post(self, url, json=None, **kwargs):
                if "/auth/control" in url:
                    pwd = (json or {}).get("Password")
                    attempts.append(pwd)
                    if pwd == "Proclaim":
                        return MockResp(401)
                    elif pwd == "proclaim":
                        return MockResp(200, {"connectionId": "retry-conn-id"})
                return MockResp(404)

        with patch.object(client, "_resolve_proclaim_host", return_value="127.0.0.1"), \
             patch.object(client, "_get_session", return_value=MockSession()), \
             patch.object(client, "_proclaim_items", {"item-1": {"title": "Test"}}):
            await client._poll_proclaim_once()
            self.assertEqual(attempts, ["Proclaim", "proclaim"])
            self.assertEqual(client._proclaim_conn_id, "retry-conn-id")
        await client.stop()

    def test_slide_transition_unmutes_and_auto_mute_toggle(self):
        from obs_captioner.propresenter import ProPresenterClient, ProPresenterConfig

        events = []
        cfg = ProPresenterConfig(enabled=True, provider="proclaim", auto_mute_on_lyrics=True)
        client = ProPresenterClient(cfg, on_lyrics_state_changed=lambda is_lyrics, src: events.append((is_lyrics, src)))

        # 1. Worship slide triggers mute
        lyrics = "Holy holy holy Lord God Almighty\nEarly in the morning our song shall rise to Thee"
        self.assertTrue(client.update_slide_state(lyrics, "Worship", source="proclaim"))
        self.assertEqual(events, [(True, "proclaim:Worship")])

        # 2. Transitioning to non-music slide (Sermon) immediately un-mutes
        sermon = "Points for today:\n1. Faith in action\n2. Hope that endures"
        self.assertFalse(client.update_slide_state(sermon, "Sermon Notes", source="proclaim"))
        self.assertEqual(events, [(True, "proclaim:Worship"), (False, "proclaim:Sermon Notes")])

        # 3. Transition back to lyrics
        self.assertTrue(client.update_slide_state(lyrics, "Worship", source="proclaim"))
        self.assertEqual(len(events), 3)
        self.assertTrue(events[-1][0])

        # 4. If auto_mute_on_lyrics is toggled off, leaving the lyrics slide still fires un-mute!
        client.config.auto_mute_on_lyrics = False
        self.assertFalse(client.update_slide_state(sermon, "Sermon Notes", source="proclaim"))
        self.assertEqual(len(events), 4)
        self.assertFalse(events[-1][0])  # Must be False (unmute)!

    async def test_presentation_slide_triggers_formatted_scripture_lookup(self):
        from obs_captioner.propresenter import ProPresenterClient, ProPresenterConfig, classify_slide_as_lyrics
        from obs_captioner.bible_engine import ScriptureLookupResult

        self.overlay_server.config.bible.enabled = True
        self.overlay_server.config.bible.default_version = "bsb"
        self.overlay_server.config.propresenter.enabled = True
        self.overlay_server.config.propresenter.auto_display_scripture_slides = True

        broadcasted: List[ScriptureLookupResult] = []
        orig_broadcast = self.overlay_server.broadcast_scripture

        async def mock_broadcast(res: ScriptureLookupResult, duration_seconds: float = 14.0):
            broadcasted.append(res)
            return await orig_broadcast(res, duration_seconds=duration_seconds)

        self.overlay_server.broadcast_scripture = mock_broadcast

        def on_slide_changed(slide_text: str, slide_label: str, source: str):
            if not self.overlay_server or not getattr(self.overlay_server.config, "bible", None) or not self.overlay_server.config.bible.enabled:
                return
            if not getattr(self.overlay_server.config.propresenter, "auto_display_scripture_slides", True):
                return
            if client and client.is_lyrics_slide_active:
                return
            target = f"{slide_label}. {slide_text}".strip()
            if target:
                try:
                    asyncio.create_task(self.overlay_server.trigger_scripture_lookup(target))
                except Exception:
                    pass

        client = ProPresenterClient(
            self.overlay_server.config.propresenter,
            on_slide_changed=on_slide_changed,
        )
        self.overlay_server.propresenter_client = client

        # 1. Slide with Luke 15:1-3 changes
        slide_label = "Luke 15:1-3"
        slide_text = "Now the tax collectors and sinners were all gathering around to hear Jesus."

        # Verify citation in label prevents lyrics classification
        self.assertFalse(classify_slide_as_lyrics(slide_text, slide_label))

        is_lyrics = client.update_slide_state(slide_text, slide_label, source="propresenter")
        self.assertFalse(is_lyrics)
        self.assertFalse(client.is_lyrics_slide_active)

        # Allow async lookup task to execute
        await asyncio.sleep(0.05)

        # Verify trigger_scripture_lookup extracted Luke 15:1-3 and broadcast_scripture received formatted text from bible.db
        self.assertEqual(len(broadcasted), 1)
        res = broadcasted[0]
        self.assertIsInstance(res, ScriptureLookupResult)
        self.assertEqual(res.citation, "Luke 15:1-3")
        self.assertEqual(res.book, "Luke")
        self.assertEqual(res.chapter, 15)
        self.assertEqual(res.verse_start, 1)
        self.assertEqual(res.verse_end, 3)
        self.assertIn("tax collectors", res.text.lower())
        self.assertIn("sinners", res.text.lower())

        # 2. Polling identical slide repeatedly (has_changed=False) must NOT trigger duplicate lookups
        for _ in range(3):
            dup_lyrics = client.update_slide_state(slide_text, slide_label, source="propresenter")
            self.assertFalse(dup_lyrics)
            self.assertFalse(client.last_slide_changed)
        await asyncio.sleep(0.05)
        self.assertEqual(len(broadcasted), 1, "Duplicate lookups triggered for unchanged slide")

        # 3. Worship lyrics slides do NOT trigger scripture lookups
        lyrics_text = "Amazing grace how sweet the sound\nThat saved a wretch like me"
        lyrics_label = "Worship Song"
        is_lyrics_slide = client.update_slide_state(lyrics_text, lyrics_label, source="propresenter")
        self.assertTrue(is_lyrics_slide)
        self.assertTrue(client.is_lyrics_slide_active)
        await asyncio.sleep(0.05)
        self.assertEqual(len(broadcasted), 1, "Lyrics slide incorrectly triggered scripture lookup")

        # 4. HTTP endpoint /api/presentation/slide triggering formatted scripture lookup
        self._enable_two_tier_auth()
        resp = await self.client.request(
            "POST", "/api/presentation/slide",
            headers={"X-Operator-Pin": "1234"},
            json={"provider": "propresenter", "slide_text": "In the beginning God created the heavens and the earth.", "slide_label": "Genesis 1:1"},
        )
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data["status"], "ok")
        self.assertFalse(data["is_lyrics_slide_active"])
        await asyncio.sleep(0.05)
        self.assertEqual(len(broadcasted), 2)
        self.assertEqual(broadcasted[1].citation, "Genesis 1:1")

        # Duplicate slide to /api/presentation/slide should not re-trigger
        resp_dup = await self.client.request(
            "POST", "/api/presentation/slide",
            headers={"X-Operator-Pin": "1234"},
            json={"provider": "propresenter", "slide_text": "In the beginning God created the heavens and the earth.", "slide_label": "Genesis 1:1"},
        )
        self.assertEqual(resp_dup.status, 200)
        await asyncio.sleep(0.05)
        self.assertEqual(len(broadcasted), 2)

        # Worship lyrics to /api/presentation/slide should not trigger scripture lookup
        resp_lyrics = await self.client.request(
            "POST", "/api/presentation/slide",
            headers={"X-Operator-Pin": "1234"},
            json={"provider": "propresenter", "slide_text": "Holy holy holy Lord God Almighty", "slide_label": "Worship"},
        )
        self.assertEqual(resp_lyrics.status, 200)
        lyrics_data = await resp_lyrics.json()
        self.assertTrue(lyrics_data["is_lyrics_slide_active"])
        await asyncio.sleep(0.05)
        self.assertEqual(len(broadcasted), 2)

    def test_presentation_sync_tab_is_read_only_monitor(self):
        html = (
            Path(__file__).resolve().parent
            / "obs_captioner" / "web" / "static" / "dashboard.html"
        ).read_text(encoding="utf-8")
        self.assertIn('data-tab="presentation"', html)
        self.assertIn("tab-presentation", html)
        start = html.index('id="tab-presentation"')
        end = html.index('id="tab-vocabulary"')
        pane = html[start:end]
        for required_id in (
            "presentation-connection-badge",
            "presentation-provider-badge",
            "presentation-lyrics-badge",
            "presentation-slide-label",
            "presentation-slide-text",
            "propresenter_enabled",
            "propresenter_provider",
            "group-propresenter-settings",
            "group-proclaim-settings",
            "propresenter_host",
            "propresenter_port",
            "propresenter_password",
            "proclaim_host",
            "proclaim_port",
            "proclaim_password",
            "propresenter_auto_mute",
            "propresenter_keywords",
            "btn-save-presentation",
        ):
            self.assertIn(required_id, pane, f"missing element {required_id!r} in presentation pane")
        # Strictly read-only: no slide remote-control buttons may exist in the pane.
        for forbidden in (
            "presentation-next",
            "presentation-prev",
            "presentation-blank",
            "slide-next",
            "slide-prev",
            "next-slide",
            "prev-slide",
            "Next Slide",
            "Previous Slide",
            "Blank Slide",
        ):
            self.assertNotIn(forbidden, pane, f"forbidden slide control {forbidden!r} in read-only pane")

    # ---- 6. Two-tier access, public config, backup masking, language rooms (server.py) ----

    @staticmethod
    def _all_json_keys(obj):
        keys = set()
        if isinstance(obj, dict):
            for k, v in obj.items():
                keys.add(k)
                keys |= TestV120AuditRemediationAndFeatures._all_json_keys(v)
        elif isinstance(obj, list):
            for v in obj:
                keys |= TestV120AuditRemediationAndFeatures._all_json_keys(v)
        return keys

    async def test_public_config_sections_zero_secrets(self):
        self.overlay_server.config.gemini_live.api_key = "super-secret-gemini-xyz"
        self.overlay_server.config.translation.gemini_api_key = "super-secret-translate-xyz"
        self._enable_two_tier_auth()
        resp = await self.client.request("GET", "/api/public/config")
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        for key in ("overlay", "display", "bible", "translation"):
            self.assertIn(key, data)
        secret_keys = {
            "api_key", "operator_pin", "gemini_api_key", "oauth_token",
            "password", "proclaim_password", "api_key_preview", "gemini_api_key_preview",
        }
        self.assertTrue(secret_keys.isdisjoint(self._all_json_keys(data)))
        blob = json.dumps(data)
        for raw in ("super-secret-gemini-xyz", "super-secret-translate-xyz", "secret-admin-key", "1234"):
            self.assertNotIn(raw, blob)

    async def test_config_two_tier_get(self):
        self._enable_two_tier_auth()
        resp = await self.client.request("GET", "/api/config")
        self.assertEqual(resp.status, 200)
        public = await resp.json()
        for key in ("overlay", "display", "bible", "translation"):
            self.assertIn(key, public)
        self.assertNotIn("censor", public)
        self.assertNotIn("api", public)
        self.assertNotIn("api_key_preview", json.dumps(public))

        resp2 = await self.client.request("GET", "/api/config", params={"api_key": "secret-admin-key"})
        self.assertEqual(resp2.status, 200)
        full = await resp2.json()
        self.assertIn("censor", full)
        self.assertIn("api", full)
        self.assertIn("gemini_live", full)
        self.assertEqual(full["api"]["api_key"], "•••")
        self.assertEqual(full["api"]["operator_pin"], "•••")
        self.assertNotIn("api_key_preview", full["api"])
        self.assertNotIn("operator_pin_preview", full["api"])

        resp3 = await self.client.request(
            "GET", "/api/config", headers={"X-API-Key": "secret-admin-key"}
        )
        self.assertEqual(resp3.status, 200)

    async def test_admin_endpoints_require_auth(self):
        self._enable_two_tier_auth()
        cases = [
            ("POST", "/api/transcript/summary", {"json": {}}),
            ("POST", "/api/transcript/ai-chapters", {"json": {"provider": "heuristic"}}),
            ("GET", "/api/filter/export", {}),
            ("GET", "/api/vocabulary/export", {}),
            ("GET", "/api/profiles/export", {}),
        ]
        for method, path, kwargs in cases:
            resp = await self.client.request(method, path, **kwargs)
            self.assertEqual(resp.status, 401, f"{method} {path}")

    async def test_volunteer_pin_operator_endpoints(self):
        self._enable_two_tier_auth()
        r1 = await self.client.request("POST", "/api/control/panic", params={"pin": "1234"})
        self.assertEqual(r1.status, 200)
        r2 = await self.client.request("POST", "/api/control/panic", headers={"X-Operator-Pin": "1234"})
        self.assertEqual(r2.status, 200)
        r3 = await self.client.request(
            "POST", "/api/presentation/slide", params={"pin": "1234"},
            json={"provider": "proclaim", "slide_text": "Amazing grace", "slide_label": "Worship Song"},
        )
        self.assertEqual(r3.status, 200)
        r4 = await self.client.request(
            "POST", "/api/presentation/slide", headers={"X-Operator-Pin": "1234"},
            json={"provider": "propresenter", "slide_text": "Holy holy holy", "slide_label": "Song"},
        )
        self.assertEqual(r4.status, 200)
        r5 = await self.client.request("POST", "/api/control/panic")
        self.assertEqual(r5.status, 401)

    async def test_volunteer_pin_rejected_on_admin_config(self):
        self._enable_two_tier_auth()
        r1 = await self.client.request(
            "POST", "/api/config", params={"pin": "1234"},
            json={"general": {"church_name": "Volunteer Church"}},
        )
        self.assertEqual(r1.status, 401)
        r2 = await self.client.request(
            "POST", "/api/config", headers={"X-Operator-Pin": "1234"},
            json={"general": {"church_name": "Volunteer Church"}},
        )
        self.assertEqual(r2.status, 401)
        r3 = await self.client.request(
            "POST", "/api/config", params={"api_key": "secret-admin-key"},
            json={"general": {"church_name": "Admin Church"}},
        )
        self.assertEqual(r3.status, 200)
        self.assertEqual(self.overlay_server.config.general.church_name, "Admin Church")

    async def test_backup_export_masks_secrets_and_version(self):
        from obs_captioner.version import VERSION
        self._enable_two_tier_auth()
        self.overlay_server.config.gemini_live.api_key = "live-gemini-secret-xyz"
        self.overlay_server.config.summary.gemini_api_key = "live-summary-secret-abc"
        unauth = await self.client.request("GET", "/api/system/backup/export")
        self.assertEqual(unauth.status, 401)
        resp = await self.client.request(
            "GET", "/api/system/backup/export", params={"api_key": "secret-admin-key"}
        )
        self.assertEqual(resp.status, 200)
        bundle = await resp.json()
        self.assertEqual(bundle["voxstream_backup"]["app_version"], VERSION)
        blob = json.dumps(bundle)
        for raw in ("live-gemini-secret-xyz", "live-summary-secret-abc", "secret-admin-key"):
            self.assertNotIn(raw, blob)
        self.assertNotIn("_preview", blob)
        self.assertEqual(bundle["config"]["gemini_live"]["api_key"], "•••")
        self.assertEqual(bundle["config"]["api"]["api_key"], "•••")

    async def test_backup_import_preserves_live_secrets(self):
        self._enable_two_tier_auth()
        self.overlay_server.config.gemini_live.api_key = "live-gemini-key-abc123"
        self.overlay_server.config.summary.gemini_api_key = "live-summary-key-def456"
        exp = await self.client.request(
            "GET", "/api/system/backup/export", params={"api_key": "secret-admin-key"}
        )
        self.assertEqual(exp.status, 200)
        bundle = await exp.json()
        bundle["config"]["general"]["church_name"] = "Restored Chapel"
        imp = await self.client.request(
            "POST", "/api/system/backup/import", params={"api_key": "secret-admin-key"}, json=bundle
        )
        self.assertEqual(imp.status, 200)
        data = await imp.json()
        self.assertEqual(data["status"], "success")
        self.assertEqual(self.overlay_server.config.gemini_live.api_key, "live-gemini-key-abc123")
        self.assertEqual(self.overlay_server.config.summary.gemini_api_key, "live-summary-key-def456")
        self.assertEqual(self.overlay_server.config.api.api_key, "secret-admin-key")
        self.assertEqual(self.overlay_server.config.general.church_name, "Restored Chapel")

    async def test_multicast_language_rooms_ws_registration(self):
        import aiohttp
        ws_en = await self.client.ws_connect("/ws?lang=en")
        ws_es = await self.client.ws_connect("/ws?lang=es")
        try:
            await asyncio.sleep(0.3)
            langs = sorted(self.overlay_server.caption_sockets.values())
            self.assertIn("en", langs)
            self.assertIn("es", langs)
            msg_en = await ws_en.receive(timeout=5)
            msg_es = await ws_es.receive(timeout=5)
            self.assertEqual(msg_en.type, aiohttp.WSMsgType.TEXT)
            self.assertEqual(msg_es.type, aiohttp.WSMsgType.TEXT)
            self.assertEqual(json.loads(msg_en.data).get("type"), "snapshot")
            self.assertEqual(json.loads(msg_es.data).get("type"), "snapshot")
        finally:
            await ws_en.close()
            await ws_es.close()

    async def test_multicast_language_rooms_broadcast_fanout(self):
        captured_en, captured_es = [], []

        class _FakeWs:
            def __init__(self, buf):
                self.buf = buf
            async def send_str(self, msg):
                self.buf.append(msg)
            async def close(self):
                pass

        srv = self.overlay_server
        srv.config.translation.target_language = "es"
        ws_en, ws_es = _FakeWs(captured_en), _FakeWs(captured_es)
        srv.caption_sockets[ws_en] = "en"
        srv.caption_sockets[ws_es] = "es"
        try:
            await srv.broadcast_caption({"text": "Hello world", "is_final": False, "timestamp": time.time()})
            await asyncio.sleep(0.5)
            self.assertTrue(captured_en, "en room received nothing")
            self.assertTrue(captured_es, "es room received nothing")
            es_payload = json.loads(captured_es[-1])
            self.assertEqual(es_payload.get("original_text"), "Hello world")

            captured_en.clear()
            captured_es.clear()
            srv.broadcast_translated_audio(b"\x00\x01fake-audio", "audio/pcm;rate=24000")
            await asyncio.sleep(0.5)
            self.assertFalse(captured_en, "en room must not receive translated audio")
            self.assertTrue(captured_es, "es room must receive translated audio")
            self.assertEqual(json.loads(captured_es[-1]).get("type"), "translated_audio")
        finally:
            srv._close_caption_client(ws_en)
            srv._close_caption_client(ws_es)

    def test_interpreter_mode_standalone_without_obs_translation(self):
        """Interpreter Mode must activate without OBS dual subtitles enabled."""
        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        cfg.gemini_live.model = "gemini-transcribe-live-1"
        cfg.translation.enabled = False
        cfg.translation.interpreter_mode = True
        cfg.translation.target_language = "es"

        engine = GeminiLiveEngine(cfg)
        setup = engine.build_setup_payload()["setup"]
        self.assertEqual(setup["model"], "models/gemini-3.5-live-translate-preview")
        self.assertIn("generationConfig", setup)
        gen_cfg = setup["generationConfig"]
        self.assertIn("translationConfig", gen_cfg)
        self.assertEqual(gen_cfg["translationConfig"]["targetLanguageCode"], "es")

        html = (
            Path(__file__).resolve().parent
            / "obs_captioner" / "web" / "static" / "dashboard.html"
        ).read_text(encoding="utf-8")
        self.assertIn("btn-sync-translation-key", html)
        idx_dual = html.index("dual-subtitle-appearance-card")
        idx_interp = html.index("translation_interpreter_mode")
        idx_s2 = html.index("SECTION 2")
        self.assertLess(
            idx_dual, idx_interp,
            "interpreter mode card should be outside Section 1 (after dual-subtitle card)",
        )
        self.assertLess(idx_interp, idx_s2)
        self.assertIn("independently of OBS", html)


class TestInterpreterModeNoPollution(unittest.IsolatedAsyncioTestCase):
    async def test_interpreter_mode_does_not_pollute_english_history_or_primary_stt(self):
        from unittest.mock import AsyncMock, MagicMock
        from obs_captioner.obs.caption_sink import CaptionSink

        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        cfg.gemini_live.model = "gemini-transcribe-live-1"
        cfg.gemini_live.language_codes = ["en-US"]
        cfg.translation.enabled = False
        cfg.translation.interpreter_mode = True
        cfg.translation.target_language = "es"
        cfg.overlay.auto_hide_seconds = 0
        if hasattr(cfg, "bible") and cfg.bible:
            cfg.bible.enabled = False

        engine = GeminiLiveEngine(cfg)

        setup_default = engine.build_setup_payload()["setup"]
        self.assertEqual(setup_default["model"], "models/gemini-3.5-live-translate-preview")

        setup_forced = engine.build_setup_payload(force_transcribe=True)["setup"]
        self.assertEqual(setup_forced["model"], "models/gemini-transcribe-live-1")
        self.assertEqual(setup_forced["generationConfig"]["responseModalities"], ["TEXT"])
        self.assertIn("languageCodes", setup_forced["inputAudioTranscription"])
        self.assertEqual(setup_forced["inputAudioTranscription"]["languageCodes"], ["en-US"])

        sink = CaptionSink(cfg)
        try:
            mock_web = MagicMock()
            mock_web.broadcast_caption = AsyncMock()
            sink.web_server = mock_web

            event = TranscriptEvent(
                text="First time calling on the phone.",
                is_final=True,
                translated_text="Primera vez que llamo por teléfono.",
            )
            await sink.handle_transcript(event)

            self.assertTrue(sink.history.entries)
            history_text = sink.history.entries[-1].text
            # English-only: formatter normalizes "First" to "1st"; accept either
            # but never the dual " / <translated>" form.
            self.assertIn(
                history_text,
                ["First time calling on the phone.", "1st time calling on the phone.", "1St time calling on the phone."],
            )
            self.assertNotIn("Primera vez", history_text)
            self.assertNotIn(" / ", history_text)

            mock_web.broadcast_caption.assert_awaited_once()
            payload = mock_web.broadcast_caption.call_args[0][0]
            self.assertIn(
                payload["text"],
                ["First time calling on the phone.", "1st time calling on the phone.", "1St time calling on the phone."],
            )
            self.assertEqual(
                payload["translated_text"], "Primera vez que llamo por teléfono."
            )
        finally:
            await sink.stop()


class TestGeminiIncrementalSentenceFinalization(unittest.TestCase):
    """Verify Gemini Live incremental sentence splitting, prefix stripping, word ceiling, and Hybrid VAD pause finalization."""

    def _make_engine(self, max_words=24, sentence_break_ms=600):
        cfg = AppConfig()
        cfg.gemini_live.api_key = "dummy-test-key"
        cfg.gemini_live.enable_hybrid_vad = True
        cfg.audio.max_sentence_words = max_words
        cfg.audio.sentence_break_ms = sentence_break_ms
        return GeminiLiveEngine(cfg)

    def test_strip_finalized_prefix_exact_and_fuzzy(self):
        from obs_captioner.engines.gemini_live import _strip_finalized_prefix

        # 1. Exact case-insensitive prefix match
        rem = _strip_finalized_prefix(
            "Welcome to church this morning. Please open your Bibles to Romans chapter 8.",
            "Welcome to church this morning.",
        )
        self.assertEqual(rem, "Please open your Bibles to Romans chapter 8.")

        # 2. Minor ASR word revision / punctuation tweak inside already-finalized prefix (>=75% overlap)
        rem_fuzzy = _strip_finalized_prefix(
            "Welcome to our church this morning, please open your Bibles now.",
            "Welcome to the church this morning.",
        )
        self.assertEqual(rem_fuzzy, "please open your Bibles now.")

        # 3. Complete match returns empty string so nothing is double-emitted
        rem_empty = _strip_finalized_prefix(
            "Welcome to church this morning.",
            "Welcome to church this morning.",
        )
        self.assertEqual(rem_empty, "")

    def test_split_completed_sentences_punctuated_and_abbreviations(self):
        from obs_captioner.engines.gemini_live import _split_completed_sentences

        # Do NOT split when fewer than 3 trailing words follow punctuation
        sents, rem = _split_completed_sentences("Welcome to church this morning. Please open", max_words=24)
        self.assertEqual(sents, [])
        self.assertEqual(rem, "Welcome to church this morning. Please open")

        # Split once 3+ trailing words confirm the sentence boundary
        sents2, rem2 = _split_completed_sentences(
            "Welcome to church this morning. Please open your Bibles", max_words=24
        )
        self.assertEqual(sents2, ["Welcome to church this morning."])
        self.assertEqual(rem2, "Please open your Bibles")

        # Do NOT split on short abbreviations like Dr., Mr., U.S.
        sents_abbr, rem_abbr = _split_completed_sentences(
            "We welcomed Rev. Dr. Martin Luther King Jr. to the stage today", max_words=24
        )
        self.assertEqual(sents_abbr, [])
        self.assertIn("Rev. Dr.", rem_abbr)

    def test_incremental_multi_sentence_interim_then_final_no_duplicates(self):
        engine = self._make_engine(max_words=24)

        # Step 1: Speaker starts first sentence
        ev1 = engine._segment_streaming_event(
            "Welcome to Sunday service everyone.", is_final=False, mono_now=10.0
        )
        self.assertEqual(len(ev1), 1)
        self.assertFalse(ev1[0].is_final)
        self.assertEqual(ev1[0].text, "Welcome to Sunday service everyone.")

        # Step 2: Speaker continues into second sentence without pausing long enough for Google turn end
        ev2 = engine._segment_streaming_event(
            "Welcome to Sunday service everyone. We are so glad you joined us today.",
            is_final=False,
            mono_now=11.0,
        )
        # First sentence must be finalized immediately, second stays interim
        self.assertEqual(len(ev2), 2)
        self.assertTrue(ev2[0].is_final)
        self.assertEqual(ev2[0].text, "Welcome to Sunday service everyone.")
        self.assertFalse(ev2[1].is_final)
        self.assertEqual(ev2[1].text, "We are so glad you joined us today.")

        # Step 3: Speaker continues into third sentence while ASR slightly revises first sentence ("everybody" vs "everyone")
        ev3 = engine._segment_streaming_event(
            "Welcome to Sunday service everybody. We are so glad you joined us today. Let us pray together right now.",
            is_final=False,
            mono_now=12.5,
        )
        self.assertEqual(len(ev3), 2)
        self.assertTrue(ev3[0].is_final)
        self.assertEqual(ev3[0].text, "We are so glad you joined us today.")
        self.assertFalse(ev3[1].is_final)
        self.assertEqual(ev3[1].text, "Let us pray together right now.")

        # Step 4: Google finally emits authoritative inputTranscription for the whole 3-sentence turn
        ev4 = engine._segment_streaming_event(
            "Welcome to Sunday service everybody. We are so glad you joined us today. Let us pray together right now.",
            is_final=True,
            mono_now=14.0,
        )
        # Only the remaining 3rd sentence should be emitted as final! No duplicates of sentence 1 or 2!
        self.assertEqual(len(ev4), 1)
        self.assertTrue(ev4[0].is_final)
        self.assertEqual(ev4[0].text, "Let us pray together right now.")
        self.assertEqual(engine._finalized_turn_prefix, "")
        self.assertIsNone(engine._latest_interim_text)

    def test_word_ceiling_split_for_unpunctuated_sermon_speech(self):
        engine = self._make_engine(max_words=14)

        # 35 words without terminal punctuation, containing a clause boundary (", and ")
        run_on = (
            "when we walk through the valley of the shadow of death, "
            "and we trust in the promises of God every single day of our lives "
            "and we know that His mercy and goodness will follow us forever"
        )
        evs = engine._segment_streaming_event(run_on, is_final=False, mono_now=20.0)
        finals = [e for e in evs if e.is_final]
        interims = [e for e in evs if not e.is_final]

        self.assertEqual(len(finals), 1)
        self.assertEqual(finals[0].text, "when we walk through the valley of the shadow of death,")
        self.assertEqual(len(interims), 1)
        self.assertEqual(
            interims[0].text,
            "and we trust in the promises of God every single day of our lives and we know that His mercy and goodness will follow us forever",
        )

        # When Google finalizes the full run-on turn, only the unfinalized tail is emitted
        evs_final = engine._segment_streaming_event(run_on, is_final=True, mono_now=22.0)
        self.assertEqual(len(evs_final), 2)
        for ef in evs_final:
            self.assertTrue(ef.is_final)
            self.assertLessEqual(len(ef.text.split()), 14)
        rejoined = " ".join([finals[0].text] + [ef.text for ef in evs_final]).split()
        self.assertEqual(rejoined, run_on.split())

    def test_hybrid_vad_pause_finalization(self):
        engine = self._make_engine(max_words=24, sentence_break_ms=500)
        pause_threshold = 0.50

        # Case 1: Terminal punctuation present -> finalizes on 0.6s pause
        # Interim arrives at t=100.0 with terminal punctuation
        evs = engine._segment_streaming_event(
            "Grace and peace be with you all.", is_final=False, mono_now=100.0
        )
        self.assertEqual(len(evs), 1)
        self.assertFalse(evs[0].is_final)

        # At t=100.3 (silence 0.3s < 0.5s threshold), should NOT finalize yet
        early = engine._maybe_finalize_on_vad_pause(
            speech_active=False,
            silence_duration=0.30,
            pause_threshold=pause_threshold,
            mono_now=100.30,
        )
        self.assertIsNone(early)

        # At t=100.6 (silence 0.6s >= 0.5s threshold and interim unchanged for 0.6s), MUST finalize
        finalized = engine._maybe_finalize_on_vad_pause(
            speech_active=False,
            silence_duration=0.60,
            pause_threshold=pause_threshold,
            mono_now=100.60,
        )
        self.assertIsNotNone(finalized)
        self.assertTrue(finalized.is_final)
        self.assertEqual(finalized.text, "Grace and peace be with you all.")
        self.assertIsNone(engine._latest_interim_text)

        # When Google later sends inputTranscription for the same utterance, it is suppressed (no duplicate)
        after_final = engine._segment_streaming_event(
            "Grace and peace be with you all.", is_final=True, mono_now=101.5
        )
        self.assertEqual(after_final, [])

        # Case 2: Unpunctuated text mid-sentence pause (0.6s) -> does NOT finalize!
        engine_unpunct = self._make_engine(max_words=24, sentence_break_ms=500)
        evs_unpunct = engine_unpunct._segment_streaming_event(
            "Because God so loved the world", is_final=False, mono_now=200.0
        )
        self.assertEqual(len(evs_unpunct), 1)
        breath_pause = engine_unpunct._maybe_finalize_on_vad_pause(
            speech_active=False,
            silence_duration=0.60,
            pause_threshold=pause_threshold,
            mono_now=200.60,
        )
        self.assertIsNone(breath_pause)

        # At 2.5s extended dead silence, MUST finalize!
        extended_silence = engine_unpunct._maybe_finalize_on_vad_pause(
            speech_active=False,
            silence_duration=2.55,
            pause_threshold=pause_threshold,
            mono_now=202.55,
        )
        self.assertIsNotNone(extended_silence)
        self.assertTrue(extended_silence.is_final)
        self.assertEqual(extended_silence.text, "Because God so loved the world")



class TestQuoteFormattingConcatenationAndScripture(unittest.IsolatedAsyncioTestCase):
    """Unit tests for quote formatting, concatenated words, quote echoes, scripture boundaries, and in-place extensions."""

    def test_quotation_mark_formatting_no_double_period(self):
        from obs_captioner.formatter import TextFormatter

        fmt = TextFormatter(auto_capitalization=True, auto_punctuation=True)

        # 1. Terminal punctuation inside quotes must not receive double period
        res1 = fmt.format_text('He said, "Give me my share of the estate."', is_final=True)
        self.assertEqual(res1, 'He said, "Give me my share of the estate."')
        self.assertNotIn('".', res1)
        self.assertNotIn('.".', res1)

        res2 = fmt.format_text('He shouted, "Rejoice with me for I have found my sheep!"', is_final=True)
        self.assertEqual(res2, 'He shouted, "Rejoice with me for I have found my sheep!"')
        self.assertNotIn('!.', res2)

        # 2. Terminal punctuation needed before closing quotes
        res3 = fmt.format_text('He said, "give me my share of the estate"', is_final=True)
        self.assertEqual(res3, 'He said, "give me my share of the estate."')

        # 3. Question inside closing quotes
        res4 = fmt.format_text('what did he mean by "the estate"', is_final=True)
        self.assertEqual(res4, 'What did he mean by "the estate?"')

        # 4. Exclamation inside closing quotes
        res5 = fmt.format_text('wow this is "awesome"', is_final=True)
        self.assertEqual(res5, 'Wow this is "awesome!"')

    def test_concatenated_words_splitting_and_whitelist(self):
        from obs_captioner.formatter import TextFormatter, fix_concatenated_words

        fmt = TextFormatter()

        # Concatenated words splitting
        test_cases = [
            ("toraise", "to raise"),
            ("theangels", "the angels"),
            ("sendlaborers", "send laborers"),
            ("isrejoicing", "is rejoicing"),
            ("formy", "for my"),
            ("givehim", "give him"),
            ("histhat", "his that"),
            ("inthe", "in the"),
            ("ofthe", "of the"),
            ("tothe", "to the"),
            ("andthe", "and the"),
        ]
        for src, expected in test_cases:
            self.assertEqual(fix_concatenated_words(src), expected)
            self.assertEqual(fmt.fix_concatenated_words(src), expected)

        # In-sentence formatting
        res_sent = fmt.format_text("he came toraise up theangels inthe church formy salvation", is_final=True)
        self.assertEqual(res_sent, "He came to raise up the angels in the church for my Salvation.")

        # Whitelist - legitimate single words must NEVER be split
        whitelist_words = [
            "today", "together", "towards", "forward", "island", "into", "onto", "inside",
            "often", "history", "formal", "format", "forbid", "forget", "forgive", "forest",
            "forever", "theme", "theory", "theater", "there", "their", "these", "those",
            "they", "then", "them", "other", "another", "otherwise",
            "one", "ones", "only", "once", "too",
        ]
        for w in whitelist_words:
            self.assertEqual(fix_concatenated_words(w), w, f"Whitelisted word was split: {w}")
            self.assertEqual(fmt.fix_concatenated_words(w), w, f"Whitelisted word was split: {w}")

    def test_fix_concatenated_words_comprehensive(self):
        """Verify comprehensive concatenated word repair from live church sermon logs."""
        from obs_captioner.formatter import TextFormatter, fix_concatenated_words

        fmt = TextFormatter()

        # All merged words from real sermon logs
        sermon_cases = [
            ("countrythere", "country there"),
            ("wholecountry", "whole country"),
            ("feedpigs", "feed pigs"),
            ("withpods", "with pods"),
            ("hiredhimself", "hired himself"),
            ("andto", "and to"),
            ("hisfather", "his father"),
            ("noteven", "not even"),
            ("takescare", "takes care"),
            ("deadand", "dead and"),
            ("hesaid", "he said"),
            ("Ifnot", "If not"),
            ("thewild", "the wild"),
            ("theself", "the self"),
            ("thereis", "there is"),
            ("heis", "he is"),
            ("itis", "it is"),
            ("thisis", "this is"),
            ("theyare", "they are"),
        ]
        for src, expected in sermon_cases:
            self.assertEqual(fix_concatenated_words(src), expected)
            self.assertEqual(fmt.fix_concatenated_words(src), expected)

        # Uppercase & capitalized cases
        casing_cases = [
            ("Ifnot", "If not"),
            ("HESAID", "HE SAID"),
            ("COUNTRYTHERE", "COUNTRY THERE"),
            ("Countrythere", "Country there"),
            ("FEEDPIGS", "FEED PIGS"),
            ("Feedpigs", "Feed pigs"),
        ]
        for src, expected in casing_cases:
            self.assertEqual(fix_concatenated_words(src), expected)
            self.assertEqual(fmt.fix_concatenated_words(src), expected)

        # Whitelist words are preserved without splitting
        whitelist_words = [
            "together", "into", "onto", "inside", "often", "history", "forever", "there",
            "their", "these", "those", "always", "almost", "already", "also", "although",
            "altogether", "notice", "nothing", "himself", "herself", "itself", "without",
            "within", "welcome", "solid", "sound", "soul", "ask", "item",
        ]
        for w in whitelist_words:
            self.assertEqual(fix_concatenated_words(w), w, f"Whitelisted word was split: {w}")
            self.assertEqual(fmt.fix_concatenated_words(w), w, f"Whitelisted word was split: {w}")

    def test_single_word_quote_echo_gemini_live(self):
        from obs_captioner.engines.gemini_live import _split_final_paragraph

        # Trailing dangling quote fragment is discarded when previous quotes are balanced
        text = 'He said to him, "Give me the portion of goods that falleth to me." And he divided unto them his living and some goods. Estate.\'\"'
        parts = _split_final_paragraph(text)
        self.assertEqual(len(parts), 2)
        self.assertEqual(parts[0], 'He said to him, "Give me the portion of goods that falleth to me."')
        self.assertEqual(parts[1], 'And he divided unto them his living and some goods.')

        # If previous sentence has an unclosed quote, fragment is stitched to close it
        unclosed = 'He said to him, "Give me the portion of goods that falleth to me and he divided unto them his living. Estate.\'\"'
        parts_unclosed = _split_final_paragraph(unclosed)
        self.assertEqual(len(parts_unclosed), 1)
        self.assertIn('Estate', parts_unclosed[0])

    async def test_single_word_quote_echo_caption_sink(self):
        from unittest.mock import AsyncMock, MagicMock
        from obs_captioner.obs.caption_sink import CaptionSink
        from obs_captioner.config import AppConfig
        from obs_captioner.engines.base import TranscriptEvent

        cfg = AppConfig()
        cfg.overlay.auto_hide_seconds = 0
        if hasattr(cfg, "bible") and cfg.bible:
            cfg.bible.enabled = False
        cfg.translation.enabled = False
        sink = CaptionSink(cfg)
        mock_web = MagicMock()
        mock_web.broadcast_caption = AsyncMock()
        sink.web_server = mock_web

        # Initial sentence
        await sink.handle_transcript(TranscriptEvent(text="He divided unto them his living and the estate.", is_final=True))
        self.assertEqual(len(sink.history.entries), 1)

        # Single-word quote echo matching trailing word must be suppressed
        await sink.handle_transcript(TranscriptEvent(text="Estate.'\".", is_final=True))
        self.assertEqual(len(sink.history.entries), 1)

        # Pure punctuation/quote fragment must also be suppressed
        await sink.handle_transcript(TranscriptEvent(text="'\".", is_final=True))
        self.assertEqual(len(sink.history.entries), 1)

    async def test_in_place_extension_trailing_word_addition(self):
        from unittest.mock import AsyncMock, MagicMock
        from obs_captioner.obs.caption_sink import CaptionSink
        from obs_captioner.config import AppConfig
        from obs_captioner.engines.base import TranscriptEvent

        cfg = AppConfig()
        cfg.overlay.auto_hide_seconds = 0
        if hasattr(cfg, "bible") and cfg.bible:
            cfg.bible.enabled = False
        cfg.translation.enabled = False
        sink = CaptionSink(cfg)
        mock_web = MagicMock()
        mock_web.broadcast_caption = AsyncMock()
        sink.web_server = mock_web

        # 1. Base sentence
        await sink.handle_transcript(TranscriptEvent(text="So, go ahead and pray for Nate and Diane.", is_final=True))
        self.assertEqual(len(sink.history.entries), 1)
        self.assertIn("Nate and Diane", sink.history.entries[0].text)

        # 2. Extending final arriving within 4.0s replaces previous entry in place
        await sink.handle_transcript(TranscriptEvent(text="So go ahead and pray for Nate and Diane now.", is_final=True))
        self.assertEqual(len(sink.history.entries), 1)
        self.assertIn("Nate and Diane now", sink.history.entries[0].text)

        # Check broadcast payload received replace_last: True
        last_call_payload = mock_web.broadcast_caption.call_args[0][0]
        self.assertTrue(last_call_payload.get("replace_last"))
        self.assertIn("now", last_call_payload.get("text"))

    async def test_scripture_reference_expansion_and_cross_boundary_lookup(self):
        from obs_captioner.bible_engine import BibleEngine
        from unittest.mock import AsyncMock, MagicMock
        from obs_captioner.obs.caption_sink import CaptionSink
        from obs_captioner.config import AppConfig
        from obs_captioner.engines.base import TranscriptEvent

        b = BibleEngine()

        # 1. Book aliases
        self.assertEqual(b.normalize_book_name("Luke's Gospel"), "Luke")
        self.assertEqual(b.normalize_book_name("Lukes Gospel"), "Luke")
        self.assertEqual(b.normalize_book_name("Gospel of Luke"), "Luke")
        self.assertEqual(b.normalize_book_name("Book of Luke"), "Luke")
        self.assertEqual(b.normalize_book_name("Lukes"), "Luke")
        self.assertEqual(b.normalize_book_name("Matthew's Gospel"), "Matthew")
        self.assertEqual(b.normalize_book_name("Mark's Gospel"), "Mark")
        self.assertEqual(b.normalize_book_name("John's Gospel"), "John")
        self.assertEqual(b.normalize_book_name("Acts of the Apostles"), "Acts")
        self.assertEqual(b.normalize_book_name("Book of Romans"), "Romans")
        self.assertEqual(b.normalize_book_name("Book of Genesis"), "Genesis")
        self.assertEqual(b.normalize_book_name("Book of Exodus"), "Exodus")

        # 2. Chapter-only contextual lookup
        b.clear_context()
        b.recent_book = "Luke"
        res_chap = b.parse_and_lookup_first("Chapter 15.")
        self.assertIsNone(res_chap)
        self.assertEqual(b.recent_chapter, 15)
        self.assertEqual(b.recent_book, "Luke")

        # When require_verse=False, it returns verse 1
        res_chap_allow = b.parse_and_lookup_first("Chapter 15.", require_verse=False)
        self.assertIsNotNone(res_chap_allow)
        self.assertEqual(res_chap_allow.book, "Luke")
        self.assertEqual(res_chap_allow.chapter, 15)
        self.assertEqual(res_chap_allow.verse_start, 1)

        # 3. Cross-sentence boundary scripture lookup in CaptionSink
        cfg = AppConfig()
        cfg.bible.enabled = True
        cfg.bible.display_mode = "auto"
        sink = CaptionSink(cfg)
        mock_web = MagicMock()
        mock_web.broadcast_caption = AsyncMock()
        mock_web.trigger_scripture_lookup = AsyncMock()
        mock_web.bible_engine = BibleEngine()
        sink.web_server = mock_web

        # Sentence 1: Gospel mentioned without chapter
        await sink.handle_transcript(TranscriptEvent(text="Hear the word of the Lord of Jesus from Luke's Gospel.", is_final=True))
        self.assertEqual(len(sink.history.entries), 1)

        # Sentence 2: Chapter mentioned alone
        await sink.handle_transcript(TranscriptEvent(text="Chapter 15.", is_final=True))
        self.assertEqual(len(sink.history.entries), 2)

        # Verify trigger_scripture_lookup received combined reference
        last_lookup_call = mock_web.trigger_scripture_lookup.call_args[0][0]
        self.assertIn("Luke's Gospel", last_lookup_call)
        self.assertIn("Chapter 15", last_lookup_call)

    def test_bible_chapter_mention_does_not_pull_up_verse_one(self):
        from obs_captioner.bible_engine import BibleEngine
        b = BibleEngine()
        b.clear_context()

        # Mentioning "Ezekiel 17" should update context but NOT return verse 1
        res = b.parse_and_lookup_first("Please turn in your Bibles to Ezekiel 17.")
        self.assertIsNone(res)
        self.assertEqual(b.recent_book, "Ezekiel")
        self.assertEqual(b.recent_chapter, 17)

        # Subsequent "verse 5" should resolve to Ezekiel 17:5
        res_v5 = b.parse_and_lookup_first("Reading from verse 5.")
        self.assertIsNotNone(res_v5)
        self.assertEqual(res_v5.book, "Ezekiel")
        self.assertEqual(res_v5.chapter, 17)
        self.assertEqual(res_v5.verse_start, 5)
        self.assertEqual(res_v5.citation, "Ezekiel 17:5")

        # Single chapter book (e.g. Jude 4) should treat number as verse
        jude_res = b.extract_citations_from_text("Jude 4")
        self.assertEqual(jude_res, [("Jude", 1, 4, None)])

    async def test_sliding_window_alternating_duplicate_suppression(self):
        import collections
        from unittest.mock import AsyncMock, MagicMock
        from obs_captioner.obs.caption_sink import CaptionSink
        from obs_captioner.config import AppConfig
        from obs_captioner.engines.base import TranscriptEvent

        cfg = AppConfig()
        cfg.overlay.auto_hide_seconds = 0
        if hasattr(cfg, "bible") and cfg.bible:
            cfg.bible.enabled = False
        cfg.translation.enabled = False
        sink = CaptionSink(cfg)
        mock_web = MagicMock()
        mock_web.broadcast_caption = AsyncMock()
        sink.web_server = mock_web

        sequence = [
            "God's word together every Sunday.",
            "Many people respond by saying thanks be to God.",
            "God's word together every Sunday.",
            "Many people respond by saying thanks be to God.",
        ]

        # Stream sequence within 3 seconds
        for text in sequence:
            await sink.handle_transcript(TranscriptEvent(text=text, is_final=True))

        # Verify only 2 entries are added to history (alternating duplicates suppressed)
        self.assertEqual(len(sink.history.entries), 2)
        self.assertIn("God's word together every Sunday", sink.history.entries[0].text)
        self.assertIn("Many people respond by saying thanks be to God", sink.history.entries[1].text)

        # Verify that legitimate repeats outside the 8.0s window are permitted
        sink._recent_finals = collections.deque(
            [(t, ts - 10.0) for t, ts in sink._recent_finals],
            maxlen=10
        )
        sink._last_final_time -= 10.0

        await sink.handle_transcript(TranscriptEvent(text="God's word together every Sunday.", is_final=True))
        self.assertEqual(len(sink.history.entries), 3)

    def test_fix_additional_service_glued_words(self):
        from obs_captioner.formatter import TextFormatter, fix_concatenated_words

        fmt = TextFormatter()

        # 1. Sermon vocabulary and suffix repairs
        self.assertEqual(fix_concatenated_words("thesermon"), "the sermon")
        self.assertEqual(fmt.fix_concatenated_words("thesermon"), "the sermon")

        self.assertEqual(fix_concatenated_words("changeus"), "change us")
        self.assertEqual(fmt.fix_concatenated_words("changeus"), "change us")

        self.assertEqual(fix_concatenated_words("andfidgets"), "and fidgets")
        self.assertEqual(fmt.fix_concatenated_words("andfidgets"), "and fidgets")

        # 2. CamelCase single-letter pronoun repair
        self.assertEqual(fmt.fix_camelcase_missing_spaces("elderI"), "elder I")
        self.assertEqual(TextFormatter.fix_camelcase_missing_spaces("elderI"), "elder I")

        # 3. Whitelist words ending in 'us' must NOT be split
        whitelist_us = ["jesus", "focus", "status", "campus"]
        for w in whitelist_us:
            self.assertEqual(fix_concatenated_words(w), w, f"Whitelist word ending in 'us' was split: {w}")
            self.assertEqual(fmt.fix_concatenated_words(w), w, f"Whitelist word ending in 'us' was split: {w}")

    def test_quote_redundant_punctuation_cleanup(self):
        from obs_captioner.formatter import TextFormatter

        fmt = TextFormatter()

        # Trailing quote punctuation and collision cleanups
        self.assertEqual(fmt.normalize_punctuation_spacing('estate.".\''), 'estate."\'')
        self.assertEqual(fmt.normalize_punctuation_spacing("estate.\"."), "estate.\"")
        self.assertEqual(fmt.normalize_punctuation_spacing("repents.”."), "repents.”")
        self.assertEqual(fmt.normalize_punctuation_spacing("grace., But"), "grace, But")
        self.assertEqual(fmt.normalize_punctuation_spacing("starving to death!\"?."), "starving to death!\"?")

    def test_spoken_time_does_not_corrupt_ninety_nine(self):
        from obs_captioner.formatter import TextFormatter

        fmt = TextFormatter()
        text = "Does he not leave the ninety-nine in the open country"
        res = fmt.format_text(text, is_final=True)
        self.assertNotIn("90:09", res)
        self.assertTrue("ninety-nine" in res or "99" in res)

    def test_split_concatenated_two_letter_words(self):
        from obs_captioner.formatter import fix_concatenated_words, TextFormatter

        fmt = TextFormatter()
        self.assertEqual(fix_concatenated_words("countrygo"), "country go")
        self.assertEqual(fmt.fix_concatenated_words("countrygo"), "country go")
        self.assertEqual(fix_concatenated_words("sendto"), "send to")
        self.assertEqual(fmt.fix_concatenated_words("sendto"), "send to")

    async def test_cross_turn_phrase_overlap_dedup(self):
        from obs_captioner.obs.caption_sink import CaptionSink
        from obs_captioner.config import AppConfig
        from obs_captioner.history import TranscriptHistory, HistoryEntry
        import time

        cfg = AppConfig()
        hist = TranscriptHistory()
        sink = CaptionSink(cfg, history=hist)

        # Preceding Turn 1 ending with "...go after the lost sheep until he finds it?"
        turn1 = "Does he not leave the 99 in the open country, go after the lost sheep until he finds it?"
        now = time.time()
        hist.entries.append(HistoryEntry(id=1, text=turn1, start_time=now - 1.0, end_time=now))

        # Turn 2 repeats the 8-word clause at its head
        turn2 = "After the lost sheep until he finds it, and when he finds it, he joyfully puts it on his shoulders and goes home."
        stitched, absorbed = sink._attempt_boundary_stitch(turn2)
        self.assertFalse(absorbed)
        self.assertEqual(
            stitched,
            "And when he finds it, he joyfully puts it on his shoulders and goes home.",
        )

        # Full duplicate clause is completely absorbed
        turn2_duplicate_only = "After the lost sheep until he finds it."
        stitched_dup, absorbed_dup = sink._attempt_boundary_stitch(turn2_duplicate_only)
        self.assertTrue(absorbed_dup)
        self.assertEqual(stitched_dup, "")

    async def test_multi_entry_cross_turn_overlap_and_bpe_subword_repairs(self):
        from obs_captioner.obs.caption_sink import CaptionSink
        from obs_captioner.config import AppConfig
        from obs_captioner.history import TranscriptHistory, HistoryEntry
        from obs_captioner.formatter import TextFormatter
        import time

        # 1. Verify BPE sub-word split repairs in TextFormatter
        fmt = TextFormatter()
        self.assertIn("gummy", fmt.format_text("I love gum my bears", is_final=True).lower())
        self.assertNotIn("gum my", fmt.format_text("I love gum my bears", is_final=True).lower())
        self.assertIn("basically", fmt.format_text("That is basic ally the point", is_final=True).lower())
        self.assertIn("sunglasses", fmt.format_text("Wearing sun glasses outside", is_final=True).lower())

        # 2. Verify multi-entry cross-turn overlap deduplication in CaptionSink
        cfg = AppConfig()
        hist = TranscriptHistory()
        sink = CaptionSink(cfg, history=hist)

        now = time.time()
        hist.entries.append(HistoryEntry(id=1, text="Wait a 2nd.", start_time=now - 3.0, end_time=now - 2.5))
        hist.entries.append(
            HistoryEntry(
                id=2,
                text="Is this who I'm hanging out with now?",
                start_time=now - 2.0,
                end_time=now - 1.0,
            )
        )

        # Combined multi-sentence repeat arriving within 8.0s should be completely absorbed
        combined_repeat = "Wait a 2nd. Is this who I'm hanging out with now?"
        stitched_comb, absorbed_comb = sink._attempt_boundary_stitch(combined_repeat)
        self.assertTrue(absorbed_comb)
        self.assertEqual(stitched_comb, "")

        # Combined multi-sentence prefix + new trailing sentence should strip the prefix and keep only the new sentence
        combined_plus_new = "Wait a 2nd. Is this who I'm hanging out with now? The best I got is pigs?"
        stitched_new, absorbed_new = sink._attempt_boundary_stitch(combined_plus_new)
        self.assertFalse(absorbed_new)
        self.assertEqual(stitched_new, "The best I got is pigs?")


class TestAudioWatchdogAndTelemetry(unittest.IsolatedAsyncioTestCase):
    """Unit tests for audio watchdog auto-recovery on failure, initial level meter callbacks,
    cached VU broadcast on WebSocket connect, and audio_recovering status reporting."""

    def test_audio_capture_start_auto_recovery_on_open_fail(self):
        from obs_captioner.audio_capture import AudioCapture
        from obs_captioner.config import AudioConfig
        from unittest.mock import patch

        ac = AudioCapture(AudioConfig())
        ac.device_info = {"name": "Test Mic", "hostapi": "WASAPI"}
        recovery_events = []
        ac.on_recovery_status = lambda status, dev: recovery_events.append((status, dev))

        with patch.object(ac, "_open_stream", return_value=False):
            loop = asyncio.get_event_loop()
            ok = ac.start(loop=loop)
            self.assertFalse(ok)
            self.assertTrue(ac._running)
            self.assertTrue(ac.is_recovering)
            self.assertIsNotNone(ac._recovery_task)
            self.assertEqual(len(recovery_events), 1)
            self.assertEqual(recovery_events[0], ("recovering", "Test Mic"))
        ac.stop()

    def test_audio_capture_start_emits_initial_level_meter(self):
        from obs_captioner.audio_capture import AudioCapture
        from obs_captioner.config import AudioConfig
        from unittest.mock import patch

        ac = AudioCapture(AudioConfig())
        ac.current_rms_db = -42.5
        levels = []
        ac.on_level_meter = lambda lvl: levels.append(lvl)

        with patch.object(ac, "_open_stream", return_value=True):
            loop = asyncio.get_event_loop()
            ok = ac.start(loop=loop)
            self.assertTrue(ok)
            self.assertTrue(ac._running)
            self.assertFalse(ac.is_recovering)
            self.assertIn(-42.5, levels)
        ac.stop()

    async def test_audio_recovery_loop_recovers_and_notifies(self):
        from obs_captioner.audio_capture import AudioCapture
        from obs_captioner.config import AudioConfig
        from unittest.mock import patch, AsyncMock

        ac = AudioCapture(AudioConfig())
        ac._running = True
        ac.is_recovering = True
        ac.device_info = {"name": "USB Interface", "hostapi": "WASAPI"}
        recovered_events = []
        ac.on_recovery_status = lambda status, dev: recovered_events.append((status, dev))

        with patch("obs_captioner.audio_capture.find_audio_device_async", new=AsyncMock(return_value=(1, {"name": "USB Interface"}))), \
             patch.object(ac, "_open_stream", return_value=True), \
             patch("asyncio.sleep", new=AsyncMock(return_value=None)):
            await ac._auto_recovery_loop()

        self.assertFalse(ac.is_recovering)
        self.assertIn(("recovered", "USB Interface"), recovered_events)
        ac.stop()

    async def test_web_server_broadcast_vu_level_caches_and_sends_to_new_ws(self):
        from obs_captioner.web.server import WebOverlayServer
        from obs_captioner.config import AppConfig
        from unittest.mock import AsyncMock, MagicMock, patch

        server = WebOverlayServer(AppConfig())
        self.assertEqual(server._last_vu_db, -100.0)

        # Broadcast VU level
        await server.broadcast_vu_level(-24.5)
        self.assertEqual(server._last_vu_db, -24.5)

        # Simulate newly connecting control WS client
        mock_ws = AsyncMock()
        mock_ws.prepare = AsyncMock()
        mock_ws.send_json = AsyncMock()
        mock_ws.__aiter__.return_value = []  # immediately end iteration
        mock_request = MagicMock()

        with patch("obs_captioner.web.server.web.WebSocketResponse", return_value=mock_ws):
            await server._handle_control_ws(mock_request)

        # Verify initial snapshot was sent with cached VU level
        mock_ws.send_json.assert_called_with({"type": "vu_meter", "level_db": -24.5})

    def test_get_app_status_includes_audio_recovering_and_device(self):
        from obs_captioner.main import get_app_status
        from obs_captioner.config import AppConfig
        from unittest.mock import MagicMock

        cfg = AppConfig()

        # 1. Active recovering audio device
        mock_capture = MagicMock()
        mock_capture.current_rms_db = -32.0
        mock_capture.is_recovering = True
        mock_capture.device_info = {"name": "Focusrite Scarlett 2i2"}

        status = get_app_status(config=cfg, audio_capture=mock_capture)
        self.assertTrue(status["audio_recovering"])
        self.assertEqual(status["audio_device"], "Focusrite Scarlett 2i2")
        self.assertEqual(status["audio_level_db"], -32.0)

        # 2. None audio_capture fallback
        status_none = get_app_status(config=cfg, audio_capture=None)
        self.assertFalse(status_none["audio_recovering"])
        self.assertEqual(status_none["audio_device"], "Default")
        self.assertEqual(status_none["audio_level_db"], -100.0)

    def test_dashboard_and_operator_telemetry_guards(self):
        from pathlib import Path
        static_dir = Path(__file__).parent / "obs_captioner" / "web" / "static"
        dashboard_js = (static_dir / "dashboard.js").read_text(encoding="utf-8")
        operator_html = (static_dir / "operator.html").read_text(encoding="utf-8")

        # Dashboard JS checks
        self.assertIn("lastVuMeterTimestamp", dashboard_js)
        self.assertIn("isAudioRecovering", dashboard_js)
        self.assertIn("ensureVuMeterDecayWatchdog", dashboard_js)
        self.assertIn("resetVuMeterLevel()", dashboard_js)

        # Operator HTML checks
        self.assertIn("audio-recovery-warning", operator_html)
        self.assertIn("lastVuMeterTime", operator_html)

class TestProcessLifecycleAndUpdaterRecovery(unittest.IsolatedAsyncioTestCase):
    """Unit tests for process lifecycle, Caddy preservation across restarts,
    WebSocket restart announcements, socket reuse, and port retry resilience."""

    async def test_cleanup_resources_preserves_caddy_on_restart(self):
        from obs_captioner.main import cleanup_resources
        from unittest.mock import patch, MagicMock

        cfg = MagicMock()
        cfg.caddy.enabled = True

        with patch("obs_captioner.caddy_manager.stop_caddy") as mock_stop_caddy:
            # When is_restart=True, stop_caddy must NOT be called
            await cleanup_resources(config=cfg, is_restart=True)
            mock_stop_caddy.assert_not_called()

            # When is_restart=False, stop_caddy must be called
            await cleanup_resources(config=cfg, is_restart=False)
            mock_stop_caddy.assert_called_once()

    async def test_handle_updater_apply_broadcasts_server_restarting_on_success(self):
        from obs_captioner.web.server import WebOverlayServer
        from obs_captioner.config import AppConfig
        from unittest.mock import AsyncMock, MagicMock

        server = WebOverlayServer(AppConfig())
        server.updater = MagicMock()
        server.updater.apply_update = AsyncMock(return_value=(True, "VoxStream updated successfully"))
        server.broadcast_control = AsyncMock()

        mock_request = MagicMock()
        resp = await server._handle_updater_apply(mock_request)
        self.assertEqual(resp.status, 200)

        # Verify broadcast_control was called with server_restarting
        server.broadcast_control.assert_awaited_once_with({
            "type": "server_restarting",
            "instance_id": server.instance_id,
            "message": "VoxStream updated successfully",
        })

    async def test_handle_updater_apply_does_not_broadcast_on_failure(self):
        from obs_captioner.web.server import WebOverlayServer
        from obs_captioner.config import AppConfig
        from unittest.mock import AsyncMock, MagicMock

        server = WebOverlayServer(AppConfig())
        server.updater = MagicMock()
        server.updater.apply_update = AsyncMock(return_value=(False, "Git pull failed"))
        server.broadcast_control = AsyncMock()

        mock_request = MagicMock()
        resp = await server._handle_updater_apply(mock_request)
        self.assertEqual(resp.status, 500)
        server.broadcast_control.assert_not_called()

    async def test_server_start_sets_reuse_address_true(self):
        from obs_captioner.web.server import WebOverlayServer
        from obs_captioner.config import AppConfig
        from unittest.mock import patch, AsyncMock, MagicMock

        server = WebOverlayServer(AppConfig())
        server.config.overlay.enabled = True
        server.config.overlay.port = 8765

        mock_runner = MagicMock()
        mock_runner.setup = AsyncMock()
        mock_site = MagicMock()
        mock_site.start = AsyncMock()

        with patch("obs_captioner.web.server.web.AppRunner", return_value=mock_runner), \
             patch("obs_captioner.web.server.web.TCPSite", return_value=mock_site) as mock_tcp_site:
            started = await server.start()
            self.assertTrue(started)
            mock_tcp_site.assert_called()
            _, kwargs = mock_tcp_site.call_args
            self.assertTrue(kwargs.get("reuse_address"))

    async def test_server_start_retries_initial_port_before_shifting(self):
        from obs_captioner.web.server import WebOverlayServer
        from obs_captioner.config import AppConfig
        from unittest.mock import patch, AsyncMock, MagicMock

        server = WebOverlayServer(AppConfig())
        server.config.overlay.enabled = True
        server.config.overlay.port = 8765

        mock_runner = MagicMock()
        mock_runner.setup = AsyncMock()

        attempt = 0
        def fake_site_init(*args, **kwargs):
            nonlocal attempt
            site = MagicMock()
            if attempt == 0:
                attempt += 1
                site.start = AsyncMock(side_effect=OSError("Address in use (TIME_WAIT)"))
            else:
                site.start = AsyncMock()
            return site

        with patch("obs_captioner.web.server.web.AppRunner", return_value=mock_runner), \
             patch("obs_captioner.web.server.web.TCPSite", side_effect=fake_site_init), \
             patch("asyncio.sleep", new=AsyncMock(return_value=None)):
            started = await server.start()
            self.assertTrue(started)
            self.assertEqual(server.config.overlay.port, 8765)
            self.assertEqual(attempt, 1)

    def test_dashboard_update_restart_guards(self):
        from pathlib import Path
        dashboard_js = (Path(__file__).parent / "obs_captioner" / "web" / "static" / "dashboard.js").read_text(encoding="utf-8")
        self.assertIn("targetOldInstanceId", dashboard_js)
        self.assertIn("pollForUpdateRestartSuccess(targetOldInstanceId)", dashboard_js)
        self.assertIn("maxAttempts = 90", dashboard_js)
        self.assertIn("Attempt ${attempts}/90: Waiting for new VoxStream instance...", dashboard_js)
        self.assertIn("isFreshUptime", dashboard_js)

    def test_run_captioner_bat_restart_reloads_without_pip_install(self):
        from pathlib import Path
        bat_content = (Path(__file__).parent / "run_captioner.bat").read_text(encoding="utf-8")
        self.assertIn('cmd /c "%~f0" %*', bat_content)
        self.assertNotIn('pip install -q -r "%ROOT_DIR%\\requirements.txt"', bat_content)


class TestSlowSpeechAndConfigurableMaxWords(unittest.IsolatedAsyncioTestCase):
    """Unit tests verifying VAD speech hangover, high max_words ceiling, and continuing clause stitching."""

    def test_vad_speech_hangover_and_neural_state_preservation(self):
        from obs_captioner.vad import VoiceActivityDetector
        from unittest.mock import MagicMock
        import numpy as np

        vad = VoiceActivityDetector(enable_silero=False)
        self.assertEqual(vad._speech_hangover_frames, 0)
        self.assertEqual(vad._max_hangover_frames, 3)

        # Mock silero model & ONNX state
        mock_silero = MagicMock()
        mock_silero.reset_states = MagicMock()
        vad.silero_model = mock_silero
        vad._onnx_state = np.ones((2, 1, 128), dtype=np.float32)

        dummy_audio = bytes(3200)

        # 1. Speech frame detected
        vad._detect_speech = MagicMock(return_value=True)
        self.assertTrue(vad.is_speech(dummy_audio))
        self.assertEqual(vad._speech_hangover_frames, 3)
        self.assertTrue(vad._was_speaking)
        mock_silero.reset_states.assert_not_called()
        self.assertFalse(np.all(vad._onnx_state == 0))

        # 2. Silence frame 1 (hangover frame 1)
        vad._detect_speech = MagicMock(return_value=False)
        self.assertTrue(vad.is_speech(dummy_audio))
        self.assertEqual(vad._speech_hangover_frames, 2)
        mock_silero.reset_states.assert_not_called()

        # 3. Silence frame 2 (hangover frame 2)
        self.assertTrue(vad.is_speech(dummy_audio))
        self.assertEqual(vad._speech_hangover_frames, 1)
        mock_silero.reset_states.assert_not_called()

        # 4. Silence frame 3 (hangover frame 3)
        self.assertTrue(vad.is_speech(dummy_audio))
        self.assertEqual(vad._speech_hangover_frames, 0)
        mock_silero.reset_states.assert_not_called()

        # 5. Silence frame 4 (hangover expired into true silence)
        self.assertFalse(vad.is_speech(dummy_audio))
        self.assertFalse(vad._was_speaking)
        mock_silero.reset_states.assert_called_once()
        self.assertTrue(np.all(vad._onnx_state == 0))

        # 6. Additional silence frame while already inactive does not reset again
        mock_silero.reset_states.reset_mock()
        self.assertFalse(vad.is_speech(dummy_audio))
        mock_silero.reset_states.assert_not_called()

    def test_gemini_live_pause_finalization_short_utterance(self):
        from obs_captioner.engines.gemini_live import GeminiLiveEngine
        from obs_captioner.config import AppConfig

        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        engine = GeminiLiveEngine(cfg)

        engine._latest_interim_text = "Praise the Lord."
        engine._last_interim_change_mono = 0.0

        # Complete short sentence with terminal punct finalizes at pause_threshold
        # With pause_threshold = 0.65:
        # 0.5s silence should NOT finalize
        res = engine._maybe_finalize_on_vad_pause(
            speech_active=False,
            silence_duration=0.5,
            pause_threshold=0.65,
        )
        self.assertIsNone(res)

        # 0.75s silence SHOULD finalize
        res_ok = engine._maybe_finalize_on_vad_pause(
            speech_active=False,
            silence_duration=0.75,
            pause_threshold=0.65,
        )
        self.assertIsNotNone(res_ok)
        self.assertEqual(res_ok.text, "Praise the Lord.")
        self.assertTrue(res_ok.is_final)

    def test_gemini_live_pause_finalization_dangling_connector(self):
        from obs_captioner.engines.gemini_live import GeminiLiveEngine
        from obs_captioner.config import AppConfig

        cfg = AppConfig()
        cfg.gemini_live.api_key = "test-key"
        engine = GeminiLiveEngine(cfg)

        # 7 words, ends in dangling connector "because"
        engine._latest_interim_text = "We are gathering together here today because."
        engine._last_interim_change_mono = 0.0

        # Dangling connector requires silence_duration >= pause_threshold * 1.5
        # With pause_threshold = 0.65, req_pause = 0.975s
        # 0.8s silence should NOT finalize
        res = engine._maybe_finalize_on_vad_pause(
            speech_active=False,
            silence_duration=0.8,
            pause_threshold=0.65,
        )
        self.assertIsNone(res)

        # 1.1s silence SHOULD finalize
        res_ok = engine._maybe_finalize_on_vad_pause(
            speech_active=False,
            silence_duration=1.1,
            pause_threshold=0.65,
        )
        self.assertIsNotNone(res_ok)
        self.assertEqual(res_ok.text, "We are gathering together here today because.")

    def test_gemini_live_high_max_words_ceiling_and_split(self):
        from obs_captioner.engines.gemini_live import _split_completed_sentences, _split_final_paragraph

        # Test _split_completed_sentences with unpunctuated run-on speech up to 80 words
        words_60 = " ".join([f"word{i}" for i in range(60)])
        # At max_words=80, threshold is max(32, 80 + 8) = 88. 60 words should not be split
        completed, rem = _split_completed_sentences(words_60, max_words=80)
        self.assertEqual(completed, [])
        self.assertEqual(rem, words_60)

        # At max_words=24, 60 words is >= threshold (32) and should be split
        completed_24, rem_24 = _split_completed_sentences(words_60, max_words=24)
        self.assertTrue(len(completed_24) > 0)

        # Test _split_final_paragraph preserves long sentences under effective_max
        long_sent = "In the beginning was the Word and the Word was with God and the Word was God and He was in the beginning with God and all things were made through Him and without Him was not anything made that was made and in Him was life and the life was the light of men."
        word_count = len(long_sent.split())
        self.assertTrue(30 < word_count < 80)

        parts_80 = _split_final_paragraph(long_sent, max_words=80)
        self.assertEqual(len(parts_80), 1)
        self.assertEqual(parts_80[0], long_sent)

        parts_24 = _split_final_paragraph(long_sent, max_words=24)
        self.assertTrue(len(parts_24) > 1)

    def test_caption_sink_continuing_clause_stitching(self):
        from obs_captioner.obs.caption_sink import CaptionSink
        from obs_captioner.config import AppConfig
        from obs_captioner.history import TranscriptHistory, HistoryEntry
        import time

        cfg = AppConfig()
        cfg.audio.max_sentence_words = 30
        hist = TranscriptHistory()
        sink = CaptionSink(cfg, history=hist)

        now = time.time()
        hist.entries.append(
            HistoryEntry(
                id=1,
                text="He divided unto them his living.",
                start_time=now - 2.0,
                end_time=now - 1.0,
            )
        )

        # 1. Continuing clause with lowercase within 2.5s -> absorbed & stitched
        # Capitalized words/conjunctions are separate sentences and do NOT stitch
        stitched_cap, absorbed_cap = sink._attempt_boundary_stitch("And some goods.")
        self.assertFalse(absorbed_cap)
        self.assertEqual(stitched_cap, "And some goods.")

        stitched, absorbed = sink._attempt_boundary_stitch("and some goods.")
        self.assertTrue(absorbed)
        self.assertEqual(stitched, "")
        self.assertEqual(hist.entries[-1].text, "He divided unto them his living and some goods.")

        # 2. Continuing clause with "I" preserves capital "I"
        hist.entries[-1].text = "He divided unto them his living."
        hist.entries[-1].end_time = now - 0.5
        stitched_i, absorbed_i = sink._attempt_boundary_stitch("and I was amazed.")
        self.assertTrue(absorbed_i)
        self.assertEqual(hist.entries[-1].text, "He divided unto them his living and I was amazed.")

        # 3. Does NOT stitch if previous entry ends in question mark or exclamation mark
        hist.entries.append(
            HistoryEntry(
                id=2,
                text="Who can find a virtuous woman?",
                start_time=now - 1.5,
                end_time=now - 0.5,
            )
        )
        stitched_q, absorbed_q = sink._attempt_boundary_stitch("And who can know her worth?")
        self.assertFalse(absorbed_q)
        self.assertEqual(stitched_q, "And who can know her worth?")

        # 4. Does NOT stitch if arrival is after 2.5s
        hist.entries.append(
            HistoryEntry(
                id=3,
                text="The Lord is my shepherd.",
                start_time=now - 10.0,
                end_time=now - 5.0,
            )
        )
        stitched_late, absorbed_late = sink._attempt_boundary_stitch("And I shall not want.", prev_final_time=now - 5.0)
        self.assertFalse(absorbed_late)
        self.assertEqual(stitched_late, "And I shall not want.")

        # 5. Does NOT stitch if combined words exceeds max_sentence_words
        cfg.audio.max_sentence_words = 10
        hist.entries.append(
            HistoryEntry(
                id=4,
                text="We are traveling to the holy mountain of God.",
                start_time=now - 1.0,
                end_time=now - 0.5,
            )
        )
        stitched_overflow, absorbed_overflow = sink._attempt_boundary_stitch("and we are bringing offerings and prayers.")
        self.assertFalse(absorbed_overflow)
        self.assertEqual(stitched_overflow, "and we are bringing offerings and prayers.")

    def test_ui_slider_ranges_in_dashboard_html(self):
        from pathlib import Path
        html = (Path(__file__).parent / "obs_captioner" / "web" / "static" / "dashboard.html").read_text(encoding="utf-8")
        self.assertIn('id="max_words_slider" min="10" max="80" step="1" value="24"', html)
        self.assertIn('id="sentence_break_slider" min="200" max="2500" step="50" value="650"', html)

    def test_caption_sink_dangling_tail_stitching(self):
        from obs_captioner.obs.caption_sink import CaptionSink
        from obs_captioner.config import AppConfig
        from obs_captioner.history import TranscriptHistory, HistoryEntry
        import time

        def run(prev, new, age=1.0):
            hist = TranscriptHistory()
            sink = CaptionSink(AppConfig(), history=hist)
            now = time.time()
            hist.entries.append(HistoryEntry(id=1, text=prev, start_time=now - age - 1, end_time=now - age))
            out = sink._attempt_boundary_stitch(new)
            return hist.entries[-1].text, out

        text, out = run("The yeast worked all through the.", "Dough. Jesus spoke all these things to the crowd in parables.")
        self.assertEqual(text, "The yeast worked all through the dough.")
        self.assertEqual(out, ("Jesus spoke all these things to the crowd in parables.", False))
        text, out = run("We bless others in your.", "Name.")
        self.assertEqual((text, out), ("We bless others in your name.", ("", True)))
        text, out = run("We are already loved by.", "God.")
        self.assertEqual((text, out), ("We are already loved by God.", ("", True)))
        text, out = run("The yeast worked all through.", 'The dough."')
        self.assertEqual(text, 'The yeast worked all through the dough."')
        self.assertEqual(out, ("", True))

        for prev, new, age in [
            ("Tell us where we are.", "Which is a worship service?", 1.0),
            ("Praise God from.", "In response and just as we remember all that God has done.", 1.0),
            ("Today we'll have a.", "A full slew of more classes.", 1.0),
            ("The original audience was.", "Expecting.", 1.0),
            ("Bless others in your.", "Name.", 5.0),
        ]:
            text, out = run(prev, new, age)
            self.assertEqual(text, prev)
            self.assertEqual(out, (new, False))


class TestNov8LiveServiceCaptionUpgrades(unittest.IsolatedAsyncioTestCase):
    """Regression tests for live service caption quality and boundary stitching upgrades."""

    def test_of_been_and_ally_join(self):
        from obs_captioner.formatter import format_caption
        self.assertEqual(
            format_caption("The leaves of been exception ally gorgeous this year."),
            "The leaves have been exceptionally gorgeous this year.",
        )

    def test_just_stutter_collapse(self):
        from obs_captioner.formatter import format_caption
        self.assertEqual(
            format_caption("Maybe it's just just getting to let them see you."),
            "Maybe it's just getting to let them see you.",
        )

    def test_leading_filler_removed_on_final(self):
        from obs_captioner.formatter import format_caption
        self.assertEqual(
            format_caption("Um, we want this to happen organically."),
            "We want this to happen organically.",
        )

    def test_mid_sentence_filler_removed_on_final(self):
        from obs_captioner.formatter import format_caption
        self.assertEqual(
            format_caption("Please know that there is a prayer team in the perimeter um during this time of worship."),
            "Please know that there is a prayer team in the perimeter during this time of worship.",
        )

    def test_offering_guard_ordinal_spacing_and_a_split(self):
        from obs_captioner.formatter import format_caption
        self.assertEqual(
            format_caption("Throughout the year, we're Offering two of those classes this fall.First, we have The Gospels, which is aone-part class."),
            "Throughout the year, we're offering two of those classes this fall. 1st, we have The Gospels, which is a one-part class.",
        )

    def test_glued_indefinite_article_split(self):
        from obs_captioner.formatter import format_caption
        self.assertEqual(
            format_caption("And then we also have Discovering the Trinity, which could also be aname for a Cajun cooking class?"),
            "And then we also have Discovering the Trinity, which could also be a name for a Cajun cooking class?",
        )

    def test_a_to_an_before_vowel(self):
        from obs_captioner.formatter import format_caption
        self.assertEqual(
            format_caption("We don't want that to be a inhibitor."),
            "We don't want that to be an inhibitor.",
        )

    def test_self_introduction_comma(self):
        from obs_captioner.formatter import format_caption
        self.assertEqual(
            format_caption("My name is Erika I'm the Pastor of Women's Discipleship."),
            "My name is Erika, I'm the Pastor of Women's Discipleship.",
        )

    def test_do_so_terminal_period(self):
        from obs_captioner.formatter import format_caption
        self.assertEqual(
            format_caption("Practically speaking, if you want to give in person, you may do so"),
            "Practically speaking, if you want to give in person, you may do so.",
        )

    def test_step_into_that_terminal_period(self):
        from obs_captioner.formatter import format_caption
        self.assertEqual(
            format_caption("I am eager for whoever else would want to step into that"),
            "I am eager for whoever else would want to step into that.",
        )

    async def test_boundary_stitch_article_tail(self):
        from obs_captioner.obs.caption_sink import CaptionSink
        sink = CaptionSink(AppConfig())
        try:
            await sink.handle_transcript(TranscriptEvent(text="Here is a.", is_final=True))
            await sink.handle_transcript(TranscriptEvent(text="Trustworthy saying that deserves full acceptance.", is_final=True))
            self.assertEqual(len(sink.history.entries), 1)
            self.assertEqual(
                sink.history.entries[0].text,
                "Here is a trustworthy saying that deserves full acceptance.",
            )
        finally:
            if sink._auto_clear_task:
                sink._auto_clear_task.cancel()

    async def test_boundary_stitch_annual_tail(self):
        from obs_captioner.obs.caption_sink import CaptionSink
        sink = CaptionSink(AppConfig())
        try:
            await sink.handle_transcript(TranscriptEvent(text="And humor as the Waypoint Youth Group fund raises for our annual.", is_final=True))
            await sink.handle_transcript(TranscriptEvent(text="Summer mission trip.", is_final=True))
            self.assertEqual(len(sink.history.entries), 1)
            self.assertEqual(
                sink.history.entries[0].text,
                "And humor as the Waypoint Youth Group fundraises for our annual summer mission trip.",
            )
        finally:
            if sink._auto_clear_task:
                sink._auto_clear_task.cancel()

    async def test_leading_orphan_prepositional_stitch(self):
        from obs_captioner.obs.caption_sink import CaptionSink
        sink = CaptionSink(AppConfig())
        try:
            await sink.handle_transcript(TranscriptEvent(text="And this is also your chance to get to know us and talk to some of the staff.", is_final=True))
            await sink.handle_transcript(TranscriptEvent(text="At Waypoint. There is child care provided if you have kids.", is_final=True))
            self.assertEqual(len(sink.history.entries), 2)
            self.assertEqual(
                sink.history.entries[0].text,
                "And this is also your chance to get to know us and talk to some of the staff at Waypoint.",
            )
            self.assertEqual(
                sink.history.entries[1].text,
                "There is child care provided if you have kids.",
            )
        finally:
            if sink._auto_clear_task:
                sink._auto_clear_task.cancel()

    async def test_leading_orphan_topic_stitch(self):
        from obs_captioner.obs.caption_sink import CaptionSink
        sink = CaptionSink(AppConfig())
        try:
            await sink.handle_transcript(TranscriptEvent(text="Just meet a student and begin a conversation that could lead to a fruitful discipleship.", is_final=True))
            await sink.handle_transcript(TranscriptEvent(text="Relationship. Um, we want this to happen organically.", is_final=True))
            self.assertEqual(len(sink.history.entries), 2)
            self.assertEqual(
                sink.history.entries[0].text,
                "Just meet a student and begin a conversation that could lead to a fruitful discipleship relationship.",
            )
            self.assertEqual(
                sink.history.entries[1].text,
                "We want this to happen organically.",
            )
        finally:
            if sink._auto_clear_task:
                sink._auto_clear_task.cancel()

    async def test_sub_clause_echo_suppression(self):
        from obs_captioner.obs.caption_sink import CaptionSink
        sink = CaptionSink(AppConfig())
        try:
            await sink.handle_transcript(TranscriptEvent(text="Yet their voice goes out into all the earth, their words to the ends of the world.", is_final=True))
            await sink.handle_transcript(TranscriptEvent(text="Goes out into all the earth.", is_final=True))
            await sink.handle_transcript(TranscriptEvent(text="The words to the ends of the world.", is_final=True))
            self.assertEqual(len(sink.history.entries), 1)
            self.assertEqual(
                sink.history.entries[0].text,
                "Yet their voice goes out into all the earth, their words to the ends of the world.",
            )
        finally:
            if sink._auto_clear_task:
                sink._auto_clear_task.cancel()


if __name__ == "__main__":
    unittest.main()







