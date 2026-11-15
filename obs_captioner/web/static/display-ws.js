// VoxStream display: live stream connection, status, and startup (loads last).

// -------------------------------------------------------------
// 🌐 WebSocket Connection Pipeline
// -------------------------------------------------------------
let reconnectDelayMs = TIMING.RECONNECT_INITIAL_MS;
const maxReconnectDelayMs = TIMING.RECONNECT_MAX_MS;
let hasConnectedOnce = false;

function connectWebSocket() {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws?lang=${encodeURIComponent(currentLang)}&role=display`;

    ws = new WebSocket(wsUrl);

    ws.onopen = () => {
        reconnectDelayMs = TIMING.RECONNECT_INITIAL_MS; // Reset backoff delay on successful connection
        if (statusText) statusText.innerHTML = '<span class="status-live-label">LIVE</span>';
        if (statusPill) {
            statusPill.classList.remove('offline');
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
                // Adopt the snapshot's high-water marks wholesale: it is the
                // first message on a fresh connection, so after a server
                // restart (seq/utterance ids reset to 1) stale old marks
                // would otherwise discard every new caption.
                lastSeenSeq = 0;
                lastFinalUtteranceId = 0;
                if (data.lines) {
                    for (const l of data.lines) {
                        if (l && typeof l.seq === 'number' && l.seq > lastSeenSeq) lastSeenSeq = l.seq;
                        if (l && typeof l.utterance_id === 'number' && l.utterance_id > lastFinalUtteranceId) lastFinalUtteranceId = l.utterance_id;
                    }
                }
                if (data.lines && data.lines.length > 0 && finalSentences.length === 0) {
                    const snapshotTexts = data.lines.map(l => (typeof l === 'string' ? l : (l.text || ''))).map(t => t.trim()).filter(Boolean);
                    if (snapshotTexts.length > 0) {
                        if (currentMode === 'live') {
                            finalSentences = snapshotTexts.slice(-2);
                        } else {
                            finalSentences = snapshotTexts;
                        }
                        paragraphStartFlags = new Array(finalSentences.length).fill(false);
                        paragraphStartIndices = new Set();
                        renderCaptions();
                        scrollToBottom(false);
                    }
                }
                return;
            }

            if (data.type === 'translated_audio') {
                if (!data.data) return;
                if (!isAudioListening) {
                    showAudioListenBanner();
                    return;
                }
                if (isAudioMuted) return;
                try {
                    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
                    if (!audioCtx || audioCtx.state === 'closed') {
                        // Hardware-rate context; 24kHz PCM is resampled
                        // natively by createBuffer() below.
                        audioCtx = new AudioContextClass();
                    }
                    if (audioCtx.state === 'suspended') {
                        await audioCtx.resume();
                    }

                    // Decode base64 to 16-bit linear PCM little-endian,
                    // sample by sample (avoids byteOffset alignment bugs).
                    const binaryStr = window.atob(data.data);
                    const len = binaryStr.length;
                    const numSamples = Math.floor(len / 2);
                    const float32 = new Float32Array(numSamples);
                    for (let i = 0; i < numSamples; i++) {
                        const low = binaryStr.charCodeAt(i * 2);
                        const high = binaryStr.charCodeAt(i * 2 + 1);
                        let sample = (high << 8) | low;
                        if (sample >= 0x8000) sample -= 0x10000;
                        float32[i] = sample / 32768.0;
                    }

                    if (float32.length > 0) {
                        const audioBuf = audioCtx.createBuffer(1, float32.length, 24000);
                        audioBuf.copyToChannel(float32, 0);

                        const source = audioCtx.createBufferSource();
                        source.buffer = audioBuf;
                        source.connect(audioCtx.destination);

                        // Schedule gaplessly but re-anchor when the clock
                        // drifts (tab sleep, backlog) to prevent latency drift.
                        const currentTime = audioCtx.currentTime;
                        const startTime = (nextAudioTime < currentTime || nextAudioTime > currentTime + 0.4)
                            ? (currentTime + 0.02)
                            : nextAudioTime;
                        source.start(startTime);
                        nextAudioTime = startTime + audioBuf.duration;
                    }
                } catch (audioErr) {
                    console.error("Audio playback error:", audioErr);
                }
                return;
            }

            if (data.type === 'scripture_verse' || (data.type === 'scripture' && data.action === 'show')) {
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

                // When connected with ?lang=XX, server WebSocket already delivers pre-translated text in data.text
                // with original English in data.original_text. Fallback to HTTP translation only if text is untranslated.
                // Fetches are chained so captions still render in arrival order — a slower
                // caption waits its turn instead of being dropped.
                if (currentLang !== 'en' && data.is_final && !data.original_text && text) {
                    const sourceText = text;
                    const job = captionTranslateChain.then(async () => {
                        try {
                            const res = await fetch(`/api/translate?text=${encodeURIComponent(sourceText)}&target=${encodeURIComponent(currentLang)}`);
                            if (res.ok) {
                                const tData = await res.json();
                                return tData.translated || sourceText;
                            }
                        } catch (e) {}
                        return sourceText;
                    });
                    captionTranslateChain = job.then(() => undefined, () => undefined);
                    text = await job;
                }

                schedulePauseMarker();

                if (data.is_final) {
                    resetInterimGate();
                    if (typeof data.utterance_id === 'number' && data.utterance_id > 0) {
                        lastFinalUtteranceId = Math.max(lastFinalUtteranceId, data.utterance_id);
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
            statusPill.title = `Connection Lost. Reconnecting in ${retrySec}s...`;
        }
        const currentDelay = reconnectDelayMs;
        reconnectDelayMs = Math.min(Math.round(reconnectDelayMs * 1.5), maxReconnectDelayMs);
        setTimeout(connectWebSocket, currentDelay);
    };

    ws.onerror = () => {
        ws.close();
    };
}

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
loadServerHistory();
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

async function updateDisplayStatus() {
    try {
        const res = await fetch('/api/status');
        if (res.ok) {
            const data = await res.json();
            if (statusText && ws && ws.readyState === WebSocket.OPEN) {
                if (data.is_switching_engine) {
                    statusText.innerHTML = `<span class="status-live-label">DOWNLOADING...</span>`;
                    if (statusPill) {
                        statusPill.style.background = "rgba(245, 158, 11, 0.15)";
                        statusPill.style.color = "#F59E0B";
                        statusPill.style.borderColor = "rgba(245, 158, 11, 0.35)";
                        statusPill.title = data.engine_switch_status || "Downloading speech recognition model...";
                    }
                } else {
                    const modelLabel = formatEngineBadge(data.engine, data.engine_name);
                    statusText.innerHTML = `<span class="status-live-label">LIVE</span><span class="status-engine-detail"> • ${modelLabel}</span>`;
                    if (statusPill) {
                        statusPill.style.background = "rgba(16, 185, 129, 0.12)";
                        statusPill.style.color = "var(--success)";
                        statusPill.style.borderColor = "rgba(16, 185, 129, 0.25)";
                        statusPill.title = `Active Model: ${data.model_detail || data.engine_name || data.engine} | Uptime: ${data.uptime_seconds || 0}s`;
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
    } catch (e) {}
}
updateDisplayStatus();
updateFloatingButtons();
setInterval(updateDisplayStatus, 5000);

// --- Progressive Web App (PWA) & Screen Wake Lock ---
if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
        navigator.serviceWorker.register('/sw.js').catch(() => {});
    });
}
