// VoxStream display: audio listen, appearance, reading aids, and settings modal.

// Web Audio Interpretation State
let audioCtx = null;
let isAudioListening = false;
let isAudioMuted = false;
let nextAudioTime = 0;
let audioPlayChain = Promise.resolve();
let audioEpoch = 0;

function refreshAudioListenBtnText() {
    if (!audioListenBtn) return;
    const t = getUiStrings(currentLang);
    if (!isAudioListening) {
        audioListenBtn.textContent = t.listen_live;
    } else if (isAudioMuted) {
        audioListenBtn.textContent = t.muted;
    } else {
        audioListenBtn.textContent = t.listening;
    }
    audioListenBtn.title = audioListenBtn.textContent;
    audioListenBtn.setAttribute('aria-label', audioListenBtn.textContent);
}

function applyUiLanguage(lang) {
    document.documentElement.lang = lang;
    document.documentElement.dir = (lang === 'ar' || lang === 'he') ? 'rtl' : 'ltr';
    const t = getUiStrings(lang);
    const setText = (id, value) => {
        const el = document.getElementById(id);
        if (el) el.textContent = value;
    };
    if (btnOpenSettings) {
        btnOpenSettings.title = t.reading_settings + ' (S)';
        btnOpenSettings.setAttribute('aria-label', t.settings);
        const settingsLabel = btnOpenSettings.querySelector('.settings-label');
        if (settingsLabel) settingsLabel.textContent = t.settings;
    }
    if (displayModeSelect) {
        displayModeSelect.title = t.display_mode;
        displayModeSelect.setAttribute('aria-label', t.display_mode);
        const optScrollable = displayModeSelect.querySelector('option[value="scrollable"]');
        if (optScrollable) optScrollable.textContent = (lang === 'en') ? 'Scrollable History' : (t.scrollable || 'Scrollable History');
        const optSmooth = displayModeSelect.querySelector('option[value="smooth"]');
        if (optSmooth) optSmooth.textContent = (lang === 'en') ? 'Smooth Flow' : (t.mode_smooth || 'Smooth Flow');
        const optLive = displayModeSelect.querySelector('option[value="live"]');
        if (optLive) optLive.textContent = (lang === 'en') ? 'Live Prompter' : (t.live_prompter || 'Live Prompter');
    }
    const btnOpenScriptureReaderEl = document.getElementById('btnOpenScriptureReader');
    if (btnOpenScriptureReaderEl) {
        btnOpenScriptureReaderEl.title = 'Scripture Passage Reader (B)';
    }
    refreshAudioListenBtnText();
    refreshAudioListenBannerText();
    const btnClearEl = document.getElementById('btnClear');
    if (btnClearEl) {
        btnClearEl.title = t.clear + ' (C)';
        btnClearEl.setAttribute('aria-label', t.clear);
    }
    const btnFullscreenEl = document.getElementById('btnFullscreen');
    if (btnFullscreenEl) {
        btnFullscreenEl.title = t.fullscreen + ' (F11)';
        btnFullscreenEl.setAttribute('aria-label', t.fullscreen);
    }
    const btnFontDecEl = document.getElementById('btnFontDec');
    if (btnFontDecEl) {
        btnFontDecEl.title = t.font_size + ' (-)';
        btnFontDecEl.setAttribute('aria-label', t.font_size + ' (-)');
    }
    const btnFontIncEl = document.getElementById('btnFontInc');
    if (btnFontIncEl) {
        btnFontIncEl.title = t.font_size + ' (+)';
        btnFontIncEl.setAttribute('aria-label', t.font_size + ' (+)');
    }
    setText('settingsModalTitle', t.reading_settings);
    setText('lblVisualAid', lang === 'en' ? 'Visual Aid Spacing' : t.visual_aid);
    setText('lblSlowDown', lang === 'en' ? 'Paced Reading (140 WPM)' : t.slow_down);
    setText('lblBionic', t.bionic);
    setText('lblFinalOnly', t.final_only);
    setText('lblFlatText', lang === 'en' ? 'Flat Text (No Shadow)' : t.flat_text);
    setText('lblTheme', t.theme);
    setText('lblTypeface', t.typeface);
    setText('lblFontSize', t.font_size);
    setText('btnDoneSettings', t.done);
    setText('btnDoneShare', t.done);
    setText('btnModalClearHistory', t.clear);
    const modalVal = document.getElementById('modalFontSizeVal');
    if (modalVal) modalVal.setAttribute('aria-label', t.font_size);
    if (transcriptContent) {
        const emptyEl = transcriptContent.querySelector('.empty-indicator');
        if (emptyEl) emptyEl.textContent = t.waiting_speech;
    }
}

function updateAudioButtonVisibility() {
    if (!audioListenBtn) return;
    if (currentLang !== 'en') {
        audioListenBtn.style.display = 'inline-flex';
    } else {
        audioListenBtn.style.display = 'none';
        stopAudioPlayback();
    }
}

function stopAudioPlayback() {
    audioEpoch++;
    audioPlayChain = Promise.resolve();
    isAudioListening = false;
    isAudioMuted = false;
    nextAudioTime = 0;
    hideAudioListenBanner();
    if (audioListenBtn) {
        audioListenBtn.classList.remove('active', 'muted');
        refreshAudioListenBtnText();
    }
    if (audioCtx) {
        try {
            audioCtx.close();
        } catch (e) {}
        audioCtx = null;
    }
}

function playPcm24kBase64(base64Data) {
    if (!base64Data || !isAudioListening || isAudioMuted) return;
    const scheduledEpoch = audioEpoch;
    const runChunk = async () => {
        if (scheduledEpoch !== audioEpoch || !isAudioListening || isAudioMuted) return;
        try {
            const AudioContextClass = window.AudioContext || window.webkitAudioContext;
            if (!AudioContextClass) return;
            if (!audioCtx || audioCtx.state === 'closed') {
                // Hardware-rate context; 24kHz PCM is resampled
                // natively by createBuffer() below.
                audioCtx = new AudioContextClass();
            }
            if (audioCtx.state === 'suspended') {
                await audioCtx.resume();
            }
            if (scheduledEpoch !== audioEpoch || !isAudioListening || isAudioMuted || !audioCtx || audioCtx.state === 'closed') {
                return;
            }

            // Decode base64 to 16-bit linear PCM little-endian,
            // sample by sample (avoids byteOffset alignment bugs).
            const decodeB64 = (typeof window !== 'undefined' && typeof window.atob === 'function') ? window.atob : atob;
            const binaryStr = decodeB64(base64Data);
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
                lastAudioActivityAt = Date.now();
                const audioBuf = audioCtx.createBuffer(1, float32.length, 24000);
                audioBuf.copyToChannel(float32, 0);

                const source = audioCtx.createBufferSource();
                source.buffer = audioBuf;
                source.connect(audioCtx.destination);

                // Schedule gaplessly, re-anchor when drift exceeds 4.0s,
                // and cap lookahead at 4.5s to prevent unbounded latency.
                const currentTime = audioCtx.currentTime;
                let startTime = (nextAudioTime < currentTime || nextAudioTime > currentTime + 4.0)
                    ? (currentTime + 0.02)
                    : nextAudioTime;
                startTime = Math.min(startTime, currentTime + 4.5);
                source.start(startTime);
                nextAudioTime = Math.min(startTime + audioBuf.duration, currentTime + 4.5);
            }
        } catch (audioErr) {
            console.error("Audio playback error:", audioErr);
        }
    };
    audioPlayChain = audioPlayChain.then(runChunk, runChunk);
}

function refreshAudioListenBannerText() {
    const banner = document.getElementById('audioListenBanner');
    if (!banner) return;
    const t = getUiStrings(currentLang);
    banner.textContent = t.audio_banner || getUiStrings('en').audio_banner;
    banner.setAttribute('aria-label', banner.textContent);
}

function showAudioListenBanner() {
    if (isAudioListening) return;
    updateAudioButtonVisibility();
    const banner = document.getElementById('audioListenBanner');
    if (!banner) return;
    refreshAudioListenBannerText();
    banner.style.display = 'block';
}

function hideAudioListenBanner() {
    const banner = document.getElementById('audioListenBanner');
    if (banner) banner.style.display = 'none';
}

async function startAudioListening() {
    const myEpoch = audioEpoch;
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!audioCtx || audioCtx.state === 'closed') {
        // Never force a sampleRate here: WebKit/Safari throws
        // NotSupportedError on non-hardware rates. 24kHz PCM buffers
        // are resampled natively by createBuffer() instead.
        audioCtx = new AudioContextClass();
    }
    if (audioCtx.state === 'suspended') {
        await audioCtx.resume();
    }
    if (myEpoch !== audioEpoch || !audioCtx || audioCtx.state === 'closed') {
        return;
    }
    isAudioListening = true;
    isAudioMuted = false;
    nextAudioTime = audioCtx.currentTime;
    hideAudioListenBanner();
    if (audioListenBtn) {
        audioListenBtn.classList.remove('muted');
        audioListenBtn.classList.add('active');
        refreshAudioListenBtnText();
    }
}

if (audioListenBtn) {
    audioListenBtn.addEventListener('click', async () => {
        if (!isAudioListening) {
            // Activate listening
            try {
                await startAudioListening();
            } catch (err) {
                console.error('Failed to initialize AudioContext:', err);
            }
        } else if (!isAudioMuted) {
            // Mute
            audioEpoch++;
            audioPlayChain = Promise.resolve();
            isAudioMuted = true;
            audioListenBtn.classList.remove('active');
            audioListenBtn.classList.add('muted');
            refreshAudioListenBtnText();
        } else {
            // Unmute
            const myEpoch = audioEpoch;
            isAudioMuted = false;
            if (audioCtx && audioCtx.state === 'suspended') {
                await audioCtx.resume();
            }
            if (myEpoch !== audioEpoch || isAudioMuted || !isAudioListening || !audioCtx || audioCtx.state === 'closed') {
                return;
            }
            nextAudioTime = Math.max(audioCtx.currentTime, nextAudioTime);
            audioListenBtn.classList.remove('muted');
            audioListenBtn.classList.add('active');
            refreshAudioListenBtnText();
        }
    });
}

// Banner pill tap behaves exactly like the listen button.
if (audioListenBanner) {
    const activateFromBanner = async () => {
        try {
            await startAudioListening();
        } catch (err) {
            console.error('Failed to initialize AudioContext:', err);
        }
    };
    audioListenBanner.addEventListener('click', activateFromBanner);
    audioListenBanner.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            activateFromBanner();
        }
    });
}

// Mode Selector: Scrollable History vs Smooth Flow vs Live Prompter
function applyDisplayMode(mode) {
    currentMode = mode;
    Prefs.set('voxstream_display_mode', currentMode);
    if (displayModeSelect) displayModeSelect.value = currentMode;

    if (currentMode === 'live') {
        document.body.classList.add('mode-live');
        document.body.classList.remove('mode-smooth');
        maxHistorySentences = 2;
        while (finalSentences.length > 2) finalSentences.shift();
        syncParagraphStartIndices();

        // Instantly prune DOM to max 2 lines
        if (transcriptContent) {
            const finals = Array.from(transcriptContent.querySelectorAll('.caption-sentence:not(#liveInterimNode)'));
            while (finals.length > 2) {
                const oldNode = finals.shift();
                oldNode.remove();
            }
            scrollToBottom(false);
        }
        if (typeof updateWordSpeedControlVisibility === 'function') updateWordSpeedControlVisibility();
    } else if (currentMode === 'smooth') {
        document.body.classList.remove('mode-live');
        document.body.classList.add('mode-smooth');
        maxHistorySentences = 300;
        if (isFinalOnlyMode) {
            clearInterimLine();
        }
        if (transcriptContent) {
            transcriptContent.classList.remove('faded');
        }
        if (finalSentences.length <= 2) {
            loadServerHistory();
        } else {
            renderCaptions();
        }
        if (typeof updateWordSpeedControlVisibility === 'function') updateWordSpeedControlVisibility();
    } else {
        document.body.classList.remove('mode-live');
        document.body.classList.remove('mode-smooth');
        maxHistorySentences = 300;
        if (transcriptContent) {
            transcriptContent.classList.remove('faded');
        }
        if (finalSentences.length <= 2) {
            loadServerHistory();
        } else {
            renderCaptions();
        }
        if (typeof updateWordSpeedControlVisibility === 'function') updateWordSpeedControlVisibility();
    }
}

if (displayModeSelect) {
    displayModeSelect.value = currentMode;
    displayModeSelect.addEventListener('change', (e) => {
        applyDisplayMode(e.target.value);
    });
}

// Language Selector
if (langSelect) {
    langSelect.value = currentLang;
    updateAudioButtonVisibility();
    applyUiLanguage(currentLang);
    langSelect.addEventListener('change', async (e) => {
        const newLang = e.target.value;
        currentLang = newLang;
        Prefs.set('voxstream_display_lang', currentLang);
        updateAudioButtonVisibility();
        applyUiLanguage(currentLang);

        const basePath = (window.location && window.location.pathname) || '/display';
        const newUrl = currentLang === 'en'
            ? basePath
            : `${basePath}?lang=${encodeURIComponent(currentLang)}`;
        if (window.history && typeof window.history.replaceState === 'function') {
            window.history.replaceState(null, '', newUrl);
        }

        if (typeof reconnectTimer !== 'undefined' && reconnectTimer !== null) {
            clearTimeout(reconnectTimer);
            reconnectTimer = null;
        }
        if (ws) {
            ws.onopen = null;
            ws.onmessage = null;
            ws.onclose = null;
            ws.onerror = null;
            try { ws.close(); } catch (err) {}
            ws = null;
        }

        captionTranslateChain = Promise.resolve();
        clearInterimLine();
        finalSentences = [];
        paragraphStartFlags = [];
        paragraphStartIndices = new Set();
        lastFinalUtteranceId = 0;
        lastHistoryId = 0;
        lastSeenSeq = 0;
        hasFullHistoryLoaded = false;
        historyLoadedLang = newLang;
        awaitingLangSnapshot = true;
        forceSyncToken++;
        forceSyncInFlight = false;
        pendingReconnectSnapshot = null;
        renderCaptions();

        if (currentMode !== 'live') {
            await loadServerHistory(false);
            if (currentLang !== newLang) return;
        }

        connectWebSocket();
    });
}

// Live Clock
function updateClock() {
    if (!clockDisplay) return;
    const now = new Date();
    clockDisplay.textContent = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}
setInterval(updateClock, 1000);
updateClock();

// Font Size & Family Controls
let fontSizeToastTimer = null;
function showFontSizeToast(size) {
    let toast = document.getElementById('fontSizeToast');
    if (!toast) {
        toast = document.createElement('div');
        toast.id = 'fontSizeToast';
        toast.className = 'font-size-toast';
        document.body.appendChild(toast);
    }
    toast.textContent = `${getUiStrings(currentLang).font_size}: ${size}px`;
    toast.classList.add('show');
    if (fontSizeToastTimer) clearTimeout(fontSizeToastTimer);
    fontSizeToastTimer = setTimeout(() => {
        toast.classList.remove('show');
    }, TIMING.TOAST_DURATION_MS);
}

function setFontSize(size, showToastFlag = false) {
    if (!Number.isFinite(size)) size = defaultFontSize;
    const minSize = isSmallPhone ? 16 : 18;
    const maxSize = isSmallPhone ? 56 : 96;
    currentFontSize = Math.max(minSize, Math.min(maxSize, size));
    document.documentElement.style.setProperty('--font-size', `${currentFontSize}px`);
    Prefs.set('voxstream_display_fontsize', currentFontSize);
    const modalVal = document.getElementById('modalFontSizeVal');
    if (modalVal) modalVal.textContent = `${currentFontSize}px`;
    if (showToastFlag) showFontSizeToast(currentFontSize);
}

function setFontFamily(font) {
    document.documentElement.style.setProperty('--font-family', font);
    Prefs.set('voxstream_display_font', font);
    if (fontSelect) fontSelect.value = font;
}

const savedSize = Prefs.get('voxstream_display_fontsize', null);
if (savedSize) {
    let parsed = parseInt(savedSize);
    // If on mobile and a giant desktop size (e.g. 48px) was previously saved, normalize to mobile default
    if (isSmallPhone && parsed > 36) parsed = defaultFontSize;
    else if (isTablet && parsed > 56) parsed = defaultFontSize;
    setFontSize(parsed);
} else {
    setFontSize(defaultFontSize);
}

const savedFont = Prefs.get('voxstream_display_font', null);
if (savedFont) setFontFamily(savedFont);

if (fontSelect) {
    fontSelect.addEventListener('change', (e) => {
        setFontFamily(e.target.value);
    });
}

// Color Theme
// FIX: Collect theme classes into array first, then remove — avoids
// classList iterator mutation bug where classes can be skipped.
// NOTE: /^theme-[a-z0-9\-]+$/ already matches 'theme-custom'.
const CUSTOM_THEME_KEY = 'voxstream_display_custom_theme';
const DEFAULT_CUSTOM_THEME = {
    bg: '#0B0F19',
    text: '#FFFFFF',
    interim: '#38BDF8',
    muted: '#94A3B8',
    card: '#141C2B',
    border: '#334155'
};
const CUSTOM_VAR_MAP = {
    bg: '--bg-color',
    text: '--text-color',
    interim: '--interim-color',
    muted: '--text-muted',
    card: '--card-bg',
    border: '--border'
};

function normalizeHex(value, fallback) {
    if (typeof value !== 'string') return fallback;
    let v = value.trim();
    if (/^#[0-9a-fA-F]{6}$/.test(v)) return '#' + v.slice(1).toUpperCase();
    const short = /^#([0-9a-fA-F]{3})$/.exec(v);
    if (short) {
        const s = short[1];
        return ('#' + s[0] + s[0] + s[1] + s[1] + s[2] + s[2]).toUpperCase();
    }
    return fallback;
}

function loadCustomTheme() {
    const theme = { ...DEFAULT_CUSTOM_THEME };
    try {
        const raw = Prefs.get(CUSTOM_THEME_KEY, null);
        if (raw) {
            const parsed = JSON.parse(raw);
            for (const key of Object.keys(DEFAULT_CUSTOM_THEME)) {
                if (typeof parsed[key] === 'string') {
                    theme[key] = normalizeHex(parsed[key], DEFAULT_CUSTOM_THEME[key]);
                }
            }
        }
    } catch (err) {}
    return theme;
}

let customTheme = loadCustomTheme();

// Relative luminance (0..1) used to pick a readable caption text-shadow.
function bgLuminance(hex) {
    const c = normalizeHex(hex, '#000000');
    const r = parseInt(c.slice(1, 3), 16) / 255;
    const g = parseInt(c.slice(3, 5), 16) / 255;
    const b = parseInt(c.slice(5, 7), 16) / 255;
    const lin = (u) => (u <= 0.03928 ? u / 12.92 : Math.pow((u + 0.055) / 1.055, 2.4));
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

function updateCustomPreview() {
    const preview = document.getElementById('customPreview');
    if (!preview) return;
    preview.style.background = customTheme.bg;
    preview.style.borderColor = customTheme.border;
    const finalEl = document.getElementById('customPreviewFinal');
    const interimEl = document.getElementById('customPreviewInterim');
    const mutedEl = document.getElementById('customPreviewMuted');
    const noTextShadow = document.body.classList.contains('no-text-shadow');
    const bionicOn = document.body.classList.contains('bionic-active')
        && typeof formatBionicReading === 'function';
    // Paint a preview line, rendering a Bionic sample when Bionic
    // Reading is toggled on so the chip mirrors the live captions.
    function paintPreviewLine(el, sampleText, baseColor, suffix, isBionicAllowed = true) {
        if (!el) return;
        el.style.color = baseColor;
        el.style.fontWeight = (bionicOn && isBionicAllowed) ? '400' : '';
        if (bionicOn && isBionicAllowed) {
            el.innerHTML = formatBionicReading(sampleText);
            if (suffix) el.append(document.createTextNode(suffix));
            const fixations = el.querySelectorAll('.bionic-fixation');
            for (const fx of fixations) {
                fx.style.color = baseColor;
                fx.style.fontWeight = '900';
            }
        } else {
            el.textContent = sampleText + (suffix || '');
        }
    }
    if (finalEl) {
        paintPreviewLine(finalEl, 'This is how final captions look', customTheme.text, '', true);
        finalEl.style.textShadow = (noTextShadow || bgLuminance(customTheme.bg) > 0.6)
            ? 'none'
            : '0 2px 8px rgba(0, 0, 0, 0.6)';
    }
    if (interimEl) {
        paintPreviewLine(interimEl, 'Live speech appears like this', customTheme.interim, ' ▍', false);
        interimEl.style.textShadow = noTextShadow ? 'none' : '';
    }
    if (mutedEl) mutedEl.style.color = customTheme.muted;
}

function applyCustomThemeVars() {
    // NOTE: vars live on document.body (inline), because the
    // body.theme-custom stylesheet rule would otherwise win over
    // inherited values from :root for body and all descendants.
    const target = document.body;
    for (const [key, cssVar] of Object.entries(CUSTOM_VAR_MAP)) {
        target.style.setProperty(cssVar, customTheme[key]);
    }
    // Light backgrounds need no dark text-shadow; dark ones keep it.
    // The no-text-shadow toggle always wins for borderless words.
    target.style.setProperty('--caption-shadow',
        (document.body.classList.contains('no-text-shadow') || bgLuminance(customTheme.bg) > 0.6)
            ? 'none'
            : '0 2px 8px rgba(0, 0, 0, 0.6)');
    updateCustomPreview();
}

function clearCustomThemeVars() {
    const target = document.body;
    for (const cssVar of Object.values(CUSTOM_VAR_MAP)) {
        target.style.removeProperty(cssVar);
    }
    target.style.removeProperty('--caption-shadow');
}

function persistCustomTheme() {
    Prefs.set(CUSTOM_THEME_KEY, JSON.stringify(customTheme));
}

function syncCustomInputs() {
    const pairs = [
        ['customBg', 'customBgHex', 'bg'],
        ['customText', 'customTextHex', 'text'],
        ['customInterim', 'customInterimHex', 'interim'],
        ['customMuted', 'customMutedHex', 'muted'],
        ['customCard', 'customCardHex', 'card'],
        ['customBorder', 'customBorderHex', 'border']
    ];
    for (const [pickerId, hexId, key] of pairs) {
        const picker = document.getElementById(pickerId);
        const hex = document.getElementById(hexId);
        if (picker) picker.value = normalizeHex(customTheme[key], DEFAULT_CUSTOM_THEME[key]);
        if (hex) hex.value = normalizeHex(customTheme[key], DEFAULT_CUSTOM_THEME[key]);
    }
    updateCustomPreview();
}

function setCustomColor(key, value, source) {
    const hex = normalizeHex(value, null);
    if (!hex) {
        if (source === 'hex') syncCustomInputs();
        return;
    }
    customTheme[key] = hex;
    persistCustomTheme();
    if (document.body.classList.contains('theme-custom')) applyCustomThemeVars();
    else updateCustomPreview();
    // Keep the paired control in sync without clobbering the one being typed in.
    const pairIds = {
        bg: ['customBg', 'customBgHex'],
        text: ['customText', 'customTextHex'],
        interim: ['customInterim', 'customInterimHex'],
        muted: ['customMuted', 'customMutedHex'],
        card: ['customCard', 'customCardHex'],
        border: ['customBorder', 'customBorderHex']
    }[key];
    if (pairIds) {
        const otherId = source === 'picker' ? pairIds[1] : pairIds[0];
        const other = document.getElementById(otherId);
        if (other && other.value !== hex) other.value = hex;
    }
}

function wireCustomColorControls() {
    const pairs = [
        ['customBg', 'customBgHex', 'bg'],
        ['customText', 'customTextHex', 'text'],
        ['customInterim', 'customInterimHex', 'interim'],
        ['customMuted', 'customMutedHex', 'muted'],
        ['customCard', 'customCardHex', 'card'],
        ['customBorder', 'customBorderHex', 'border']
    ];
    for (const [pickerId, hexId, key] of pairs) {
        const picker = document.getElementById(pickerId);
        const hex = document.getElementById(hexId);
        if (picker) {
            picker.addEventListener('input', (e) => setCustomColor(key, e.target.value, 'picker'));
        }
        if (hex) {
            hex.addEventListener('input', (e) => setCustomColor(key, e.target.value, 'hex'));
            hex.addEventListener('change', (e) => {
                setCustomColor(key, e.target.value, 'hex');
                syncCustomInputs();
            });
        }
    }
    const resetBtn = document.getElementById('btnResetCustomTheme');
    if (resetBtn) {
        resetBtn.addEventListener('click', () => {
            customTheme = { ...DEFAULT_CUSTOM_THEME };
            persistCustomTheme();
            syncCustomInputs();
            if (document.body.classList.contains('theme-custom')) applyCustomThemeVars();
        });
    }
}

function setTheme(theme) {
    if (!theme || !/^theme-[a-z0-9\-]+$/.test(theme)) return;
    const toRemove = [];
    document.body.classList.forEach(c => {
        if (c.startsWith('theme-')) toRemove.push(c);
    });
    toRemove.forEach(c => document.body.classList.remove(c));
    document.body.classList.add(theme);
    if (themeSelect) themeSelect.value = theme;
    const panel = document.getElementById('customThemePanel');
    if (panel) panel.style.display = (theme === 'theme-custom') ? 'block' : 'none';
    if (theme === 'theme-custom') {
        applyCustomThemeVars();
    } else {
        clearCustomThemeVars();
    }
}

wireCustomColorControls();
syncCustomInputs();

const savedTheme = Prefs.get('voxstream_display_theme', null);
if (savedTheme) setTheme(savedTheme);
else if (themeSelect && themeSelect.value === 'theme-custom') setTheme('theme-custom');

if (themeSelect) {
    themeSelect.addEventListener('change', (e) => {
        setTheme(e.target.value);
        Prefs.set('voxstream_display_theme', e.target.value);
    });
}

// 📏 Per-Device Line-Height Slider (Default: 1.45x)
const DEFAULT_LINE_HEIGHT = 1.45;
let customLineHeight = DEFAULT_LINE_HEIGHT;

function applyCustomLineHeight(val, persist = true) {
    let num = Number(val);
    if (!Number.isFinite(num)) num = DEFAULT_LINE_HEIGHT;
    const clamped = Math.max(1.3, Math.min(1.9, Math.round(num * 20) / 20));
    customLineHeight = clamped;
    const lhSlider = document.getElementById('lineHeightSlider');
    const lhBadge = document.getElementById('lineHeightValBadge');
    if (lhSlider) lhSlider.value = String(clamped);
    if (lhBadge) lhBadge.textContent = `${clamped.toFixed(2).replace(/0$/, '')}×`;
    const effective = (chkDisplayA11y && chkDisplayA11y.checked)
        ? String(Math.max(customLineHeight, 1.65))
        : String(customLineHeight);
    document.documentElement.style.setProperty('--line-height', effective);
    if (persist) {
        Prefs.set('voxstream_display_line_height', String(clamped));
    }
}

{
    const savedLh = Prefs.get('voxstream_display_line_height', null);
    if (savedLh !== null && !isNaN(Number(savedLh))) {
        applyCustomLineHeight(Number(savedLh), false);
    } else {
        applyCustomLineHeight(DEFAULT_LINE_HEIGHT, false);
    }
}

if (lineHeightSlider) {
    lineHeightSlider.addEventListener('input', (e) => applyCustomLineHeight(e.target.value, true));
}
if (btnResetLineHeight) {
    btnResetLineHeight.addEventListener('click', () => {
        Prefs.remove('voxstream_display_line_height');
        applyCustomLineHeight(DEFAULT_LINE_HEIGHT, false);
    });
}

// 1-Click Accessibility / Visual Aid Mode Handler
function applyDisplayA11yMode(enabled) {
    if (enabled) {
        document.documentElement.style.setProperty("--letter-spacing", "0.06em");
        document.documentElement.style.setProperty("--word-spacing", "0.15em");
        document.documentElement.style.setProperty("--line-height", String(Math.max(customLineHeight || 1.45, 1.65)));
        document.documentElement.style.setProperty("--font-style", "normal");
    } else {
        document.documentElement.style.setProperty("--letter-spacing", "normal");
        document.documentElement.style.setProperty("--word-spacing", "normal");
        document.documentElement.style.setProperty("--line-height", String(customLineHeight || 1.45));
        document.documentElement.style.setProperty("--font-style", "normal");
    }
    if (chkDisplayA11y) chkDisplayA11y.checked = enabled;
    Prefs.set("voxstream_display_a11y", enabled ? "true" : "false");
}

if (Prefs.getBool("voxstream_display_a11y", false)) applyDisplayA11yMode(true);

if (chkDisplayA11y) {
    chkDisplayA11y.addEventListener("change", (e) => applyDisplayA11yMode(e.target.checked));
}

        // 🔤 Normalize Punctuation Spacing (fixes e.g. "like.Guys" -> "like. Guys")
function normalizePunctuationSpacing(text) {
    if (!text) return '';
    return text
        .replace(/\s+([,.:;?!])/g, '$1')
        .replace(/([,;?!])([a-zA-Z])/g, '$1 $2')
        .replace(/(:)([a-zA-Z])/g, '$1 $2')
        .replace(/\b([a-zA-Z]{2,})\.([A-Z])/g, '$1. $2')
        .replace(/([.?!,;:]["'\)\]])([a-zA-Z])/g, '$1 $2')
        .replace(/\b([a-z]+)([A-Z][a-z]+)\b/g, '$1 $2')
        .replace(/[ \t]+/g, ' ')
        .trim();
}

// ⚡ Bionic Reading (Saccadic Word Fixation)
function formatBionicReading(text) {
    if (!text) return '';
    text = normalizePunctuationSpacing(text);
    if (!isBionicReadingEnabled) {
        return escapeHtml(text);
    }

    return text.split(/(\s+)/).map(part => {
        if (/^\s+$/.test(part)) return part;

        const match = part.match(/^([^a-zA-Z0-9\u00C0-\u024F\u1E00-\u1EFF]*)([a-zA-Z0-9\u00C0-\u024F\u1E00-\u1EFF]+)(.*)$/);
        if (!match) return escapeHtml(part);

        const leadingPunct = escapeHtml(match[1]);
        const word = match[2];
        const trailingPunct = escapeHtml(match[3]);

        const len = word.length;
        let boldLen = 1;
        if (len === 1) boldLen = 1;
        else if (len <= 3) boldLen = 1;
        else if (len <= 5) boldLen = 2;
        else if (len <= 8) boldLen = 3;
        else boldLen = Math.ceil(len * 0.45);

        const boldPart = escapeHtml(word.slice(0, boldLen));
        const restPart = escapeHtml(word.slice(boldLen));

        return `${leadingPunct}<b class="bionic-fixation">${boldPart}</b>${restPart}${trailingPunct}`;
    }).join('');
}

function applyDisplayBionicMode(enabled) {
    isBionicReadingEnabled = enabled;
    document.body.classList.toggle("bionic-active", enabled);
    if (chkDisplayBionic) chkDisplayBionic.checked = enabled;
    Prefs.set("voxstream_display_bionic", enabled ? "true" : "false");
    renderCaptions();
    if (typeof updateCustomPreview === "function") updateCustomPreview();
}

function applyBionicReading(enabled) {
    return applyDisplayBionicMode(enabled);
}
window.applyBionicReading = applyBionicReading;

if (Prefs.getBool("voxstream_display_bionic", false)) applyDisplayBionicMode(true);

if (chkDisplayBionic) {
    chkDisplayBionic.addEventListener("change", (e) => applyDisplayBionicMode(e.target.checked));
}

// 🎯 Active Focus Highlight Mode Handler

function updateWordSpeedControlVisibility() {
    const grp = document.getElementById('wordSpeedControlGroup');
    if (grp) {
        const shouldShow = (currentMode === 'smooth' || isPacedReadingEnabled);
        grp.style.display = shouldShow ? 'block' : 'none';
    }
    const anchorGrp = document.getElementById('teleprompterAnchorGroup');
    if (anchorGrp) {
        anchorGrp.style.display = (currentMode === 'smooth') ? 'flex' : 'none';
    }
    // Smooth Flow / paced readers need the WPM slider and Teleprompter
    // Anchor immediately, so keep the collapsible Pacing section open.
    const advDetails = document.getElementById('advancedSettingsDetails');
    if (advDetails && (currentMode === 'smooth' || isPacedReadingEnabled)) {
        advDetails.open = true;
    }
}

function applyDisplayReadingColumnMode(enabled) {
    isReadingColumnEnabled = !!enabled;
    document.body.classList.toggle("reading-column-mode", !!enabled);
    if (chkReadingColumn) chkReadingColumn.checked = isReadingColumnEnabled;
    Prefs.set("voxstream_display_reading_column", isReadingColumnEnabled ? "true" : "false");
}

function applyDisplayFocusHighlightMode(enabled) {
    isFocusHighlightEnabled = !!enabled;
    document.body.classList.toggle('focus-highlight-mode', isFocusHighlightEnabled);
    if (chkActiveFocusHighlight) chkActiveFocusHighlight.checked = isFocusHighlightEnabled;
    Prefs.set("voxstream_display_focus_highlight", isFocusHighlightEnabled ? "true" : "false");
}

function applyDisplayParagraphGroupingMode(enabled) {
    isParagraphGroupingEnabled = !!enabled;
    document.body.classList.toggle('paragraph-grouping-mode', isParagraphGroupingEnabled);
    if (chkParagraphGrouping) chkParagraphGrouping.checked = isParagraphGroupingEnabled;
    Prefs.set("voxstream_display_paragraph_grouping", isParagraphGroupingEnabled ? "true" : "false");
}

{
    const savedFocus = Prefs.get("voxstream_display_focus_highlight", null);
    if (savedFocus !== null) {
        applyDisplayFocusHighlightMode(savedFocus === "true");
    } else {
        applyDisplayFocusHighlightMode(false);
    }
}

{
    const savedGrouping = Prefs.get("voxstream_display_paragraph_grouping", null);
    if (savedGrouping !== null) {
        applyDisplayParagraphGroupingMode(savedGrouping === "true");
    } else {
        applyDisplayParagraphGroupingMode(false);
    }
}

{
    const urlReadingColumn = urlParams.get('reading_column');
    if (urlReadingColumn === '1' || urlReadingColumn === 'true' || urlReadingColumn === 'yes') {
        applyDisplayReadingColumnMode(true);
    } else if (urlReadingColumn === '0' || urlReadingColumn === 'false' || urlReadingColumn === 'no') {
        applyDisplayReadingColumnMode(false);
    } else {
        const savedReadingColumn = Prefs.get("voxstream_display_reading_column", null);
        if (savedReadingColumn !== null) {
            applyDisplayReadingColumnMode(savedReadingColumn === "true");
        } else {
            applyDisplayReadingColumnMode(false);
        }
    }
}

if (chkActiveFocusHighlight) {
    chkActiveFocusHighlight.addEventListener("change", (e) => applyDisplayFocusHighlightMode(e.target.checked));
}

if (chkParagraphGrouping) {
    chkParagraphGrouping.addEventListener("change", (e) => applyDisplayParagraphGroupingMode(e.target.checked));
}

if (chkReadingColumn) {
    chkReadingColumn.addEventListener("change", (e) => applyDisplayReadingColumnMode(e.target.checked));
}

// 🎬 Teleprompter Anchor (Smooth Flow): hold the active line ~2/3 down the screen
function applyTeleprompterAnchorMode(enabled) {
    isTeleprompterAnchorEnabled = !!enabled;
    document.body.classList.toggle('teleprompter-anchor', isTeleprompterAnchorEnabled);
    if (chkTeleprompterAnchor) chkTeleprompterAnchor.checked = isTeleprompterAnchorEnabled;
    Prefs.set('voxstream_display_teleprompter_anchor', isTeleprompterAnchorEnabled ? 'true' : 'false');
}

applyTeleprompterAnchorMode(Prefs.getBool('voxstream_display_teleprompter_anchor', false));

if (chkTeleprompterAnchor) {
    chkTeleprompterAnchor.addEventListener('change', (e) => applyTeleprompterAnchorMode(e.target.checked));
}

// 🐢 Slow Down Text / Paced Mode Handler
function applyDisplayPacingMode(enabled) {
    isPacedReadingEnabled = enabled;
    if (enabled) {
        document.body.classList.add("slow-flow-mode");
    } else {
        document.body.classList.remove("slow-flow-mode");
    }
    if (chkDisplayPacing) chkDisplayPacing.checked = enabled;
    Prefs.set("voxstream_display_pacing", enabled ? "true" : "false");
    updateWordSpeedControlVisibility();
}

if (Prefs.getBool("voxstream_display_pacing", false)) applyDisplayPacingMode(true);

updateWordSpeedControlVisibility();

if (chkDisplayPacing) {
    chkDisplayPacing.addEventListener("change", (e) => applyDisplayPacingMode(e.target.checked));
}

// 🌊 Per-Device Word Stream Speed Slider (Default: 285 WPM = 210ms/word)
const DEFAULT_WORD_SPEED_WPM = 285;
let customWordSpeedWpm = DEFAULT_WORD_SPEED_WPM;

function getBaseWordIntervalMs() {
    const wpm = Math.max(100, Math.min(600, Number(customWordSpeedWpm) || DEFAULT_WORD_SPEED_WPM));
    const baseMs = Math.round(60000 / wpm);
    // If "🐢 Slow Down Text" is also toggled on, add 45% more breathing time per word
    return isPacedReadingEnabled ? Math.round(baseMs * 1.45) : baseMs;
}

function applyWordSpeedWpm(wpm, persist = true) {
    const clamped = Math.max(120, Math.min(500, Math.round(Number(wpm) || DEFAULT_WORD_SPEED_WPM)));
    customWordSpeedWpm = clamped;
    const ms = Math.round(60000 / clamped);
    if (wordSpeedSlider) wordSpeedSlider.value = String(clamped);
    if (wordSpeedValBadge) wordSpeedValBadge.textContent = `${clamped} WPM (${ms}ms)`;
    if (persist) {
        Prefs.set("voxstream_display_word_speed_wpm", String(clamped));
    }
}

{
    const urlWpm = urlParams.get("word_wpm");
    const savedWpm = Prefs.get("voxstream_display_word_speed_wpm", null);
    if (urlWpm !== null && !isNaN(Number(urlWpm))) {
        applyWordSpeedWpm(Number(urlWpm), false);
    } else if (savedWpm !== null && !isNaN(Number(savedWpm))) {
        applyWordSpeedWpm(Number(savedWpm), false);
    } else {
        applyWordSpeedWpm(DEFAULT_WORD_SPEED_WPM, false);
    }
}

if (wordSpeedSlider) {
    wordSpeedSlider.addEventListener("input", (e) => applyWordSpeedWpm(e.target.value, true));
}
if (btnResetWordSpeed) {
    btnResetWordSpeed.addEventListener("click", () => applyWordSpeedWpm(DEFAULT_WORD_SPEED_WPM, true));
}

// ✨ Final-Only Mode Handler (Only show captions once fully prepared)
function applyDisplayFinalOnlyMode(enabled) {
    isFinalOnlyMode = enabled;
    document.body.classList.toggle("final-only-mode", enabled);
    if (chkDisplayFinalOnly) chkDisplayFinalOnly.checked = enabled;
    Prefs.set("voxstream_display_final_only", enabled ? "true" : "false");
    if (enabled) {
        clearInterimLine();
    }
    renderCaptions();
}

{
    const urlFinalOnly = urlParams.get('final_only');
    if (urlFinalOnly === '1' || urlFinalOnly === 'true' || urlFinalOnly === 'yes') {
        applyDisplayFinalOnlyMode(true);
    } else {
        const savedFinalOnly = Prefs.get("voxstream_display_final_only", null);
        if (savedFinalOnly !== null) {
            applyDisplayFinalOnlyMode(savedFinalOnly === "true");
        }
    }
}

if (chkDisplayFinalOnly) {
    chkDisplayFinalOnly.addEventListener("change", (e) => applyDisplayFinalOnlyMode(e.target.checked));
}

// 🔤 Disable Text Shadow / Border on Words (all themes)
function applyDisplayNoTextShadowMode(enabled) {
    document.body.classList.toggle("no-text-shadow", enabled);
    if (chkDisableTextShadow) chkDisableTextShadow.checked = enabled;
    Prefs.set("voxstream_display_no_text_shadow", enabled ? "true" : "false");
    // Keep the Custom Theme live vars + preview chip in sync.
    if (document.body.classList.contains('theme-custom')) applyCustomThemeVars();
    else updateCustomPreview();
}

{
    const savedNoTextShadow = Prefs.get("voxstream_display_no_text_shadow", null);
    if (savedNoTextShadow !== null) {
        applyDisplayNoTextShadowMode(savedNoTextShadow === "true");
    }
}

if (chkDisableTextShadow) {
    chkDisableTextShadow.addEventListener("change", (e) => applyDisplayNoTextShadowMode(e.target.checked));
}

// 📖 Scripture / Bible Overlay Display Toggle
function applyDisplayScriptureOverlayMode(enabled) {
    isScriptureOverlayEnabled = !!enabled;
    if (chkShowScriptureOverlay) chkShowScriptureOverlay.checked = isScriptureOverlayEnabled;
    Prefs.set("voxstream_display_show_scripture", isScriptureOverlayEnabled ? "true" : "false");
    if (!isScriptureOverlayEnabled) {
        if (typeof dismissStageScripture === 'function') dismissStageScripture();
    }
}

{
    const urlBible = urlParams.get('bible') || urlParams.get('scripture');
    if (urlBible !== null) {
        applyDisplayScriptureOverlayMode(!(urlBible === '0' || urlBible === 'false' || urlBible === 'off' || urlBible === 'no'));
    } else {
        const savedScripture = Prefs.get("voxstream_display_show_scripture", null);
        if (savedScripture !== null) {
            applyDisplayScriptureOverlayMode(savedScripture === "true");
        } else {
            applyDisplayScriptureOverlayMode(true);
        }
    }
}

if (chkShowScriptureOverlay) {
    chkShowScriptureOverlay.addEventListener("change", (e) => applyDisplayScriptureOverlayMode(e.target.checked));
}

// Settings Modal Open/Close Logic
if (btnOpenSettings && settingsModal) {
    btnOpenSettings.addEventListener('click', () => {
        if (typeof updateWordSpeedControlVisibility === 'function') updateWordSpeedControlVisibility();
        settingsModal.style.display = 'flex';
    });
}
if (btnCloseSettings && settingsModal) {
    btnCloseSettings.addEventListener('click', () => {
        settingsModal.style.display = 'none';
    });
}
if (btnDoneSettings && settingsModal) {
    btnDoneSettings.addEventListener('click', () => {
        settingsModal.style.display = 'none';
    });
}
if (settingsModal) {
    settingsModal.addEventListener('click', (e) => {
        if (e.target === settingsModal) {
            settingsModal.style.display = 'none';
        }
    });
}

// Action Buttons
if (btnFontInc) btnFontInc.addEventListener('click', () => setFontSize(currentFontSize + 4, true));

if (btnFontDec) btnFontDec.addEventListener('click', () => setFontSize(currentFontSize - 4, true));

if (btnModalFontInc) btnModalFontInc.addEventListener('click', () => setFontSize(currentFontSize + (isMobile ? 2 : 4), true));

if (btnModalFontDec) btnModalFontDec.addEventListener('click', () => setFontSize(currentFontSize - (isMobile ? 2 : 4), true));

// Two-Finger Pinch to Resize Text (Mobile Accessibility)
let initialPinchDist = null;
let initialPinchFontSize = currentFontSize;
window.addEventListener('touchstart', (e) => {
    if (e.touches.length === 2) {
        const dx = e.touches[0].clientX - e.touches[1].clientX;
        const dy = e.touches[0].clientY - e.touches[1].clientY;
        initialPinchDist = Math.hypot(dx, dy);
        initialPinchFontSize = currentFontSize;
    }
}, { passive: true });

window.addEventListener('touchmove', (e) => {
    if (e.touches.length === 2 && initialPinchDist) {
        const dx = e.touches[0].clientX - e.touches[1].clientX;
        const dy = e.touches[0].clientY - e.touches[1].clientY;
        const dist = Math.hypot(dx, dy);
        if (dist > 10) {
            const scale = dist / initialPinchDist;
            const targetSize = Math.round(initialPinchFontSize * scale);
            setFontSize(targetSize, true);
        }
    }
}, { passive: true });

window.addEventListener('touchend', (e) => {
    if (e.touches.length < 2) {
        initialPinchDist = null;
    }
}, { passive: true });

if (btnClear) {
    btnClear.addEventListener('click', () => {
        clearAllCaptions();
    });
}

if (btnModalClearHistory) {
    btnModalClearHistory.addEventListener('click', () => {
        clearAllCaptions();
        if (settingsModal) settingsModal.style.display = 'none';
    });
}

// FIX: Add webkit prefix fallback — requestFullscreen() silently fails
// in Safari without webkitRequestFullscreen().
if (btnFullscreen) {
    btnFullscreen.addEventListener('click', () => {
        const el = document.documentElement;
        const isFullscreen = document.fullscreenElement || document.webkitFullscreenElement;
        if (!isFullscreen) {
            if (el.requestFullscreen) {
                el.requestFullscreen().catch(() => {});
            } else if (el.webkitRequestFullscreen) {
                el.webkitRequestFullscreen();
            }
        } else {
            if (document.exitFullscreen) {
                document.exitFullscreen().catch(() => {});
            } else if (document.webkitExitFullscreen) {
                document.webkitExitFullscreen();
            }
        }
    });
}

function updateFloatingButtons() {
    // 1. Settings Gear: Show at top-right ONLY when top header bar is collapsed
    if (btnToggleHeader && headerBar) {
        if (headerBar.classList.contains('hidden')) {
            btnToggleHeader.classList.add('visible');
        } else {
            btnToggleHeader.classList.remove('visible');
        }
    }

    // 2. Jump to Live Button: Show at bottom-right ONLY when scrolled up away from live captions
    if (autoScroll) {
        missedSentencesWhileScrolledUp = 0;
    }
    document.body.classList.toggle('history-browsing', !autoScroll);
    if (btnScrollBottom) {
        if (!autoScroll) {
            btnScrollBottom.classList.add('visible');
        } else {
            btnScrollBottom.classList.remove('visible');
        }
        if (!autoScroll && missedSentencesWhileScrolledUp > 0) {
            btnScrollBottom.textContent = `↓ ${missedSentencesWhileScrolledUp} new · Resume Auto-Scroll`;
        } else {
            btnScrollBottom.textContent = '↓ Resume Auto-Scroll';
        }
    }
}

function applyHeaderCollapsed(collapsed, persist = true) {
    const isCollapsed = Boolean(collapsed);
    if (headerBar) {
        headerBar.classList.toggle('hidden', isCollapsed);
    }
    if (persist) {
        Prefs.set(HEADER_COLLAPSED_PREF_KEY, isCollapsed ? 'true' : 'false');
    }
    updateFloatingButtons();
}

applyHeaderCollapsed(
    Prefs.getBool(HEADER_COLLAPSED_PREF_KEY, DEFAULT_PREFS.headerCollapsed),
    false
);

if (btnToggleHeader && headerBar) {
    btnToggleHeader.addEventListener('click', () => applyHeaderCollapsed(false));
}

if (btnCollapseHeader && headerBar) {
    btnCollapseHeader.addEventListener('click', () => applyHeaderCollapsed(true));
}

if (btnScrollBottom) {
    btnScrollBottom.addEventListener('click', () => {
        autoScroll = true;
        missedSentencesWhileScrolledUp = 0;
        scrollToBottom(true);
        updateFloatingButtons();
    });
}

// Keyboard Shortcuts
window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
        if (tutorialModal) tutorialModal.style.display = 'none';
        if (pwaModal) pwaModal.style.display = 'none';
        if (settingsModal) settingsModal.style.display = 'none';
        if (shareModal) shareModal.style.display = 'none';
        if (scriptureReaderModal) scriptureReaderModal.style.display = 'none';
        return;
    }
    const tag = (e.target && e.target.tagName) || '';
    if (['INPUT', 'SELECT', 'TEXTAREA'].includes(tag)) return;
    if (tag === 'BUTTON' && (e.code === 'Space' || e.key === ' ' || e.key === 'Enter')) return;
    if (e.key === '?' || e.key === 't' || e.key === 'T') {
        toggleTutorialModal();
        return;
    }
    if (e.code === 'Space' || e.key === ' ') {
        e.preventDefault();
        autoScroll = !autoScroll;
        if (autoScroll) {
            scrollToBottom(true);
        }
        updateFloatingButtons();
        return;
    }
    if (['BUTTON'].includes(tag)) return;
    if (e.key === '+' || e.key === '=') setFontSize(currentFontSize + 4, true);
    if (e.key === '-' || e.key === '_') setFontSize(currentFontSize - 4, true);
    if (e.key === 's' || e.key === 'S') {
        if (settingsModal) {
            if (settingsModal.style.display !== 'flex' && typeof updateWordSpeedControlVisibility === 'function') updateWordSpeedControlVisibility();
            settingsModal.style.display = settingsModal.style.display === 'flex' ? 'none' : 'flex';
        }
    }
    if (e.key === 'b' || e.key === 'B') {
        if (scriptureReaderModal && scriptureReaderModal.style.display === 'flex') {
            closeScriptureReader();
        } else {
            openScriptureReader();
        }
    }
    if (e.key === 'h' || e.key === 'H') {
        if (headerBar) applyHeaderCollapsed(!headerBar.classList.contains('hidden'));
    }
    if (e.key === 'c' || e.key === 'C') {
        clearAllCaptions();
    }
    if (e.key === 'f' || e.key === 'F') {
        applyDisplayFinalOnlyMode(!isFinalOnlyMode);
    }
});
