// VoxStream display: shared prefs, timing, screen state, and DOM lookups (loads first).

const Prefs = {
    get(key, fallback) {
        try {
            const v = localStorage.getItem(key);
            return v === null ? fallback : v;
        } catch {
            return fallback;
        }
    },
    set(key, val) {
        try {
            localStorage.setItem(key, String(val));
        } catch {}
    },
    getBool(key, fallback) {
        const v = this.get(key, null);
        return v === null ? fallback : v === 'true';
    },
    remove(key) {
        try { localStorage.removeItem(key); } catch {}
    }
};
const DEFAULT_PREFS = {
    headerCollapsed: false
};
const HEADER_COLLAPSED_PREF_KEY = 'voxstream_display_header_collapsed';
const TIMING = {
    PROSODY_PAUSE_MS: 1500,
    IDLE_PAUSE_MARKER_MS: 4000,
    JUST_FINALIZED_HOLD_MS: 2200,
    INTERIM_GATE_STABILIZE_MS: 300,
    RECONNECT_INITIAL_MS: 2000,
    RECONNECT_MAX_MS: 10000,
    TOAST_DURATION_MS: 1200,
    IDLE_RELOAD_QUIET_MS: 20000,
    IDLE_RELOAD_HIDDEN_QUIET_MS: 5000,
    IDLE_RELOAD_USER_QUIET_MS: 10000,
    IDLE_RELOAD_COOLDOWN_MS: 60000,
    SW_UPDATE_CHECK_MS: 300000,
    IDLE_RELOAD_POLL_MS: 5000
};
// Screen & State
const isMobile = window.innerWidth <= 768;
const isTablet = (window.innerWidth >= 600 && window.innerWidth <= 1100) || (navigator.maxTouchPoints > 1 && window.innerWidth <= 1366);
const isSmallPhone = window.innerWidth < 600;
const defaultFontSize = isSmallPhone ? 24 : (isTablet ? 36 : 48);
let currentFontSize = defaultFontSize;

// URL & Preference State
const urlParams = new URLSearchParams(window.location.search);
let currentLang = urlParams.get('lang') || Prefs.get('voxstream_display_lang', 'en');
let currentMode = urlParams.get('mode') || Prefs.get('voxstream_display_mode', 'scrollable');

// In 'scrollable' mode we retain up to 300 sentences for scrolling back; in 'live' mode only 2 active lines
let maxHistorySentences = (currentMode === 'live') ? 2 : 300;

let finalSentences = [];
let interimText = "";
let lastSeenSeq = 0;
let lastFinalUtteranceId = 0;
let lastHistoryId = 0;
let lastInterimUtteranceId = 0;
let interimGen = 0;
let captionTranslateChain = Promise.resolve();
let hasFullHistoryLoaded = false;
let historyLoadedLang = currentLang;
let awaitingLangSnapshot = false;
let forceSyncInFlight = false;
let forceSyncToken = 0;
let pendingReconnectSnapshot = null;
let lastFinalTextAt = 0;
let pendingInterimText = null;
let interimRafPending = false;
let ws = null;
let autoScroll = true;
let silenceHideTimer = null;
        let isPacedReadingEnabled = false;
let isBionicReadingEnabled = false;
let isFinalOnlyMode = false;
let isScriptureOverlayEnabled = true;

// 📖 Readability Enhancements state
let lastFinalAppendedAt = 0;
let lastCaptionActivityAt = Date.now();
let lastAudioActivityAt = 0;
let lastUserActivityAt = Date.now();
let paragraphStartIndices = new Set();
let paragraphStartFlags = [];
let missedSentencesWhileScrolledUp = 0;
let pauseMarkerTimer = null;
let interimGateUtteranceId = 0;
let interimGateUnlocked = false;
let interimGateFirstWords = "";
let interimGateTimer = null;
let isTeleprompterAnchorEnabled = false;
let isFocusHighlightEnabled = false;
let isParagraphGroupingEnabled = false;
let isReadingColumnEnabled = false;
let isSmoothScrollingToBottom = false;
let smoothScrollTimer = null;
let scrollRafPending = false;
let pendingScrollSmooth = false;
let lastUserScrollUpGestureAt = 0;
let touchStartY = 0;
let wordStreamQueue = [];
let wordStreamTimer = null;
let smoothInterimNode = null;
let smoothInterimTargetWords = [];
let smoothInterimRenderedWords = [];
let smoothInterimSpans = [];
let justFinalizedTimer = null;
let lastInterimLineHeight = 0;
let stageScriptureTimer = null;
let lastShownScriptureData = null;
let sessionScriptures = [];
let currentReaderBook = "";
let currentReaderChapter = 1;
let currentReaderVerseStart = 1;
let currentReaderVerseEnd = null;

// DOM Elements
const stageContainer = document.getElementById('stageContainer');
const transcriptContent = document.getElementById('transcriptContent');
const clockDisplay = document.getElementById('clockDisplay');
const statusPill = document.getElementById('statusPill');
const statusText = document.getElementById('statusText');
const displayModeSelect = document.getElementById('displayModeSelect');
const langSelect = document.getElementById('langSelect');
const fontSelect = document.getElementById('fontSelect');
const themeSelect = document.getElementById('themeSelect');
const headerBar = document.getElementById('headerBar');

const chkDisplayA11y = document.getElementById('chkDisplayA11y');
const chkDisplayPacing = document.getElementById('chkDisplayPacing');
const chkDisplayBionic = document.getElementById('chkDisplayBionic');
const chkDisplayFinalOnly = document.getElementById('chkDisplayFinalOnly');
const chkDisableTextShadow = document.getElementById('chkDisableTextShadow');
const chkShowScriptureOverlay = document.getElementById('chkShowScriptureOverlay');
const chkTeleprompterAnchor = document.getElementById('chkTeleprompterAnchor');

const btnOpenSettings = document.getElementById('btnOpenSettings');
const btnCloseSettings = document.getElementById('btnCloseSettings');
const btnDoneSettings = document.getElementById('btnDoneSettings');
const settingsModal = document.getElementById('settingsModal');
const audioListenBtn = document.getElementById('audioListenBtn');
const scripturePrompterCard = document.getElementById("scripturePrompterCard");
const stageScriptureCitation = document.getElementById("stageScriptureCitation");
const stageScriptureText = document.getElementById("stageScriptureText");
const btnDismissStageScripture = document.getElementById("btnDismissStageScripture");
const INTERIM_FILLER_SINGLE = ['um', 'uh', 'umm', 'uhh', 'er', 'ah', 'hmm'];

// Shared DOM lookups used across modules. Declared up front with the
// state above so later classic scripts never run into declaration-order issues.
const audioListenBanner = document.getElementById('audioListenBanner');

const lineHeightSlider = document.getElementById('lineHeightSlider');

const btnResetLineHeight = document.getElementById('btnResetLineHeight');

const chkActiveFocusHighlight = document.getElementById('chkActiveFocusHighlight');
const chkParagraphGrouping = document.getElementById('chkParagraphGrouping');
const chkReadingColumn = document.getElementById('chkReadingColumn');
const wordSpeedControlGroup = document.getElementById('wordSpeedControlGroup');

const wordSpeedSlider = document.getElementById("wordSpeedSlider");
const wordSpeedValBadge = document.getElementById("wordSpeedValBadge");
const btnResetWordSpeed = document.getElementById("btnResetWordSpeed");

const btnFontInc = document.getElementById('btnFontInc');

const btnFontDec = document.getElementById('btnFontDec');

const btnModalFontInc = document.getElementById('btnModalFontInc');

const btnModalFontDec = document.getElementById('btnModalFontDec');

const btnClear = document.getElementById('btnClear');

const btnModalClearHistory = document.getElementById('btnModalClearHistory');

const btnFullscreen = document.getElementById('btnFullscreen');

const btnToggleHeader = document.getElementById('btnToggleHeader');
const btnCollapseHeader = document.getElementById('btnCollapseHeader');
const btnScrollBottom = document.getElementById('btnScrollBottom');

const tutorialModal = document.getElementById('tutorialModal');
const btnOpenTutorial = document.getElementById('btnOpenTutorial');
const btnCloseTutorial = document.getElementById('btnCloseTutorial');
const btnDoneTutorial = document.getElementById('btnDoneTutorial');
const btnOpenTutorialFromSettings = document.getElementById('btnOpenTutorialFromSettings');

const pwaModal = document.getElementById('pwaModal');
const pwaModalBody = document.getElementById('pwaModalBody');
const btnHeaderPwaInstall = document.getElementById('btnHeaderPwaInstall');
const btnInstallPwa = document.getElementById('btnInstallPwa');
const btnClosePwa = document.getElementById('btnClosePwa');
const btnDonePwa = document.getElementById('btnDonePwa');
const pwaInstallBanner = document.getElementById('pwaInstallBanner');
const btnBannerPwaInstall = document.getElementById('btnBannerPwaInstall');
const btnDismissPwaBanner = document.getElementById('btnDismissPwaBanner');

const scriptureReaderModal = document.getElementById('scriptureReaderModal');
const btnOpenScriptureReader = document.getElementById('btnOpenScriptureReader');
const btnCloseScriptureReader = document.getElementById('btnCloseScriptureReader');
const btnDoneScriptureReader = document.getElementById('btnDoneScriptureReader');
const btnPrompterOpenReader = document.getElementById('btnPrompterOpenReader');
const btnLookupScripture = document.getElementById('btnLookupScripture');
const scriptureSearchInput = document.getElementById('scriptureSearchInput');
const scriptureVersionSelect = document.getElementById('scriptureVersionSelect');
const btnPrevChapterTop = document.getElementById('btnPrevChapterTop');
const btnNextChapterTop = document.getElementById('btnNextChapterTop');
const btnPrevChapterBottom = document.getElementById('btnPrevChapterBottom');
const btnNextChapterBottom = document.getElementById('btnNextChapterBottom');

const btnShareDisplay = document.getElementById("btnShareDisplay");
const shareModal = document.getElementById("shareModal");
const btnCloseShare = document.getElementById("btnCloseShare");
const btnDoneShare = document.getElementById("btnDoneShare");
const btnCopyDisplayShare = document.getElementById("btnCopyDisplayShare");
const displayShareUrl = document.getElementById("displayShareUrl");
const displayQrImg = document.getElementById("displayQrImg");

const btnSettingsShareQr = document.getElementById("btnSettingsShareQr");
