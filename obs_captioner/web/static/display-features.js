// VoxStream display: wake lock, tutorial, PWA, scripture reader, and share.

// --- Dual-Strategy Screen Wake Lock Manager (Native API + NoSleep Media Fallback for HTTP LAN) ---
class ScreenWakeLockManager {
    constructor() {
        this.enabled = Prefs.getBool('voxstream_display_keep_awake', true);
        this.nativeWakeLock = null;
        this.isRequestingNative = false;
        this.videoElement = null;
        this.mediaActive = false;
        this.activeStrategy = 'none'; // 'native' | 'media' | 'none'
        this.statusBadge = document.getElementById('wakeLockStatusBadge');
        this.toggleCheckbox = document.getElementById('chkKeepScreenAwake');
        this.init();
    }

    init() {
        if (this.toggleCheckbox) {
            this.toggleCheckbox.checked = this.enabled;
            this.toggleCheckbox.addEventListener('change', (e) => {
                this.setEnabled(e.target.checked);
            });
        }

        if (this.enabled) {
            this.requestWakeLock();
        } else {
            this.updateUI();
        }

        // Re-acquire on visibility change (e.g. unlocking phone or returning to tab)
        document.addEventListener('visibilitychange', () => {
            if (document.visibilityState === 'visible' && this.enabled) {
                this.requestWakeLock();
            }
        });

        // User interactions to fulfill autoplay or gesture security policies on mobile
        const handleUserGesture = () => {
            if (this.enabled) {
                if (this.activeStrategy === 'none' || (this.videoElement && this.videoElement.paused)) {
                    this.requestWakeLock();
                }
            }
        };
        window.addEventListener('pointerdown', handleUserGesture, { capture: true, passive: true });
        window.addEventListener('touchstart', handleUserGesture, { capture: true, passive: true });
        window.addEventListener('touchend', handleUserGesture, { capture: true, passive: true });
        window.addEventListener('click', handleUserGesture, { capture: true, passive: true });
        window.addEventListener('keydown', handleUserGesture, { capture: true, passive: true });
    }

    updateUI() {
        if (!this.statusBadge) return;
        if (!this.enabled) {
            this.statusBadge.textContent = '○ Disabled';
            this.statusBadge.style.color = '#94A3B8';
            this.statusBadge.style.background = 'rgba(148, 163, 184, 0.15)';
            this.statusBadge.style.borderColor = 'rgba(148, 163, 184, 0.3)';
        } else if (this.activeStrategy === 'native') {
            this.statusBadge.textContent = '● Active (Screen Lock)';
            this.statusBadge.style.color = '#34D399';
            this.statusBadge.style.background = 'rgba(16, 185, 129, 0.15)';
            this.statusBadge.style.borderColor = 'rgba(16, 185, 129, 0.3)';
        } else if (this.activeStrategy === 'media') {
            this.statusBadge.textContent = '● Active (LAN Keep-Alive)';
            this.statusBadge.style.color = '#38BDF8';
            this.statusBadge.style.background = 'rgba(56, 189, 248, 0.15)';
            this.statusBadge.style.borderColor = 'rgba(56, 189, 248, 0.3)';
        } else {
            this.statusBadge.textContent = 'Activating...';
            this.statusBadge.style.color = '#FBBF24';
            this.statusBadge.style.background = 'rgba(245, 158, 11, 0.15)';
            this.statusBadge.style.borderColor = 'rgba(245, 158, 11, 0.3)';
        }
    }

    setEnabled(val) {
        this.enabled = !!val;
        Prefs.set('voxstream_display_keep_awake', this.enabled ? 'true' : 'false');
        if (this.enabled) {
            this.requestWakeLock();
        } else {
            this.release();
        }
    }

    async requestWakeLock() {
        if (!this.enabled) return;

        // 1. Try Native Screen Wake Lock API (Requires HTTPS or localhost)
        if ('wakeLock' in navigator && navigator.wakeLock) {
            try {
                if (!this.nativeWakeLock && !this.isRequestingNative) {
                    this.isRequestingNative = true;
                    this.nativeWakeLock = await navigator.wakeLock.request('screen');
                    this.activeStrategy = 'native';
                    this.updateUI();
                    this.nativeWakeLock.addEventListener('release', () => {
                        this.nativeWakeLock = null;
                        if (this.enabled && document.visibilityState === 'visible') {
                            this.requestWakeLock();
                        } else {
                            this.activeStrategy = 'none';
                            this.updateUI();
                        }
                    });
                    return;
                } else if (this.nativeWakeLock) {
                    this.activeStrategy = 'native';
                    this.updateUI();
                    return;
                }
            } catch (err) {
                // Insecure context (HTTP over LAN IP e.g. http://192.168.0.x) or NotAllowedError
                this.nativeWakeLock = null;
            } finally {
                this.isRequestingNative = false;
            }
        }

        // 2. Fallback: Silent Inline Looping Video Element (Keeps Android & iOS screens awake over HTTP LAN)
        this.enableMediaFallback();
    }

    enableMediaFallback() {
        if (this.mediaActive && this.videoElement) {
            if (this.videoElement.paused) {
                this.videoElement.play().catch(() => {});
            }
            this.activeStrategy = 'media';
            this.updateUI();
            return;
        }

        try {
            if (!this.videoElement) {
                const video = document.createElement('video');
                video.setAttribute('title', 'VoxStream Screen Keep-Alive');
                video.setAttribute('playsinline', '');
                video.setAttribute('webkit-playsinline', '');
                video.setAttribute('muted', '');
                video.setAttribute('loop', '');
                video.muted = true;
                video.loop = true;
                video.playsInline = true;
                video.style.position = 'fixed';
                video.style.left = '-9999px';
                video.style.top = '-9999px';
                video.style.width = '1px';
                video.style.height = '1px';
                video.style.opacity = '0.001';
                video.style.pointerEvents = 'none';

                // 1. Base64 silent H.264 MP4 loop (Universal iOS / iPadOS Safari & WebKit support)
                const mp4Video = "data:video/mp4;base64,AAAAHGZ0eXBNNFYgAAACAGlzb21pc28yYXZjMQAAAAhmcmVlAAAAG21kYXQAAAGzABAHAAABthABGWAAAAABAAA2Z2VzZHMAAAAAAQABAAEAAAA2YXZjMQAAAAAAAAABAAAAAAAAAAAAAAAAAAAAAAEAAQABAAEAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAIAAAAAAAAc3R0cwAAAAAAAAABAAAAAQABAAABAAAAHHN0c2QAAAAAAAAAAQAAAFhzdHNjAAAAAAAAAAEAAAABAAAAAQAAAAEAAABoc3RzegAAAAAAAAAAAAAAAQAAAAEAAAAUc3RjbwAAAAAAAAABAAAAMAAAAGB1ZHRhAAAAWG1ldGEAAAAAAAAAIWhkbHIAAAAAAAAAAG1kaXJhcHBsAAAAAAAAAAAAAAAAK2lsc3QAAAAjqXRvbwAAABtkYXRhAAAAAQAAAABMYXZmYzgxLjEyLjEwMA==";
                // 2. Base64 silent WebM loop (Chrome / Android / Firefox support)
                const webmVideo = "data:video/webm;base64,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";

                const canPlayMp4 = video.canPlayType('video/mp4; codecs="avc1.42E01E"');
                const isAppleDevice = /iPad|iPhone|iPod|Macintosh/i.test(navigator.userAgent) || (navigator.maxTouchPoints && navigator.maxTouchPoints > 2);
                if (canPlayMp4 || isAppleDevice) {
                    video.src = mp4Video;
                } else {
                    video.src = webmVideo;
                }

                // iOS audio track workaround: some Safari versions pause muted empty videos without an audio track
                video.addEventListener('ended', () => {
                    if (this.enabled && this.mediaActive) {
                        video.play().catch(() => {});
                    }
                });

                document.body.appendChild(video);
                this.videoElement = video;
            }

            const playPromise = this.videoElement.play();
            if (playPromise !== undefined) {
                playPromise.then(() => {
                    this.mediaActive = true;
                    this.activeStrategy = 'media';
                    this.updateUI();
                }).catch(() => {
                    this.mediaActive = false;
                    this.activeStrategy = 'none';
                    this.updateUI();
                });
            }
        } catch (e) {
            this.mediaActive = false;
            this.activeStrategy = 'none';
            this.updateUI();
        }
    }

    release() {
        if (this.nativeWakeLock) {
            this.nativeWakeLock.release().catch(() => {});
            this.nativeWakeLock = null;
        }
        if (this.videoElement) {
            this.videoElement.pause();
            this.mediaActive = false;
        }
        this.activeStrategy = 'none';
        this.updateUI();
    }
}

const screenWakeManager = new ScreenWakeLockManager();

// -------------------------------------------------------------
// 💡 Read-Along Tutorial Modal Controller
// -------------------------------------------------------------

function openTutorialModal() {
    if (tutorialModal) tutorialModal.style.display = 'flex';
}

function closeTutorialModal() {
    if (tutorialModal) tutorialModal.style.display = 'none';
}

function toggleTutorialModal() {
    if (!tutorialModal) return;
    if (tutorialModal.style.display === 'flex') {
        closeTutorialModal();
    } else {
        openTutorialModal();
    }
}

if (btnOpenTutorial) btnOpenTutorial.addEventListener('click', openTutorialModal);
if (btnCloseTutorial) btnCloseTutorial.addEventListener('click', closeTutorialModal);
if (btnDoneTutorial) btnDoneTutorial.addEventListener('click', closeTutorialModal);
if (tutorialModal) {
    tutorialModal.addEventListener('click', (e) => {
        if (e.target === tutorialModal) closeTutorialModal();
    });
}
if (btnOpenTutorialFromSettings) {
    btnOpenTutorialFromSettings.addEventListener('click', () => {
        if (settingsModal) settingsModal.style.display = 'none';
        openTutorialModal();
    });
}

// -------------------------------------------------------------
// 📲 PWA Helper Modal & Install Banner Controller
// -------------------------------------------------------------
let deferredInstallPrompt = null;

function isStandaloneMode() {
    return (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) ||
           window.navigator.standalone === true ||
           document.referrer.includes('android-app://');
}

function isIosSafari() {
    const ua = navigator.userAgent;
    return (/iPad|iPhone|iPod/.test(ua) || (navigator.maxTouchPoints && navigator.maxTouchPoints > 2 && /Macintosh/.test(ua))) && !window.MSStream;
}

function isMobileDevice() {
    return /iPhone|iPad|iPod|Android/i.test(navigator.userAgent) ||
           (navigator.maxTouchPoints && navigator.maxTouchPoints > 2 && /Macintosh/i.test(navigator.userAgent)) ||
           window.innerWidth <= 768;
}

function renderPwaModalContent() {
    if (!pwaModalBody) return;

    if (isStandaloneMode()) {
        pwaModalBody.innerHTML = `
            <div style="background: rgba(16, 185, 129, 0.12); border: 1.5px solid rgba(16, 185, 129, 0.4); border-radius: 12px; padding: 20px; text-align: center;">
                <div style="font-size: 32px; margin-bottom: 8px;">✓</div>
                <div style="font-size: 15px; font-weight: 700; color: #34D399; margin-bottom: 6px;">
                    VoxStream is already installed and running as a standalone app!
                </div>
                <div style="font-size: 12.5px; color: #94A3B8; line-height: 1.45;">
                    You are experiencing distraction-free full-screen reading with automatic screen wake lock.
                </div>
            </div>
        `;
        return;
    }

    if (isIosSafari()) {
        pwaModalBody.innerHTML = `
            <div style="display: flex; flex-direction: column; gap: 14px;">
                <div style="font-size: 13px; color: #CBD5E1; line-height: 1.45;">
                    Install VoxStream to your home screen for a <strong>true full-screen prompter</strong> without browser address bars:
                </div>
                <div style="background: rgba(255,255,255,0.04); border: 1px solid rgba(255,255,255,0.08); border-radius: 12px; padding: 16px; display: flex; flex-direction: column; gap: 12px;">
                    <div style="display: flex; align-items: flex-start; gap: 12px;">
                        <span style="background: #3B82F6; color: #FFFFFF; font-weight: 800; border-radius: 50%; width: 24px; height: 24px; display: flex; align-items: center; justify-content: center; font-size: 12px; flex-shrink: 0;">1</span>
                        <div style="font-size: 13px; color: #F1F5F9; line-height: 1.4;">
                            Tap the Safari <strong>Share button</strong> <span style="font-size: 16px;">⎋</span> at the bottom (iPhone) or top (iPad) of the screen.
                        </div>
                    </div>
                    <div style="display: flex; align-items: flex-start; gap: 12px;">
                        <span style="background: #3B82F6; color: #FFFFFF; font-weight: 800; border-radius: 50%; width: 24px; height: 24px; display: flex; align-items: center; justify-content: center; font-size: 12px; flex-shrink: 0;">2</span>
                        <div style="font-size: 13px; color: #F1F5F9; line-height: 1.4;">
                            Scroll down and tap <strong>"Add to Home Screen"</strong> <span style="font-size: 16px;">⊞</span>.
                        </div>
                    </div>
                    <div style="display: flex; align-items: flex-start; gap: 12px;">
                        <span style="background: #3B82F6; color: #FFFFFF; font-weight: 800; border-radius: 50%; width: 24px; height: 24px; display: flex; align-items: center; justify-content: center; font-size: 12px; flex-shrink: 0;">3</span>
                        <div style="font-size: 13px; color: #F1F5F9; line-height: 1.4;">
                            Tap <strong>"Add"</strong> in the top right corner.
                        </div>
                    </div>
                </div>
                <div style="font-size: 12px; color: #94A3B8; background: rgba(59, 130, 246, 0.08); border-left: 3px solid #3B82F6; padding: 10px 12px; border-radius: 6px; line-height: 1.4;">
                    <strong>Benefits:</strong> True full-screen, no URL bar, and screen stays awake during the entire service.
                </div>
            </div>
        `;
        return;
    }

    if (deferredInstallPrompt) {
        pwaModalBody.innerHTML = `
            <div style="display: flex; flex-direction: column; gap: 14px; text-align: center;">
                <div style="font-size: 13px; color: #CBD5E1; line-height: 1.45;">
                    Install VoxStream as a standalone app on your device for distraction-free full-screen display and automated screen wake lock.
                </div>
                <button id="btnPwaPromptInstall" class="ctrl-btn" style="background: #2563EB; color: #FFFFFF; border: none; font-size: 14.5px; font-weight: 700; padding: 12px 20px; border-radius: 8px; cursor: pointer; display: inline-flex; align-items: center; justify-content: center; gap: 8px; box-shadow: 0 4px 14px rgba(37,99,235,0.4); margin: 4px auto 0 auto; width: 100%; max-width: 260px;">
                    Install Now
                </button>
                <div style="font-size: 11.5px; color: #94A3B8; line-height: 1.4;">
                    Runs instantly from your home screen with fast offline caching support.
                </div>
            </div>
        `;
        const promptBtn = document.getElementById('btnPwaPromptInstall');
        if (promptBtn) {
            promptBtn.addEventListener('click', async () => {
                if (deferredInstallPrompt) {
                    deferredInstallPrompt.prompt();
                    const { outcome } = await deferredInstallPrompt.userChoice;
                    if (outcome === 'accepted') {
                        closePwaModal();
                    }
                    deferredInstallPrompt = null;
                    renderPwaModalContent();
                }
            });
        }
        return;
    }

    if (isMobileDevice()) {
        pwaModalBody.innerHTML = `
            <div style="display: flex; flex-direction: column; gap: 12px;">
                <div style="font-size: 13px; color: #CBD5E1; line-height: 1.45;">
                    Install VoxStream as a standalone app on your mobile device:
                </div>
                <div style="background: rgba(255,255,255,0.04); border: 1px solid rgba(255,255,255,0.08); border-radius: 12px; padding: 14px; display: flex; flex-direction: column; gap: 10px; font-size: 12.5px; color: #F1F5F9;">
                    <div>
                        1. Tap the browser menu (<strong style="color: #60A5FA;">⋮</strong>) in the top-right corner.
                    </div>
                    <div>
                        2. Select <strong>"Install app"</strong> or <strong>"Add to Home screen"</strong>.
                    </div>
                    <div>
                        3. Tap <strong>"Install"</strong> to confirm.
                    </div>
                </div>
                <div style="font-size: 11.5px; color: #94A3B8; background: rgba(59, 130, 246, 0.08); border-left: 3px solid #3B82F6; padding: 10px 12px; border-radius: 6px;">
                    <strong>Benefits:</strong> True full-screen, no URL bar, and screen stays awake during the entire service.
                </div>
            </div>
        `;
        return;
    }

    // Desktop
    pwaModalBody.innerHTML = `
        <div style="display: flex; flex-direction: column; gap: 12px;">
            <div style="font-size: 13px; color: #CBD5E1; line-height: 1.45;">
                Install VoxStream as a native desktop application for confidence monitors, stage screens, or distraction-free reading:
            </div>
            <div style="background: rgba(255,255,255,0.04); border: 1px solid rgba(255,255,255,0.08); border-radius: 12px; padding: 14px; display: flex; flex-direction: column; gap: 10px; font-size: 12.5px; color: #F1F5F9;">
                <div>
                    <strong style="color: #60A5FA;">• Chrome / Edge:</strong> Click the <strong>Install</strong> icon <span style="font-size: 15px;">⤓</span> in the address bar (right side), or open menu (⋮) → <em>"Install VoxStream"</em>.
                </div>
                <div>
                    <strong style="color: #60A5FA;">• Safari (macOS Sonoma+):</strong> Click <strong>File</strong> in the top menu bar → <strong>"Add to Dock..."</strong>.
                </div>
            </div>
            <div style="font-size: 11.5px; color: #94A3B8; background: rgba(59, 130, 246, 0.08); border-left: 3px solid #3B82F6; padding: 10px 12px; border-radius: 6px;">
                <strong>Stage tip:</strong> Standalone apps open in a dedicated window without browser tabs or address bars, keeping displays clean.
            </div>
        </div>
    `;
}

function openPwaModal() {
    renderPwaModalContent();
    if (pwaModal) pwaModal.style.display = 'flex';
}

function closePwaModal() {
    if (pwaModal) pwaModal.style.display = 'none';
}

function hidePwaBanner() {
    if (pwaInstallBanner) pwaInstallBanner.style.display = 'none';
    document.body.classList.remove('has-pwa-banner');
    document.documentElement.style.removeProperty('--pwa-banner-h');
}

function syncPwaBannerHeight() {
    if (!pwaInstallBanner || pwaInstallBanner.style.display === 'none') return;
    const h = Math.ceil(pwaInstallBanner.getBoundingClientRect().height);
    if (h > 0) document.documentElement.style.setProperty('--pwa-banner-h', h + 'px');
}

function checkPwaInstallBanner() {
    if (!pwaInstallBanner) return;
    if (isStandaloneMode() || Prefs.get('voxstream_pwa_banner_dismissed', null) === '1' || !isMobileDevice()) {
        hidePwaBanner();
        return;
    }
    pwaInstallBanner.style.display = 'flex';
    document.body.classList.add('has-pwa-banner');
    syncPwaBannerHeight();
}

if (pwaInstallBanner && window.ResizeObserver) {
    new ResizeObserver(syncPwaBannerHeight).observe(pwaInstallBanner);
}

window.addEventListener('resize', checkPwaInstallBanner);
window.addEventListener('orientationchange', checkPwaInstallBanner);

if (btnHeaderPwaInstall) btnHeaderPwaInstall.addEventListener('click', openPwaModal);
if (btnInstallPwa) {
    btnInstallPwa.addEventListener('click', () => {
        if (settingsModal) settingsModal.style.display = 'none';
        openPwaModal();
    });
}
if (btnClosePwa) btnClosePwa.addEventListener('click', closePwaModal);
if (btnDonePwa) btnDonePwa.addEventListener('click', closePwaModal);
if (pwaModal) {
    pwaModal.addEventListener('click', (e) => {
        if (e.target === pwaModal) closePwaModal();
    });
}

if (btnBannerPwaInstall) btnBannerPwaInstall.addEventListener('click', openPwaModal);
if (btnDismissPwaBanner) {
    btnDismissPwaBanner.addEventListener('click', () => {
        Prefs.set('voxstream_pwa_banner_dismissed', '1');
        hidePwaBanner();
    });
}

window.addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault();
    deferredInstallPrompt = e;
    if (pwaModal && pwaModal.style.display === 'flex') {
        renderPwaModalContent();
    }
});

window.addEventListener('appinstalled', () => {
    deferredInstallPrompt = null;
    hidePwaBanner();
    if (pwaModal && pwaModal.style.display === 'flex') {
        renderPwaModalContent();
    }
});

checkPwaInstallBanner();

// Scripture Prompter Card Logic
function showStageScripture(data) {
    lastShownScriptureData = data;
    if (!isScriptureOverlayEnabled) return;
    if (!scripturePrompterCard) return;
    if (stageScriptureTimer) clearTimeout(stageScriptureTimer);

    let citeStr = `${data.citation || ''} • ${data.version || 'BSB'}`;
    if (data.inferred_context) {
        citeStr += ` (Context: ${data.inferred_context})`;
    }
    if (stageScriptureCitation) stageScriptureCitation.textContent = citeStr;
    if (stageScriptureText) stageScriptureText.textContent = `"${data.text || ''}"`;
    scripturePrompterCard.style.display = "block";

    const dur = (parseFloat(data.duration_seconds) || 16.0) * 1000;
    stageScriptureTimer = setTimeout(() => {
        dismissStageScripture();
    }, dur);
}

function dismissStageScripture() {
    if (stageScriptureTimer) clearTimeout(stageScriptureTimer);
    stageScriptureTimer = null;
    if (scripturePrompterCard) scripturePrompterCard.style.display = "none";
}

if (btnDismissStageScripture) {
    btnDismissStageScripture.addEventListener("click", dismissStageScripture);
}

// -------------------------------------------------------------
// 📖 Scripture Passage Reader Engine
// -------------------------------------------------------------
function recordSessionScripture(data) {
    if (!data || !data.citation) return;
    lastShownScriptureData = data;
    const citation = data.citation.trim();
    const ver = (data.version || 'BSB').toUpperCase();

    const existingIdx = sessionScriptures.findIndex(s => s.citation.toLowerCase() === citation.toLowerCase() && s.version === ver);
    const item = {
        citation: citation,
        book: data.book || '',
        chapter: parseInt(data.chapter, 10) || 1,
        verse_start: parseInt(data.verse_start, 10) || 1,
        verse_end: data.verse_end ? parseInt(data.verse_end, 10) : null,
        version: ver,
        text: data.text || ''
    };

    if (existingIdx >= 0) {
        sessionScriptures.splice(existingIdx, 1);
    }
    sessionScriptures.unshift(item);
    if (sessionScriptures.length > 25) sessionScriptures.pop();
    updateRecentScripturesUI();
}

async function fetchSermonBibleContext() {
    try {
        const res = await fetch('/api/bible/context');
        if (res.ok) {
            const ctx = await res.json();
            const statusEl = document.getElementById('scriptureContextStatus');
            const targetCite = ctx ? (ctx.primary_citation || ctx.recent_citation) : null;
            if (targetCite) {
                if (statusEl) statusEl.textContent = `Active Sermon Context: ${targetCite}`;
                if (sessionScriptures.length === 0) {
                    const m = targetCite.match(/^(.+?)\s+(\d+)$/);
                    const book = m ? m[1] : targetCite;
                    const ch = m ? parseInt(m[2], 10) : 1;
                    sessionScriptures.push({
                        citation: targetCite,
                        book: book,
                        chapter: ch,
                        verse_start: 1,
                        verse_end: null,
                        version: 'BSB',
                        text: ''
                    });
                    updateRecentScripturesUI();
                }
            } else if (statusEl) {
                statusEl.textContent = '';
            }
        }
    } catch (e) {
        console.warn("Could not fetch sermon bible context:", e);
    }
}

function updateRecentScripturesUI() {
    const listEl = document.getElementById('recentScripturesList');
    if (!listEl) return;
    listEl.innerHTML = '';

    if (sessionScriptures.length === 0) {
        const empty = document.createElement('span');
        empty.style.fontSize = '11.5px';
        empty.style.color = '#94A3B8';
        empty.textContent = 'No scripture citations detected yet this session.';
        listEl.appendChild(empty);
        return;
    }

    sessionScriptures.forEach(s => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'recent-scripture-pill';
        btn.textContent = `${s.citation} (${s.version || 'BSB'})`;
        btn.addEventListener('click', () => {
            loadScripturePassage(s.citation, s.version || 'bsb', s.verse_start, s.verse_end);
        });
        listEl.appendChild(btn);
    });
}

function updateChapterNavButtons() {
    const prevTop = document.getElementById('btnPrevChapterTop');
    const nextTop = document.getElementById('btnNextChapterTop');
    const prevBottom = document.getElementById('btnPrevChapterBottom');
    const nextBottom = document.getElementById('btnNextChapterBottom');

    const prevCh = currentReaderChapter - 1;
    const nextCh = currentReaderChapter + 1;

    const prevText = prevCh > 0 ? `← Ch ${prevCh}` : '←';
    const nextText = `Ch ${nextCh} →`;

    if (prevTop) {
        prevTop.textContent = prevText;
        prevTop.disabled = prevCh <= 0;
        prevTop.style.opacity = prevCh <= 0 ? '0.4' : '1';
        prevTop.style.cursor = prevCh <= 0 ? 'default' : 'pointer';
    }
    if (prevBottom) {
        prevBottom.textContent = prevText;
        prevBottom.disabled = prevCh <= 0;
        prevBottom.style.opacity = prevCh <= 0 ? '0.4' : '1';
        prevBottom.style.cursor = prevCh <= 0 ? 'default' : 'pointer';
    }
    if (nextTop) {
        nextTop.textContent = nextText;
    }
    if (nextBottom) {
        nextBottom.textContent = nextText;
    }
}

function navigateChapter(delta) {
    if (!currentReaderBook) return;
    const targetCh = currentReaderChapter + delta;
    if (targetCh < 1) return;
    const ver = document.getElementById('scriptureVersionSelect') ? document.getElementById('scriptureVersionSelect').value : 'bsb';
    loadScripturePassage(`${currentReaderBook} ${targetCh}:1-150`, ver, 1, 1);
}

async function loadScripturePassage(citation, version, targetVerseStart = null, targetVerseEnd = null) {
    const readerBody = document.getElementById('scriptureReaderBody');
    const titleEl = document.getElementById('currentReaderCitation');
    const versionSelect = document.getElementById('scriptureVersionSelect');
    const searchInput = document.getElementById('scriptureSearchInput');

    const ver = (version || (versionSelect ? versionSelect.value : 'bsb')).toLowerCase();
    if (versionSelect) versionSelect.value = ver;
    if (searchInput) searchInput.value = citation;

    if (readerBody) {
        readerBody.innerHTML = '<div style="text-align: center; color: #94A3B8; padding: 28px 0;">Loading scripture passage...</div>';
    }

    try {
        let fetchUrl = `/api/bible/lookup?citation=${encodeURIComponent(citation)}&version=${encodeURIComponent(ver)}&full_chapter=1`;
        let res = await fetch(fetchUrl);

        // Fallback: If 404 (e.g. user typed "Matthew 13" without verse), append ":1-150"
        if (!res.ok && !citation.includes(':')) {
            const fallbackCite = `${citation.trim()}:1-150`;
            fetchUrl = `/api/bible/lookup?citation=${encodeURIComponent(fallbackCite)}&version=${encodeURIComponent(ver)}&full_chapter=1`;
            res = await fetch(fetchUrl);
        }

        if (!res.ok) {
            if (readerBody) {
                readerBody.innerHTML = `<div style="text-align: center; color: #F87171; padding: 24px 0;">Scripture citation "<strong>${escapeHtml(citation)}</strong>" not found. Please try another reference (e.g. John 3:16 or Matthew 13).</div>`;
            }
            return;
        }

        const data = await res.json();
        currentReaderBook = data.book || '';
        currentReaderChapter = parseInt(data.chapter, 10) || 1;
        currentReaderVerseStart = targetVerseStart || data.verse_start || 1;
        currentReaderVerseEnd = targetVerseEnd || data.verse_end || currentReaderVerseStart;

        const displayCite = `${currentReaderBook} ${currentReaderChapter}`;
        if (titleEl) {
            titleEl.textContent = `${displayCite} • ${data.version || ver.toUpperCase()}`;
        }

        updateChapterNavButtons();

        if (readerBody) {
            readerBody.innerHTML = '';

            if (Array.isArray(data.chapter_verses) && data.chapter_verses.length > 0) {
                data.chapter_verses.forEach(v => {
                    const isTarget = (v.verse >= currentReaderVerseStart && (!currentReaderVerseEnd || v.verse <= currentReaderVerseEnd));
                    const verseDiv = document.createElement('div');
                    verseDiv.className = `reader-verse${isTarget ? ' highlighted-verse' : ''}`;
                    verseDiv.id = `reader-verse-${v.verse}`;
                    verseDiv.innerHTML = `<strong>${v.verse}</strong> ${escapeHtml(v.text)}`;
                    readerBody.appendChild(verseDiv);
                });
            } else if (data.text) {
                const verseDiv = document.createElement('div');
                verseDiv.className = 'reader-verse highlighted-verse';
                verseDiv.id = `reader-verse-${currentReaderVerseStart}`;
                const label = data.verse_start ? `${data.verse_start}${data.verse_end ? '-' + data.verse_end : ''}` : '1';
                verseDiv.innerHTML = `<strong>${label}</strong> ${escapeHtml(data.text)}`;
                readerBody.appendChild(verseDiv);
            }

            setTimeout(() => {
                const targetNode = document.getElementById(`reader-verse-${currentReaderVerseStart}`);
                if (targetNode) {
                    targetNode.scrollIntoView({ behavior: 'smooth', block: 'center' });
                }
            }, 60);
        }
    } catch (err) {
        console.error("Error loading scripture passage:", err);
        if (readerBody) {
            readerBody.innerHTML = `<div style="text-align: center; color: #F87171; padding: 24px 0;">Error loading scripture. Please check your connection.</div>`;
        }
    }
}

function openScriptureReader(initialCitation = null, initialVersion = null) {
    if (!scriptureReaderModal) return;
    scriptureReaderModal.style.display = 'flex';
    fetchSermonBibleContext();
    updateRecentScripturesUI();

    if (initialCitation) {
        loadScripturePassage(initialCitation, initialVersion || 'bsb');
    } else if (!currentReaderBook) {
        if (sessionScriptures.length > 0) {
            loadScripturePassage(sessionScriptures[0].citation, sessionScriptures[0].version || 'bsb', sessionScriptures[0].verse_start, sessionScriptures[0].verse_end);
        } else {
            loadScripturePassage('John 3:16', 'bsb', 16, 16);
        }
    }
}

function closeScriptureReader() {
    if (scriptureReaderModal) scriptureReaderModal.style.display = 'none';
}

function triggerScriptureLookup() {
    if (!scriptureSearchInput) return;
    const val = scriptureSearchInput.value.trim();
    if (!val) return;
    const ver = scriptureVersionSelect ? scriptureVersionSelect.value : 'bsb';
    loadScripturePassage(val, ver);
}

if (btnOpenScriptureReader) {
    btnOpenScriptureReader.addEventListener('click', () => openScriptureReader());
}
if (btnPrompterOpenReader) {
    btnPrompterOpenReader.addEventListener('click', () => {
        const cite = lastShownScriptureData ? lastShownScriptureData.citation : null;
        const ver = lastShownScriptureData ? lastShownScriptureData.version : null;
        openScriptureReader(cite, ver);
    });
}
if (btnCloseScriptureReader) {
    btnCloseScriptureReader.addEventListener('click', closeScriptureReader);
}
if (btnDoneScriptureReader) {
    btnDoneScriptureReader.addEventListener('click', closeScriptureReader);
}
if (scriptureReaderModal) {
    scriptureReaderModal.addEventListener('click', (e) => {
        if (e.target === scriptureReaderModal) closeScriptureReader();
    });
}
if (btnLookupScripture) {
    btnLookupScripture.addEventListener('click', triggerScriptureLookup);
}
if (scriptureSearchInput) {
    scriptureSearchInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
            e.preventDefault();
            triggerScriptureLookup();
        }
    });
}
if (scriptureVersionSelect) {
    scriptureVersionSelect.addEventListener('change', () => {
        if (currentReaderBook && currentReaderChapter) {
            const ver = scriptureVersionSelect.value;
            loadScripturePassage(`${currentReaderBook} ${currentReaderChapter}`, ver, currentReaderVerseStart, currentReaderVerseEnd);
        }
    });
}
if (btnPrevChapterTop) btnPrevChapterTop.addEventListener('click', () => navigateChapter(-1));
if (btnPrevChapterBottom) btnPrevChapterBottom.addEventListener('click', () => navigateChapter(-1));
if (btnNextChapterTop) btnNextChapterTop.addEventListener('click', () => navigateChapter(1));
if (btnNextChapterBottom) btnNextChapterBottom.addEventListener('click', () => navigateChapter(1));

// --- Share & QR Modal Handlers for Stage Display ---

function openShareModal() {
    if (!shareModal) return;
    const currentLang = (langSelect && langSelect.value) ? langSelect.value : "";
    let target = displayLanUrl || window.location.href.split("#")[0];
    if (currentLang && currentLang !== "en" && currentLang !== "original") {
        try {
            const urlObj = new URL(target, window.location.origin);
            urlObj.searchParams.set("lang", currentLang);
            target = urlObj.toString();
        } catch (e) {
            target = `${target}?lang=${encodeURIComponent(currentLang)}`;
        }
    }
    if (displayShareUrl) displayShareUrl.value = target;
    if (displayQrImg) {
        const langParam = (currentLang && currentLang !== "en" && currentLang !== "original") ? `&lang=${encodeURIComponent(currentLang)}` : "";
        let hostParam = "";
        if (displayLanUrl) {
            try {
                const parsed = new URL(displayLanUrl);
                if (parsed.hostname && parsed.hostname !== "127.0.0.1" && parsed.hostname !== "localhost") {
                    hostParam = `&host=${encodeURIComponent(parsed.hostname)}`;
                }
            } catch (e) {}
        }
        displayQrImg.src = `/api/display/qr?t=${Date.now()}${langParam}${hostParam}`;
    }
    shareModal.style.display = "flex";
}

function closeShareModal() {
    if (shareModal) shareModal.style.display = "none";
}

if (btnShareDisplay) btnShareDisplay.addEventListener("click", openShareModal);
if (btnSettingsShareQr) {
    btnSettingsShareQr.addEventListener("click", () => {
        if (settingsModal) settingsModal.style.display = "none";
        openShareModal();
    });
}
if (btnCloseShare) btnCloseShare.addEventListener("click", closeShareModal);
if (btnDoneShare) btnDoneShare.addEventListener("click", closeShareModal);
if (shareModal) {
    shareModal.addEventListener("click", (e) => {
        if (e.target === shareModal) closeShareModal();
    });
}
if (btnCopyDisplayShare && displayShareUrl) {
    btnCopyDisplayShare.addEventListener("click", async () => {
        try {
            await navigator.clipboard.writeText(displayShareUrl.value);
            btnCopyDisplayShare.textContent = "Copied!";
            setTimeout(() => { btnCopyDisplayShare.textContent = "Copy"; }, 2500);
        } catch (e) {
            displayShareUrl.select();
            document.execCommand("copy");
            btnCopyDisplayShare.textContent = "Copied!";
            setTimeout(() => { btnCopyDisplayShare.textContent = "Copy"; }, 2500);
        }
    });
}
