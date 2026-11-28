// VoxStream shared dual-strategy Screen Wake Lock Manager (Native API + Silent Video Fallback).

class ScreenWakeLockManager {
    constructor(options = {}) {
        this.storageKey = options.storageKey || 'voxstream_display_keep_awake';
        this.storage = options.storage || (typeof Prefs !== 'undefined' ? Prefs : null);
        this.statusBadge = ('statusBadge' in options)
            ? options.statusBadge
            : (typeof document !== 'undefined' ? document.getElementById('wakeLockStatusBadge') : null);
        this.toggleCheckbox = ('toggleCheckbox' in options)
            ? options.toggleCheckbox
            : (typeof document !== 'undefined' ? document.getElementById('chkKeepScreenAwake') : null);
        this.toggleBtn = options.toggleBtn || null;
        this.onToggle = typeof options.onToggle === 'function' ? options.onToggle : null;
        this.onUpdateUI = typeof options.onUpdateUI === 'function' ? options.onUpdateUI : null;

        this.enabled = this._readEnabledPref();
        this.nativeWakeLock = null;
        this.isRequestingNative = false;
        this.videoElement = null;
        this.mediaActive = false;
        this.activeStrategy = 'none'; // 'native' | 'media' | 'none'
        this.init();
    }

    _readEnabledPref() {
        try {
            if (this.storage && typeof this.storage.getBool === 'function') {
                return this.storage.getBool(this.storageKey, true);
            }
            if (this.storage && typeof this.storage.getItem === 'function') {
                const v = this.storage.getItem(this.storageKey);
                return v === null ? true : v === 'true';
            }
            if (typeof localStorage !== 'undefined') {
                const v = localStorage.getItem(this.storageKey);
                return v === null ? true : v === 'true';
            }
        } catch (e) {}
        return true;
    }

    _writeEnabledPref(val) {
        const str = val ? 'true' : 'false';
        try {
            if (this.storage && typeof this.storage.set === 'function') {
                this.storage.set(this.storageKey, str);
                return;
            }
            if (this.storage && typeof this.storage.setItem === 'function') {
                this.storage.setItem(this.storageKey, str);
                return;
            }
            if (typeof localStorage !== 'undefined') {
                localStorage.setItem(this.storageKey, str);
            }
        } catch (e) {}
    }

    init() {
        if (this.toggleCheckbox) {
            this.toggleCheckbox.checked = this.enabled;
            this.toggleCheckbox.addEventListener('change', (e) => {
                this.setEnabled(e.target.checked);
                if (this.onToggle) this.onToggle(this.enabled);
            });
        }

        if (this.toggleBtn) {
            this.toggleBtn.addEventListener('click', () => {
                this.setEnabled(!this.enabled);
                if (this.onToggle) this.onToggle(this.enabled);
            });
        }

        if (this.enabled) {
            this.requestWakeLock();
        } else {
            this.updateUI();
        }

        // Re-acquire on visibility change (e.g. unlocking phone or returning to tab)
        if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
            document.addEventListener('visibilitychange', () => {
                if (document.visibilityState === 'visible' && this.enabled) {
                    this.requestWakeLock();
                }
            });
        }

        // User interactions to fulfill autoplay or gesture security policies on mobile
        const handleUserGesture = () => {
            if (this.enabled) {
                if (this.activeStrategy === 'none' || (this.videoElement && this.videoElement.paused)) {
                    this.requestWakeLock();
                }
            }
        };
        if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
            window.addEventListener('pointerdown', handleUserGesture, { capture: true, passive: true });
            window.addEventListener('touchstart', handleUserGesture, { capture: true, passive: true });
            window.addEventListener('touchend', handleUserGesture, { capture: true, passive: true });
            window.addEventListener('click', handleUserGesture, { capture: true, passive: true });
            window.addEventListener('keydown', handleUserGesture, { capture: true, passive: true });
        }
    }

    updateUI() {
        if (this.onUpdateUI) {
            this.onUpdateUI({ enabled: this.enabled, activeStrategy: this.activeStrategy });
        }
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
        this._writeEnabledPref(this.enabled);
        if (this.enabled) {
            this.requestWakeLock();
        } else {
            this.release();
        }
    }

    async requestWakeLock() {
        if (!this.enabled) return;

        // 1. Try Native Screen Wake Lock API (Requires HTTPS or localhost)
        if (typeof navigator !== 'undefined' && 'wakeLock' in navigator && navigator.wakeLock) {
            try {
                if (!this.nativeWakeLock && !this.isRequestingNative) {
                    this.isRequestingNative = true;
                    this.nativeWakeLock = await navigator.wakeLock.request('screen');
                    this.activeStrategy = 'native';
                    this.updateUI();
                    this.nativeWakeLock.addEventListener('release', () => {
                        this.nativeWakeLock = null;
                        if (this.enabled && typeof document !== 'undefined' && document.visibilityState === 'visible') {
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
                const p = this.videoElement.play();
                if (p && typeof p.catch === 'function') p.catch(() => {});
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

                const canPlayMp4 = typeof video.canPlayType === 'function' ? video.canPlayType('video/mp4; codecs="avc1.42E01E"') : '';
                const ua = (typeof navigator !== 'undefined' && navigator.userAgent) ? navigator.userAgent : '';
                const maxTouch = (typeof navigator !== 'undefined' && navigator.maxTouchPoints) ? navigator.maxTouchPoints : 0;
                const isAppleDevice = /iPad|iPhone|iPod|Macintosh/i.test(ua) || (maxTouch && maxTouch > 2);
                if (canPlayMp4 || isAppleDevice) {
                    video.src = mp4Video;
                } else {
                    video.src = webmVideo;
                }

                // iOS audio track workaround: some Safari versions pause muted empty videos without an audio track
                video.addEventListener('ended', () => {
                    if (this.enabled && this.mediaActive) {
                        const p = video.play();
                        if (p && typeof p.catch === 'function') p.catch(() => {});
                    }
                });

                document.body.appendChild(video);
                this.videoElement = video;
            }

            const playPromise = this.videoElement.play();
            if (playPromise !== undefined && typeof playPromise.then === 'function') {
                playPromise.then(() => {
                    this.mediaActive = true;
                    this.activeStrategy = 'media';
                    this.updateUI();
                }).catch(() => {
                    this.mediaActive = false;
                    this.activeStrategy = 'none';
                    this.updateUI();
                });
            } else {
                this.mediaActive = true;
                this.activeStrategy = 'media';
                this.updateUI();
            }
        } catch (e) {
            this.mediaActive = false;
            this.activeStrategy = 'none';
            this.updateUI();
        }
    }

    release() {
        if (this.nativeWakeLock) {
            const p = this.nativeWakeLock.release();
            if (p && typeof p.catch === 'function') p.catch(() => {});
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
