"""Frontend PWA, WebAudio, i18n, wake-lock, and operator auth tests (M3 review remediation)."""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

STATIC_DIR = Path(__file__).parent / "obs_captioner" / "web" / "static"


def _run_node_vm(driver_js: str, *args: str) -> subprocess.CompletedProcess:
    node = shutil.which("node")
    if node is None:
        raise unittest.SkipTest("node is not installed")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as handle:
        handle.write(driver_js)
        driver_path = handle.name
    try:
        return subprocess.run(
            [node, driver_path, str(STATIC_DIR), *args],
            capture_output=True,
            text=True,
            timeout=60,
        )
    finally:
        try:
            Path(driver_path).unlink()
        except OSError:
            pass


_COMMON_VM_HARNESS = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const staticDir = process.argv[2];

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
    tagName: (tag || 'div').toUpperCase(),
    id: '',
    className: '',
    style: makeStyle(),
    classList: makeClassList(),
    children: [],
    dataset: {},
    attributes: {},
    textContent: '',
    innerHTML: '',
    value: '',
    title: '',
    href: '',
    src: '',
    muted: false,
    loop: false,
    playsInline: false,
    paused: false,
    disabled: false,
    checked: false,
    lang: '',
    dir: '',
    parentNode: null,
    scrollTop: 0,
    scrollHeight: 0,
    clientHeight: 0,
    offsetHeight: 0,
    _listeners: {},
    addEventListener(type, fn) { (this._listeners[type] = this._listeners[type] || []).push(fn); },
    removeEventListener(type, fn) {
      if (!this._listeners[type]) return;
      this._listeners[type] = this._listeners[type].filter((f) => f !== fn);
    },
    dispatchEvent(evt) {
      const e = evt || { type: '' };
      if (!e.target) e.target = this;
      if (!e.preventDefault) e.preventDefault = () => {};
      if (!e.stopPropagation) e.stopPropagation = () => {};
      for (const fn of (this._listeners[e.type] || [])) fn(e);
    },
    appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
    insertBefore(c) { this.children.push(c); c.parentNode = this; return c; },
    remove() {
      if (this.parentNode) {
        const i = this.parentNode.children.indexOf(this);
        if (i >= 0) this.parentNode.children.splice(i, 1);
        this.parentNode = null;
      }
    },
    querySelector(sel) {
      if (sel === '.status-dot' && this.id === 'statusPill') {
        if (!this._dot) { this._dot = makeElement('span'); this._dot.className = 'status-dot'; }
        return this._dot;
      }
      return null;
    },
    querySelectorAll() { return []; },
    getElementsByClassName() { return []; },
    setAttribute(k, v) { this.attributes[k] = String(v); },
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attributes, k) ? this.attributes[k] : null; },
    removeAttribute(k) { delete this.attributes[k]; },
    getBoundingClientRect() { return { top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0 }; },
    click() { this.dispatchEvent({ type: 'click', target: this }); },
    focus() {},
    blur() {},
    closest() { return null; },
    scrollIntoView() {},
    scrollTo() {},
    scrollBy() {},
    canPlayType() { return ''; },
    play() { this.paused = false; return Promise.resolve(); },
    pause() { this.paused = true; },
  };
  return el;
}

function makeStorage(seed) {
  const store = Object.assign({}, seed || {});
  return {
    _store: store,
    getItem(k) { return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null; },
    setItem(k, v) { store[k] = String(v); },
    removeItem(k) { delete store[k]; },
    clear() { for (const k of Object.keys(store)) delete store[k]; },
  };
}

function createDisplayEnv(opts = {}) {
  const elementCache = {};
  const documentListeners = {};
  const createdElements = [];
  let metaContent = opts.metaAssetVersion !== undefined ? opts.metaAssetVersion : null;

  const documentMock = {
    hidden: false,
    visibilityState: 'visible',
    title: 'test',
    referrer: '',
    activeElement: null,
    getElementById(id) {
      if (!elementCache[id]) {
        elementCache[id] = makeElement(id === 'langSelect' || id === 'displayModeSelect' ? 'select' : 'div');
        elementCache[id].id = id;
      }
      return elementCache[id];
    },
    createElement(tag) {
      const el = makeElement(tag);
      createdElements.push(el);
      return el;
    },
    querySelector(sel) {
      if (sel === 'meta[name="voxstream-asset-version"]' && metaContent !== null) {
        return {
          content: metaContent,
          getAttribute(k) { return k === 'content' ? metaContent : null; },
        };
      }
      return null;
    },
    querySelectorAll() { return []; },
    addEventListener(type, fn) { (documentListeners[type] = documentListeners[type] || []).push(fn); },
    removeEventListener() {},
    documentElement: makeElement('html'),
    body: makeElement('body'),
    fonts: { ready: Promise.resolve() },
  };

  const reloadCalls = [];
  const windowListeners = {};
  const historyCalls = [];
  const windowMock = {
    innerWidth: 1024,
    location: {
      protocol: 'http:',
      host: 'localhost:8765',
      hostname: 'localhost',
      port: '8765',
      origin: 'http://localhost:8765',
      pathname: '/display',
      search: opts.search || '',
      reload() { reloadCalls.push(Date.now()); },
    },
    history: {
      replaceState(s, t, u) { historyCalls.push(u); },
    },
    addEventListener(type, fn) { (windowListeners[type] = windowListeners[type] || []).push(fn); },
    removeEventListener() {},
    matchMedia: undefined,
    ResizeObserver: undefined,
    MSStream: undefined,
    navigator: null,
    atob: (s) => Buffer.from(s, 'base64').toString('binary'),
    btoa: (s) => Buffer.from(s, 'binary').toString('base64'),
  };

  const swRegisterCalls = [];
  const swUpdateCalls = [];
  const postMessageCalls = [];
  const swContainerListeners = {};
  const mockReg = {
    installing: null,
    waiting: null,
    _listeners: {},
    addEventListener(type, fn) { (this._listeners[type] = this._listeners[type] || []).push(fn); },
    dispatchEvent(evt) {
      for (const fn of (this._listeners[evt.type] || [])) fn(evt);
    },
    update() { swUpdateCalls.push(1); return Promise.resolve(true); },
  };
  const swContainerMock = {
    controller: opts.initialController || null,
    addEventListener(type, fn) { (swContainerListeners[type] = swContainerListeners[type] || []).push(fn); },
    register(p) { swRegisterCalls.push(p); return Promise.resolve(mockReg); },
  };

  const navigatorMock = {
    maxTouchPoints: opts.maxTouchPoints || 0,
    onLine: true,
    userAgent: opts.userAgent || 'node-vm-test',
    language: 'en',
    standalone: false,
    serviceWorker: swContainerMock,
  };
  windowMock.navigator = navigatorMock;

  const wsInstances = [];
  class MockWebSocket {
    constructor(url) {
      this.url = url;
      this.readyState = 1;
      this.onopen = null; this.onmessage = null; this.onclose = null; this.onerror = null;
      this.closedCount = 0;
      MockWebSocket.last = this;
      wsInstances.push(this);
    }
    send() {}
    close() {
      this.readyState = 3;
      this.closedCount++;
      if (this.onclose) this.onclose();
    }
  }
  MockWebSocket.OPEN = 1;
  MockWebSocket.CLOSED = 3;
  MockWebSocket.CONNECTING = 0;
  MockWebSocket.CLOSING = 2;

  let timerSeq = 1;
  const activeTimeouts = new Map();
  const scheduledIntervals = [];
  const fetchCalls = [];
  let fetchHandler = opts.fetchHandler || (async () => ({ ok: false, status: 404, json: async () => ({}), text: async () => '' }));

  const mathObj = Object.create(Math);
  if (opts.randomFn) mathObj.random = opts.randomFn;

  const sandbox = {
    console: { log() {}, warn() {}, error() {}, info() {}, debug() {} },
    Math: mathObj,
    window: windowMock,
    document: documentMock,
    navigator: navigatorMock,
    localStorage: opts.localStorage || makeStorage(opts.localStorageSeed),
    sessionStorage: makeStorage(),
    fetch: async (url, fOpts) => {
      fetchCalls.push(url);
      return fetchHandler(url, fOpts);
    },
    WebSocket: MockWebSocket,
    setInterval: (fn, ms) => {
      const id = timerSeq++;
      scheduledIntervals.push({ id, fn, ms });
      return id;
    },
    setTimeout: (fn, ms) => {
      const id = timerSeq++;
      activeTimeouts.set(id, { id, fn, ms });
      return id;
    },
    clearInterval() {},
    clearTimeout(id) { activeTimeouts.delete(id); },
    requestAnimationFrame: () => 0,
    cancelAnimationFrame() {},
    getComputedStyle: () => ({ getPropertyValue: () => '' }),
    performance: { now: () => Date.now() },
    atob: (s) => Buffer.from(s, 'base64').toString('binary'),
    btoa: (s) => Buffer.from(s, 'binary').toString('base64'),
    URL,
    URLSearchParams,
    postMessageCalls,
  };
  sandbox.globalThis = sandbox;
  sandbox.window.window = sandbox.window;
  vm.createContext(sandbox);

  function loadScripts(names) {
    const list = names || [
      'display-state.js',
      'display-i18n.js',
      'display-renderer.js',
      'wake-lock.js',
      'display-features.js',
      'display-settings.js',
      'display-ws.js',
    ];
    for (const name of list) {
      const src = fs.readFileSync(path.join(staticDir, name), 'utf-8');
      vm.runInContext(src, sandbox, { filename: name });
    }
  }

  return {
    sandbox,
    run: (code) => vm.runInContext(code, sandbox),
    loadScripts,
    documentMock,
    documentListeners,
    windowMock,
    windowListeners,
    swContainerMock,
    swContainerListeners,
    mockReg,
    swUpdateCalls,
    swRegisterCalls,
    reloadCalls,
    wsInstances,
    activeTimeouts,
    scheduledIntervals,
    fetchCalls,
    createdElements,
    setFetchHandler(fn) { fetchHandler = fn; },
    async flushMicrotasks(rounds = 8) {
      for (let i = 0; i < rounds; i++) await Promise.resolve();
    },
  };
}
"""


class TestFrontendR11aR12aR22R32(unittest.TestCase):
    """R1.1a, R1.2a, R2.2, and R3.2 remediation checks."""

    def test_sw_js_no_skip_waiting_in_install_and_trimmed_precache(self):
        sw_js = (STATIC_DIR / "sw.js").read_text(encoding="utf-8")
        self.assertIn("const CACHE_NAME = 'voxstream-cache-v19';", sw_js)

        install_match = re.search(
            r"self\.addEventListener\('install',.*?\n\}\);", sw_js, re.S
        )
        self.assertIsNotNone(install_match)
        self.assertNotIn("skipWaiting", install_match.group(0))

        message_match = re.search(
            r"self\.addEventListener\('message',.*?\n\}\);", sw_js, re.S
        )
        self.assertIsNotNone(message_match)
        self.assertIn("SKIP_WAITING", message_match.group(0))
        self.assertIn("self.skipWaiting()", message_match.group(0))

        precache_match = re.search(r"const PRECACHE_ASSETS = \[(.*?)\];", sw_js, re.S)
        self.assertIsNotNone(precache_match)
        precache_block = precache_match.group(1)
        for required in (
            "'/display'",
            "'/manifest-display.json'",
            "'/static/display.css'",
            "'/static/wake-lock.js'",
            "'/static/display-state.js'",
            "'/static/display-i18n.js'",
            "'/static/display-renderer.js'",
            "'/static/display-features.js'",
            "'/static/display-settings.js'",
            "'/static/display-ws.js'",
            "'/static/fonts/OpenDyslexic-Regular.woff'",
            "'/static/fonts/OpenDyslexic-Bold.woff'",
            "'/static/fonts/OpenDyslexic-Italic.woff'",
        ):
            self.assertIn(required, precache_block)
        for forbidden in (
            "'/dashboard'",
            "'/operator'",
            "'/bible'",
            "'/manifest.json'",
            "'/manifest-dashboard.json'",
            "'/static/dashboard.js'",
            "'/static/dashboard.css'",
            "'/static/overlay.js'",
        ):
            self.assertNotIn(forbidden, precache_block)

    def test_display_html_meta_asset_version_and_no_status_polling(self):
        display_html = (STATIC_DIR / "display.html").read_text(encoding="utf-8")
        head_match = re.search(r"<head>(.*?)</head>", display_html, re.S)
        self.assertIsNotNone(head_match)
        self.assertIn('<meta name="voxstream-asset-version" content="">', head_match.group(1))

        display_ws = (STATIC_DIR / "display-ws.js").read_text(encoding="utf-8")
        self.assertNotIn("setInterval(updateDisplayStatus", display_ws)
        self.assertNotIn("fetch('/api/status')", display_ws)

    def test_pwa_lifecycle_and_ws_status_in_vm(self):
        driver = _COMMON_VM_HARNESS + r"""
const assert = require('assert');

(async () => {
  // 1. Audio listening blocker & meta asset version initialization
  {
    const env = createDisplayEnv({ metaAssetVersion: 'meta1234abcd' });
    env.loadScripts();
    assert.strictEqual(env.run('pwaUpdateManager.initialAssetVersion'), 'meta1234abcd');
    env.run(`
      navigator.onLine = true;
      ws.readyState = 1;
      wordStreamQueue = [];
      interimText = ''; pendingInterimText = null;
      lastCaptionActivityAt = Date.now() - 30000;
      lastFinalAppendedAt = Date.now() - 30000;
      lastAudioActivityAt = 0;
      lastUserActivityAt = Date.now() - 30000;
      autoScroll = true; missedSentencesWhileScrolledUp = 0;
      document.hidden = false;
      sessionStorage.clear();
      pwaUpdateManager.state = 'ready_for_idle';
      isAudioListening = true;
      isAudioMuted = false;
    `);
    const blockers = env.run('pwaUpdateManager.getIdleReloadBlockers()');
    assert(blockers.includes('audio_listening'), 'expected audio_listening blocker');
    assert.strictEqual(env.run('pwaUpdateManager.maybeReloadIfIdle()'), false);
    assert.strictEqual(env.reloadCalls.length, 0);
    env.run('isAudioMuted = true');
    assert(!env.run('pwaUpdateManager.getIdleReloadBlockers()').includes('audio_listening'));
  }

  // 2. Empty meta tag leaves initialAssetVersion === null until server status
  {
    const env = createDisplayEnv({ metaAssetVersion: '   ' });
    env.loadScripts();
    assert.strictEqual(env.run('pwaUpdateManager.initialAssetVersion'), null);
    env.run("pwaUpdateManager.handleServerStatus({ instance_id: 'i1', display_asset_version: 'v1' })");
    assert.strictEqual(env.run('pwaUpdateManager.initialAssetVersion'), 'v1');
  }

  // 3. instance_id restart updates initialInstanceId (no 5s storm)
  {
    const env = createDisplayEnv({ initialController: {} });
    env.loadScripts();
    for (const fn of (env.windowListeners.load || [])) fn();
    await env.flushMicrotasks();
    env.run("pwaUpdateManager.handleServerStatus({ instance_id: 'srv-1', display_asset_version: 'v1' })");
    assert.strictEqual(env.swUpdateCalls.length, 0);
    env.run("pwaUpdateManager.handleServerStatus({ instance_id: 'srv-2', display_asset_version: 'v1' })");
    assert.strictEqual(env.run('pwaUpdateManager.initialInstanceId'), 'srv-2');
    assert.strictEqual(env.swUpdateCalls.length, 1);
    env.run("pwaUpdateManager.handleServerStatus({ instance_id: 'srv-2', display_asset_version: 'v1' })");
    assert.strictEqual(env.swUpdateCalls.length, 1, 'should not storm reg.update() on repeat status');
  }

  // 4. reg.update() rejection & sync throw reset state = 'up_to_date' & clear pollTimer
  {
    const env = createDisplayEnv({ initialController: {} });
    const skipPosts = [];
    env.mockReg.waiting = { postMessage: (m) => skipPosts.push(m) };
    env.loadScripts();
    for (const fn of (env.windowListeners.load || [])) fn();
    await env.flushMicrotasks();
    skipPosts.length = 0;

    env.run("pwaUpdateManager.handleServerStatus({ instance_id: 'srv-1', display_asset_version: 'v1' })");
    env.mockReg.update = () => Promise.reject(new Error('offline'));
    env.run("pwaUpdateManager.handleServerStatus({ instance_id: 'srv-1', display_asset_version: 'v2' })");
    await env.flushMicrotasks();
    assert.strictEqual(skipPosts.length, 0, 'must not post SKIP_WAITING on rejection');
    assert.strictEqual(env.run('pwaUpdateManager.state'), 'up_to_date');
    assert.strictEqual(env.run('pwaUpdateManager.pollTimer'), null);
    assert.strictEqual(env.reloadCalls.length, 0);

    // Sync throw also recovers
    env.mockReg.update = () => { throw new Error('sync fail'); };
    env.run("pwaUpdateManager.handleServerStatus({ instance_id: 'srv-1', display_asset_version: 'v2' })");
    await env.flushMicrotasks();
    assert.strictEqual(env.run('pwaUpdateManager.state'), 'up_to_date');

    // Restore reg.update and retry
    env.mockReg.update = () => { env.swUpdateCalls.push(1); return Promise.resolve(true); };
    env.run("pwaUpdateManager.handleServerStatus({ instance_id: 'srv-1', display_asset_version: 'v2' })");
    await env.flushMicrotasks();
    assert.strictEqual(skipPosts.length, 1);
    assert.strictEqual(env.run('pwaUpdateManager.state'), 'syncing_sw');
  }

  // 5. Shift+Reload (!hadInitialController) syncing_sw does not deadlock
  {
    const env = createDisplayEnv({ initialController: null });
    const skipPosts = [];
    env.loadScripts();
    assert.strictEqual(env.run('pwaUpdateManager.hadInitialController'), false);
    for (const fn of (env.windowListeners.load || [])) fn();
    await env.flushMicrotasks();

    env.run("pwaUpdateManager.handleServerStatus({ instance_id: 'srv-1', display_asset_version: 'v1' })");
    const installing = {
      state: 'installing',
      _listeners: {},
      addEventListener(t, fn) { (this._listeners[t] = this._listeners[t] || []).push(fn); },
      setState(s) {
        this.state = s;
        for (const fn of (this._listeners.statechange || [])) fn();
      },
    };
    env.mockReg.update = () => {
      env.mockReg.installing = installing;
      env.mockReg.dispatchEvent({ type: 'updatefound' });
      env.mockReg.waiting = { postMessage: (m) => skipPosts.push(m) };
      installing.setState('installed');
      return Promise.resolve(true);
    };
    env.run("pwaUpdateManager.handleServerStatus({ instance_id: 'srv-1', display_asset_version: 'v2' })");
    await env.flushMicrotasks();
    assert(skipPosts.some((m) => m.type === 'SKIP_WAITING'), 'expected SKIP_WAITING during syncing_sw');
    for (const fn of (env.swContainerListeners.controllerchange || [])) fn();
    assert.strictEqual(env.run('pwaUpdateManager.state'), 'ready_for_idle');
  }

  // 5b. Pre-existing reg.installing at register() resolution transitions cleanly out of syncing_sw
  {
    const env = createDisplayEnv({ initialController: null });
    const skipPosts = [];
    const preExistingInstalling = {
      state: 'installing',
      _listeners: {},
      addEventListener(t, fn) { (this._listeners[t] = this._listeners[t] || []).push(fn); },
      setState(s) {
        this.state = s;
        for (const fn of (this._listeners.statechange || [])) fn();
      },
    };
    env.mockReg.installing = preExistingInstalling;
    env.loadScripts();
    for (const fn of (env.windowListeners.load || [])) fn();
    await env.flushMicrotasks();

    env.run("pwaUpdateManager.handleServerStatus({ instance_id: 'srv-1', display_asset_version: 'v1' })");
    env.mockReg.update = () => Promise.resolve(true);
    env.run("pwaUpdateManager.handleServerStatus({ instance_id: 'srv-1', display_asset_version: 'v2' })");
    assert.strictEqual(env.run('pwaUpdateManager.state'), 'syncing_sw');

    // No updatefound fired; pre-existing installing listener must handle installed -> SKIP_WAITING -> controllerchange
    env.mockReg.installing = null;
    env.mockReg.waiting = { postMessage: (m) => skipPosts.push(m) };
    preExistingInstalling.setState('installed');
    assert(skipPosts.some((m) => m.type === 'SKIP_WAITING'), 'expected SKIP_WAITING from pre-existing installing');
    for (const fn of (env.swContainerListeners.controllerchange || [])) fn();
    assert.strictEqual(env.run('pwaUpdateManager.state'), 'ready_for_idle');

    // Also verify pre-existing reg.installing reaching redundant exits syncing_sw directly
    const env2 = createDisplayEnv({ initialController: null });
    const preExisting2 = {
      state: 'installing',
      _listeners: {},
      addEventListener(t, fn) { (this._listeners[t] = this._listeners[t] || []).push(fn); },
      setState(s) {
        this.state = s;
        for (const fn of (this._listeners.statechange || [])) fn();
      },
    };
    env2.mockReg.installing = preExisting2;
    env2.loadScripts();
    for (const fn of (env2.windowListeners.load || [])) fn();
    await env2.flushMicrotasks();
    env2.run("pwaUpdateManager.handleServerStatus({ instance_id: 'srv-1', display_asset_version: 'v1' })");
    env2.mockReg.update = () => Promise.resolve(true);
    env2.run("pwaUpdateManager.handleServerStatus({ instance_id: 'srv-1', display_asset_version: 'v2' })");
    assert.strictEqual(env2.run('pwaUpdateManager.state'), 'syncing_sw');
    preExisting2.setState('redundant');
    assert.strictEqual(env2.run('pwaUpdateManager.state'), 'ready_for_idle');
  }

  // 6. 0-15s reload jitter & cancellation on blocker
  {
    const env = createDisplayEnv({ randomFn: () => 0.5 });
    env.loadScripts();
    env.run(`
      navigator.onLine = true;
      ws.readyState = 1;
      wordStreamQueue = [];
      interimText = ''; pendingInterimText = null;
      lastCaptionActivityAt = Date.now() - 30000;
      lastFinalAppendedAt = Date.now() - 30000;
      lastAudioActivityAt = 0;
      lastUserActivityAt = Date.now() - 30000;
      autoScroll = true; missedSentencesWhileScrolledUp = 0;
      document.hidden = false;
      sessionStorage.clear();
      pwaUpdateManager.state = 'ready_for_idle';
    `);
    assert.strictEqual(env.run('pwaUpdateManager.maybeReloadIfIdle()'), false);
    assert.strictEqual(env.reloadCalls.length, 0);
    assert.strictEqual(env.activeTimeouts.size, 1);
    const firstTimer = Array.from(env.activeTimeouts.values())[0];
    assert.strictEqual(firstTimer.ms, 7500);

    // Calling again does not double-schedule
    env.run('pwaUpdateManager.maybeReloadIfIdle()');
    assert.strictEqual(env.activeTimeouts.size, 1);

    // Blocker cancels timer and prevents reload even if callback runs
    env.run("interimText = 'hello'");
    env.run('pwaUpdateManager.maybeReloadIfIdle()');
    assert.strictEqual(env.activeTimeouts.size, 0);
    firstTimer.fn();
    assert.strictEqual(env.reloadCalls.length, 0);
    assert.strictEqual(env.run('pwaUpdateManager.state'), 'ready_for_idle');

    // Clear blocker, re-schedule, flush timer
    env.run("interimText = ''");
    env.run('pwaUpdateManager.maybeReloadIfIdle()');
    assert.strictEqual(env.activeTimeouts.size, 1);
    const secondTimer = Array.from(env.activeTimeouts.values())[0];
    secondTimer.fn();
    assert.strictEqual(env.reloadCalls.length, 1);
    assert.strictEqual(env.run('pwaUpdateManager.state'), 'reloading');
  }

  // 7. R1.2a + R3.2: /ws snapshot/status badge rendering (PAUSED, DOWNLOADING..., LIVE, offline cleanup)
  {
    const env = createDisplayEnv();
    env.loadScripts();
    await env.run(`ws.onmessage({ data: JSON.stringify({
      type: 'snapshot',
      lines: [],
      status: {
        engine: 'gemini_live',
        engine_name: 'Gemini Live',
        is_running: false,
        is_switching_engine: false,
        instance_id: 'i1',
        display_asset_version: 'v1',
        display_url: 'http://192.168.1.50:8765/display',
      }
    }) })`);
    assert(env.documentMock.getElementById('statusText').innerHTML.includes('PAUSED'));
    assert.strictEqual(env.documentMock.getElementById('statusPill').style.color, '#94A3B8');
    assert.strictEqual(env.run('displayLanUrl'), 'http://192.168.1.50:8765/display');
    assert.strictEqual(env.run('pwaUpdateManager.initialInstanceId'), 'i1');

    // is_switching_engine overrides !is_running
    await env.run(`ws.onmessage({ data: JSON.stringify({
      type: 'status',
      engine: 'vosk',
      is_running: false,
      is_switching_engine: true,
    }) })`);
    assert(env.documentMock.getElementById('statusText').innerHTML.includes('DOWNLOADING...'));
    assert.strictEqual(env.documentMock.getElementById('statusPill').style.color, '#F59E0B');

    // LIVE when is_running: true
    await env.run(`ws.onmessage({ data: JSON.stringify({
      type: 'status',
      engine: 'vosk',
      engine_name: 'Vosk',
      is_running: true,
      is_switching_engine: false,
    }) })`);
    const liveHtml = env.documentMock.getElementById('statusText').innerHTML;
    assert(liveHtml.includes('LIVE') && liveHtml.includes('Vosk'));

    // ws.onclose clears inline styles so .offline CSS wins
    env.run('ws.onclose()');
    const pill = env.documentMock.getElementById('statusPill');
    assert(pill.classList.contains('offline'));
    assert.strictEqual(pill.style.background, '');
    assert.strictEqual(pill.style.color, '');
    assert.strictEqual(pill.style.borderColor, '');
    assert.strictEqual(pill.querySelector('.status-dot').style.background, '');
    assert.strictEqual(pill.querySelector('.status-dot').style.boxShadow, '');

    // Minimal status frames omitting model_detail, engine_name, engine fall back to 'Active' (never 'undefined')
    await env.run(`ws.onmessage({ data: JSON.stringify({
      type: 'status',
      is_running: false,
      is_switching_engine: false,
    }) })`);
    assert(pill.title.includes('Model: Active'), `expected Model: Active in paused title, got ${pill.title}`);
    assert(!pill.title.includes('undefined'), `paused title must not include undefined: ${pill.title}`);

    await env.run(`ws.onmessage({ data: JSON.stringify({
      type: 'status',
      is_running: true,
      is_switching_engine: false,
    }) })`);
    assert(pill.title.includes('Active Model: Active'), `expected Active Model: Active in live title, got ${pill.title}`);
    assert(!pill.title.includes('undefined'), `live title must not include undefined: ${pill.title}`);
  }

  console.log('R11A-R12A-R22-R32-PASSED');
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""
        proc = _run_node_vm(driver)
        self.assertEqual(proc.returncode, 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("R11A-R12A-R22-R32-PASSED", proc.stdout)


class TestFrontendR14cAndR24(unittest.TestCase):
    """R1.4c (snapshot/history/#langSelect/fallback) and R2.4 (WebAudio serialization & drift)."""

    def test_r14c_and_r24_in_vm(self):
        driver = _COMMON_VM_HARNESS + r"""
const assert = require('assert');
function eqJson(actual, expected, msg) {
  assert.deepStrictEqual(JSON.parse(JSON.stringify(actual)), expected, msg);
}

function makePcm16Base64(numSamples) {
  const buf = Buffer.alloc(numSamples * 2);
  for (let i = 0; i < numSamples; i++) buf.writeInt16LE(1000, i * 2);
  return buf.toString('base64');
}

(async () => {
  // 1. Translated snapshot replaces untranslated lines and preserves is_paragraph_start
  {
    const env = createDisplayEnv();
    env.loadScripts();
    env.run("finalSentences = ['English line']; currentLang = 'es'; hasFullHistoryLoaded = false;");
    await env.run(`ws.onmessage({ data: JSON.stringify({
      type: 'snapshot',
      translated: true,
      lines: [{ text: 'Linea 1', utterance_id: 4, seq: 9, is_paragraph_start: true }],
    }) })`);
    eqJson(env.run('finalSentences'), ['Linea 1']);
    assert.strictEqual(env.run('lastFinalUtteranceId'), 4);
    assert.strictEqual(env.run('lastSeenSeq'), 9);
    eqJson(env.run('paragraphStartFlags'), [true]);
    assert.strictEqual(env.run('paragraphStartIndices.has(0)'), true);
  }

  // 2. Translated snapshot merges without truncating 300-line history & tracks lastHistoryId separately from lastFinalUtteranceId
  {
    const env = createDisplayEnv();
    const entries25 = [];
    for (let i = 25; i >= 1; i--) {
      entries25.push({ id: i, text: 'Es line ' + i, is_paragraph_start: i === 1 });
    }
    env.setFetchHandler(async (url) => {
      if (url.startsWith('/api/history')) {
        return { ok: true, status: 200, json: async () => ({ history: entries25 }) };
      }
      return { ok: false, status: 404, json: async () => ({}) };
    });
    env.loadScripts();
    env.run("currentLang = 'es'; currentMode = 'scrollable'; lastFinalUtteranceId = 7;");
    await env.run('loadServerHistory(false)');
    assert.strictEqual(env.run('finalSentences.length'), 25);
    assert.strictEqual(env.run('lastHistoryId'), 25);
    assert.strictEqual(env.run('lastFinalUtteranceId'), 7, 'loadServerHistory must never mutate lastFinalUtteranceId');

    const lines10 = [];
    for (let i = 17; i <= 25; i++) lines10.push({ text: 'Es line ' + i });
    lines10.push({ text: 'Es line 26' }); // no utterance_id
    await env.run(`ws.onmessage({ data: JSON.stringify({ type: 'snapshot', translated: true, lines: ${JSON.stringify(lines10)} }) })`);
    assert.strictEqual(env.run('finalSentences.length'), 26);
    assert.strictEqual(env.run('lastHistoryId'), 25);
    assert.strictEqual(env.run('lastFinalUtteranceId'), 7);
  }

  // 2b. Server restart (instance_id change) with hasFullHistoryLoaded === true resets lastSeenSeq & lastFinalUtteranceId
  for (const restartLines of [[], [{ text: 'Disk history line', is_final: true, timestamp: 1234 }]]) {
    const env = createDisplayEnv();
    env.setFetchHandler(async (url) => {
      if (url.startsWith('/api/history')) {
        return { ok: true, status: 200, json: async () => ({ history: [{ id: 10, text: 'Old line 10' }] }) };
      }
      return { ok: false, status: 404, json: async () => ({}) };
    });
    env.loadScripts();
    env.run("currentMode = 'scrollable'; currentLang = 'en';");
    await env.run('loadServerHistory(false)');
    assert.strictEqual(env.run('hasFullHistoryLoaded'), true);

    await env.run(`ws.onmessage({ data: JSON.stringify({
      type: 'snapshot',
      lines: [],
      status: { instance_id: 'srv-1', display_asset_version: 'v1' },
    }) })`);
    await env.run(`ws.onmessage({ data: JSON.stringify({
      type: 'caption',
      seq: 50,
      utterance_id: 50,
      is_final: true,
      text: 'Before restart',
    }) })`);
    assert.strictEqual(env.run('lastSeenSeq'), 50);
    assert.strictEqual(env.run('lastFinalUtteranceId'), 50);

    await env.run(`ws.onmessage({ data: JSON.stringify({
      type: 'snapshot',
      lines: ${JSON.stringify(restartLines)},
      status: { instance_id: 'srv-2', display_asset_version: 'v1' },
    }) })`);
    assert.strictEqual(env.run('lastSeenSeq'), 0);
    assert.strictEqual(env.run('lastFinalUtteranceId'), 0);

    await env.run(`ws.onmessage({ data: JSON.stringify({
      type: 'caption',
      seq: 1,
      utterance_id: 1,
      is_final: false,
      text: 'First interim after restart',
    }) })`);
    assert.strictEqual(env.run('interimText'), 'First interim after restart');

    await env.run(`ws.onmessage({ data: JSON.stringify({
      type: 'caption',
      seq: 2,
      utterance_id: 1,
      is_final: true,
      text: 'First caption after restart',
    }) })`);
    assert(env.run('finalSentences').includes('First caption after restart'), 'expected caption seq 2 after restart');
  }

  // 3. Final caption fallback checks translated === false, legacy !original_text, and lang-change race
  {
    const env = createDisplayEnv();
    const translateRequests = [];
    let releasePendingTranslate = null;
    env.setFetchHandler(async (url) => {
      if (url.startsWith('/api/translate')) {
        translateRequests.push(url);
        if (url.includes('Race')) {
          await new Promise((resolve) => { releasePendingTranslate = resolve; });
          return { ok: true, status: 200, json: async () => ({ translated: 'Carrera ES' }) };
        }
        return { ok: true, status: 200, json: async () => ({ translated: 'Traducido' }) };
      }
      return { ok: false, status: 404, json: async () => ({}) };
    });
    env.loadScripts();
    env.run("currentLang = 'es'; finalSentences = [];");

    // 3a. translated: false WITH original_text -> triggers /api/translate
    await env.run(`ws.onmessage({ data: JSON.stringify({ type: 'caption', seq: 1, utterance_id: 1, is_final: true, text: 'Fallback 1', original_text: 'Fallback 1', translated: false }) })`);
    // 3b. legacy: neither translated nor original_text -> triggers /api/translate
    await env.run(`ws.onmessage({ data: JSON.stringify({ type: 'caption', seq: 2, utterance_id: 2, is_final: true, text: 'Fallback 2' }) })`);
    // 3c. translated: true -> skips /api/translate
    await env.run(`ws.onmessage({ data: JSON.stringify({ type: 'caption', seq: 3, utterance_id: 3, is_final: true, text: 'Ya traducido 3', translated: true }) })`);
    // 3d. legacy: original_text present, translated omitted -> skips /api/translate
    await env.run(`ws.onmessage({ data: JSON.stringify({ type: 'caption', seq: 4, utterance_id: 4, is_final: true, text: 'Ya traducido 4', original_text: 'Already 4' }) })`);
    assert.strictEqual(translateRequests.length, 2);

    // 3e. Lang switch while /api/translate is pending drops stale translation
    const pendingPromise = env.run(`ws.onmessage({ data: JSON.stringify({ type: 'caption', seq: 5, utterance_id: 5, is_final: true, text: 'Race source', translated: false }) })`);
    await env.flushMicrotasks();
    env.run("currentLang = 'fr'");
    releasePendingTranslate();
    await pendingPromise;
    assert(!env.run('finalSentences').includes('Carrera ES'), 'stale es translation must not append after switching to fr');
  }

  // 4. loadServerHistory(forceSync) since_id, limit=300, tail-merge, and empty-history awaitingLangSnapshot reset
  {
    const env = createDisplayEnv();
    const seenUrls = [];
    let nextResponse = { history: [] };
    env.setFetchHandler(async (url) => {
      if (url.startsWith('/api/history')) seenUrls.push(url);
      return { ok: true, status: 200, json: async () => nextResponse };
    });
    env.loadScripts();
    await env.flushMicrotasks();
    seenUrls.length = 0;
    env.run("currentMode = 'scrollable'; currentLang = 'es'; awaitingLangSnapshot = true;");
    await env.run('loadServerHistory(false)');
    assert(seenUrls[0].includes('/api/history?limit=300'));
    assert(!seenUrls[0].includes('since_id='));
    assert(!seenUrls[0].includes('&since='));
    assert.strictEqual(env.run('awaitingLangSnapshot'), false, 'empty history must clear awaitingLangSnapshot');

    env.run("finalSentences = ['S1', 'S2']; paragraphStartFlags = [false, true]; lastHistoryId = 2; lastFinalUtteranceId = 1;");
    nextResponse = {
      history: [
        { id: 4, text: 'S4', is_paragraph_start: true },
        { id: 3, text: 'S3', is_paragraph_start: false },
        { id: 2, text: 'S2', is_paragraph_start: true },
      ],
    };
    await env.run('loadServerHistory(true)');
    assert(seenUrls[1].includes('limit=300'));
    assert(seenUrls[1].includes('since_id=2'));
    eqJson(env.run('finalSentences'), ['S1', 'S2', 'S3', 'S4']);
    eqJson(env.run('paragraphStartFlags'), [false, true, false, true]);
    assert.strictEqual(env.run('lastHistoryId'), 4);
    assert.strictEqual(env.run('lastFinalUtteranceId'), 1);
  }

  // 5. #langSelect uses loadServerHistory (0 /api/translate calls) and cleanly returns to en
  {
    const env = createDisplayEnv();
    const translateCalls = [];
    const historyCalls = [];
    env.setFetchHandler(async (url) => {
      if (url.startsWith('/api/translate')) {
        translateCalls.push(url);
        return { ok: true, status: 200, json: async () => ({ translated: 'x' }) };
      }
      if (url.startsWith('/api/history')) {
        historyCalls.push(url);
        if (url.includes('lang=fr')) {
          return { ok: true, status: 200, json: async () => ({ history: [{ id: 10, text: 'Bonjour' }] }) };
        }
        return { ok: true, status: 200, json: async () => ({ history: [{ id: 10, text: 'Hello' }] }) };
      }
      return { ok: false, status: 404, json: async () => ({}) };
    });
    env.loadScripts();
    const langSelect = env.documentMock.getElementById('langSelect');
    env.run(`
      currentMode = 'scrollable';
      finalSentences = Array.from({ length: 50 }, (_, i) => 'Line ' + i);
      paragraphStartFlags = new Array(50).fill(false);
    `);
    historyCalls.length = 0;

    langSelect.value = 'fr';
    await langSelect._listeners.change[0]({ target: langSelect });
    assert.strictEqual(translateCalls.length, 0);
    assert.strictEqual(historyCalls.length, 1);
    assert(historyCalls[0].includes('limit=300'));
    assert(historyCalls[0].includes('lang=fr'));
    eqJson(env.run('finalSentences'), ['Bonjour']);
    assert(env.wsInstances[env.wsInstances.length - 1].url.includes('lang=fr'));

    langSelect.value = 'en';
    await langSelect._listeners.change[0]({ target: langSelect });
    assert.strictEqual(translateCalls.length, 0);
    assert.strictEqual(historyCalls.length, 2);
    assert(!historyCalls[1].includes('lang='));
    eqJson(env.run('finalSentences'), ['Hello']);
    assert(env.wsInstances[env.wsInstances.length - 1].url.includes('lang=en'));
  }

  // 6. R2.4: playPcm24kBase64 serializes concurrent resume(), raises re-anchor to 4.0s, caps lookahead at 4.5s
  {
    const env = createDisplayEnv();
    const startTimes = [];
    const resumeResolvers = [];
    class MockAudioContext {
      constructor() {
        this.currentTime = 10.0;
        this.state = 'suspended';
        this.destination = {};
      }
      resume() {
        return new Promise((resolve) => {
          resumeResolvers.push(() => {
            this.state = 'running';
            resolve();
          });
        });
      }
      createBuffer(ch, len, sr) {
        return {
          duration: len / sr,
          copyToChannel() {},
        };
      }
      createBufferSource() {
        return {
          buffer: null,
          connect() {},
          start(t) { startTimes.push(Number(t.toFixed(4))); },
        };
      }
      close() { this.state = 'closed'; }
    }
    env.sandbox.window.AudioContext = MockAudioContext;
    env.loadScripts();

    const listenPromise = env.run('startAudioListening()');
    await env.flushMicrotasks();
    resumeResolvers.shift()(); // resolve startAudioListening resume
    await listenPromise;

    const pcm1s = makePcm16Base64(24000);
    // Queue 2 chunks while context temporarily suspended to test out-of-order resume serialization
    env.run("audioCtx.state = 'suspended'");
    await env.run(`ws.onmessage({ data: JSON.stringify({ type: 'translated_audio', data: '${pcm1s}' }) })`);
    await env.run(`ws.onmessage({ data: JSON.stringify({ type: 'translated_audio', data: '${pcm1s}' }) })`);
    await env.flushMicrotasks();
    assert.strictEqual(resumeResolvers.length, 1, 'second chunk must wait behind audioPlayChain');
    resumeResolvers.shift()();
    await env.flushMicrotasks();
    assert.deepStrictEqual(startTimes, [10.0, 11.0]);

    // Test 4.0s re-anchor threshold & 4.5s lookahead cap
    const pcm1200ms = makePcm16Base64(28800);
    env.run(`playPcm24kBase64('${pcm1200ms}')`); // 12.0 -> 13.2 (<= 14.0)
    env.run(`playPcm24kBase64('${pcm1200ms}')`); // 13.2 -> 14.4 (<= 14.0? 13.2 <= 14.0, capped at 14.4)
    env.run(`playPcm24kBase64('${pcm1200ms}')`); // 14.4 > 14.0 -> re-anchors to 10.02 -> 11.22
    await env.flushMicrotasks();
    assert.deepStrictEqual(startTimes, [10.0, 11.0, 12.0, 13.2, 10.02]);

    // Test lookahead cap at 4.5s
    startTimes.length = 0;
    env.run('nextAudioTime = 13.8');
    env.run(`playPcm24kBase64('${pcm1200ms}')`); // 13.8 + 1.2 = 15.0 -> capped at 14.5
    await env.flushMicrotasks();
    assert.strictEqual(startTimes[0], 13.8);
    assert.strictEqual(Number(env.run('nextAudioTime').toFixed(4)), 14.5);
  }

  // 7. R2.4: stopAudioPlayback() and mute abort queued playPcm24kBase64 chunks
  {
    const env = createDisplayEnv();
    const startTimes = [];
    const resumeResolvers = [];
    class MockAudioContext {
      constructor() {
        this.currentTime = 5.0;
        this.state = 'running';
        this.destination = {};
      }
      resume() {
        return new Promise((resolve) => {
          resumeResolvers.push(() => {
            this.state = 'running';
            resolve();
          });
        });
      }
      createBuffer(ch, len, sr) { return { duration: len / sr, copyToChannel() {} }; }
      createBufferSource() {
        return { buffer: null, connect() {}, start(t) { startTimes.push(t); } };
      }
      close() { this.state = 'closed'; }
    }
    env.sandbox.window.AudioContext = MockAudioContext;
    env.loadScripts();
    await env.run('startAudioListening()');

    const pcm1s = makePcm16Base64(24000);
    env.run("audioCtx.state = 'suspended'");
    env.run(`playPcm24kBase64('${pcm1s}')`);
    env.run(`playPcm24kBase64('${pcm1s}')`);
    await env.flushMicrotasks();
    env.run('stopAudioPlayback()');
    while (resumeResolvers.length) resumeResolvers.shift()();
    await env.flushMicrotasks();
    assert.strictEqual(startTimes.length, 0);

    // Subtest: mute button aborts queued chunks
    await env.run('startAudioListening()');
    env.run("audioCtx.state = 'suspended'");
    env.run(`playPcm24kBase64('${pcm1s}')`);
    await env.flushMicrotasks();
    const btn = env.documentMock.getElementById('audioListenBtn');
    await btn._listeners.click[0](); // mute
    while (resumeResolvers.length) resumeResolvers.shift()();
    await env.flushMicrotasks();
    assert.strictEqual(startTimes.length, 0);
  }

  console.log('R14C-R24-PASSED');
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""
        proc = _run_node_vm(driver)
        self.assertEqual(proc.returncode, 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("R14C-R24-PASSED", proc.stdout)


class TestFrontendR23R33R34bR15b(unittest.TestCase):
    """R2.3, R3.3, R3.4b, and R1.5b verification."""

    def test_display_css_standalone_top_cascade_and_compact_landscape(self):
        css = (STATIC_DIR / "display.css").read_text(encoding="utf-8")
        supports_idx = css.find("@supports (-webkit-touch-callout: none)")
        self.assertGreater(supports_idx, 0)
        before_supports = css[:supports_idx]
        self.assertIn(".top-toggle-btn {", before_supports)
        self.assertIn(".welcome-banner {", before_supports)
        self.assertIn(".audio-listen-banner {", before_supports)

        supports_end = css.find("\n/* ---", supports_idx)
        supports_block = css[supports_idx:supports_end] if supports_end > supports_idx else css[supports_idx:]
        after_supports = css[supports_end:] if supports_end > supports_idx else ""
        self.assertNotIn(".top-toggle-btn {", after_supports)
        self.assertNotIn(".header-bar {", after_supports)
        self.assertIn("@media (display-mode: standalone)", supports_block)
        self.assertIn("--standalone-top: max(26px, env(safe-area-inset-top, 26px));", supports_block)
        self.assertIn(".top-toggle-btn", supports_block)
        self.assertIn(".audio-listen-banner", supports_block)
        self.assertIn("#welcome-banner", supports_block)
        self.assertIn("@media (display-mode: standalone) and (min-height: 551px)", supports_block)
        self.assertIn("padding-top: var(--standalone-top) !important;", supports_block)
        self.assertIn("@media (max-height: 550px)", css)

    def test_header_collapse_persisted_in_prefs_and_restored_in_vm(self):
        driver = _COMMON_VM_HARNESS + r"""
const assert = require('assert');

(async () => {
  const sharedStorage = makeStorage();

  // First load: default headerCollapsed === false
  const env1 = createDisplayEnv({ localStorage: sharedStorage });
  env1.loadScripts();
  assert.strictEqual(env1.run('DEFAULT_PREFS.headerCollapsed'), false);
  const header1 = env1.documentMock.getElementById('headerBar');
  const toggleBtn1 = env1.documentMock.getElementById('btnToggleHeader');
  const collapseBtn1 = env1.documentMock.getElementById('btnCollapseHeader');
  assert.strictEqual(header1.classList.contains('hidden'), false);

  collapseBtn1.click();
  assert.strictEqual(header1.classList.contains('hidden'), true);
  assert.strictEqual(toggleBtn1.classList.contains('visible'), true);
  assert.strictEqual(sharedStorage.getItem('voxstream_display_header_collapsed'), 'true');

  // Second load sharing storage: header starts collapsed
  const env2 = createDisplayEnv({ localStorage: sharedStorage });
  env2.loadScripts();
  const header2 = env2.documentMock.getElementById('headerBar');
  const toggleBtn2 = env2.documentMock.getElementById('btnToggleHeader');
  assert.strictEqual(header2.classList.contains('hidden'), true);
  assert.strictEqual(toggleBtn2.classList.contains('visible'), true);

  // 'h' key toggles open and persists 'false'
  for (const fn of (env2.windowListeners.keydown || [])) {
    fn({ key: 'h', target: { tagName: 'BODY' }, preventDefault() {} });
  }
  assert.strictEqual(header2.classList.contains('hidden'), false);
  assert.strictEqual(sharedStorage.getItem('voxstream_display_header_collapsed'), 'false');

  // Toggle again with 'H', then restore via btnToggleHeader
  for (const fn of (env2.windowListeners.keydown || [])) {
    fn({ key: 'H', target: { tagName: 'BODY' }, preventDefault() {} });
  }
  assert.strictEqual(header2.classList.contains('hidden'), true);
  toggleBtn2.click();
  assert.strictEqual(header2.classList.contains('hidden'), false);
  assert.strictEqual(sharedStorage.getItem('voxstream_display_header_collapsed'), 'false');

  console.log('R23-HEADER-PERSIST-PASSED');
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""
        proc = _run_node_vm(driver)
        self.assertEqual(proc.returncode, 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("R23-HEADER-PERSIST-PASSED", proc.stdout)

    def test_html_and_sw_wire_wake_lock_js(self):
        display_html = (STATIC_DIR / "display.html").read_text(encoding="utf-8")
        operator_html = (STATIC_DIR / "operator.html").read_text(encoding="utf-8")
        sw_js = (STATIC_DIR / "sw.js").read_text(encoding="utf-8")

        self.assertIn('<script src="/static/wake-lock.js"></script>', display_html)
        self.assertIn('<script src="/static/wake-lock.js"></script>', operator_html)
        self.assertNotIn("class ScreenWakeLockManager", operator_html)
        self.assertIn("'/static/wake-lock.js'", sw_js)

    def test_wake_lock_h264_fallback_display_and_operator_in_vm(self):
        driver = _COMMON_VM_HARNESS + r"""
const assert = require('assert');

(async () => {
  // 1. iPad Safari over HTTP LAN (no navigator.wakeLock): chooses H.264 mp4Video
  const env = createDisplayEnv({
    userAgent: 'Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X) AppleWebKit/605.1.15',
    maxTouchPoints: 5,
  });
  env.loadScripts(['display-state.js', 'wake-lock.js']);

  env.sandbox._badge = makeElement('span');
  env.sandbox._chk = makeElement('input');
  const displayMgr = env.run(`new ScreenWakeLockManager({
    storageKey: 'voxstream_display_keep_awake',
    storage: Prefs,
    statusBadge: _badge,
    toggleCheckbox: _chk,
  })`);
  await env.flushMicrotasks();
  assert.strictEqual(displayMgr.activeStrategy, 'media');
  assert(displayMgr.videoElement, 'videoElement created');
  assert(displayMgr.videoElement.src.startsWith('data:video/mp4;base64,'));
  assert(env.sandbox._badge.textContent.includes('LAN Keep-Alive'));

  // 'ended' event replays video
  let playCalls = 0;
  const origPlay = displayMgr.videoElement.play.bind(displayMgr.videoElement);
  displayMgr.videoElement.play = () => { playCalls++; return origPlay(); };
  displayMgr.videoElement.dispatchEvent({ type: 'ended' });
  assert.strictEqual(playCalls, 1);

  // pointerdown / touchend re-arms when video.paused === true
  displayMgr.videoElement.paused = true;
  for (const fn of (env.windowListeners.pointerdown || [])) fn();
  await env.flushMicrotasks();
  assert.strictEqual(playCalls, 2);

  displayMgr.videoElement.paused = true;
  for (const fn of (env.windowListeners.touchend || [])) fn();
  await env.flushMicrotasks();
  assert.strictEqual(playCalls, 3);

  // setEnabled(false) releases and persists
  displayMgr.setEnabled(false);
  assert.strictEqual(displayMgr.activeStrategy, 'none');
  assert.strictEqual(env.sandbox.localStorage.getItem('voxstream_display_keep_awake'), 'false');
  assert(env.sandbox._badge.textContent.includes('Disabled'));

  // 2. Operator mode (localStorage, null statusBadge/toggleCheckbox, onToggle, onUpdateUI, non-Promise play mock)
  const opBtn = makeElement('button');
  const uiStates = [];
  const toggles = [];
  const origCreate = env.documentMock.createElement.bind(env.documentMock);
  env.documentMock.createElement = (tag) => {
    const el = origCreate(tag);
    if (tag === 'video') {
      el.play = () => { el.paused = false; }; // non-Promise mock
    }
    return el;
  };
  env.sandbox._opBtn = opBtn;
  env.sandbox._onToggle = (v) => toggles.push(v);
  env.sandbox._onUpdateUI = (st) => uiStates.push(st);
  const opMgr = env.run(`new ScreenWakeLockManager({
    storageKey: 'voxstream_operator_keep_awake',
    storage: localStorage,
    statusBadge: null,
    toggleCheckbox: null,
    toggleBtn: _opBtn,
    onToggle: _onToggle,
    onUpdateUI: _onUpdateUI,
  })`);
  await env.flushMicrotasks();
  assert.strictEqual(opMgr.activeStrategy, 'media');
  assert.strictEqual(uiStates[uiStates.length - 1].activeStrategy, 'media');
  opBtn.click();
  assert.deepStrictEqual(JSON.parse(JSON.stringify(toggles)), [false]);
  assert.strictEqual(env.sandbox.localStorage.getItem('voxstream_operator_keep_awake'), 'false');

  console.log('R33-WAKELOCK-PASSED');
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""
        proc = _run_node_vm(driver)
        self.assertEqual(proc.returncode, 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("R33-WAKELOCK-PASSED", proc.stdout)

    def test_display_features_safe_without_wake_lock_js(self):
        driver = _COMMON_VM_HARNESS + r"""
const assert = require('assert');
const env = createDisplayEnv();
env.loadScripts([
  'display-state.js',
  'display-i18n.js',
  'display-renderer.js',
  'display-features.js',
  'display-settings.js',
  'display-ws.js',
]);
assert.strictEqual(env.run('screenWakeManager'), null);
console.log('SAFE-WITHOUT-WAKELOCK-PASSED');
"""
        proc = _run_node_vm(driver)
        self.assertEqual(proc.returncode, 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("SAFE-WITHOUT-WAKELOCK-PASSED", proc.stdout)

    def test_lang_select_and_ui_localizations_parity_and_audio_banner(self):
        display_html = (STATIC_DIR / "display.html").read_text(encoding="utf-8")
        select_match = re.search(
            r'<select[^>]*id="langSelect"[^>]*>(.*?)</select>', display_html, re.S
        )
        self.assertIsNotNone(select_match)
        html_langs = re.findall(r'<option value="([^"]+)"', select_match.group(1))
        self.assertIn("he", html_langs)

        driver = _COMMON_VM_HARNESS + r"""
const env = createDisplayEnv();
env.loadScripts(['display-i18n.js']);
console.log(JSON.stringify(env.run('UI_LOCALIZATIONS')));
"""
        proc = _run_node_vm(driver)
        self.assertEqual(proc.returncode, 0, f"STDERR:\n{proc.stderr}")
        localizations = json.loads(proc.stdout.strip())

        self.assertEqual(set(html_langs), set(localizations.keys()))
        self.assertEqual(len(localizations), 20)
        en_keys = set(localizations["en"].keys())
        for locale, mapping in localizations.items():
            self.assertEqual(set(mapping.keys()), en_keys, f"Key mismatch in locale {locale}")
            banner = mapping.get("audio_banner", "")
            self.assertTrue(isinstance(banner, str) and len(banner.strip()) > 0, f"Empty audio_banner in {locale}")
            self.assertNotIn("{", banner)
            self.assertNotIn("%s", banner)

    def test_operator_auth_headers_prompt_recovery_and_ws_in_vm(self):
        operator_html = (STATIC_DIR / "operator.html").read_text(encoding="utf-8")
        scripts = re.findall(r"<script>(.*?)</script>", operator_html, re.S)
        self.assertTrue(scripts)
        inline_script = scripts[-1]

        driver = _COMMON_VM_HARNESS + r"""
const assert = require('assert');
const opScript = fs.readFileSync(process.argv[3], 'utf-8');

(async () => {
  const env = createDisplayEnv({ localStorageSeed: { voxstream_operator_keep_awake: 'false' } });

  // Prepare operator.html DOM elements before executing inline script
  const pill1 = makeElement('button');
  pill1.className = 'engine-pill';
  pill1.dataset.engine = 'vosk';
  pill1.textContent = 'Vosk';
  env.documentMock.querySelectorAll = (sel) => (sel === '.engine-pill' ? [pill1] : []);

  const promptResponses = [];
  const promptMessages = [];
  const nativeCalls = [];
  let nativeResponder = async (url, opts) => ({ ok: true, status: 200, json: async () => ({ is_running: true, engine: 'vosk', context: {} }) });

  env.sandbox.prompt = (msg) => {
    promptMessages.push(msg);
    return promptResponses.length ? promptResponses.shift() : null;
  };
  env.sandbox.window.fetch = async (url, opts) => {
    nativeCalls.push({ url, headers: (opts && opts.headers) || {} });
    return nativeResponder(url, opts);
  };
  env.sandbox.fetch = env.sandbox.window.fetch;

  env.loadScripts(['wake-lock.js']);
  vm.runInContext(opScript, env.sandbox, { filename: 'operator-inline.js' });
  await env.flushMicrotasks();

  // Initial WS should not include api_key when storage empty
  assert.strictEqual(env.wsInstances.length, 1);
  assert(!env.wsInstances[0].url.includes('api_key='));

  // 1. User cancels 401 prompt -> authPromptShown recovers; wrong initial credential is NOT persisted
  nativeResponder = async () => ({ ok: false, status: 401, json: async () => ({}) });
  promptResponses.push(null, 'wrong-initial-key', 'pin-1234');
  let res1 = await env.sandbox.window.fetch('/api/control/toggle', { method: 'POST' });
  assert.strictEqual(res1.status, 401);
  assert.strictEqual(promptMessages.length, 1);
  assert(promptMessages[0].includes('Operator PIN'), 'prompt must mention Operator PIN');

  // Unverified wrong credential on initial 401 prompt MUST NOT be saved to localStorage
  let resWrongInitial = await env.sandbox.window.fetch('/api/control/toggle', { method: 'POST' });
  assert.strictEqual(resWrongInitial.status, 401);
  assert.strictEqual(promptMessages.length, 2);
  assert.strictEqual(env.sandbox.localStorage.getItem('voxstream_api_key'), null);
  assert.strictEqual(env.wsInstances.length, 1, 'controlWs must not reconnect on unverified wrong key');

  // Subsequent 401 succeeds on retry with pin-1234 -> saves key & reconnects controlWs
  let attempt = 0;
  nativeResponder = async (url, opts) => {
    attempt++;
    if (attempt === 1) return { ok: false, status: 401, json: async () => ({}) };
    return { ok: true, status: 200, json: async () => ({ is_running: true }) };
  };
  let res2 = await env.sandbox.window.fetch('/api/control/toggle', { method: 'POST' });
  assert.strictEqual(res2.status, 200);
  assert.strictEqual(promptMessages.length, 3, 'authPromptShown must reset in finally after prompt');
  assert.strictEqual(env.sandbox.localStorage.getItem('voxstream_api_key'), 'pin-1234');
  assert.strictEqual(nativeCalls[nativeCalls.length - 1].headers.Authorization, 'Bearer pin-1234');
  assert.strictEqual(nativeCalls[nativeCalls.length - 1].headers['X-API-Key'], 'pin-1234');
  assert(env.wsInstances.length >= 2, 'controlWs must reconnect on credential update');
  assert(env.wsInstances[env.wsInstances.length - 1].url.includes('api_key=pin-1234'));

  // 2. Admin-only POST /api/config 401 with wrong retry MUST NOT clobber valid operator_pin
  nativeResponder = async () => ({ ok: false, status: 401, json: async () => ({}) });
  promptResponses.push('wrong-admin-key');
  await pill1._listeners.click[0]({ stopPropagation() {} });
  await env.flushMicrotasks();
  assert.strictEqual(env.sandbox.localStorage.getItem('voxstream_api_key'), 'pin-1234');
  const toasts = env.documentMock.getElementById('toast-container').children.map((c) => c.textContent);
  assert(toasts.some((t) => t.includes('Admin API key required')), 'expected admin API key toast on 401');

  console.log('R15B-OPERATOR-AUTH-PASSED');
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as op_file:
            op_file.write(inline_script)
            op_path = op_file.name
        try:
            proc = _run_node_vm(driver, op_path)
        finally:
            try:
                Path(op_path).unlink()
            except OSError:
                pass
        self.assertEqual(proc.returncode, 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("R15B-OPERATOR-AUTH-PASSED", proc.stdout)

    def test_overlay_control_ws_preserved(self):
        overlay_js = (STATIC_DIR / "overlay.js").read_text(encoding="utf-8")
        self.assertIn("/api/control/ws", overlay_js)
        self.assertIn('msg.type === "config_updated"', overlay_js)

    def test_fix1_and_fix4_display_history_id_and_reconnect_ordering_in_vm(self):
        driver = _COMMON_VM_HARNESS + r"""
const assert = require('assert');
function eqJson(actual, expected, msg) {
  assert.deepStrictEqual(JSON.parse(JSON.stringify(actual)), expected, msg);
}

(async () => {
  // 1. Same-day restart: disk history has id=50 (no utterance_id); new live utterances start at utterance_id=1
  {
    const env = createDisplayEnv();
    const seenUrls = [];
    env.setFetchHandler(async (url) => {
      seenUrls.push(url);
      if (url.startsWith('/api/history')) {
        return { ok: true, status: 200, json: async () => ({ history: [{ id: 50, text: 'Line 50' }] }) };
      }
      return { ok: false, status: 404, json: async () => ({}) };
    });
    env.loadScripts();
    env.run("currentMode = 'scrollable'; currentLang = 'en';");
    await env.run('loadServerHistory(false)');
    assert.strictEqual(env.run('lastHistoryId'), 50);
    assert.strictEqual(env.run('lastFinalUtteranceId'), 0);

    await env.run(`ws.onmessage({ data: JSON.stringify({
      type: 'snapshot',
      lines: [{ text: 'Line 50', history_id: 50, is_final: true }],
      status: { instance_id: 'srv-1', display_asset_version: 'v1' },
    }) })`);
    await env.run(`ws.onmessage({ data: JSON.stringify({
      type: 'caption', seq: 9, utterance_id: 9, history_id: 50, is_final: true, text: 'Line 50'
    }) })`);
    assert.strictEqual(env.run('lastFinalUtteranceId'), 9);

    // Same-day server restart: snapshot comes from self.history with history_id=50 and NO utterance_id
    await env.run(`ws.onmessage({ data: JSON.stringify({
      type: 'snapshot',
      lines: [{ text: 'Line 50', history_id: 50, is_final: true }],
      status: { instance_id: 'srv-2', display_asset_version: 'v1' },
    }) })`);
    assert.strictEqual(env.run('lastHistoryId'), 50);
    assert.strictEqual(env.run('lastFinalUtteranceId'), 0, 'restart disk snapshot must reset lastFinalUtteranceId to 0');

    // Live interim with utterance_id=1 must NOT be dropped even though lastHistoryId=50
    await env.run(`ws.onmessage({ data: JSON.stringify({
      type: 'caption', seq: 1, utterance_id: 1, is_final: false, text: 'One two three live'
    }) })`);
    assert.strictEqual(env.run('interimText'), 'One two three live');

    await env.run(`ws.onmessage({ data: JSON.stringify({
      type: 'caption', seq: 2, utterance_id: 1, history_id: 51, is_final: true, text: 'Live final 51'
    }) })`);
    assert.strictEqual(env.run('lastFinalUtteranceId'), 1);
    assert.strictEqual(env.run('lastHistoryId'), 51);

    seenUrls.length = 0;
    await env.run('loadServerHistory(true)');
    assert(seenUrls[0].includes('since_id=51'), `expected since_id=51, got ${seenUrls[0]}`);
  }

  // 2. Reconnect loadServerHistory(true) vs /ws snapshot tail-merge ordering race
  {
    const env = createDisplayEnv();
    let releaseHistoryFetch = null;
    env.setFetchHandler(async (url) => {
      if (url.startsWith('/api/history')) {
        return await new Promise((resolve) => {
          releaseHistoryFetch = () => resolve({
            ok: true,
            status: 200,
            json: async () => ({
              history: [
                { id: 5, text: 'S5' },
                { id: 4, text: 'S4' },
                { id: 3, text: 'S3' },
              ],
            }),
          });
        });
      }
      return { ok: false, status: 404, json: async () => ({}) };
    });
    env.loadScripts();
    env.run(`
      currentMode = 'scrollable';
      currentLang = 'en';
      hasFullHistoryLoaded = true;
      historyLoadedLang = 'en';
      finalSentences = ['S1', 'S2'];
      paragraphStartFlags = [false, false];
      lastHistoryId = 2;
      hasConnectedOnce = true;
    `);
    env.run('ws.onopen()');
    await env.flushMicrotasks();
    assert.strictEqual(env.run('forceSyncInFlight'), true);

    // Snapshot arrives BEFORE /api/history resolves, containing overlapping S4..S5 and newer S6
    await env.run(`ws.onmessage({ data: JSON.stringify({
      type: 'snapshot',
      lines: [
        { text: 'S4', history_id: 4, is_final: true },
        { text: 'S5', history_id: 5, is_final: true },
        { text: 'S6', history_id: 6, is_final: true },
      ],
    }) })`);
    eqJson(env.run('finalSentences'), ['S1', 'S2'], 'snapshot tail-merge must defer while forceSyncInFlight');
    assert.strictEqual(env.run('pendingReconnectSnapshot.length'), 3);

    releaseHistoryFetch();
    await env.flushMicrotasks(16);
    assert.strictEqual(env.run('forceSyncInFlight'), false);
    assert.strictEqual(env.run('pendingReconnectSnapshot'), null);
    eqJson(env.run('finalSentences'), ['S1', 'S2', 'S3', 'S4', 'S5', 'S6']);
    assert.strictEqual(env.run('lastHistoryId'), 6);
  }

  console.log('FIX1-FIX4-DISPLAY-PASSED');
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""
        proc = _run_node_vm(driver)
        self.assertEqual(proc.returncode, 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("FIX1-FIX4-DISPLAY-PASSED", proc.stdout)

    def test_fix2_and_fix3_overlay_and_dashboard_auth_in_vm(self):
        driver = _COMMON_VM_HARNESS + r"""
const assert = require('assert');

(async () => {
  // 1. overlay.js without ?api_key= or ?pin= skips /api/control/ws and applies config_updated from /ws?role=caption
  {
    const env = createDisplayEnv({ search: '' });
    env.setFetchHandler(async (url) => {
      if (url === '/api/config') {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            overlay: { font_size: '42px', max_lines: 2 },
            bible: { show_on_stream_overlay: false },
          }),
        };
      }
      return { ok: false, status: 404, json: async () => ({}) };
    });
    env.loadScripts(['overlay.js']);
    for (const fn of (env.windowListeners.DOMContentLoaded || [])) {
      await fn();
    }
    assert.strictEqual(env.wsInstances.length, 1, 'should only open caption WS when no credentials in search');
    assert(env.wsInstances[0].url.includes('/ws?lang=en&role=caption'));
    assert.strictEqual(env.documentMock.documentElement.style.getPropertyValue('--font-size'), '42px');
    assert.strictEqual(env.run('config.show_bible_on_stream'), false);

    env.wsInstances[0].onmessage({
      data: JSON.stringify({
        type: 'config_updated',
        config: {
          overlay: { font_size: '64px', max_lines: 3 },
          bible: { show_on_stream_overlay: true },
        },
      }),
    });
    assert.strictEqual(env.documentMock.documentElement.style.getPropertyValue('--font-size'), '64px');
    assert.strictEqual(env.run('config.max_lines'), 3);
    assert.strictEqual(env.run('config.show_bible_on_stream'), true);
  }

  // 2. overlay.js WITH ?api_key= opens /api/control/ws?api_key=...
  {
    const env = createDisplayEnv({ search: '?api_key=obs-secret&lang=es' });
    env.setFetchHandler(async () => ({ ok: true, status: 200, json: async () => ({}) }));
    env.loadScripts(['overlay.js']);
    for (const fn of (env.windowListeners.DOMContentLoaded || [])) {
      await fn();
    }
    assert.strictEqual(env.wsInstances.length, 2);
    assert(env.wsInstances[0].url.includes('/ws?lang=es&role=caption'));
    assert(env.wsInstances[1].url.includes('/api/control/ws?api_key=obs-secret'));
  }

  // 3. dashboard.js loadConfig() uses /api/config?admin=1, prompts on 401, reconnects controlWs, and refreshes admin config
  {
    const env = createDisplayEnv();
    env.windowMock.location.pathname = '/dashboard';
    const nativeCalls = [];
    const promptCalls = [];
    const prompts = ['good-admin-key'];
    env.sandbox.prompt = (msg) => {
      promptCalls.push(msg);
      return prompts.length ? prompts.shift() : null;
    };
    env.sandbox.alert = () => {};
    env.sandbox.confirm = () => false;
    env.sandbox.window.fetch = async (url, opts) => {
      nativeCalls.push({ url, headers: (opts && opts.headers) || {} });
      if (url === '/api/config?admin=1' || url === '/api/profiles') {
        const auth = opts && opts.headers && opts.headers.Authorization;
        if (auth === 'Bearer good-admin-key') {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              general: { church_name: 'Admin Waypoint' },
              overlay: {},
              api: { api_key: '•••' },
            }),
          };
        }
        return { ok: false, status: 401, json: async () => ({ error: 'Unauthorized' }) };
      }
      return { ok: true, status: 200, json: async () => ({}) };
    };
    env.sandbox.fetch = (...args) => env.sandbox.window.fetch(...args);
    env.loadScripts(['dashboard.js']);

    // Connect controlWs initially without key, then trigger /api/config?admin=1 via loadConfig()
    env.run('connectControlWs()');
    assert.strictEqual(env.wsInstances.length, 1);
    assert(!env.wsInstances[0].url.includes('api_key='));

    await env.run('loadConfig()');
    assert.strictEqual(promptCalls.length, 1);
    assert.strictEqual(env.sandbox.localStorage.getItem('voxstream_api_key'), 'good-admin-key');
    assert.strictEqual(env.wsInstances[0].closedCount, 1, 'old controlWs must close on key update');
    assert.strictEqual(env.wsInstances.length, 2, 'controlWs must reconnect on valid API key');
    assert(env.wsInstances[1].url.includes('api_key=good-admin-key'));
    assert.strictEqual(
      nativeCalls.filter((c) => c.url === '/api/config?admin=1').length,
      2,
      'loadConfig() itself must not re-fetch /api/config?admin=1 redundantly'
    );

    // Simulate another endpoint triggering 401 auth recovery -> calls loadConfig() to refresh admin settings
    env.sandbox.localStorage.removeItem('voxstream_api_key');
    prompts.push('good-admin-key');
    const profRes = await env.run("window.fetch('/api/profiles')");
    assert.strictEqual(profRes.status, 200);
    await env.flushMicrotasks(10);
    assert.strictEqual(env.wsInstances[1].closedCount, 1);
    assert.strictEqual(env.wsInstances.length, 3);
    assert(env.wsInstances[2].url.includes('api_key=good-admin-key'));
    assert.strictEqual(
      nativeCalls.filter((c) => c.url === '/api/config?admin=1').length,
      3,
      'non-config 401 recovery must trigger loadConfig() refresh'
    );
  }

  console.log('FIX2-FIX3-OVERLAY-DASHBOARD-PASSED');
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""
        proc = _run_node_vm(driver)
        self.assertEqual(proc.returncode, 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("FIX2-FIX3-OVERLAY-DASHBOARD-PASSED", proc.stdout)

    def test_overlay_preserves_final_lines_and_live_interim_in_vm(self):
        driver = _COMMON_VM_HARNESS + r"""
const assert = require('assert');

(async () => {
  // Case A: max_lines: 2, two finals arrive, then an interim arrives, then an empty interim arrives.
  // #final-lines must keep both "First line." and "Second line." throughout.
  {
    const env = createDisplayEnv({ search: '' });
    env.setFetchHandler(async (url) => {
      if (url === '/api/config') {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            overlay: { max_lines: 2, min_display_seconds: 0 },
          }),
        };
      }
      return { ok: false, status: 404, json: async () => ({}) };
    });
    env.loadScripts(['overlay.js']);
    for (const fn of (env.windowListeners.DOMContentLoaded || [])) {
      await fn();
    }

    const ws = env.wsInstances[0];
    const finalLinesEl = env.documentMock.getElementById('final-lines');

    ws.onmessage({ data: JSON.stringify({ seq: 1, utterance_id: 1, is_final: true, text: 'First line.' }) });
    ws.onmessage({ data: JSON.stringify({ seq: 2, utterance_id: 2, is_final: true, text: 'Second line.' }) });
    assert(finalLinesEl.innerHTML.includes('First line.'), 'should show First line. after 2 finals');
    assert(finalLinesEl.innerHTML.includes('Second line.'), 'should show Second line. after 2 finals');

    ws.onmessage({ data: JSON.stringify({ seq: 3, utterance_id: 3, is_final: false, text: 'Third partial' }) });
    assert(!finalLinesEl.innerHTML.includes('First line.'), 'must shift First line. out while interim is active');
    assert(finalLinesEl.innerHTML.includes('Second line.'), 'must keep Second line. while interim is active');

    ws.onmessage({ data: JSON.stringify({ seq: 4, utterance_id: 3, is_final: false, text: '' }) });
    assert(finalLinesEl.innerHTML.includes('First line.'), 'must restore First line. after empty interim');
    assert(finalLinesEl.innerHTML.includes('Second line.'), 'must keep Second line. after empty interim');
  }

  // Case B: max_lines: 2, min_display_seconds: 3.5, two finals arrive, a third final queues in
  // pendingFinalQueue, then a new utterance interim arrives ("Fourth partial"), then processPendingQueue() runs.
  // #interim-line must still contain "Fourth partial".
  {
    const env = createDisplayEnv({ search: '' });
    env.setFetchHandler(async (url) => {
      if (url === '/api/config') {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            overlay: { max_lines: 2, min_display_seconds: 3.5 },
          }),
        };
      }
      return { ok: false, status: 404, json: async () => ({}) };
    });
    env.loadScripts(['overlay.js']);
    for (const fn of (env.windowListeners.DOMContentLoaded || [])) {
      await fn();
    }

    const ws = env.wsInstances[0];
    const interimLineEl = env.documentMock.getElementById('interim-line');

    ws.onmessage({ data: JSON.stringify({ seq: 1, utterance_id: 1, is_final: true, text: 'First line.' }) });
    ws.onmessage({ data: JSON.stringify({ seq: 2, utterance_id: 2, is_final: true, text: 'Second line.' }) });
    ws.onmessage({ data: JSON.stringify({ seq: 3, utterance_id: 3, is_final: true, text: 'Third line.' }) });
    assert.strictEqual(env.run('pendingFinalQueue.length'), 1, 'third final should queue in pendingFinalQueue');

    ws.onmessage({ data: JSON.stringify({ seq: 4, utterance_id: 4, is_final: false, text: 'Fourth partial' }) });
    const stripTags = (s) => String(s || '').replace(/<[^>]+>/g, '');
    assert(stripTags(interimLineEl.innerHTML).includes('Fourth partial'), 'interim should render Fourth partial');

    // Age the oldest displayed line past min_display_seconds so processPendingQueue() pops the queued final
    env.run('finalLines[0].displayedAt = Date.now() - 4000');
    env.run('processPendingQueue()');

    assert.strictEqual(env.run('pendingFinalQueue.length'), 0, 'queued final should be drained');
    assert.strictEqual(
      stripTags(interimLineEl.innerHTML),
      '',
      'processPendingQueue() clears #interim-line when queued final renders'
    );
  }

  console.log('OVERLAY-PRESERVES-LINES-AND-INTERIM-PASSED');
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""
        proc = _run_node_vm(driver)
        self.assertEqual(proc.returncode, 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("OVERLAY-PRESERVES-LINES-AND-INTERIM-PASSED", proc.stdout)


class TestFrontendTargetedFixes(unittest.TestCase):
    """Targeted regression tests for interim filler dimming, overlay interim cap, 769-1149px header, and dashboard fixes."""

    def test_interim_filler_dimming_excludes_you_know_in_vm(self):
        driver = _COMMON_VM_HARNESS + r"""
const assert = require('assert');
const env = createDisplayEnv();
env.loadScripts();
env.run(`escapeHtml = (s) => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');`);

const html = env.run("formatInterimWithFillers('um you know uh i mean grace')");
assert(html.includes('<span class="filler-word">um</span>'), 'expected um to be dimmed: ' + html);
assert(html.includes('<span class="filler-word">uh</span>'), 'expected uh to be dimmed: ' + html);
assert(html.includes('<span class="filler-word">i mean</span>'), 'expected i mean to be dimmed: ' + html);
assert(!html.includes('<span class="filler-word">you know</span>'), 'you know must not be dimmed: ' + html);
assert(!html.includes('<span class="filler-word">you</span>'), 'you must not be dimmed: ' + html);
assert(!html.includes('<span class="filler-word">know</span>'), 'know must not be dimmed: ' + html);

env.run("var _w = ['you', 'know', 'i', 'mean', 'um'];");
assert.strictEqual(env.run("formatSmoothInterimWordAt(_w, 0)"), 'you');
assert.strictEqual(env.run("formatSmoothInterimWordAt(_w, 1)"), 'know');
assert.strictEqual(env.run("formatSmoothInterimWordAt(_w, 2)"), '<span class="filler-word">i</span>');
assert.strictEqual(env.run("formatSmoothInterimWordAt(_w, 3)"), '<span class="filler-word">mean</span>');
assert.strictEqual(env.run("formatSmoothInterimWordAt(_w, 4)"), '<span class="filler-word">um</span>');

console.log('INTERIM-FILLER-YOU-KNOW-PASSED');
"""
        proc = _run_node_vm(driver)
        self.assertEqual(proc.returncode, 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("INTERIM-FILLER-YOU-KNOW-PASSED", proc.stdout)

    def test_overlay_interim_height_bounded_and_tail_trimmed(self):
        style_css = (STATIC_DIR / "style.css").read_text(encoding="utf-8")
        self.assertIn(".interim-line {", style_css)
        self.assertIn("max-height:", style_css)
        self.assertIn("overflow-y: auto;", style_css)

        driver = _COMMON_VM_HARNESS + r"""
const assert = require('assert');
(async () => {
  const env = createDisplayEnv({ search: '' });
  env.setFetchHandler(async () => ({ ok: true, status: 200, json: async () => ({ overlay: { max_lines: 2 } }) }));
  env.loadScripts(['overlay.js']);
  for (const fn of (env.windowListeners.DOMContentLoaded || [])) {
    await fn();
  }

  const interimLineEl = env.documentMock.getElementById('interim-line');
  interimLineEl.scrollHeight = 240;

  // Build a 60-word (~400+ char) interim transcript
  const longWords = Array.from({ length: 60 }, (_, i) => `word${i + 1}`);
  const longText = longWords.join(' ');
  env.wsInstances[0].onmessage({
    data: JSON.stringify({ seq: 1, utterance_id: 1, is_final: false, text: longText }),
  });

  const stripTags = (s) => String(s || '').replace(/<[^>]+>/g, '').trim();
  const rendered = stripTags(interimLineEl.innerHTML);
  assert(rendered.startsWith('… '), 'expected ellipsis prefix on trimmed interim: ' + rendered);
  assert(rendered.includes('word60'), 'expected newest word60 to remain visible: ' + rendered);
  assert(!rendered.includes('word1 '), 'expected oldest word1 to be trimmed: ' + rendered);
  assert(rendered.length <= 225, 'expected bounded interim length, got ' + rendered.length);
  assert.strictEqual(interimLineEl.scrollTop, 240, 'expected scrollTop pinned to scrollHeight');

  console.log('OVERLAY-INTERIM-BOUNDED-PASSED');
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""
        proc = _run_node_vm(driver)
        self.assertEqual(proc.returncode, 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("OVERLAY-INTERIM-BOUNDED-PASSED", proc.stdout)

    def test_display_css_narrow_tablet_header_rules(self):
        css = (STATIC_DIR / "display.css").read_text(encoding="utf-8")
        self.assertIn("@media (min-width: 769px) and (max-width: 1149px)", css)
        self.assertIn("@media (max-width: 960px)", css)
        self.assertIn("@media (min-width: 1150px)", css)
        self.assertIn("@media (min-width: 1150px) and (max-width: 1420px)", css)

    def test_dashboard_update_church_mode_labels_and_footer_version_in_vm(self):
        from obs_captioner.version import VERSION
        dashboard_html = (STATIC_DIR / "dashboard.html").read_text(encoding="utf-8")
        self.assertIn(f'<span id="footerAppVersion">v{VERSION}</span>', dashboard_html)
        self.assertNotIn("VoxStream v1.2.6", dashboard_html)

        driver = _COMMON_VM_HARNESS + r"""
const assert = require('assert');
(async () => {
  const env = createDisplayEnv();
  env.windowMock.location.pathname = '/dashboard';
  env.sandbox.alert = () => {};
  env.sandbox.confirm = () => false;
  env.sandbox.prompt = () => null;
  env.sandbox.window.fetch = async (url) => {
    if (url === '/api/profiles') {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          active_profile: 'general',
          profiles: [{ id: 'general', name: 'General Event', church_mode: false, is_builtin: true }],
          profile: { id: 'general', name: 'General Event', church_mode: false, speech_biasing_words: [] },
        }),
      };
    }
    if (url === '/api/status') {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          app_version: '1.3.1',
          is_running: true,
          engine: 'vosk',
        }),
      };
    }
    if (url === '/api/vocabulary') {
      return { ok: true, status: 200, json: async () => ({ custom_terms: [] }) };
    }
    return { ok: true, status: 200, json: async () => ({}) };
  };
  env.sandbox.fetch = (...args) => env.sandbox.window.fetch(...args);
  const profileSelect = env.documentMock.getElementById('profile_select');
  profileSelect.options = [];
  profileSelect.appendChild = (opt) => {
    profileSelect.children.push(opt);
    profileSelect.options.push(opt);
    if (opt.selected) profileSelect.value = opt.value;
    return opt;
  };
  env.loadScripts(['dashboard.js']);

  // Top-level updateChurchModeLabels must be defined and callable from loadProfiles()
  assert.strictEqual(env.run('typeof updateChurchModeLabels'), 'function');
  await env.run('loadProfiles()');
  const orgLabel = env.documentMock.getElementById('church_name_label');
  assert(orgLabel.innerHTML.includes('Organization Name'), 'expected non-church label after loadProfiles');

  // Footer version sync from /api/status and /api/updater/status
  const footerEl = env.documentMock.getElementById('footerAppVersion');
  await env.run('refreshEngineStatus()');
  assert.strictEqual(footerEl.textContent, 'v1.3.1');

  env.run("renderUpdateUI({ current_version: '1.3.1', current_commit: '87a3daa', update_available: false })");
  assert.strictEqual(footerEl.textContent, 'v1.3.1 (87a3daa)');

  // Subsequent /api/status poll must preserve commit suffix for matching version
  await env.run('refreshEngineStatus()');
  assert.strictEqual(footerEl.textContent, 'v1.3.1 (87a3daa)');

  console.log('DASHBOARD-FIXES-PASSED');
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""
        proc = _run_node_vm(driver)
        self.assertEqual(proc.returncode, 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("DASHBOARD-FIXES-PASSED", proc.stdout)


if __name__ == "__main__":
    unittest.main()
