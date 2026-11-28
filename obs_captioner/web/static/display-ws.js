// VoxStream display: live stream connection, status, and startup (loads last).

// -------------------------------------------------------------
// 🌐 WebSocket Connection Pipeline
// -------------------------------------------------------------
let reconnectDelayMs = TIMING.RECONNECT_INITIAL_MS;
const maxReconnectDelayMs = TIMING.RECONNECT_MAX_MS;
let hasConnectedOnce = false;
let reconnectTimer = null;

function connectWebSocket() {
    if (reconnectTimer !== null) {
        clearTimeout(reconnectTimer);
        reconnectTimer = null;
    }
    if (ws) {
        ws.onopen = null;
        ws.onmessage = null;
        ws.onclose = null;
        ws.onerror = null;
        try { ws.close(); } catch (e) {}
        ws = null;
    }

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws?lang=${encodeURIComponent(currentLang)}&role=display`;

    ws = new WebSocket(wsUrl);

    ws.onopen = () => {
        reconnectDelayMs = TIMING.RECONNECT_INITIAL_MS; // Reset backoff delay on successful connection
        if (statusText) statusText.innerHTML = '<span class="status-live-label">LIVE</span>';
        if (statusPill) {
            statusPill.classList.remove('offline');
            statusPill.style.background = '';
            statusPill.style.color = '';
            statusPill.style.borderColor = '';
            const dot = statusPill.querySelector('.status-dot');
            if (dot && dot.style) {
                dot.style.background = '';
                dot.style.boxShadow = '';
            }
            statusPill.title = "Connected to Live Caption Stream";
        }
        if (hasConnectedOnce) {
            // Reconnected after Wi-Fi drop or sleeping phone: pull any missed transcript lines!
            loadServerHistory(true);
        }
        hasConnectedOnce = true;
    };

    ws.onmessage = async (event) => {
        try {
            const data = JSON.parse(event.data);

            if (data.type === 'snapshot') {
                clearInterimLine();
                const snapshotStatus = (data.status && typeof data.status === 'object') ? data.status : data;
                const isServerRestart = Boolean(
                    snapshotStatus
                    && snapshotStatus.instance_id
                    && pwaUpdateManager.initialInstanceId
                    && snapshotStatus.instance_id !== pwaUpdateManager.initialInstanceId
                );
                let snapMaxSeq = 0;
                let snapMaxUttId = 0;
                let snapMaxHistId = 0;
                if (data.lines) {
                    for (const l of data.lines) {
                        if (l && typeof l.seq === 'number' && l.seq > snapMaxSeq) snapMaxSeq = l.seq;
                        if (l && typeof l.utterance_id === 'number' && l.utterance_id > snapMaxUttId) snapMaxUttId = l.utterance_id;
                        const hId = (l && typeof l.history_id === 'number' && l.history_id > 0)
                            ? l.history_id
                            : (l && typeof l.id === 'number' && l.id > 0 ? l.id : 0);
                        if (hId > snapMaxHistId) snapMaxHistId = hId;
                    }
                }
                lastSeenSeq = snapMaxSeq;
                if (isServerRestart) {
                    lastFinalUtteranceId = snapMaxUttId;
                    if (snapMaxHistId > 0) {
                        lastHistoryId = snapMaxHistId;
                    } else if (!forceSyncInFlight) {
                        lastHistoryId = 0;
                    }
                } else {
                    if (snapMaxUttId > 0) {
                        lastFinalUtteranceId = Math.max(lastFinalUtteranceId, snapMaxUttId);
                    } else if (!hasFullHistoryLoaded) {
                        lastFinalUtteranceId = 0;
                    }
                    if (snapMaxHistId > lastHistoryId) {
                        lastHistoryId = snapMaxHistId;
                    }
                }

                if (Array.isArray(data.lines) && data.lines.length > 0) {
                    const snapshotEntries = data.lines.map((l) => ({
                        text: (typeof l === 'string' ? l : (l && l.text ? l.text : '')).trim(),
                        isParagraphStart: Boolean(l && typeof l === 'object' && l.is_paragraph_start),
                    })).filter((item) => Boolean(item.text));

                    if (snapshotEntries.length > 0) {
                        const cap = (currentMode === 'live') ? 2 : maxHistorySentences;
                        const canReplaceWithSnapshot =
                            finalSentences.length === 0
                            || awaitingLangSnapshot
                            || (data.translated === true && (
                                !hasFullHistoryLoaded
                                || historyLoadedLang !== currentLang
                                || currentMode === 'live'
                                || finalSentences.length <= snapshotEntries.length
                            ));

                        if (canReplaceWithSnapshot) {
                            pendingReconnectSnapshot = null;
                            const sliced = snapshotEntries.slice(-cap);
                            finalSentences = sliced.map((item) => item.text);
                            paragraphStartFlags = sliced.map((item) => item.isParagraphStart);
                            syncParagraphStartIndices();
                            renderCaptions();
                            scrollToBottom(false);
                        } else if (currentLang === 'en' || data.translated === true) {
                            if (forceSyncInFlight) {
                                pendingReconnectSnapshot = snapshotEntries;
                            } else {
                                mergeSnapshotTailEntries(snapshotEntries, cap);
                            }
                        }
                    }
                }
                if (currentLang === 'en' || data.translated !== undefined) {
                    awaitingLangSnapshot = false;
                }
                if (
                    snapshotStatus.engine !== undefined
                    || snapshotStatus.instance_id !== undefined
                    || snapshotStatus.display_asset_version !== undefined
                    || snapshotStatus.is_running !== undefined
                    || snapshotStatus.is_switching_engine !== undefined
                    || snapshotStatus.display_url !== undefined
                ) {
                    applyDisplayStatus(snapshotStatus, true);
                }
                return;
            }

            if (data.type === 'status') {
                applyDisplayStatus(data, true);
                return;
            }

            if (data.type === 'translated_audio') {
                if (!data.data) return;
                if (!isAudioListening) {
                    showAudioListenBanner();
                    return;
                }
                if (isAudioMuted) return;
                if (typeof playPcm24kBase64 === 'function') {
                    playPcm24kBase64(data.data);
                }
                return;
            }

            if (data.type === 'scripture_verse' || (data.type === 'scripture' && data.action === 'show')) {
                lastCaptionActivityAt = Date.now();
                recordSessionScripture(data);
                if (data.show_on_stage_display === false || !isScriptureOverlayEnabled) return;
                showStageScripture(data);
                return;
            }
            if (data.type === 'scripture_dismiss' || (data.type === 'scripture' && data.action === 'dismiss')) {
                dismissStageScripture();
                return;
            }

            if (data.type === 'clear') {
                clearAllCaptions();
                return;
            }

            if (data.type === 'caption' || data.text !== undefined) {
                if (typeof data.seq === 'number' && data.seq > 0) {
                    if (data.seq <= lastSeenSeq) return;
                    lastSeenSeq = data.seq;
                }
                if (!data.is_final && typeof data.utterance_id === 'number' && data.utterance_id > 0
                    && data.utterance_id <= lastFinalUtteranceId) return;

                let text = (data.text || '').trim();

                if (data.panic) {
                    clearAllCaptions();
                    return;
                }

                if (!text) {
                    clearInterimLine();
                    if (data.is_final) triggerSilenceTimer(0);
                    return;
                }
                lastCaptionActivityAt = Date.now();

                // When connected with ?lang=XX, server WebSocket already delivers pre-translated text in data.text
                // with original English in data.original_text. Fallback to HTTP translation only if text is untranslated.
                // Fetches are chained so captions still render in arrival order — a slower
                // caption waits its turn instead of being dropped.
                const needsFallbackTranslation = (data.translated === false) || (data.translated == null && !data.original_text);
                if (currentLang !== 'en' && data.is_final && needsFallbackTranslation && text) {
                    const sourceText = text;
                    const requestLang = currentLang;
                    const job = captionTranslateChain.then(async () => {
                        if (currentLang !== requestLang) return sourceText;
                        try {
                            const res = await fetch(`/api/translate?text=${encodeURIComponent(sourceText)}&target=${encodeURIComponent(requestLang)}`);
                            if (res.ok) {
                                const tData = await res.json();
                                return tData.translated || sourceText;
                            }
                        } catch (e) {}
                        return sourceText;
                    });
                    captionTranslateChain = job.then(() => undefined, () => undefined);
                    text = await job;
                    if (currentLang !== requestLang) return;
                }

                schedulePauseMarker();

                if (data.is_final) {
                    resetInterimGate();
                    if (typeof data.utterance_id === 'number' && data.utterance_id > 0) {
                        lastFinalUtteranceId = Math.max(lastFinalUtteranceId, data.utterance_id);
                    }
                    if (typeof data.history_id === 'number' && data.history_id > 0) {
                        lastHistoryId = Math.max(lastHistoryId, data.history_id);
                    }
                    if (data.replace_last) {
                        clearInterimLine();
                        lastFinalTextAt = Date.now();
                        replaceLastFinalSentence(text);
                    } else {
                        const prevFinal = finalSentences.length > 0 ? finalSentences[finalSentences.length - 1] : "";
                        // Suppress only immediate engine double-emits: genuine
                        // verbatim repetitions (chorus, "Amen.") arrive later
                        // and must be kept.
                        const nowMs = Date.now();
                        const norm = (s) => (s || "").replace(/[^\w\s]/g, "").trim().toLowerCase();
                        if (norm(prevFinal) === norm(text) && (nowMs - lastFinalTextAt) < 1000) {
                            return;
                        }
                        lastFinalTextAt = nowMs;
                        appendFinalSentence(text, data.utterance_id);
                    }
                } else {
                    if (isFinalOnlyMode) return;
                    if (typeof data.utterance_id === 'number' && data.utterance_id > 0) {
                        lastInterimUtteranceId = data.utterance_id;
                    }
                    if (typeof data.utterance_id === 'number' && data.utterance_id > 0 && data.utterance_id !== interimGateUtteranceId) {
                        interimGateUtteranceId = data.utterance_id;
                        resetInterimGate();
                    }
                    const gateWords = text.trim().split(/\s+/).filter(Boolean);
                    if (interimGateUnlocked || gateWords.length >= 3) {
                        interimGateUnlocked = true;
                        if (interimGateTimer) {
                            clearTimeout(interimGateTimer);
                            interimGateTimer = null;
                        }
                        interimText = text;
                        updateInterimSpeech(text);
                    } else {
                        interimText = text;
                        const prefixKey = gateWords.join(' ').toLowerCase();
                        if (prefixKey !== interimGateFirstWords) {
                            interimGateFirstWords = prefixKey;
                            if (interimGateTimer) clearTimeout(interimGateTimer);
                            interimGateTimer = setTimeout(() => {
                                interimGateTimer = null;
                                if (!interimGateUnlocked && interimText) {
                                    interimGateUnlocked = true;
                                    updateInterimSpeech(interimText);
                                }
                            }, TIMING.INTERIM_GATE_STABILIZE_MS);
                        }
                    }
                }
            }
        } catch (err) {
            console.error("WS Parse Error:", err);
        }
    };

    ws.onclose = () => {
        clearInterimLine();
        const retrySec = Math.round(reconnectDelayMs / 1000);
        if (statusText) statusText.innerHTML = '<span class="status-live-label">DISCONNECTED</span>';
        if (statusPill) {
            statusPill.classList.add('offline');
            statusPill.style.background = '';
            statusPill.style.color = '';
            statusPill.style.borderColor = '';
            const dot = statusPill.querySelector('.status-dot');
            if (dot && dot.style) {
                dot.style.background = '';
                dot.style.boxShadow = '';
            }
            statusPill.title = `Connection Lost. Reconnecting in ${retrySec}s...`;
        }
        const currentDelay = reconnectDelayMs;
        reconnectDelayMs = Math.min(Math.round(reconnectDelayMs * 1.5), maxReconnectDelayMs);
        reconnectTimer = setTimeout(connectWebSocket, currentDelay);
    };

    ws.onerror = () => {
        ws.close();
    };
}

// -------------------------------------------------------------
// 🔄 Idle-Safe PWA Auto-Reload
// -------------------------------------------------------------
['pointerdown', 'keydown', 'touchstart', 'wheel'].forEach((evt) => {
    window.addEventListener(evt, () => { lastUserActivityAt = Date.now(); }, { passive: true });
});

function readInitialAssetVersionMeta() {
    if (typeof document === 'undefined' || typeof document.querySelector !== 'function') {
        return null;
    }
    const meta = document.querySelector('meta[name="voxstream-asset-version"]');
    if (!meta) return null;
    const raw = (typeof meta.content === 'string')
        ? meta.content
        : (typeof meta.getAttribute === 'function' ? (meta.getAttribute('content') || '') : '');
    const trimmed = String(raw || '').trim();
    return trimmed || null;
}

const pwaUpdateManager = {
    state: 'up_to_date',
    hadInitialController: Boolean(navigator.serviceWorker && navigator.serviceWorker.controller),
    initialInstanceId: null,
    initialAssetVersion: readInitialAssetVersionMeta(),
    swRegistration: null,
    lastSwCheckAt: 0,
    pollTimer: null,
    reloadJitterTimer: null,

    getIdleReloadBlockers(now = Date.now()) {
        const blockers = [];
        if (typeof navigator !== 'undefined' && navigator.onLine === false) {
            blockers.push('offline');
        }
        const wsOpenState = typeof WebSocket !== 'undefined' ? WebSocket.OPEN : 1;
        if (!ws || ws.readyState !== wsOpenState) {
            blockers.push('ws_not_open');
        }
        if (wordStreamQueue.length > 0) {
            blockers.push('streaming');
        }
        const smoothInterimActive = !isFinalOnlyMode && (currentMode === 'smooth' || isPacedReadingEnabled)
            && smoothInterimNode && smoothInterimNode.parentNode
            && smoothInterimRenderedWords.length < smoothInterimTargetWords.length;
        if (smoothInterimActive || Boolean(interimText) || Boolean(pendingInterimText)) {
            blockers.push('interim_active');
        }
        const quietMs = document.hidden ? TIMING.IDLE_RELOAD_HIDDEN_QUIET_MS : TIMING.IDLE_RELOAD_QUIET_MS;
        const latestSpeechAt = Math.max(lastCaptionActivityAt || 0, lastFinalAppendedAt || 0);
        if ((now - latestSpeechAt) < quietMs) {
            blockers.push('speech_recent');
        }
        if (lastAudioActivityAt > 0 && (now - lastAudioActivityAt) < TIMING.IDLE_RELOAD_QUIET_MS) {
            blockers.push('audio_recent');
        }
        if (typeof isAudioListening !== 'undefined' && isAudioListening && (typeof isAudioMuted === 'undefined' || !isAudioMuted)) {
            blockers.push('audio_listening');
        }
        const modals = [settingsModal, tutorialModal, pwaModal, scriptureReaderModal, shareModal];
        if (modals.some((m) => m && m.style && m.style.display === 'flex')) {
            blockers.push('modal_open');
        }
        if (scripturePrompterCard && ((scripturePrompterCard.classList && scripturePrompterCard.classList.contains('visible'))
            || (scripturePrompterCard.style && scripturePrompterCard.style.display && scripturePrompterCard.style.display !== 'none'))) {
            blockers.push('scripture_visible');
        }
        if (!autoScroll || missedSentencesWhileScrolledUp > 0) {
            blockers.push('scrolled_up');
        }
        if (!document.hidden && (now - lastUserActivityAt) < TIMING.IDLE_RELOAD_USER_QUIET_MS) {
            blockers.push('user_active');
        }
        try {
            const lastReload = parseInt(sessionStorage.getItem('voxstream_last_idle_reload_at') || '0', 10) || 0;
            if (lastReload > 0 && (now - lastReload) < TIMING.IDLE_RELOAD_COOLDOWN_MS) {
                blockers.push('reload_cooldown');
            }
        } catch (e) {}
        return blockers;
    },

    ensurePollTimer() {
        if (this.pollTimer !== null) return;
        this.pollTimer = setInterval(() => { this.maybeReloadIfIdle(); }, TIMING.IDLE_RELOAD_POLL_MS);
    },

    cancelReloadJitter() {
        if (this.reloadJitterTimer !== null) {
            clearTimeout(this.reloadJitterTimer);
            this.reloadJitterTimer = null;
        }
    },

    markUpdateReady() {
        if (this.state === 'reloading') return;
        this.state = 'ready_for_idle';
        this.ensurePollTimer();
        this.maybeReloadIfIdle();
    },

    executeIdleReload(now = Date.now()) {
        this.reloadJitterTimer = null;
        if (this.state !== 'ready_for_idle') return false;
        if (this.getIdleReloadBlockers(now).length > 0) return false;
        this.state = 'reloading';
        if (this.pollTimer !== null) {
            clearInterval(this.pollTimer);
            this.pollTimer = null;
        }
        try {
            sessionStorage.setItem('voxstream_last_idle_reload_at', String(now));
        } catch (e) {}
        window.location.reload();
        return true;
    },

    maybeReloadIfIdle(now = Date.now()) {
        if (this.state !== 'ready_for_idle') {
            this.cancelReloadJitter();
            return false;
        }
        if (this.getIdleReloadBlockers(now).length > 0) {
            this.cancelReloadJitter();
            return false;
        }
        if (this.reloadJitterTimer !== null) {
            return false;
        }
        const jitterMs = Math.floor(Math.random() * 15000);
        this.reloadJitterTimer = setTimeout(() => {
            this.executeIdleReload(Date.now());
        }, jitterMs);
        return false;
    },

    checkForServiceWorkerUpdate(force = false) {
        const reg = this.swRegistration;
        if (!reg) return null;
        if (!force && (Date.now() - this.lastSwCheckAt) < 60000) return null;
        this.lastSwCheckAt = Date.now();
        let updateResult = null;
        try {
            updateResult = reg.update();
        } catch (e) {
            return Promise.reject(e);
        }
        const postSkipWaiting = () => {
            try {
                if (reg.waiting && (this.hadInitialController || this.state === 'syncing_sw')) {
                    reg.waiting.postMessage({ type: 'SKIP_WAITING' });
                }
            } catch (e) {}
        };
        if (updateResult && typeof updateResult.then === 'function') {
            return updateResult.then(() => {
                postSkipWaiting();
            });
        }
        postSkipWaiting();
        return null;
    },

    handleServerStatus(data) {
        if (!data) return;
        if (this.initialInstanceId === null && data.instance_id) {
            this.initialInstanceId = data.instance_id;
        }
        if (this.initialAssetVersion === null && data.display_asset_version) {
            this.initialAssetVersion = data.display_asset_version;
        }
        if (data.display_asset_version && this.initialAssetVersion
            && data.display_asset_version !== this.initialAssetVersion) {
            if (data.instance_id) {
                this.initialInstanceId = data.instance_id;
            }
            if (this.state === 'up_to_date') {
                this.state = 'syncing_sw';
                this.ensurePollTimer();
                const updateResult = this.checkForServiceWorkerUpdate(true);
                const promoteIfSettled = () => {
                    const reg = this.swRegistration;
                    if (this.state === 'syncing_sw' && (!reg || (!reg.installing && !reg.waiting))) {
                        this.markUpdateReady();
                    }
                };
                const resetOnUpdateError = () => {
                    if (this.state === 'syncing_sw') {
                        this.state = 'up_to_date';
                    }
                    if (this.pollTimer !== null) {
                        clearInterval(this.pollTimer);
                        this.pollTimer = null;
                    }
                };
                if (updateResult && typeof updateResult.then === 'function') {
                    updateResult.then(promoteIfSettled, resetOnUpdateError);
                } else {
                    promoteIfSettled();
                }
            }
        } else if (data.instance_id && this.initialInstanceId && data.instance_id !== this.initialInstanceId) {
            this.initialInstanceId = data.instance_id;
            const updateResult = this.checkForServiceWorkerUpdate(true);
            if (updateResult && typeof updateResult.catch === 'function') {
                updateResult.catch(() => {});
            }
        }
    }
};

async function loadServerDisplayConfig() {
    try {
        const res = await fetch('/api/config');
        if (res.ok) {
            const cfg = await res.json();
            if (cfg && cfg.display) {
                const d = cfg.display;
                // 1. Theme
                if (d.theme && Prefs.get('voxstream_display_theme', null) === null && !urlParams.has('theme')) {
                    const themeClass = d.theme.startsWith('theme-') ? d.theme : `theme-${d.theme}`;
                    setTheme(themeClass);
                }
                // 2. Font Family
                if (d.font_family && Prefs.get('voxstream_display_font', null) === null && !urlParams.has('font')) {
                    setFontFamily(d.font_family);
                }
                // 3. Font Size
                if (d.font_size && Prefs.get('voxstream_display_fontsize', null) === null && !urlParams.has('size')) {
                    setFontSize(parseInt(d.font_size, 10));
                }
                // 4. Line Height
                if (d.line_height && Prefs.get('voxstream_display_a11y', null) === null && Prefs.get('voxstream_display_line_height', null) === null) {
                    applyCustomLineHeight(parseFloat(d.line_height), false);
                }
                // 5. Interim Speech (Final Only)
                if (d.show_interim !== undefined && Prefs.get("voxstream_display_final_only", null) === null && !urlParams.has('final_only')) {
                    applyDisplayFinalOnlyMode(!d.show_interim);
                }
                // 6. Dyslexia Mode
                if (d.dyslexia_mode !== undefined && Prefs.get("voxstream_display_a11y", null) === null && !urlParams.has('dyslexia')) {
                    applyDisplayA11yMode(Boolean(d.dyslexia_mode));
                }
                // 6b. Auto-Popup Scripture Display Toggle
                const srvScripture = (d.show_scripture !== undefined) ? d.show_scripture : (cfg.bible && cfg.bible.show_on_stage_display);
                if (Prefs.get("voxstream_display_show_scripture", null) === null && !urlParams.has('bible') && !urlParams.has('scripture') && srvScripture !== undefined) {
                    applyDisplayScriptureOverlayMode(Boolean(srvScripture));
                }
                // 7. Custom Branding Title
                const effectiveTitle = urlParams.get('title') || (d && d.custom_title);
                if (effectiveTitle) {
                    document.title = `${effectiveTitle} - VoxStream`;
                    const headerTitle = document.getElementById('headerCustomTitle') || document.querySelector('.header-title') || document.querySelector('h1');
                    if (headerTitle) headerTitle.textContent = effectiveTitle;
                }
                // 8. Welcome / Connection Card Banner Link
                if (d.welcome_banner_text) {
                    const banner = document.getElementById('welcome-banner');
                    const link = document.getElementById('welcome-banner-link');
                    if (banner && link) {
                        link.textContent = d.welcome_banner_text;
                        if (d.welcome_banner_url) {
                            const safeUrl = /^(https?:\/\/|\/)/i.test(String(d.welcome_banner_url).trim()) ? String(d.welcome_banner_url).trim() : "";
                            if (safeUrl) {
                                link.href = safeUrl;
                                link.style.pointerEvents = 'auto';
                                link.style.cursor = 'pointer';
                            } else {
                                link.removeAttribute('href');
                                link.style.pointerEvents = 'none';
                                link.style.cursor = 'default';
                            }
                        } else {
                            link.removeAttribute('href');
                            link.style.pointerEvents = 'none';
                            link.style.cursor = 'default';
                        }
                        banner.style.display = 'block';
                    }
                }
            }
            if (cfg && cfg.overlay && cfg.overlay.final_only !== undefined) {
                if (Prefs.get("voxstream_display_final_only", null) === null && !urlParams.has('final_only') && (!cfg.display || cfg.display.show_interim === undefined)) {
                    applyDisplayFinalOnlyMode(Boolean(cfg.overlay.final_only));
                }
            }
        }
    } catch(e) {}
}

connectWebSocket();
applyDisplayMode(currentMode);
loadServerDisplayConfig();

function formatEngineBadge(engine, engineName) {
    const raw = (engineName || engine || '').toLowerCase();
    if (raw.includes('gemini')) return 'Gemini';
    if (raw.includes('moonshine')) return 'Moonshine';
    if (raw.includes('whisper')) return 'Whisper';
    if (raw.includes('vosk')) return 'Vosk';
    if (raw.includes('bandwidth')) return 'Bandwidth';
    let clean = (engineName || engine || 'Active').split('(')[0].trim();
    if (clean.length > 10) clean = clean.substring(0, 10);
    return clean;
}

let displayLanUrl = "";

function applyDisplayStatus(data, fromWs = false) {
    if (!data) return;
    pwaUpdateManager.handleServerStatus(data);
    const wsOpenState = typeof WebSocket !== 'undefined' ? WebSocket.OPEN : 1;
    if (statusText && (fromWs || (ws && ws.readyState === wsOpenState))) {
        const dot = statusPill ? statusPill.querySelector('.status-dot') : null;
        if (data.is_switching_engine) {
            statusText.innerHTML = `<span class="status-live-label">DOWNLOADING...</span>`;
            if (statusPill) {
                statusPill.classList.remove('offline');
                statusPill.style.background = "rgba(245, 158, 11, 0.15)";
                statusPill.style.color = "#F59E0B";
                statusPill.style.borderColor = "rgba(245, 158, 11, 0.35)";
                statusPill.title = data.engine_switch_status || "Downloading speech recognition model...";
            }
            if (dot && dot.style) {
                dot.style.background = '';
                dot.style.boxShadow = '';
            }
        } else if (data.is_running === false) {
            const modelLabel = formatEngineBadge(data.engine, data.engine_name);
            statusText.innerHTML = `<span class="status-live-label">PAUSED</span><span class="status-engine-detail"> • ${modelLabel}</span>`;
            if (statusPill) {
                statusPill.classList.remove('offline');
                statusPill.style.background = "rgba(148, 163, 184, 0.15)";
                statusPill.style.color = "#94A3B8";
                statusPill.style.borderColor = "rgba(148, 163, 184, 0.3)";
                statusPill.title = `Speech recognition paused | Model: ${data.model_detail || data.engine_name || data.engine || 'Active'}`;
            }
            if (dot && dot.style) {
                dot.style.background = "#94A3B8";
                dot.style.boxShadow = "none";
            }
        } else {
            const modelLabel = formatEngineBadge(data.engine, data.engine_name);
            statusText.innerHTML = `<span class="status-live-label">LIVE</span><span class="status-engine-detail"> • ${modelLabel}</span>`;
            if (statusPill) {
                statusPill.classList.remove('offline');
                statusPill.style.background = "rgba(16, 185, 129, 0.12)";
                statusPill.style.color = "var(--success)";
                statusPill.style.borderColor = "rgba(16, 185, 129, 0.25)";
                statusPill.title = `Active Model: ${data.model_detail || data.engine_name || data.engine || 'Active'} | Uptime: ${data.uptime_seconds || 0}s`;
            }
            if (dot && dot.style) {
                dot.style.background = '';
                dot.style.boxShadow = '';
            }
        }
    }
    if (data.display_url) {
        displayLanUrl = data.display_url;
        const shareInput = document.getElementById("displayShareUrl");
        if (shareInput && (!shareInput.value || shareInput.value.includes('localhost') || shareInput.value.includes('127.0.0.1'))) {
            shareInput.value = data.display_url;
        }
    }
}
updateFloatingButtons();

// --- Progressive Web App (PWA) & Screen Wake Lock ---
if ('serviceWorker' in navigator) {
    navigator.serviceWorker.addEventListener('controllerchange', () => {
        const wasUncontrolled = !pwaUpdateManager.hadInitialController;
        pwaUpdateManager.hadInitialController = true;
        if (wasUncontrolled && pwaUpdateManager.state === 'up_to_date') {
            return;
        }
        pwaUpdateManager.markUpdateReady();
    });
    window.addEventListener('load', () => {
        navigator.serviceWorker.register('/sw.js').then((reg) => {
            pwaUpdateManager.swRegistration = reg;
            const attachedWorkers = new WeakSet();
            const attachInstallingListener = (installing) => {
                if (!installing || attachedWorkers.has(installing)) return;
                attachedWorkers.add(installing);
                installing.addEventListener('statechange', () => {
                    if (installing.state === 'installed') {
                        if (reg.waiting && (pwaUpdateManager.hadInitialController || pwaUpdateManager.state === 'syncing_sw')) {
                            try { reg.waiting.postMessage({ type: 'SKIP_WAITING' }); } catch (e) {}
                        }
                    } else if (installing.state === 'activated') {
                        if (!reg.waiting && pwaUpdateManager.state === 'syncing_sw') {
                            pwaUpdateManager.markUpdateReady();
                        }
                    } else if (installing.state === 'redundant' && pwaUpdateManager.state === 'syncing_sw') {
                        pwaUpdateManager.markUpdateReady();
                    }
                });
            };
            if (reg.waiting && (pwaUpdateManager.hadInitialController || pwaUpdateManager.state === 'syncing_sw')) {
                try { reg.waiting.postMessage({ type: 'SKIP_WAITING' }); } catch (e) {}
            } else if (!reg.waiting && !reg.installing && pwaUpdateManager.state === 'syncing_sw') {
                pwaUpdateManager.markUpdateReady();
            }
            if (reg.installing) {
                attachInstallingListener(reg.installing);
            }
            reg.addEventListener('updatefound', () => {
                attachInstallingListener(reg.installing);
            });
        }).catch(() => {});
    });
    setInterval(() => {
        if (!document.hidden && navigator.onLine !== false) {
            const res = pwaUpdateManager.checkForServiceWorkerUpdate(false);
            if (res && typeof res.catch === 'function') res.catch(() => {});
        }
    }, TIMING.SW_UPDATE_CHECK_MS);
    document.addEventListener('visibilitychange', () => {
        if (document.hidden) {
            pwaUpdateManager.maybeReloadIfIdle();
        } else {
            const res = pwaUpdateManager.checkForServiceWorkerUpdate(false);
            if (res && typeof res.catch === 'function') res.catch(() => {});
        }
    });
}
