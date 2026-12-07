
// Global Machine Network IP & Base URL Resolver
let currentLanIp = "";
let currentPort = window.location.port || "8765";

function getMachineBaseUrl() {
    if (currentLanIp && currentLanIp !== "127.0.0.1" && currentLanIp !== "0.0.0.0") {
        return `http://${currentLanIp}:${currentPort}`;
    }
    if (window.location.hostname && !window.location.hostname.startsWith("127.") && window.location.hostname !== "localhost") {
        return window.location.origin;
    }
    return `http://127.0.0.1:${currentPort}`;
}

function updateNetworkUrls(data) {
    if (!data) return;
    if (data.lan_ip) currentLanIp = data.lan_ip;
    if (data.port) currentPort = data.port;

    const base = getMachineBaseUrl();
    const isNetwork = currentLanIp && currentLanIp !== "127.0.0.1" && currentLanIp !== "0.0.0.0";

    // 1. Header Captions Link
    const headerCaptionsLink = document.getElementById("btn-header-captions-view");
    if (headerCaptionsLink) {
        headerCaptionsLink.href = data.display_url || `${base}/display`;
        headerCaptionsLink.title = `Open live reader display: ${data.display_url || `${base}/display`}`;
    }

    // 1b. Captions Display Pill
    const pillCaptionsDisplayUrl = document.getElementById("pill-captions-display-url");
    if (pillCaptionsDisplayUrl) {
        pillCaptionsDisplayUrl.textContent = data.display_url || `${base}/display`;
    }

    // 1c. Audience Display Tab URL
    const displayTabUrlEl = document.getElementById("display-tab-live-url");
    if (displayTabUrlEl) {
        const primaryDisplayUrl = data.display_url || `${base}/display`;
        if (isNetwork) {
            displayTabUrlEl.innerHTML = `<span style="color: #38BDF8; font-weight: 700;">${primaryDisplayUrl}</span> <span style="color: #64748B; font-size: 11px; margin-left: 6px;">(Local: http://127.0.0.1:${currentPort}/display)</span>`;
        } else {
            displayTabUrlEl.innerHTML = `<span style="color: #38BDF8; font-weight: 700;">${primaryDisplayUrl}</span>`;
        }
    }
    const btnOpenAudienceTab = document.getElementById("btn-open-audience-tab");
    if (btnOpenAudienceTab) {
        btnOpenAudienceTab.href = data.display_url || `${base}/display`;
    }

    // 2. OBS Overlay Live URL display
    const obsUrlEl = document.getElementById("obs-overlay-live-url");
    if (obsUrlEl) {
        const primaryUrl = `${base}/`;
        if (isNetwork) {
            obsUrlEl.innerHTML = `<span style="color: #38BDF8; font-weight: 700;">${primaryUrl}</span> <span style="color: #64748B; font-size: 11px; margin-left: 6px;">(Local: http://127.0.0.1:${currentPort}/)</span>`;
        } else {
            obsUrlEl.innerHTML = `<span style="color: #38BDF8; font-weight: 700;">${primaryUrl}</span>`;
        }
    }

    // 3. Bible Overlay Live URL display
    const bibleUrlEl = document.getElementById("bible-overlay-live-url");
    if (bibleUrlEl) {
        const primaryBibleUrl = `${base}/bible`;
        if (isNetwork) {
            bibleUrlEl.innerHTML = `<span style="color: #FBBF24; font-weight: 700;">${primaryBibleUrl}</span> <span style="color: #64748B; font-size: 11px; margin-left: 6px;">(Local: http://127.0.0.1:${currentPort}/bible)</span>`;
        } else {
            bibleUrlEl.innerHTML = `<span style="color: #FBBF24; font-weight: 700;">${primaryBibleUrl}</span>`;
        }
    }

    // 4. QR Direct Input field & modal
    if (typeof qrDirectUrl !== "undefined" && qrDirectUrl) {
        qrDirectUrl.dataset.baseUrl = data.display_url || `${base}/display`;
        if (typeof updateDisplayQrUrl === "function") {
            updateDisplayQrUrl();
        }
    }

    // 5. Multi-Language Display & Stream URLs Card
    const streamDisplayEl = document.getElementById("stream-url-display");
    if (streamDisplayEl) streamDisplayEl.textContent = data.display_url || `${base}/display`;

    const streamOverlayEl = document.getElementById("stream-url-overlay");
    if (streamOverlayEl) streamOverlayEl.textContent = `${base}/`;

    const streamOverlayEsEl = document.getElementById("stream-url-overlay-es");
    if (streamOverlayEsEl) streamOverlayEsEl.textContent = `${base}/?lang=es`;

    const streamDashboardEl = document.getElementById("stream-url-dashboard");
    if (streamDashboardEl) streamDashboardEl.textContent = data.dashboard_url || `${base}/dashboard`;

    // 6. REST API Control Endpoints
    const apiPanic = document.getElementById("api-url-panic");
    if (apiPanic) apiPanic.textContent = `POST ${base}/api/control/panic`;

    const apiToggle = document.getElementById("api-url-toggle");
    if (apiToggle) apiToggle.textContent = `POST ${base}/api/control/toggle`;

    const apiReopen = document.getElementById("api-url-reopen");
    if (apiReopen) apiReopen.textContent = `POST ${base}/api/control/reopen-screen`;

    const apiPreset = document.getElementById("api-url-preset");
    if (apiPreset) apiPreset.textContent = `POST ${base}/api/presets/apply`;
}

function setupA11yPresets() {
    // Accessibility-first workflow preset in Features Modal
    const btnA11yPreset = document.querySelector('.btn-workflow-preset[data-preset="a11y"]');
    if (btnA11yPreset) {
        btnA11yPreset.addEventListener("click", () => {
            // Apply high-contrast accessibility parameters
            const chkOpenDys = document.getElementById("a11y_toggle_opendyslexic");
            if (chkOpenDys) chkOpenDys.checked = true;
            const fontSel = document.getElementById("font_family");
            if (fontSel) fontSel.value = "'OpenDyslexic', sans-serif";
            const chkLetterSp = document.getElementById("a11y_toggle_letter_spacing");
            if (chkLetterSp) chkLetterSp.checked = true;
            const chkStroke = document.getElementById("a11y_toggle_contrast_outline");
            if (chkStroke) chkStroke.checked = true;
            const chkMotion = document.getElementById("a11y_toggle_reduce_motion");
            if (chkMotion) chkMotion.checked = true;
            const chkItal = document.getElementById("overlay_use_italics");
            if (chkItal) chkItal.checked = false;
            
            // Set high contrast yellow text on black background
            const txtCol = document.getElementById("text_color");
            if (txtCol) txtCol.value = "#FDE047";
            const intCol = document.getElementById("interim_color");
            if (intCol) intCol.value = "#FEF08A";
            const bgCol = document.getElementById("bg_color_picker");
            if (bgCol) bgCol.value = "#000000";
            const bgOp = document.getElementById("bg_opacity_slider");
            if (bgOp) bgOp.value = 95;

            updatePreviewStyles();
            showToast("👁️ High-Visibility Visual Aid configuration applied!", "success", 3500);
        });
    }
}


    // Accessibility Controls Event Listeners

    const chkOpenDys = document.getElementById("a11y_toggle_opendyslexic");
    if (chkOpenDys) {
        chkOpenDys.addEventListener("change", () => {
            const fontSel = document.getElementById("font_family");
            if (fontSel) {
                if (chkOpenDys.checked) {
                    if (!fontSel.value.includes("OpenDyslexic")) {
                        fontSel.dataset.prevFont = fontSel.value;
                    }
                    setSelectValue(fontSel, "'OpenDyslexic', sans-serif");
                } else {
                    const prev = fontSel.dataset.prevFont;
                    setSelectValue(fontSel, (prev && !prev.includes("OpenDyslexic")) ? prev : "Inter, sans-serif");
                }
            }
            updatePreviewStyles();
            autoSyncStyleChanges();
        });
    }

    const chkLetterSp = document.getElementById("a11y_toggle_letter_spacing");
    if (chkLetterSp) {
        chkLetterSp.addEventListener("change", () => {
            updatePreviewStyles();
            autoSyncStyleChanges();
        });
    }

    const chkStroke = document.getElementById("a11y_toggle_contrast_outline");
    if (chkStroke) {
        chkStroke.addEventListener("change", () => {
            updatePreviewStyles();
            autoSyncStyleChanges();
        });
    }

    const chkMotion = document.getElementById("a11y_toggle_reduce_motion");
    if (chkMotion) {
        chkMotion.addEventListener("change", () => {
            const animSel = document.getElementById("animation_style");
            if (animSel && chkMotion.checked) {
                animSel.value = "instant";
            }
            updatePreviewStyles();
            autoSyncStyleChanges();
        });
    }

    const chkItal = document.getElementById("overlay_use_italics");
    if (chkItal) {
        chkItal.addEventListener("change", () => {
            updatePreviewStyles();
            autoSyncStyleChanges();
        });
    }

    const chkFinalOnly = document.getElementById("overlay_final_only");
    if (chkFinalOnly) {
        chkFinalOnly.addEventListener("change", () => {
            if (chkFinalOnly.checked && previewInterim) {
                previewInterim.textContent = "";
            }
            updatePreviewStyles();
            autoSyncStyleChanges();
        });
    }


// Feature Module Manager & Dynamic Tab Visibility
const FEATURE_DEFAULTS = {
    display: true,
    bible: true,
    vocabulary: true,
    filter: true,
    translation: true,
    projectors: true,
    twitch: true,
    transcript: true,
    api: true
};

let userFeatures = { ...FEATURE_DEFAULTS };

function loadFeatureSettings() {
    try {
        const stored = localStorage.getItem("voxstream_features");
        if (stored) {
            userFeatures = Object.assign({}, FEATURE_DEFAULTS, JSON.parse(stored));
        }
    } catch(e) {
        userFeatures = { ...FEATURE_DEFAULTS };
    }
    applyFeatureToggles();
}

function saveFeatureSettings(newFeats) {
    userFeatures = Object.assign({}, userFeatures, newFeats);
    try {
        localStorage.setItem("voxstream_features", JSON.stringify(userFeatures));
    } catch(e) {}
    applyFeatureToggles();
}

function applyFeatureToggles() {
    for (const [tabKey, isEnabled] of Object.entries(userFeatures)) {
        const tabBtn = document.querySelector(`.tab-btn[data-tab="${tabKey}"]`);
        if (tabBtn) {
            tabBtn.style.display = isEnabled ? "" : "none";
            // If active tab was just hidden, switch back to styling (OBS Caption Overlay)
            if (!isEnabled && tabBtn.classList.contains("active")) {
                const defaultTab = document.querySelector('.tab-btn[data-tab="styling"]');
                if (defaultTab) defaultTab.click();
            }
        }
        const toggleInput = document.getElementById(`feat_toggle_${tabKey}`);
        if (toggleInput) {
            toggleInput.checked = isEnabled;
        }
    }
}

function initFeatureManagerHandlers() {
    const modal = document.getElementById("modal-feature-settings");
    const btnOpen = document.getElementById("btn-open-features-modal");
    const btnClose = document.getElementById("btn-close-features-modal");
    const btnDone = document.getElementById("btn-save-feature-settings");

    if (btnOpen && modal) {
        btnOpen.addEventListener("click", () => {
            modal.style.display = "flex";
        });
    }

    const closeModal = () => {
        if (modal) modal.style.display = "none";
    };

    if (btnClose) btnClose.addEventListener("click", closeModal);
    if (btnDone) btnDone.addEventListener("click", () => {
        closeModal();
        showToast("⚙️ Feature workspace settings saved!", "success", 2500);
    });

    // Close on backdrop click
    if (modal) {
        modal.addEventListener("click", (e) => {
            if (e.target === modal) closeModal();
        });
    }

    // Toggle input listeners
    document.querySelectorAll(".feature-toggle-item input[type='checkbox']").forEach(input => {
        input.addEventListener("change", (e) => {
            const tabKey = e.target.dataset.targetTab;
            if (tabKey) {
                userFeatures[tabKey] = e.target.checked;
                saveFeatureSettings({ [tabKey]: e.target.checked });
            }
        });
    });

    // Workflow Presets
    document.querySelectorAll(".btn-workflow-preset").forEach(btn => {
        btn.addEventListener("click", () => {
            const p = btn.dataset.preset;
            let presetSettings = {};
            if (p === "all") {
                presetSettings = { bible: true, vocabulary: true, filter: true, translation: true, projectors: true, twitch: true, transcript: true, api: true };
            } else if (p === "church") {
                presetSettings = { bible: true, vocabulary: true, filter: true, translation: true, projectors: true, twitch: false, transcript: true, api: true };
            } else if (p === "streamer") {
                presetSettings = { bible: false, vocabulary: true, filter: true, translation: false, projectors: false, twitch: true, transcript: true, api: true };
            } else if (p === "minimal") {
                presetSettings = { bible: false, vocabulary: false, filter: false, translation: false, projectors: false, twitch: false, transcript: false, api: false };
            }
            saveFeatureSettings(presetSettings);
            showToast(`⚙️ Applied ${btn.textContent.trim()} workspace preset!`, "info", 3000);
        });
    });

    loadFeatureSettings();
}


// Complete Bible 66 Books & Chapter Counts for Smart Autofill
const BIBLE_BOOKS_CHAPTERS = [
    { name: "Genesis", chapters: 50, testaments: "OT", popular: ["Genesis 1:1", "Genesis 1:26-27", "Genesis 12:1-3"] },
    { name: "Exodus", chapters: 40, testaments: "OT", popular: ["Exodus 14:14", "Exodus 20:1-17"] },
    { name: "Leviticus", chapters: 27, testaments: "OT", popular: ["Leviticus 19:18"] },
    { name: "Numbers", chapters: 36, testaments: "OT", popular: ["Numbers 6:24-26"] },
    { name: "Deuteronomy", chapters: 34, testaments: "OT", popular: ["Deuteronomy 6:4-5", "Deuteronomy 31:6"] },
    { name: "Joshua", chapters: 24, testaments: "OT", popular: ["Joshua 1:9", "Joshua 24:15"] },
    { name: "Judges", chapters: 21, testaments: "OT" },
    { name: "Ruth", chapters: 4, testaments: "OT", popular: ["Ruth 1:16-17"] },
    { name: "1 Samuel", chapters: 31, testaments: "OT", popular: ["1 Samuel 16:7"] },
    { name: "2 Samuel", chapters: 24, testaments: "OT", popular: ["2 Samuel 22:2-4"] },
    { name: "1 Kings", chapters: 22, testaments: "OT", popular: ["1 Kings 19:11-12"] },
    { name: "2 Kings", chapters: 25, testaments: "OT", popular: ["2 Kings 6:16-17"] },
    { name: "1 Chronicles", chapters: 29, testaments: "OT", popular: ["1 Chronicles 16:34"] },
    { name: "2 Chronicles", chapters: 36, testaments: "OT", popular: ["2 Chronicles 7:14"] },
    { name: "Ezra", chapters: 10, testaments: "OT" },
    { name: "Nehemiah", chapters: 13, testaments: "OT", popular: ["Nehemiah 8:10"] },
    { name: "Esther", chapters: 10, testaments: "OT", popular: ["Esther 4:14"] },
    { name: "Job", chapters: 42, testaments: "OT", popular: ["Job 19:25"] },
    { name: "Psalms", chapters: 150, testaments: "OT", popular: ["Psalm 23", "Psalm 91", "Psalm 119", "Psalm 121", "Psalm 46:1", "Psalm 100"] },
    { name: "Proverbs", chapters: 31, testaments: "OT", popular: ["Proverbs 3:5-6", "Proverbs 4:23", "Proverbs 18:10"] },
    { name: "Ecclesiastes", chapters: 12, testaments: "OT", popular: ["Ecclesiastes 3:1-8"] },
    { name: "Song of Solomon", chapters: 8, testaments: "OT" },
    { name: "Isaiah", chapters: 66, testaments: "OT", popular: ["Isaiah 9:6", "Isaiah 40:31", "Isaiah 41:10", "Isaiah 53:5"] },
    { name: "Jeremiah", chapters: 52, testaments: "OT", popular: ["Jeremiah 29:11", "Jeremiah 33:3"] },
    { name: "Lamentations", chapters: 5, testaments: "OT", popular: ["Lamentations 3:22-23"] },
    { name: "Ezekiel", chapters: 48, testaments: "OT", popular: ["Ezekiel 36:26"] },
    { name: "Daniel", chapters: 12, testaments: "OT", popular: ["Daniel 3:17-18", "Daniel 6:26-27"] },
    { name: "Hosea", chapters: 14, testaments: "OT" },
    { name: "Joel", chapters: 3, testaments: "OT", popular: ["Joel 2:28"] },
    { name: "Amos", chapters: 9, testaments: "OT", popular: ["Amos 5:24"] },
    { name: "Obadiah", chapters: 1, testaments: "OT" },
    { name: "Jonah", chapters: 4, testaments: "OT" },
    { name: "Micah", chapters: 7, testaments: "OT", popular: ["Micah 6:8"] },
    { name: "Nahum", chapters: 3, testaments: "OT", popular: ["Nahum 1:7"] },
    { name: "Habakkuk", chapters: 3, testaments: "OT", popular: ["Habakkuk 3:17-19"] },
    { name: "Zephaniah", chapters: 3, testaments: "OT", popular: ["Zephaniah 3:17"] },
    { name: "Haggai", chapters: 2, testaments: "OT" },
    { name: "Zechariah", chapters: 14, testaments: "OT", popular: ["Zechariah 4:6"] },
    { name: "Malachi", chapters: 4, testaments: "OT", popular: ["Malachi 3:10"] },
    { name: "Matthew", chapters: 28, testaments: "NT", popular: ["Matthew 5:3-12", "Matthew 6:9-13", "Matthew 6:33", "Matthew 11:28-30", "Matthew 28:19-20"] },
    { name: "Mark", chapters: 16, testaments: "NT", popular: ["Mark 10:45", "Mark 11:24"] },
    { name: "Luke", chapters: 24, testaments: "NT", popular: ["Luke 1:37", "Luke 2:10-11", "Luke 19:10"] },
    { name: "John", chapters: 21, testaments: "NT", popular: ["John 1:1-5", "John 3:16", "John 10:10", "John 14:6", "John 15:5"] },
    { name: "Acts", chapters: 28, testaments: "NT", popular: ["Acts 1:8", "Acts 2:38", "Acts 4:12"] },
    { name: "Romans", chapters: 16, testaments: "NT", popular: ["Romans 3:23", "Romans 4:1-8", "Romans 5:8", "Romans 6:23", "Romans 8:1", "Romans 8:28", "Romans 10:9-10", "Romans 12:1-2"] },
    { name: "1 Corinthians", chapters: 16, testaments: "NT", popular: ["1 Corinthians 10:13", "1 Corinthians 13:4-8", "1 Corinthians 15:55-57"] },
    { name: "2 Corinthians", chapters: 13, testaments: "NT", popular: ["2 Corinthians 5:17", "2 Corinthians 12:9"] },
    { name: "Galatians", chapters: 6, testaments: "NT", popular: ["Galatians 2:20", "Galatians 5:22-23"] },
    { name: "Ephesians", chapters: 6, testaments: "NT", popular: ["Ephesians 2:8-10", "Ephesians 3:20", "Ephesians 6:10-18"] },
    { name: "Philippians", chapters: 4, testaments: "NT", popular: ["Philippians 4:6-7", "Philippians 4:13", "Philippians 4:19"] },
    { name: "Colossians", chapters: 4, testaments: "NT", popular: ["Colossians 3:1-4", "Colossians 3:23"] },
    { name: "1 Thessalonians", chapters: 5, testaments: "NT", popular: ["1 Thessalonians 5:16-18", "1 Thessalonians 4:16-18"] },
    { name: "2 Thessalonians", chapters: 3, testaments: "NT", popular: ["2 Thessalonians 3:3"] },
    { name: "1 Timothy", chapters: 6, testaments: "NT", popular: ["1 Timothy 4:12", "1 Timothy 6:12"] },
    { name: "2 Timothy", chapters: 4, testaments: "NT", popular: ["2 Timothy 1:7", "2 Timothy 3:16-17"] },
    { name: "Titus", chapters: 3, testaments: "NT", popular: ["Titus 2:11-14"] },
    { name: "Philemon", chapters: 1, testaments: "NT" },
    { name: "Hebrews", chapters: 13, testaments: "NT", popular: ["Hebrews 4:12", "Hebrews 11:1", "Hebrews 12:1-2", "Hebrews 13:8"] },
    { name: "James", chapters: 5, testaments: "NT", popular: ["James 1:2-4", "James 1:5", "James 4:7-8"] },
    { name: "1 Peter", chapters: 5, testaments: "NT", popular: ["1 Peter 2:9", "1 Peter 5:7"] },
    { name: "2 Peter", chapters: 3, testaments: "NT", popular: ["2 Peter 3:9"] },
    { name: "1 John", chapters: 5, testaments: "NT", popular: ["1 John 1:9", "1 John 4:7-8", "1 John 4:19"] },
    { name: "2 John", chapters: 1, testaments: "NT" },
    { name: "3 John", chapters: 1, testaments: "NT" },
    { name: "Jude", chapters: 1, testaments: "NT", popular: ["Jude 1:24-25"] },
    { name: "Revelation", chapters: 22, testaments: "NT", popular: ["Revelation 1:8", "Revelation 21:4", "Revelation 22:20"] }
];

function setupBibleAutofill() {
    const input = document.getElementById("bible-tab-search-input");
    const dropdown = document.getElementById("bible-autocomplete-dropdown");
    const btnSearch = document.getElementById("btn-bible-tab-search");
    if (!input || !dropdown) return;

    let selectedIndex = -1;

    function renderSuggestions(query) {
        query = query.trim().toLowerCase();
        if (!query) {
            dropdown.style.display = "none";
            return;
        }

        const items = [];

        // Match books
        for (const book of BIBLE_BOOKS_CHAPTERS) {
            const bLower = book.name.toLowerCase();
            const bClean = bLower.replace(/^[1-3]\s+/, "");
            
            if (bLower.startsWith(query) || bClean.startsWith(query)) {
                // Add popular passages first
                if (book.popular) {
                    for (const pop of book.popular) {
                        items.push({ text: pop, type: "verse", badge: "Passage" });
                    }
                }
                // Add chapters
                const maxChToShow = Math.min(book.chapters, 12);
                for (let ch = 1; ch <= maxChToShow; ch++) {
                    items.push({ text: `${book.name} ${ch}`, type: "chapter", badge: `Ch 1-${book.chapters}` });
                }
            } else if (query.startsWith(bLower + " ") || query.startsWith(bClean + " ")) {
                // User typed book name and is typing chapter
                const remainder = query.replace(bLower, "").replace(bClean, "").trim();
                if (book.popular) {
                    for (const pop of book.popular) {
                        if (pop.toLowerCase().includes(query)) {
                            items.push({ text: pop, type: "verse", badge: "Passage" });
                        }
                    }
                }
                for (let ch = 1; ch <= book.chapters; ch++) {
                    const candidate = `${book.name} ${ch}`;
                    if (candidate.toLowerCase().startsWith(query)) {
                        items.push({ text: candidate, type: "chapter", badge: `Chapter ${ch}` });
                    }
                }
            }
        }

        if (items.length === 0) {
            dropdown.style.display = "none";
            return;
        }

        selectedIndex = -1;
        const displayItems = items.slice(0, 15);
        dropdown.innerHTML = displayItems.map((it, idx) => `
            <div class="bible-autocomplete-item" data-idx="${idx}" data-val="${escapeHtml(it.text)}">
                <span>📖 <strong>${escapeHtml(it.text)}</strong></span>
                <span style="font-size: 10.5px; opacity: 0.7; background: rgba(255,255,255,0.1); padding: 1px 6px; border-radius: 3px;">${escapeHtml(it.badge)}</span>
            </div>
        `).join("");

        dropdown.style.display = "block";

        // Click listeners on items
        dropdown.querySelectorAll(".bible-autocomplete-item").forEach(el => {
            el.addEventListener("click", () => {
                input.value = el.dataset.val;
                dropdown.style.display = "none";
                if (btnSearch) btnSearch.click();
            });
        });
    }

    input.addEventListener("input", (e) => {
        renderSuggestions(e.target.value);
    });

    input.addEventListener("keydown", (e) => {
        const items = dropdown.querySelectorAll(".bible-autocomplete-item");
        if (dropdown.style.display === "block" && items.length > 0) {
            if (e.key === "ArrowDown") {
                e.preventDefault();
                selectedIndex = (selectedIndex + 1) % items.length;
                updateSelection(items);
            } else if (e.key === "ArrowUp") {
                e.preventDefault();
                selectedIndex = (selectedIndex - 1 + items.length) % items.length;
                updateSelection(items);
            } else if (e.key === "Enter" && selectedIndex >= 0) {
                e.preventDefault();
                items[selectedIndex].click();
            } else if (e.key === "Escape") {
                dropdown.style.display = "none";
            }
        }
    });

    function updateSelection(items) {
        items.forEach((it, idx) => {
            if (idx === selectedIndex) {
                it.classList.add("selected");
                it.scrollIntoView({ block: "nearest" });
            } else {
                it.classList.remove("selected");
            }
        });
    }

    // Hide dropdown when clicking outside
    document.addEventListener("click", (e) => {
        if (!input.contains(e.target) && !dropdown.contains(e.target)) {
            dropdown.style.display = "none";
        }
    });

    // 1-Click Fast Scripture Pills
    document.querySelectorAll(".btn-scripture-pill").forEach(pill => {
        pill.addEventListener("click", () => {
            const ref = pill.dataset.ref;
            if (ref) {
                input.value = ref;
                dropdown.style.display = "none";
                if (btnSearch) btnSearch.click();
            }
        });
    });
}


function updateBibleTabPreviewStyling() {
    const previewText = document.getElementById("bible-tab-preview-text");
    const previewCard = document.getElementById("bible-tab-preview-card");
    const previewBadge = document.getElementById("bible-tab-preview-badge");
    const fontFam = document.getElementById("bible_tab_font_family");
    const fontSz = document.getElementById("bible_tab_font_size");
    const themeSel = document.getElementById("bible_tab_card_theme");
    const useItal = document.getElementById("bible_tab_use_italics");

    if (previewText) {
        if (fontFam) previewText.style.fontFamily = fontFam.value;
        if (fontSz) previewText.style.fontSize = `${Math.max(14, (parseInt(fontSz.value, 10) || 26) * 0.75)}px`;
        previewText.style.fontStyle = (useItal && useItal.checked) ? "italic" : "normal";
    }

    if (previewCard && themeSel && previewBadge) {
        const t = themeSel.value;
        if (t === "blue") {
            previewCard.style.borderColor = "#38BDF8";
            previewBadge.style.background = "#2563EB";
            previewBadge.style.color = "#FFFFFF";
        } else if (t === "dark") {
            previewCard.style.borderColor = "#71717A";
            previewBadge.style.background = "#FFFFFF";
            previewBadge.style.color = "#000000";
        } else if (t === "light") {
            previewCard.style.borderColor = "#D97706";
            previewBadge.style.background = "#D97706";
            previewBadge.style.color = "#FFFFFF";
        } else {
            previewCard.style.borderColor = "#F59E0B";
            previewBadge.style.background = "#F59E0B";
            previewBadge.style.color = "#000000";
        }
    }
}


// Dedicated Scripture Studio Dashboard Handlers
function initBibleHandlers() {
    setupBibleAutofill();
    // 1. Populate Live Scripture URL
    const bibleUrlEl = document.getElementById("bible-overlay-live-url");
    if (bibleUrlEl) {
        bibleUrlEl.textContent = `${getMachineBaseUrl()}/bible`;
    }

    // 2. Copy Scripture URL Button
    const btnCopyBible = document.getElementById("btn-copy-bible-overlay-url");
    if (btnCopyBible) {
        btnCopyBible.addEventListener("click", () => {
            const url = `${getMachineBaseUrl()}/bible`;
            navigator.clipboard.writeText(url).then(() => {
                showToast("📋 Copied OBS Scripture Browser Source URL to clipboard!", "success", 3000);
            }).catch(() => {
                showToast(`URL: ${url}`, "info", 6000);
            });
        });
    }

    // 3. Duration Slider Label
    const durSlider = document.getElementById("bible_tab_duration_slider");
    const durVal = document.getElementById("val-bible-tab-duration");
    if (durSlider && durVal) {
        durSlider.addEventListener("input", (e) => {
            durVal.textContent = `${e.target.value}s`;
        });
    }

    
    // Font Size Slider Label & Live Preview
    const fsSlider = document.getElementById("bible_tab_font_size");
    const fsVal = document.getElementById("val-bible-tab-font-size");
    if (fsSlider && fsVal) {
        fsSlider.addEventListener("input", (e) => {
            fsVal.textContent = `${e.target.value}px`;
            updateBibleTabPreviewStyling();
        });
    }

    const fontFamilySel = document.getElementById("bible_tab_font_family");
    if (fontFamilySel) {
        fontFamilySel.addEventListener("change", updateBibleTabPreviewStyling);
    }

    const cardThemeSel = document.getElementById("bible_tab_card_theme");
    if (cardThemeSel) {
        cardThemeSel.addEventListener("change", updateBibleTabPreviewStyling);
    }

    
    const overlayItal = document.getElementById("overlay_use_italics");
    if (overlayItal) {
        overlayItal.addEventListener("change", () => {
            updatePreviewStyles();
            autoSyncStyleChanges();
        });
        overlayItal.addEventListener("click", () => {
            updatePreviewStyles();
            autoSyncStyleChanges();
        });
    }

    const bibleItal = document.getElementById("bible_tab_use_italics");
    if (bibleItal) {
        bibleItal.addEventListener("change", updateBibleTabPreviewStyling);
        bibleItal.addEventListener("click", updateBibleTabPreviewStyling);
    }

    // 4. Live Verse Search & Preview
    const searchInput = document.getElementById("bible-tab-search-input");
    const btnSearch = document.getElementById("btn-bible-tab-search");
    const btnPush = document.getElementById("btn-bible-tab-push");
    const btnDismiss = document.getElementById("btn-bible-tab-dismiss");
    const previewCard = document.getElementById("bible-tab-preview-card");
    const previewBadge = document.getElementById("bible-tab-preview-badge");
    const previewText = document.getElementById("bible-tab-preview-text");
    const verSelect = document.getElementById("bible_tab_version_select");

    let lastLookedUp = null;

    if (btnSearch && searchInput) {
        btnSearch.addEventListener("click", async () => {
            const query = searchInput.value.trim();
            if (!query) {
                showToast("Please enter a scripture reference (e.g. John 3:16, Romans 4:1-8).", "warning", 3000);
                return;
            }
            const ver = verSelect ? verSelect.value : "bsb";
            try {
                const r = await fetch(`/api/bible/lookup?citation=${encodeURIComponent(query)}&version=${encodeURIComponent(ver)}`);
                const data = await r.json();
                if (r.ok && data.citation) {
                    lastLookedUp = data;
                    if (previewCard && previewBadge && previewText) {
                        previewCard.style.display = "block";
                        previewBadge.textContent = `📖 ${data.citation} • ${data.version}`;
                        previewText.textContent = `"${data.text}"`;
                    }
                    showToast(`📖 Found ${data.citation} [${data.version}]`, "success", 2500);
                } else {
                    if (previewCard && previewText && previewBadge) {
                        previewCard.style.display = "block";
                        previewBadge.textContent = "❌ NOT FOUND";
                        previewText.textContent = data.error || "Passage not found. Check book name and chapter/verse numbers.";
                    }
                    showToast(data.error || "Passage not found", "error", 3500);
                }
            } catch(e) {
                showToast(`Search error: ${e.message}`, "error", 3500);
            }
        });

        // Search on Enter key
        searchInput.addEventListener("keydown", (e) => {
            if (e.key === "Enter") {
                e.preventDefault();
                btnSearch.click();
            }
        });
    }

    // 5. Push to Stream & Stage
    if (btnPush && searchInput) {
        btnPush.addEventListener("click", async () => {
            const query = searchInput.value.trim();
            if (!query) {
                showToast("Please enter a scripture reference first.", "warning", 3000);
                return;
            }
            const ver = verSelect ? verSelect.value : "bsb";
            const dur = durSlider ? parseFloat(durSlider.value) : 14.0;
            try {
                const r = await fetch("/api/bible/display", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ citation: query, version: ver, duration: dur })
                });
                const data = await r.json();
                if (r.ok && data.scripture) {
                    lastLookedUp = data.scripture;
                    if (previewCard && previewBadge && previewText) {
                        previewCard.style.display = "block";
                        previewBadge.textContent = `📖 ${data.scripture.citation} • ${data.scripture.version}`;
                        previewText.textContent = `"${data.scripture.text}"`;
                    }
                    showToast(`✓ Pushed to Stage Display! (${data.scripture.citation} [${data.scripture.version.toUpperCase()}])`, "success", 4000);
                } else {
                    showToast(`❌ ${data.error || 'Failed to display scripture'}`, "error", 4000);
                }
            } catch(e) {
                showToast(`❌ Error: ${e.message}`, "error", 4000);
            }
        });
    }

    // 6. Dismiss On-Screen Card
    if (btnDismiss) {
        btnDismiss.addEventListener("click", async () => {
            try {
                await fetch("/api/bible/dismiss", { method: "POST" });
                showToast("Scripture pop-up dismissed from all screens.", "info", 3000);
            } catch(e) {
                console.error(e);
            }
        });
    }

    // 6b. Active Sermon Context Management
    async function fetchSermonContext() {
        try {
            const r = await fetch("/api/bible/context");
            if (r.ok) {
                const data = await r.json();
                const ctx = data.context || {};
                const primaryEl = document.getElementById("sermon-context-primary");
                const recentEl = document.getElementById("sermon-context-recent");
                if (primaryEl) primaryEl.textContent = ctx.primary_citation || "None set (Listening...)";
                if (recentEl) recentEl.textContent = ctx.recent_citation || "None set";
            }
        } catch(e) {
            console.warn("Could not fetch sermon context:", e);
        }
    }
    fetchSermonContext();

    const btnSetPrimaryCtx = document.getElementById("btn-set-primary-context");
    const inputSetPrimaryCtx = document.getElementById("input-set-primary-context");
    if (btnSetPrimaryCtx && inputSetPrimaryCtx) {
        btnSetPrimaryCtx.addEventListener("click", async () => {
            const val = inputSetPrimaryCtx.value.trim();
            if (!val) {
                showToast("Please enter a passage citation (e.g. Romans 8)", "warning", 2500);
                return;
            }
            try {
                const r = await fetch("/api/bible/context", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ citation: val })
                });
                const data = await r.json();
                if (r.ok) {
                    showToast(`📌 ${data.message}`, "success", 3000);
                    inputSetPrimaryCtx.value = "";
                    fetchSermonContext();
                } else {
                    showToast(`❌ ${data.error}`, "error", 3000);
                }
            } catch(e) {
                showToast(`❌ ${e.message}`, "error", 3000);
            }
        });
    }

    const btnClearCtx = document.getElementById("btn-clear-sermon-context");
    if (btnClearCtx) {
        btnClearCtx.addEventListener("click", async () => {
            try {
                const r = await fetch("/api/bible/context", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ action: "clear" })
                });
                if (r.ok) {
                    showToast("🧹 Sermon context reset!", "info", 2500);
                    fetchSermonContext();
                }
            } catch(e) {
                console.error(e);
            }
        });
    }

    // Two-way sync for Stage Display Scripture toggle between Scripture and Display tabs
    const bibleStageToggle = document.getElementById("bible_tab_show_on_stage_display");
    const displayScriptureToggle = document.getElementById("display_show_scripture");
    if (bibleStageToggle && displayScriptureToggle) {
        bibleStageToggle.addEventListener("change", (e) => {
            displayScriptureToggle.checked = e.target.checked;
        });
        displayScriptureToggle.addEventListener("change", (e) => {
            bibleStageToggle.checked = e.target.checked;
        });
    }

    // 7. Save Settings Button
    const btnSaveBible = document.getElementById("btn-save-bible-tab-settings");
    if (btnSaveBible) {
        btnSaveBible.addEventListener("click", async () => {
            const isStageDisplay = document.getElementById("bible_tab_show_on_stage_display") ? document.getElementById("bible_tab_show_on_stage_display").checked : true;
            const payload = {
                bible: {
                    enabled: document.getElementById("bible_tab_enabled").checked,
                    default_version: document.getElementById("bible_tab_version_select").value,
                    display_mode: document.getElementById("bible_tab_display_mode").value,
                    display_duration_seconds: parseFloat(document.getElementById("bible_tab_duration_slider").value) || 14.0,
                    font_family: document.getElementById("bible_tab_font_family").value,
                    font_size: parseInt(document.getElementById("bible_tab_font_size").value, 10) || 26,
                    card_theme: document.getElementById("bible_tab_card_theme").value,
                    vertical_align: document.getElementById("bible_tab_vertical_align").value,
                    use_italics: document.getElementById("bible_tab_use_italics") ? document.getElementById("bible_tab_use_italics").checked : false,
                    letter_spacing: (document.getElementById("bible_tab_letter_spacing") && document.getElementById("bible_tab_letter_spacing").checked) ? "0.05em" : "normal",
                    high_contrast_outline: document.getElementById("bible_tab_high_contrast") ? document.getElementById("bible_tab_high_contrast").checked : false,
                    show_on_stream_overlay: document.getElementById("bible_tab_show_on_stream_overlay") ? document.getElementById("bible_tab_show_on_stream_overlay").checked : false,
                    max_verses_per_slide: parseInt(document.getElementById("bible_tab_max_verses_per_slide")?.value || "2", 10),
                    show_on_stage_display: isStageDisplay,
                },
                display: {
                    show_scripture: isStageDisplay,
                }
            };
            await saveConfigPayload(payload, "Scripture Studio settings saved successfully!");
        });
    }
}


    // Copy OBS Overlay URL Button
    const btnCopyOverlay = document.getElementById("btn-copy-obs-overlay-url");
    if (btnCopyOverlay) {
        btnCopyOverlay.addEventListener("click", () => {
            const url = `${getMachineBaseUrl()}/`;
            navigator.clipboard.writeText(url).then(() => {
                showToast("📋 Copied OBS Browser Source URL to clipboard!", "success", 3000);
            }).catch(() => {
                showToast(`URL: ${url}`, "info", 6000);
            });
        });
    }

    const vertSelect = document.getElementById("vertical_align");
    if (vertSelect) {
        vertSelect.addEventListener("change", autoSyncStyleChanges);
    }


async function triggerModelDelete(modelId, modelName = "") {
    try {
        const res = await fetch("/api/models/delete", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ model_id: modelId })
        });
        const data = await res.json();
        if (res.ok) {
            showToast(`🗑️ ${data.message || 'Model deleted from disk.'}`, "success", 4000);
            await loadModelsStatus();
        } else {
            showToast(`❌ Error deleting model: ${data.message || 'Unknown error'}`, "error", 5000);
        }
    } catch (e) {
        showToast(`❌ Error deleting model: ${e}`, "error", 5000);
    }
}


// --- Offline Models Pre-Downloader Management --------------------------------
let isModelsDownloading = false;

async function loadModelsStatus() {
    try {
        const res = await fetch("/api/models/status");
        if (res.ok) {
            const data = await res.json();
            renderModelsStatus(data);
        }
    } catch (e) {
        console.debug("Error loading models status:", e);
    }
}

function renderModelsStatus(data) {
    const countEl = document.getElementById("models-cache-count");
    const container = document.getElementById("models-list-container");
    const btnDownloadAll = document.getElementById("btn-download-all-models");
    const progressBox = document.getElementById("models-batch-progress-box");

    if (countEl) {
        countEl.innerHTML = `💾 <strong>${data.cached_models} of ${data.total_models} models ready</strong> (~${data.cached_size_mb} MB cached on disk)`;
    }

    if (btnDownloadAll) {
        if (data.all_downloaded) {
            btnDownloadAll.innerHTML = "<span>✅ All Models Downloaded</span>";
            btnDownloadAll.style.background = "#10B981";
            btnDownloadAll.disabled = false;
        } else if (data.is_downloading) {
            btnDownloadAll.innerHTML = "<span>⏳ Downloading Models...</span>";
            btnDownloadAll.style.background = "#2563EB";
            btnDownloadAll.disabled = true;
        } else {
            btnDownloadAll.innerHTML = "<span>📥 Download All Models</span>";
            btnDownloadAll.style.background = "#2563EB";
            btnDownloadAll.disabled = false;
        }
    }

    if (!container || !data.models) return;

    container.innerHTML = data.models.map(m => {
        let badgeHtml = "";
        let actionBtnHtml = "";

        if (m.is_cached) {
            badgeHtml = `<span style="background: rgba(16, 185, 129, 0.15); color: #10B981; border: 1px solid rgba(16, 185, 129, 0.3); padding: 3px 8px; border-radius: 4px; font-size: 11px; font-weight: 700; display: inline-flex; align-items: center; gap: 4px;">✅ Cached (${m.size_mb} MB)</span>`;
            actionBtnHtml = `<button type="button" class="btn btn-secondary btn-sm btn-delete-single-model" data-model-id="${m.id}" data-model-name="${escapeHtml(m.name)}" data-model-size="${m.size_mb}" title="Delete model from disk" style="padding: 4px 8px; font-size: 11px; border: 1px solid rgba(239, 68, 68, 0.35); background: rgba(239, 68, 68, 0.1); color: #F87171; cursor: pointer; display: inline-flex; align-items: center; gap: 4px;">🗑️ Delete</button>`;
        } else if (m.status === "downloading" || (data.is_downloading && data.current_download_id === m.id)) {
            badgeHtml = `<span style="background: rgba(59, 130, 246, 0.2); color: #60A5FA; border: 1px solid rgba(59, 130, 246, 0.4); padding: 3px 8px; border-radius: 4px; font-size: 11px; font-weight: 700; display: inline-flex; align-items: center; gap: 4px;">⏳ Downloading...</span>`;
            actionBtnHtml = `<span style="font-size: 12px; color: #60A5FA; font-weight: 600;">In Progress</span>`;
        } else {
            badgeHtml = `<span style="background: rgba(255, 255, 255, 0.08); color: var(--text-muted); padding: 3px 8px; border-radius: 4px; font-size: 11px; font-weight: 600;">Not Cached (~${m.size_mb} MB)</span>`;
            actionBtnHtml = `<button type="button" class="btn btn-secondary btn-sm btn-download-single-model" data-model-id="${m.id}" style="padding: 4px 10px; font-size: 11.5px; font-weight: 600;">📥 Download</button>`;
        }

        const engineIcon = m.engine === "moonshine" ? "⚡" : (m.engine === "vosk" ? "🎙️" : "💻");

        return `
            <div style="background: #161B22; border: 1px solid var(--border-color); border-radius: 6px; padding: 10px 14px; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap;">
                <div style="flex: 1; min-width: 200px;">
                    <div style="display: flex; align-items: center; gap: 8px;">
                        <span style="font-size: 14px;">${engineIcon}</span>
                        <strong style="color: var(--text-main); font-size: 13px;">${escapeHtml(m.name)}</strong>
                        ${m.recommended ? '<span style="background: rgba(245, 158, 11, 0.2); color: #F59E0B; font-size: 9.5px; font-weight: 700; padding: 1px 5px; border-radius: 3px; text-transform: uppercase;">Recommended</span>' : ''}
                    </div>
                    <div style="font-size: 11.5px; color: var(--text-muted); margin-top: 2px;">
                        ${escapeHtml(m.description)}
                    </div>
                </div>
                <div style="display: flex; align-items: center; gap: 10px;">
                    ${badgeHtml}
                    ${actionBtnHtml}
                </div>
            </div>
        `;
    }).join("");

    // Attach click listeners to single download buttons
    container.querySelectorAll(".btn-download-single-model").forEach(btn => {
        btn.addEventListener("click", async (e) => {
            const mId = e.currentTarget.getAttribute("data-model-id");
            if (mId) {
                await triggerModelDownload(mId);
            }
        });
    });

    // Attach click listeners to single delete buttons
    container.querySelectorAll(".btn-delete-single-model").forEach(btn => {
        btn.addEventListener("click", async (e) => {
            const mId = e.currentTarget.getAttribute("data-model-id");
            const mName = e.currentTarget.getAttribute("data-model-name") || mId;
            const mSize = e.currentTarget.getAttribute("data-model-size") || "";
            if (confirm(`Delete '${mName}' (~${mSize} MB) from local disk cache?`)) {
                await triggerModelDelete(mId, mName);
            }
        });
    });
}

async function triggerModelDownload(modelId = "all") {
    const progressBox = document.getElementById("models-batch-progress-box");
    const progressTitle = document.getElementById("batch-progress-title");
    const progressDetail = document.getElementById("batch-progress-detail");
    const progressBar = document.getElementById("batch-progress-bar");

    if (progressBox) progressBox.style.display = "block";
    if (progressTitle) progressTitle.textContent = modelId === "all" ? "Starting full model suite download..." : `Downloading ${modelId}...`;
    if (progressDetail) progressDetail.textContent = "Connecting to model repository...";
    if (progressBar) progressBar.style.width = "5%";

    try {
        const res = await fetch("/api/models/download", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ model_id: modelId })
        });
        const data = await res.json();
        if (res.ok) {
            showToast(`📥 Pre-download started for ${modelId === "all" ? "all models" : modelId}!`, "info", 4000);
            await loadModelsStatus();
        } else {
            showToast(`❌ Download failed: ${data.message || "Unknown error"}`, "error", 5000);
        }
    } catch (e) {
        showToast(`❌ Download error: ${e}`, "error", 5000);
    }
}

function handleModelDownloadProgressEvent(msg) {
    const progressBox = document.getElementById("models-batch-progress-box");
    const progressTitle = document.getElementById("batch-progress-title");
    const progressDetail = document.getElementById("batch-progress-detail");
    const progressBar = document.getElementById("batch-progress-bar");

    if (!progressBox) return;

    if (msg.status === "downloading") {
        progressBox.style.display = "block";
        if (progressTitle) progressTitle.textContent = msg.message || "Downloading model weights...";
        if (progressDetail) progressDetail.textContent = msg.message || "";
        if (progressBar && msg.current_index && msg.total_count) {
            const pct = Math.round((msg.current_index / msg.total_count) * 100);
            progressBar.style.width = `${pct}%`;
        }
        loadModelsStatus();
    } else if (msg.status === "completed") {
        progressBox.style.display = "block";
        if (progressTitle) progressTitle.textContent = "✅ Downloads Complete!";
        if (progressDetail) progressDetail.textContent = msg.message || "All models are cached locally.";
        if (progressBar) progressBar.style.width = "100%";
        showToast("🎉 All speech recognition models downloaded and cached for offline use!", "success", 5000);
        setTimeout(() => {
            if (progressBox) progressBox.style.display = "none";
        }, 6000);
        loadModelsStatus();
    } else if (msg.status === "error" || msg.status === "canceled") {
        progressBox.style.display = "block";
        if (progressTitle) progressTitle.textContent = msg.status === "error" ? "❌ Download Error" : "⚠️ Canceled";
        if (progressDetail) progressDetail.textContent = msg.message || "Download stopped.";
        if (progressBar) progressBar.style.width = "0%";
        loadModelsStatus();
    }
}


function handleEngineSwitchProgress(msg) {
    const box = document.getElementById("engine-switching-box");
    const spinner = document.getElementById("engine-switching-spinner");
    const title = document.getElementById("engine-switching-title");
    const tag = document.getElementById("engine-switching-tag");
    const text = document.getElementById("engine-switching-status-text");
    const badgeText = document.getElementById("active-engine-badge-text");

    if (!box) return;

    if (msg.is_switching) {
        box.style.display = "block";
        if (msg.is_error) {
            box.style.background = "rgba(239, 68, 68, 0.15)";
            box.style.borderColor = "rgba(239, 68, 68, 0.4)";
            if (spinner) { spinner.textContent = "⚠️"; spinner.style.animation = "none"; }
            if (title) { title.textContent = `❌ Failed to initialize ${msg.target_name || msg.target_engine}`; title.style.color = "#F87171"; }
            if (tag) { tag.textContent = "Error"; tag.style.background = "rgba(239, 68, 68, 0.25)"; tag.style.color = "#FCA5A5"; }
            if (text) { text.textContent = msg.status_text || "Error initializing model."; }
            showToast(msg.status_text || "Error initializing model.", "error", 6000);
        } else {
            box.style.background = "rgba(59, 130, 246, 0.12)";
            box.style.borderColor = "rgba(59, 130, 246, 0.4)";
            if (spinner) { spinner.textContent = "🔄"; spinner.style.animation = "spin 1s infinite linear"; }
            if (title) { title.textContent = `⏳ Loading / Downloading ${msg.target_name || msg.target_engine}...`; title.style.color = "#60A5FA"; }
            if (tag) { tag.textContent = "Downloading"; tag.style.background = "rgba(59, 130, 246, 0.25)"; tag.style.color = "#93C5FD"; }
            if (text) { text.textContent = msg.status_text || "Downloading model weights..."; }
            if (badgeText) { badgeText.textContent = `⏳ Loading ${msg.target_name || msg.target_engine}...`; }
        }
    } else {
        if (msg.is_error) {
            box.style.display = "block";
            box.style.background = "rgba(239, 68, 68, 0.15)";
            box.style.borderColor = "rgba(239, 68, 68, 0.4)";
            if (spinner) { spinner.textContent = "⚠️"; spinner.style.animation = "none"; }
            if (title) { title.textContent = `❌ Initialization Failed`; title.style.color = "#F87171"; }
            if (tag) { tag.textContent = "Failed"; tag.style.background = "rgba(239, 68, 68, 0.25)"; tag.style.color = "#FCA5A5"; }
            if (text) { text.textContent = msg.status_text; }
        } else {
            box.style.background = "rgba(16, 185, 129, 0.12)";
            box.style.borderColor = "rgba(16, 185, 129, 0.4)";
            if (spinner) { spinner.textContent = "✅"; spinner.style.animation = "none"; }
            if (title) { title.textContent = `✅ Ready: ${msg.target_name || msg.target_engine}`; title.style.color = "#34D399"; }
            if (tag) { tag.textContent = "Ready"; tag.style.background = "rgba(16, 185, 129, 0.25)"; tag.style.color = "#6EE7B7"; }
            if (text) { text.textContent = msg.status_text || "Model loaded into memory."; }
            setTimeout(() => {
                if (box.style.display !== "none" && tag && tag.textContent === "Ready") {
                    box.style.display = "none";
                }
            }, 5000);
        }
    }
}

// OBS Live Captions Dashboard & Dock Controller (PRO Suite)

// --- API auth -------------------------------------------------------------
// When api.api_key is set in config.json the backend returns 401 on control
// endpoints. Wrap fetch for same-origin /api/ calls so a stored key is sent
// as a Bearer token, prompting for it once when the server rejects us.
const API_KEY_STORAGE = "voxstream_api_key";
const nativeFetch = window.fetch.bind(window);
let authPromptShown = false;
window.fetch = async (url, opts = {}) => {
    if (typeof url === "string" && url.startsWith("/api/")) {
        const key = localStorage.getItem(API_KEY_STORAGE);
        if (key) {
            opts.headers = Object.assign({}, opts.headers, { "Authorization": `Bearer ${key}` });
        }
        let res = await nativeFetch(url, opts);
        if (res.status === 401 && !authPromptShown) {
            authPromptShown = true;
            try {
                const entered = prompt("This VoxStream server requires an API key (config.json → api.api_key):");
                const candidate = entered ? entered.trim() : "";
                if (candidate) {
                    opts.headers = Object.assign({}, opts.headers, { "Authorization": `Bearer ${candidate}` });
                    res = await nativeFetch(url, opts);
                    if (res.ok) {
                        localStorage.setItem(API_KEY_STORAGE, candidate);
                        if (typeof connectControlWs === "function") {
                            connectControlWs();
                        }
                        if (url !== "/api/config?admin=1" && typeof loadConfig === "function") {
                            loadConfig();
                        }
                    }
                }
            } finally {
                authPromptShown = false;
            }
        }
        return res;
    }
    return nativeFetch(url, opts);
};

function apiKeyQuerySuffix() {
    const key = localStorage.getItem(API_KEY_STORAGE);
    return key ? `?api_key=${encodeURIComponent(key)}` : "";
}
// --------------------------------------------------------------------------

let currentConfig = null;
let controlWs = null;
let controlReconnectTimer = null;
let captionWs = null;
let isRunning = true;
let activeThemeId = "modern_clean";
let isActivelyTranscribing = false;
let transcribingTimeout = null;

function triggerModelTranscribingActivity(text) {
    if (!text || !text.trim()) return;
    isActivelyTranscribing = true;

    // Header badge
    const engineDot = document.getElementById("active-engine-dot");
    const engineTag = document.getElementById("active-engine-status-tag");
    if (engineDot) engineDot.className = "status-dot pulse-transcribing";
    if (engineTag) {
        engineTag.textContent = "TRANSCRIBING";
        engineTag.style.background = "rgba(56, 189, 248, 0.25)";
        engineTag.style.color = "#38BDF8";
    }

    // Preview status bar
    const previewModelDot = document.getElementById("preview-model-dot");
    const previewModelState = document.getElementById("preview-model-state");
    if (previewModelDot) previewModelDot.className = "status-dot pulse-transcribing";
    if (previewModelState) {
        previewModelState.textContent = "⚡ Transcribing Speech...";
        previewModelState.style.color = "#38BDF8";
    }

    // Hero card status
    const heroState = document.getElementById("hero-live-state");
    if (heroState) {
        heroState.textContent = "⚡ Transcribing Speech...";
        heroState.style.color = "#38BDF8";
    }

    if (transcribingTimeout) clearTimeout(transcribingTimeout);
    transcribingTimeout = setTimeout(() => {
        isActivelyTranscribing = false;
        if (engineDot) engineDot.className = isRunning ? "status-dot pulse-active" : "status-dot offline";
        if (engineTag) {
            engineTag.textContent = isRunning ? "LISTENING" : "PAUSED";
            engineTag.style.background = isRunning ? "rgba(16, 185, 129, 0.2)" : "rgba(239, 68, 68, 0.2)";
            engineTag.style.color = isRunning ? "#34D399" : "#FCA5A5";
        }
        if (previewModelDot) previewModelDot.className = isRunning ? "status-dot pulse-active" : "status-dot offline";
        if (previewModelState) {
            previewModelState.textContent = isRunning ? "🟢 Listening & Ready" : "⏸️ Captions Paused";
            previewModelState.style.color = isRunning ? "#34D399" : "#94A3B8";
        }
        if (heroState) {
            heroState.textContent = isRunning ? "🟢 Model Active & Working" : "⏸️ Engine Paused";
            heroState.style.color = isRunning ? "#34D399" : "#94A3B8";
        }
    }, 2000);
}

// DOM Elements
const vuBar = document.getElementById("vu-meter-bar");
const vuDbText = document.getElementById("vu-meter-db");

function applyVuMeterLevel(db) {
    const pct = Math.max(0, Math.min(100, ((db + 60) / 60) * 100));
    if (vuBar) vuBar.style.width = `${pct}%`;
    const tabVu = document.getElementById("audio-tab-vu-meter");
    if (tabVu) tabVu.style.width = `${pct}%`;

    const renderDb = (el) => {
        if (!el) return;
        if (db <= -58.0) {
            el.textContent = "-∞ dB";
            el.style.color = "#64748B";
        } else {
            el.textContent = `${db.toFixed(1)} dB`;
            if (db >= -3.0) {
                el.style.color = "#EF4444";
            } else if (db >= -12.0) {
                el.style.color = "#F59E0B";
            } else {
                el.style.color = "#34D399";
            }
        }
    };
    renderDb(vuDbText);
    renderDb(document.getElementById("audio-vu-db-text"));
}

function resetVuMeterLevel() {
    if (vuBar) vuBar.style.width = "0%";
    if (vuDbText) {
        vuDbText.textContent = "-∞ dB";
        vuDbText.style.color = "#64748B";
    }
    const tabVu = document.getElementById("audio-tab-vu-meter");
    const tabVuDb = document.getElementById("audio-vu-db-text");
    if (tabVu) tabVu.style.width = "0%";
    if (tabVuDb) {
        tabVuDb.textContent = "-∞ dB";
        tabVuDb.style.color = "#64748B";
    }
    const previewMic = document.getElementById("preview-mic-indicator");
    if (previewMic) {
        previewMic.textContent = "🎙️ Mic: Idle";
        previewMic.style.color = "#64748B";
    }
    const warnBadge = document.getElementById("mic-silence-warning");
    if (warnBadge) warnBadge.style.display = "none";
}
const statusPill = document.getElementById("status-pill");
const statusText = document.getElementById("status-text");
const btnToggleEngine = document.getElementById("btn-toggle-engine");
const btnHeaderRec = document.getElementById("btn-header-rec");
const headerRecDot = document.getElementById("header-rec-dot");
const headerRecText = document.getElementById("header-rec-text");
const btnHeaderQr = document.getElementById("btn-header-qr");
const modalDisplayQr = document.getElementById("modal-display-qr");
const btnCloseQrModal = document.getElementById("btn-close-qr-modal");
const btnDoneQr = document.getElementById("btn-done-qr");
const btnCopyQrUrl = document.getElementById("btn-copy-qr-url");
const qrDirectUrl = document.getElementById("qr-direct-url");
const qrOpenTabBtn = document.getElementById("qr-open-tab-btn");
const qrCodeImg = document.getElementById("qr-code-img");

// Live Subtitle Recording UI
let isRecordingSubtitles = false;

function updateRecordingUI(rec) {
    if (!btnHeaderRec || !headerRecDot || !headerRecText) return;
    if (rec && rec.is_recording) {
        isRecordingSubtitles = true;
        headerRecDot.style.background = "#EF4444";
        headerRecDot.style.boxShadow = "0 0 8px #EF4444";
        const count = rec.entry_count || 0;
        const timeStr = rec.elapsed_formatted || "00:00";
        headerRecText.textContent = `🔴 REC ${timeStr} (${count})`;
        btnHeaderRec.style.background = "rgba(239, 68, 68, 0.2)";
        btnHeaderRec.style.borderColor = "rgba(239, 68, 68, 0.6)";
        btnHeaderRec.style.color = "#FCA5A5";
        btnHeaderRec.title = `Recording synced sidecar: ${rec.file_path || 'active'}`;
    } else {
        isRecordingSubtitles = false;
        headerRecDot.style.background = "#94A3B8";
        headerRecDot.style.boxShadow = "none";
        headerRecText.textContent = "⏺ REC Sidecar";
        btnHeaderRec.style.background = "rgba(239, 68, 68, 0.08)";
        btnHeaderRec.style.borderColor = "rgba(239, 68, 68, 0.35)";
        btnHeaderRec.style.color = "#FCA5A5";
        btnHeaderRec.title = "Live Synchronized Subtitle Sidecar Recording (.srt / .vtt)";
    }
}

if (btnHeaderRec) {
    btnHeaderRec.addEventListener("click", async () => {
        try {
            if (isRecordingSubtitles) {
                const res = await fetch("/api/recording/stop", { method: "POST" });
                const data = await res.json();
                updateRecordingUI(data.recording);
                showToast(`⏹ Subtitle recording saved: ${data.recording?.file_path || ''}`, "success", 4000);
            } else {
                const res = await fetch("/api/recording/start", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({}),
                });
                const data = await res.json();
                updateRecordingUI(data.recording);
                showToast(`🔴 Synchronized subtitle recording started!`, "info", 4000);
            }
        } catch (e) {
            showToast(`Error toggling subtitle recording: ${e.message}`, "error");
        }
    });
}

// Stage Display QR Code Modal Handlers
const qrLanguageSelect = document.getElementById("qr-language-select");

function updateDisplayQrUrl() {
    if (!qrDirectUrl || !qrCodeImg) return;
    const lang = qrLanguageSelect ? qrLanguageSelect.value : "en";
    let base = qrDirectUrl.dataset.baseUrl || `${getMachineBaseUrl()}/display`;
    qrDirectUrl.dataset.baseUrl = base;
    const finalUrl = (lang && lang !== "en") ? `${base}?lang=${encodeURIComponent(lang)}` : base;
    qrDirectUrl.value = finalUrl;
    if (qrOpenTabBtn) qrOpenTabBtn.href = finalUrl;

    const host = (currentLanIp && currentLanIp !== "127.0.0.1") ? currentLanIp : "";
    const hostParam = host ? `&host=${encodeURIComponent(host)}` : "";
    qrCodeImg.src = (lang && lang !== "en")
        ? `/api/display/qr?lang=${encodeURIComponent(lang)}${hostParam}&t=${Date.now()}`
        : `/api/display/qr?t=${Date.now()}${hostParam}`;
}

if (qrLanguageSelect) {
    qrLanguageSelect.addEventListener("change", updateDisplayQrUrl);
}

async function openDisplayQrModal() {
    if (!modalDisplayQr) return;
    try {
        const res = await fetch("/api/network/info");
        if (res.ok) {
            const data = await res.json();
            updateNetworkUrls(data);
        }
    } catch (e) {
        console.warn("Error fetching network info:", e);
    }
    updateDisplayQrUrl();
    modalDisplayQr.style.display = "flex";
}

function closeDisplayQrModal() {
    if (modalDisplayQr) modalDisplayQr.style.display = "none";
}

if (btnHeaderQr) btnHeaderQr.addEventListener("click", openDisplayQrModal);
const btnHeaderCaptionsQr = document.getElementById("btn-header-captions-qr");
if (btnHeaderCaptionsQr) btnHeaderCaptionsQr.addEventListener("click", openDisplayQrModal);
document.querySelectorAll(".btn-open-captions-qr").forEach(btn => {
    btn.addEventListener("click", openDisplayQrModal);
});
if (btnCloseQrModal) btnCloseQrModal.addEventListener("click", closeDisplayQrModal);
if (btnDoneQr) btnDoneQr.addEventListener("click", closeDisplayQrModal);
if (modalDisplayQr) {
    modalDisplayQr.addEventListener("click", (e) => {
        if (e.target === modalDisplayQr) closeDisplayQrModal();
    });
}
if (btnCopyQrUrl && qrDirectUrl) {
    btnCopyQrUrl.addEventListener("click", async () => {
        try {
            await navigator.clipboard.writeText(qrDirectUrl.value);
            showToast("📋 Stage display link copied to clipboard!", "success");
        } catch (e) {
            qrDirectUrl.select();
            document.execCommand("copy");
            showToast("📋 Stage display link copied!", "success");
        }
    });
}

// --- Google Gemini API Key Help & Setup Modal ---
function openGeminiKeyModal() {
    const modal = document.getElementById("modal-gemini-key");
    const input = document.getElementById("modal-gemini-key-input");
    if (modal) {
        modal.style.display = "flex";
        if (input) {
            input.value = "";
            setTimeout(() => input.focus(), 60);
        }
    }
}

function closeGeminiKeyModal() {
    const modal = document.getElementById("modal-gemini-key");
    if (modal) modal.style.display = "none";
}

function openShortcutsModal() {
    const modal = document.getElementById("modal-shortcuts");
    if (modal) modal.style.display = "flex";
}

function closeShortcutsModal() {
    const modal = document.getElementById("modal-shortcuts");
    if (modal) modal.style.display = "none";
}

// Delegated click handler for Gemini & Shortcuts modal triggers, close buttons, and backdrop
document.addEventListener("click", (e) => {
    // Open trigger buttons
    if (e.target.closest(".btn-open-gemini-key-modal")) {
        e.preventDefault();
        openGeminiKeyModal();
        return;
    }
    if (e.target.closest("#btn-open-shortcuts-modal")) {
        e.preventDefault();
        openShortcutsModal();
        return;
    }
    // Close trigger buttons
    if (e.target.closest("#btn-close-gemini-modal") || e.target.closest("#btn-done-gemini-modal")) {
        e.preventDefault();
        closeGeminiKeyModal();
        return;
    }
    if (e.target.closest("#btn-close-shortcuts-modal") || e.target.closest("#btn-done-shortcuts-modal")) {
        e.preventDefault();
        closeShortcutsModal();
        return;
    }
    // Backdrop clicks
    const gModal = document.getElementById("modal-gemini-key");
    if (gModal && e.target === gModal) {
        closeGeminiKeyModal();
        return;
    }
    const sModal = document.getElementById("modal-shortcuts");
    if (sModal && e.target === sModal) {
        closeShortcutsModal();
        return;
    }
    // Save key button inside modal
    if (e.target.closest("#btn-modal-save-gemini-key")) {
        e.preventDefault();
        saveGeminiKeyFromModal();
    }
});

// Global Keyboard Accessibility & Shortcuts
window.addEventListener("keydown", (e) => {
    const target = e.target;
    const isInput = target && (
        ['INPUT', 'SELECT', 'TEXTAREA'].includes(target.tagName) ||
        target.isContentEditable
    );

    if (e.key === "Escape") {
        if (typeof closeDisplayQrModal === "function") closeDisplayQrModal();
        closeGeminiKeyModal();
        closeShortcutsModal();
        const featModal = document.getElementById("modal-feature-settings");
        if (featModal) featModal.style.display = "none";
        const schedModal = document.getElementById("modal-scheduler");
        if (schedModal) schedModal.style.display = "none";
        return;
    }

    if (isInput) {
        if (e.key === "Enter" && target && target.id === "modal-gemini-key-input") {
            e.preventDefault();
            saveGeminiKeyFromModal();
        }
        return;
    }

    // Single-key Hotkeys (active when focus is outside form inputs)
    if (e.key === "?" || (e.key === "/" && e.shiftKey)) {
        e.preventDefault();
        const sModal = document.getElementById("modal-shortcuts");
        if (sModal) {
            sModal.style.display = (sModal.style.display === "flex") ? "none" : "flex";
        }
    } else if (e.code === "Space" || e.key === " ") {
        e.preventDefault();
        const btnToggle = document.getElementById("btn-toggle-engine");
        if (btnToggle) btnToggle.click();
    } else if (e.key === "c" || e.key === "C") {
        e.preventDefault();
        fetch("/api/control/panic", { method: "POST" }).catch(() => {});
        showToast("🧹 Panic: Live captions wiped across all screens!", "info", 2000);
    } else if (e.key === "e" || e.key === "E") {
        e.preventDefault();
        const engSelect = document.getElementById("engine_select");
        if (engSelect) engSelect.focus();
    } else if (e.key === "s" || e.key === "S") {
        e.preventDefault();
        const featModal = document.getElementById("modal-feature-settings");
        if (featModal) {
            featModal.style.display = (featModal.style.display === "flex") ? "none" : "flex";
        }
    }
});

async function saveGeminiKeyFromModal() {
    const modalGeminiKeyInput = document.getElementById("modal-gemini-key-input");
    const btnModalSaveGeminiKey = document.getElementById("btn-modal-save-gemini-key");
    const key = (modalGeminiKeyInput ? modalGeminiKeyInput.value : "").trim();
    if (!key) {
        showToast("Please enter or paste your API key first.", "warning", 2000);
        return;
    }
    try {
        if (btnModalSaveGeminiKey) {
            btnModalSaveGeminiKey.innerHTML = "Saving...";
            btnModalSaveGeminiKey.disabled = true;
        }

        const payload = {
            gemini_live: { api_key: key },
            summary: { gemini_api_key: key }
        };

        const resp = await fetch("/api/config", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });

        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);

        // Update Tab 1 UI
        const tab1KeyInput = document.getElementById("gemini_api_key");
        const keyStatus = document.getElementById("gemini_key_status");
        if (tab1KeyInput) tab1KeyInput.value = "••••••••••••";
        if (keyStatus) keyStatus.style.display = "inline";

        // Update summary status
        if (typeof checkSummaryStatus === "function") {
            await checkSummaryStatus();
        }

        showToast("✓ Google Gemini API Key saved and activated!", "success", 3000);
        closeGeminiKeyModal();
    } catch (err) {
        console.error("Failed to save API key:", err);
        showToast("Error saving API key.", "error", 3000);
    } finally {
        if (btnModalSaveGeminiKey) {
            btnModalSaveGeminiKey.innerHTML = "Save Key";
            btnModalSaveGeminiKey.disabled = false;
        }
    }
}

// Preview Elements
const previewBox = document.getElementById("preview-box");
const previewFinal = document.getElementById("preview-final");
const previewInterim = document.getElementById("preview-interim");

// Initialize Tabs
document.querySelectorAll(".tab-btn").forEach(btn => {
    btn.addEventListener("click", () => {
        document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
        document.querySelectorAll(".tab-pane").forEach(p => p.classList.remove("active"));
        
        btn.classList.add("active");
        const tabId = `tab-${btn.dataset.tab}`;
        const pane = document.getElementById(tabId);
        if (pane) pane.classList.add("active");

        if (btn.dataset.tab === "transcript") {
            loadTranscriptHistory();
        } else if (btn.dataset.tab === "filter") {
            loadFilterState();
        } else if (btn.dataset.tab === "projectors") {
            loadObsStatus();
            loadObsMonitors();
            refreshObsScenesList();
        } else if (btn.dataset.tab === "presentation") {
            refreshPresentationMonitor();
        }
    });
});

// Load Config from Server
async function loadConfig() {
    try {
        const res = await fetch("/api/config?admin=1");
        if (res.ok) {
            currentConfig = await res.json();
            populateFormFields(currentConfig);
            updatePreviewStyles();
        }
    } catch (e) {
        console.error("Failed to load config:", e);
    }
}

// Theme Presets & Category Filters
let cachedThemePresets = [];
let activeThemeCategory = "all";

function setupPresetCategoryFilters() {
    const bar = document.getElementById("preset-filter-bar");
    if (!bar) return;
    bar.querySelectorAll(".preset-cat-btn").forEach(btn => {
        btn.addEventListener("click", () => {
            bar.querySelectorAll(".preset-cat-btn").forEach(b => b.classList.remove("active"));
            btn.classList.add("active");
            activeThemeCategory = btn.dataset.category || "all";
            renderFilteredThemeGrid();
        });
    });
}

// Load Theme Presets
async function loadThemes() {
    try {
        const res = await fetch("/api/presets");
        if (res.ok) {
            const data = await res.json();
            cachedThemePresets = data.presets || [];
            renderFilteredThemeGrid();
        }
    } catch (e) {
        console.error("Failed to load themes:", e);
    }
}

function renderFilteredThemeGrid() {
    const grid = document.getElementById("theme-grid");
    if (!grid) return;

    let filtered = cachedThemePresets;
    if (activeThemeCategory && activeThemeCategory !== "all") {
        filtered = cachedThemePresets.filter(p => {
            if (p.is_custom) return true;
            const cat = p.category || "cinema";
            return cat === activeThemeCategory;
        });
    }

    const catLabels = {
        broadcast: "📺 Broadcast",
        sanctuary: "⛪ Sanctuary",
        cinema: "🎬 Stream/Cinema",
        accessibility: "♿ Accessibility",
    };

    grid.innerHTML = filtered.map(p => {
        const catBadge = p.is_custom
            ? '<span style="font-size: 10px; background: rgba(99, 102, 241, 0.2); color: #A5B4FC; padding: 2px 6px; border-radius: 4px; display: inline-block; margin-bottom: 6px; font-weight: 600;">Custom Preset</span>'
            : (catLabels[p.category] ? `<span class="theme-card-cat-tag">${catLabels[p.category]}</span>` : '');

        return `
        <div class="theme-card ${p.id === activeThemeId ? 'active' : ''}" data-theme-id="${escapeHtml(p.id)}">
            <div style="display: flex; justify-content: space-between; align-items: flex-start; gap: 8px;">
                <div class="theme-card-name">${escapeHtml(p.name)}</div>
                ${p.is_custom ? `<button class="btn-icon-del btn-del-preset" data-del-preset="${escapeHtml(p.id)}" title="Delete Custom Preset" style="padding: 2px 6px; font-size: 11px; border: 1px solid rgba(239, 68, 68, 0.4); border-radius: 4px; background: rgba(239, 68, 68, 0.15); color: #EF4444; cursor: pointer;">🗑️</button>` : ''}
            </div>
            ${catBadge}
            <div class="theme-card-desc">${escapeHtml(p.description)}</div>
        </div>
        `;
    }).join("");

    grid.querySelectorAll(".theme-card").forEach(card => {
        card.addEventListener("click", async (e) => {
            if (e.target.closest(".btn-del-preset")) return;
            const themeId = card.dataset.themeId;
            await applyThemePreset(themeId);
        });
    });

    grid.querySelectorAll(".btn-del-preset").forEach(btn => {
        btn.addEventListener("click", async (e) => {
            e.stopPropagation();
            const presetId = btn.dataset.delPreset;
            if (!confirm(`Are you sure you want to delete this custom preset?`)) return;
            try {
                const res = await fetch("/api/presets/delete", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ id: presetId }),
                });
                if (res.ok) {
                    showToast("🗑️ Custom preset deleted.", "info");
                    await loadThemes();
                } else {
                    const err = await res.json();
                    showToast(`⚠️ Failed to delete preset: ${err.error || "Unknown error"}`, "error");
                }
            } catch (err) {
                console.error("Error deleting preset:", err);
            }
        });
    });
}

function renderThemeGrid(presets) {
    cachedThemePresets = presets || [];
    renderFilteredThemeGrid();
}

async function applyThemePreset(themeId) {
    try {
        const res = await fetch("/api/presets/apply", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ theme_id: themeId }),
        });
        if (res.ok) {
            activeThemeId = themeId;
            await loadConfig();
            await loadThemes();
            showToast("🎨 Theme preset applied!", "success", 2000);
        }
    } catch (e) {
        console.error("Error applying theme:", e);
    }
}

// Save Custom Preset Handlers
const btnOpenSavePreset = document.getElementById("btn-open-save-preset");
const savePresetCard = document.getElementById("save-preset-card");
const btnCancelSavePreset = document.getElementById("btn-cancel-save-preset");
const btnSaveNewPreset = document.getElementById("btn-save-new-preset");

if (btnOpenSavePreset && savePresetCard) {
    btnOpenSavePreset.addEventListener("click", () => {
        const isHidden = savePresetCard.style.display === "none";
        savePresetCard.style.display = isHidden ? "block" : "none";
        if (isHidden) {
            document.getElementById("preset-new-name")?.focus();
        }
    });
}

if (btnCancelSavePreset && savePresetCard) {
    btnCancelSavePreset.addEventListener("click", () => {
        savePresetCard.style.display = "none";
    });
}

if (btnSaveNewPreset) {
    btnSaveNewPreset.addEventListener("click", async () => {
        const nameInput = document.getElementById("preset-new-name");
        const descInput = document.getElementById("preset-new-desc");
        const name = nameInput ? nameInput.value.trim() : "";
        const desc = descInput ? descInput.value.trim() : "";

        if (!name) {
            showToast("⚠️ Please enter a name for your custom preset.", "error");
            return;
        }

        // Collect current styling: form controls for what the form edits, and
        // the currently-applied overlay config for everything else (so saving
        // a preset doesn't silently reset weight/line-height/radius/etc.)
        const bgPicker = document.getElementById("bg_color_picker")?.value || "#0f0f14";
        const bgOpacity = (parseInt(document.getElementById("bg_opacity_slider")?.value || 72, 10) / 100).toFixed(2);
        const pr = parseInt(bgPicker.slice(1, 3), 16);
        const pg = parseInt(bgPicker.slice(3, 5), 16);
        const pb = parseInt(bgPicker.slice(5, 7), 16);
        const ov = (currentConfig && currentConfig.overlay) || {};
        const presetData = {
            name: name,
            description: desc || "Custom user preset.",
            font_family: document.getElementById("font_family")?.value || ov.font_family || "Inter, sans-serif",
            font_size: (document.getElementById("font_size_slider")?.value || "32") + "px",
            font_weight: ov.font_weight || "700",
            line_height: ov.line_height || "1.35",
            text_color: document.getElementById("text_color")?.value || "#FFFFFF",
            interim_color: document.getElementById("interim_color")?.value || "#90CAF9",
            highlight_color: document.getElementById("highlight_color")?.value || "#FFD166",
            background_box_color: `rgba(${pr}, ${pg}, ${pb}, ${bgOpacity})`,
            border_radius: ov.border_radius || "12px",
            box_padding: ov.box_padding || "14px 26px",
            text_shadow: ov.text_shadow || "2px 2px 5px rgba(0, 0, 0, 0.95)",
            text_stroke: ov.text_stroke || "2px #000000",
            animation_style: document.getElementById("animation_style")?.value || "word_pop",
            bottom_offset_px: parseInt(document.getElementById("bottom_offset_slider") ? document.getElementById("bottom_offset_slider").value : "40", 10) || 40,
            backdrop_blur: `${parseInt(document.getElementById("backdrop_blur_slider") ? document.getElementById("backdrop_blur_slider").value : "8", 10) || 8}px`,
            accent_line: document.getElementById("accent_line") ? document.getElementById("accent_line").value : "none",
            accent_color: document.getElementById("accent_color") ? document.getElementById("accent_color").value : "#38BDF8",
        };

        try {
            const res = await fetch("/api/presets/save", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(presetData),
            });
            if (res.ok) {
                const resData = await res.json();
                showToast(`✅ Saved custom preset "${name}"!`, "success");
                if (nameInput) nameInput.value = "";
                if (descInput) descInput.value = "";
                if (savePresetCard) savePresetCard.style.display = "none";
                await applyThemePreset(resData.preset.id);
            } else {
                const errData = await res.json();
                showToast(`⚠️ Failed to save preset: ${errData.error || "Unknown error"}`, "error");
            }
        } catch (e) {
            console.error("Error saving preset:", e);
            showToast(`❌ Error saving preset: ${e.message || e}`, "error");
        }
    });
}

// Load Available Audio Devices
async function loadAudioDevices() {
    try {
        const res = await fetch("/api/devices");
        if (res.ok) {
            const data = await res.json();
            const select = document.getElementById("audio_device_select");
            select.innerHTML = '<option value="default">Default Input Device</option>';
            
            data.devices.forEach(dev => {
                const opt = document.createElement("option");
                opt.value = dev.name;
                opt.dataset.deviceIndex = dev.index;
                opt.textContent = `[${dev.index}] ${dev.name} (${dev.hostapi})`;
                select.appendChild(opt);
            });

            if (currentConfig && currentConfig.audio) {
                if (currentConfig.audio.device_index !== null && currentConfig.audio.device_index !== undefined) {
                    const matchByIdx = Array.from(select.options).find(o => o.dataset && o.dataset.deviceIndex === String(currentConfig.audio.device_index));
                    if (matchByIdx) {
                        select.value = matchByIdx.value;
                    } else if (currentConfig.audio.device_name_filter) {
                        select.value = currentConfig.audio.device_name_filter;
                    }
                } else if (currentConfig.audio.device_name_filter) {
                    select.value = currentConfig.audio.device_name_filter;
                }
            }
        }
    } catch (e) {
        console.error("Failed to load audio devices:", e);
    }
}

// Load Available System GPUs and populate #preferred_gpu_select
async function loadAvailableGpus() {
    try {
        const res = await fetch("/api/hardware/gpus");
        if (!res.ok) return;
        const data = await res.json();
        const select = document.getElementById("preferred_gpu_select");
        if (!select) return;

        const currentVal = (currentConfig && currentConfig.general && currentConfig.general.preferred_gpu) || data.preferred_gpu || "auto";
        select.innerHTML = "";

        // Option 1: Auto (Recommended)
        const recGpu = (data.gpus || []).find(g => g.recommended && g.device_id !== "cpu");
        const autoOpt = document.createElement("option");
        autoOpt.value = "auto";
        if (recGpu && recGpu.name) {
            autoOpt.textContent = `⚡ Auto (Best Available: ${recGpu.name})`;
        } else {
            autoOpt.textContent = "⚡ Auto (Selects Best GPU with Highest VRAM)";
        }
        select.appendChild(autoOpt);

        // Individual GPU Options
        (data.gpus || []).forEach(gpu => {
            const opt = document.createElement("option");
            opt.value = gpu.device_id;
            let label = gpu.name || gpu.device_id;
            const details = [];
            if (gpu.recommended && gpu.device_id !== "cpu") details.push("Recommended");
            if (gpu.vram_mb > 0) details.push(`${gpu.vram_mb} MB VRAM`);
            if (gpu.is_cuda) details.push("CUDA");
            else if (gpu.is_directml) details.push("DirectML");
            if (details.length > 0) {
                label += ` [${details.join(" • ")}]`;
            }
            opt.textContent = label;
            select.appendChild(opt);
        });

        setSelectValue(select, currentVal);

        // Update hint
        const hint = document.getElementById("preferred_gpu_hint");
        if (hint && data.active_gpu) {
            const vramStr = data.active_gpu.vram_mb > 0 ? ` (${data.active_gpu.vram_mb} MB VRAM)` : "";
            const accelType = data.active_gpu.is_cuda ? " • CUDA Hardware Accelerated" : (data.active_gpu.is_directml ? " • DirectML" : "");
            hint.innerHTML = `Active AI compute: <strong>${data.active_gpu.name || 'CPU'}</strong>${vramStr}${accelType}. Changes take effect dynamically.`;
        }
    } catch (e) {
        console.error("Failed to load available GPUs:", e);
    }
}

function initGpuSelector() {
    const gpuSelect = document.getElementById("preferred_gpu_select");
    if (!gpuSelect || gpuSelect.dataset.initialized) return;
    gpuSelect.dataset.initialized = "true";

    gpuSelect.addEventListener("change", async (e) => {
        const val = e.target.value;
        const selText = gpuSelect.options[gpuSelect.selectedIndex] ? gpuSelect.options[gpuSelect.selectedIndex].text : val;
        showToast(`🔄 Switching AI compute device to: ${selText}...`, "info", 3500);

        try {
            const resp = await fetch("/api/config", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    general: { preferred_gpu: val }
                })
            });

            if (resp.ok) {
                showToast("✅ AI compute device updated! Reloading speech engine...", "success", 3000);
                if (currentConfig && currentConfig.general) {
                    currentConfig.general.preferred_gpu = val;
                }
                await refreshEngineStatus();
                await loadAvailableGpus();
            } else {
                showToast("Failed to save GPU preference", "error", 3000);
            }
        } catch (err) {
            console.error("Error saving preferred GPU:", err);
            showToast("Network error saving GPU preference", "error", 3000);
        }
    });
}

// Set a <select> value, adding the option dynamically if it's missing so an
// unlisted config value (e.g. a theme's font) can't collapse to "" and get
// written back to config.json as an empty string on the next auto-sync.
function setSelectValue(select, value) {
    if (!select || value === undefined || value === null || value === "") return;
    select.value = String(value);
    if (select.value !== String(value)) {
        const normalized = String(value).replace(/['"]/g, "").toLowerCase().trim();
        let found = false;
        for (const opt of select.options) {
            if (opt.value.replace(/['"]/g, "").toLowerCase().trim() === normalized) {
                select.value = opt.value;
                found = true;
                break;
            }
        }
        if (!found) {
            const opt = document.createElement("option");
            opt.value = String(value);
            opt.textContent = String(value);
            select.appendChild(opt);
            select.value = String(value);
        }
    }
}

// Parse a stored background color ("rgba(r,g,b,a)" or "#rrggbb") into the
// color picker + opacity slider so style tweaks preserve the theme's box.
function populateBackgroundControls(bgColor) {
    const picker = document.getElementById("bg_color_picker");
    const opacitySlider = document.getElementById("bg_opacity_slider");
    const opacityLabel = document.getElementById("val-bg-opacity");
    if (!picker || !opacitySlider || !bgColor) return;

    const toHex = (n) => Math.max(0, Math.min(255, Math.round(n))).toString(16).padStart(2, "0");
    const rgbaMatch = bgColor.match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*([\d.]+))?\s*\)/i);
    if (rgbaMatch) {
        picker.value = `#${toHex(+rgbaMatch[1])}${toHex(+rgbaMatch[2])}${toHex(+rgbaMatch[3])}`;
        const alpha = rgbaMatch[4] !== undefined ? parseFloat(rgbaMatch[4]) : 1.0;
        opacitySlider.value = Math.round(alpha * 100);
    } else if (/^#[0-9a-f]{6}$/i.test(bgColor)) {
        picker.value = bgColor;
        opacitySlider.value = 100;
    } else {
        return;
    }
    if (opacityLabel) opacityLabel.textContent = `${opacitySlider.value}%`;
}

function updateChurchModeLabels(isChurchMode) {
    const cLabel = document.getElementById("church_name_label");
    const cSubtext = document.getElementById("church_name_subtext");
    const cSublabel = document.getElementById("church_name_sublabel");
    const cInput = document.getElementById("church_name");
    const cBtn = document.getElementById("btn-save-church-name");

    if (isChurchMode) {
        if (cLabel) cLabel.innerHTML = '<span>⛪ Church Name / Organization</span>';
        if (cSublabel) cSublabel.textContent = 'Auto-formats your church & ministry names in live captions';
        if (cSubtext) cSubtext.innerHTML = '✨ <strong>Universal Church Ready:</strong> Any church can enter their name here. VoxStream will automatically recognize and capitalize your church name, kids ministry, and campus references, while keeping all built-in scripture citations ("John 3:16") and sacred terms 100% active.';
        if (cInput && !cInput.value.trim()) cInput.placeholder = 'e.g. Waypoint Church, Grace Community Church, First Baptist';
        if (cBtn) cBtn.textContent = 'Save Church Name';
    } else {
        if (cLabel) cLabel.innerHTML = '<span>🏢 Organization Name</span>';
        if (cSublabel) cSublabel.textContent = 'Auto-capitalizes and formats your company, school, or event name';
        if (cSubtext) cSubtext.innerHTML = '🏢 <strong>General Organization Mode:</strong> Church Mode is turned off. Biblical scripture formatting and sacred terms are disabled, tailoring captions for corporate events, schools, keynote conferences, and municipal meetings.';
        if (cInput && !cInput.value.trim()) cInput.placeholder = 'e.g. Acme Corporation, Lincoln High School, Tech Summit';
        if (cBtn) cBtn.textContent = 'Save Organization Name';
    }

    const vBadge = document.getElementById("vocab-active-org-badge");
    const vIcon = document.getElementById("vocab-active-org-icon");
    const vLabel = document.getElementById("vocab-active-org-label");
    if (isChurchMode) {
        if (vIcon) vIcon.textContent = "⛪";
        if (vLabel) vLabel.textContent = "Active Church:";
        if (vBadge) {
            vBadge.style.background = "rgba(245, 158, 11, 0.12)";
            vBadge.style.borderColor = "rgba(245, 158, 11, 0.3)";
            vBadge.style.color = "#FCD34D";
        }
    } else {
        if (vIcon) vIcon.textContent = "🏢";
        if (vLabel) vLabel.textContent = "Active Organization:";
        if (vBadge) {
            vBadge.style.background = "rgba(59, 130, 246, 0.12)";
            vBadge.style.borderColor = "rgba(59, 130, 246, 0.3)";
            vBadge.style.color = "#93C5FD";
        }
    }

    const bBadge = document.getElementById("biasing-church-mode-badge");
    const bDesc = document.getElementById("biasing-church-mode-desc");
    if (bBadge) {
        if (isChurchMode) {
            bBadge.textContent = "✓ Active in Current Profile";
            bBadge.style.background = "rgba(34, 197, 94, 0.15)";
            bBadge.style.color = "#4ADE80";
            bBadge.style.borderColor = "rgba(34, 197, 94, 0.3)";
        } else {
            bBadge.textContent = "✕ Disabled (General Profile)";
            bBadge.style.background = "rgba(100, 116, 139, 0.2)";
            bBadge.style.color = "#94A3B8";
            bBadge.style.borderColor = "rgba(100, 116, 139, 0.3)";
        }
    }
    if (bDesc) {
        bDesc.textContent = isChurchMode
            ? "When Church Mode is enabled, the following terms are passed directly into Gemini Live before transcription. You do not need to manually re-enter these standard church terms below:"
            : "Church Mode is turned off for this profile. Standard church terms and scripture names are NOT being automatically biased. Only the custom words you add below will be passed to Gemini Live.";
    }
}

// Populate Inputs with Config Values
function populateFormFields(cfg) {
    // Style tab
    if (cfg.overlay) {
        const ov = cfg.overlay;
        activeThemeId = ov.theme_id || "modern_clean";
        setSelectValue(document.getElementById("font_family"), ov.font_family);
        const chkOpenDys = document.getElementById("a11y_toggle_opendyslexic");
        if (chkOpenDys) {
            chkOpenDys.checked = !!(ov.font_family && ov.font_family.toLowerCase().includes("opendyslexic"));
        }
        if (ov.font_size) {
            const sizeVal = parseInt(ov.font_size) || 32;
            document.getElementById("font_size_slider").value = sizeVal;
            document.getElementById("val-font-size").textContent = `${sizeVal}px`;
        }
        if (ov.max_width) {
            const wVal = parseInt(ov.max_width) || 90;
            document.getElementById("max_width_slider").value = wVal;
            document.getElementById("val-max-width").textContent = `${wVal}%`;
        }
        if (ov.max_lines) setSelectValue(document.getElementById("max_lines"), ov.max_lines);
        if (ov.text_align) document.getElementById("text_align").value = ov.text_align;
        if (ov.animation_style) setSelectValue(document.getElementById("animation_style"), ov.animation_style);
        if (ov.auto_hide_seconds !== undefined) {
            document.getElementById("auto_hide_slider").value = ov.auto_hide_seconds;
            document.getElementById("val-auto-hide").textContent = `${ov.auto_hide_seconds}s`;
        }
        if (ov.min_display_seconds !== undefined || true) {
            const minDisp = ov.min_display_seconds ?? 2.5;
            const mEl = document.getElementById("min_display_slider");
            if (mEl) mEl.value = minDisp;
            const vEl = document.getElementById("val-min-display");
            if (vEl) vEl.textContent = `${minDisp}s`;
        }
        if (ov.text_color) document.getElementById("text_color").value = ov.text_color;
        if (ov.interim_color) document.getElementById("interim_color").value = ov.interim_color;
        if (ov.highlight_color) document.getElementById("highlight_color").value = ov.highlight_color;
        if (ov.final_only !== undefined) {
            const el = document.getElementById("overlay_final_only");
            if (el) el.checked = !!ov.final_only;
        }
        if (ov.letter_spacing !== undefined) {
            const chkLetterSp = document.getElementById("a11y_toggle_letter_spacing");
            if (chkLetterSp) chkLetterSp.checked = (ov.letter_spacing === "0.05em");
        }
        if (ov.high_contrast_outline !== undefined) {
            const chkStroke = document.getElementById("a11y_toggle_contrast_outline");
            if (chkStroke) chkStroke.checked = !!ov.high_contrast_outline;
        }
        if (ov.reduce_motion !== undefined) {
            const chkMotion = document.getElementById("a11y_toggle_reduce_motion");
            if (chkMotion) chkMotion.checked = !!ov.reduce_motion;
        }
        if (ov.use_italics !== undefined) {
            const chkItal = document.getElementById("overlay_use_italics");
            if (chkItal) chkItal.checked = !!ov.use_italics;
        }
        if (ov.bottom_offset_px !== undefined) {
            const boEl = document.getElementById("bottom_offset_slider");
            if (boEl) boEl.value = ov.bottom_offset_px;
            const boVal = document.getElementById("val-bottom-offset");
            if (boVal) boVal.textContent = `${ov.bottom_offset_px}px`;
        }
        if (ov.backdrop_blur !== undefined) {
            const bbVal = parseInt(ov.backdrop_blur) || 8;
            const bbEl = document.getElementById("backdrop_blur_slider");
            if (bbEl) bbEl.value = bbVal;
            const bbText = document.getElementById("val-backdrop-blur");
            if (bbText) bbText.textContent = `${bbVal}px`;
        }
        if (ov.accent_line) {
            const alEl = document.getElementById("accent_line");
            if (alEl) alEl.value = ov.accent_line;
        }
        if (ov.accent_color) {
            const acEl = document.getElementById("accent_color");
            if (acEl) acEl.value = ov.accent_color;
        }
        populateBackgroundControls(ov.background_box_color);
    }

    // Filter tab
    if (cfg.censor) {
        const c = cfg.censor;
        document.getElementById("censor_enabled").checked = !!c.enabled;
        document.getElementById("censor_mode").value = c.mode || "replacement";
        document.getElementById("filter_standard_profanity").checked = !!c.filter_standard_profanity;
        document.getElementById("filter_church_blasphemy").checked = !!c.filter_church_blasphemy;
        document.getElementById("filter_crude_terms").checked = !!c.filter_crude_terms;
        const fCustom = document.getElementById("filter_custom_blacklist");
        if (fCustom) fCustom.checked = c.filter_custom_blacklist !== false;
    }

    // Translation tab
    if (cfg.translation) {
        document.getElementById("translation_enabled").checked = !!cfg.translation.enabled;
        if (document.getElementById("translation_interpreter_mode")) {
            document.getElementById("translation_interpreter_mode").checked = !!cfg.translation.interpreter_mode;
        }
        if (document.getElementById("translation_provider")) {
            document.getElementById("translation_provider").value = cfg.translation.provider || "google_free";
        }
        const transKeyInput = document.getElementById("translation_gemini_key");
        const transKeyStatus = document.getElementById("translation_key_status");
        if (transKeyInput && document.activeElement !== transKeyInput) {
            transKeyInput.value = cfg.translation.gemini_api_key || "";
        }
        if (transKeyStatus) {
            if (cfg.translation.gemini_api_key && cfg.translation.gemini_api_key.length > 0) {
                const preview = cfg.translation.gemini_api_key_preview ? ` (${cfg.translation.gemini_api_key_preview})` : "";
                transKeyStatus.textContent = `✓ Dedicated Key Configured${preview}`;
                transKeyStatus.style.color = "#22c55e";
                transKeyStatus.style.display = "inline";
                if (transKeyInput) {
                    transKeyInput.placeholder = "AIzaSy... (leave blank to auto-use Gemini Live key)";
                }
            } else if (cfg.gemini_live && cfg.gemini_live.api_key && cfg.gemini_live.api_key.length > 0) {
                const livePreview = cfg.gemini_live.api_key_preview || cfg.translation.gemini_api_key_preview;
                const preview = livePreview ? ` (${livePreview})` : "";
                transKeyStatus.textContent = `✓ Synced with Gemini Live${preview}`;
                transKeyStatus.style.color = "#38bdf8";
                transKeyStatus.style.display = "inline";
                if (transKeyInput) {
                    transKeyInput.placeholder = "Inheriting from Gemini Live (Active)";
                }
            } else {
                transKeyStatus.style.display = "none";
                if (transKeyInput) {
                    transKeyInput.placeholder = "AIzaSy... (leave blank to auto-use Gemini Live key)";
                }
            }
        }
        document.getElementById("translation_target").value = cfg.translation.target_language || "es";
        document.getElementById("translation_mode").value = cfg.translation.display_mode || "dual";

        if (document.getElementById("translation_dual_color")) {
            document.getElementById("translation_dual_color").value = cfg.translation.dual_subtitle_color || "#FFD700";
        }
        if (document.getElementById("translation_dual_scale")) {
            const scale = cfg.translation.dual_subtitle_scale !== undefined ? cfg.translation.dual_subtitle_scale : 0.85;
            document.getElementById("translation_dual_scale").value = scale;
            if (document.getElementById("translation_dual_scale_val")) {
                document.getElementById("translation_dual_scale_val").textContent = `${Math.round(scale * 100)}%`;
            }
        }
        if (document.getElementById("translation_dual_format")) {
            document.getElementById("translation_dual_format").value = cfg.translation.dual_subtitle_format || "clean";
        }
        const dualCard = document.getElementById("dual-subtitle-appearance-card");
        if (dualCard) {
            dualCard.style.display = (cfg.translation.display_mode === "dual") ? "block" : "none";
        }

        const geminiFields = document.getElementById("translation-gemini-fields");
        if (geminiFields) {
            geminiFields.style.display = (cfg.translation.provider === "gemini" || cfg.translation.provider === "gemini_live") ? "block" : "none";
        }
        const nllbFields = document.getElementById("translation-nllb-fields");
        if (nllbFields) {
            nllbFields.style.display = (cfg.translation.provider === "nllb") ? "block" : "none";
            if (cfg.translation.provider === "nllb" && typeof checkNllbStatus === "function") {
                checkNllbStatus();
            }
        }
    }

    // Audio tab
    if (cfg.general) {
        document.getElementById("engine_select").value = cfg.general.engine || "vosk";
        document.getElementById("language_select").value = cfg.general.language || "en-US";
        if (document.getElementById("preferred_gpu_select")) {
            setSelectValue(document.getElementById("preferred_gpu_select"), cfg.general.preferred_gpu || "auto");
        }
        if (cfg.general.auto_capitalization !== undefined) {
            document.getElementById("auto_capitalization").checked = !!cfg.general.auto_capitalization;
        }
        if (cfg.general.auto_punctuation !== undefined) {
            document.getElementById("auto_punctuation").checked = !!cfg.general.auto_punctuation;
        }
        if (cfg.general.church_mode !== undefined) {
            document.getElementById("church_mode").checked = !!cfg.general.church_mode;
        }
        const geminiChurchBadge = document.getElementById("gemini_church_lexicon_badge");
        if (geminiChurchBadge) {
            geminiChurchBadge.style.display = (cfg.general.church_mode !== false) ? "flex" : "none";
        }
        updateChurchModeLabels(cfg.general.church_mode !== false);
        const churchName = cfg.general.church_name || "Waypoint Church";
        const cNameEl = document.getElementById("church_name");
        if (cNameEl && document.activeElement !== cNameEl) {
            cNameEl.value = churchName;
        }
        const brandEl = document.getElementById("brand-church-title");
        if (brandEl) {
            const shortName = churchName.replace(/\s+church$/i, "").trim();
            brandEl.textContent = shortName ? `${shortName} VoxStream` : "VoxStream";
        }
        const vBadgeEl = document.getElementById("vocab-active-church-name");
        if (vBadgeEl) {
            vBadgeEl.textContent = churchName;
        }
        if (cfg.general.fallback_engine && document.getElementById("fallback_engine_select")) {
            document.getElementById("fallback_engine_select").value = cfg.general.fallback_engine;
        }
        if (cfg.general.enable_auto_fallback !== undefined && document.getElementById("enable_auto_fallback")) {
            document.getElementById("enable_auto_fallback").checked = !!cfg.general.enable_auto_fallback;
        }
        toggleEngineFields(cfg.general.engine || "vosk");
    }
    if (cfg.audio) {
        if (cfg.audio.device_settle_seconds !== undefined && document.getElementById("device_settle_seconds")) {
            document.getElementById("device_settle_seconds").value = cfg.audio.device_settle_seconds;
        }
        const ngVal = cfg.audio.noise_gate_db ?? -52.0;
        document.getElementById("noise_gate_slider").value = ngVal;
        document.getElementById("val-noise-gate").textContent = `${ngVal} dB`;

        const vadVal = cfg.audio.vad_threshold ?? 0.35;
        document.getElementById("vad_slider").value = vadVal;
        document.getElementById("val-vad").textContent = vadVal;

        const breakVal = cfg.audio.sentence_break_ms ?? 650;
        const sBreakEl = document.getElementById("sentence_break_slider");
        if (sBreakEl) sBreakEl.value = breakVal;
        const vBreakEl = document.getElementById("val-sentence-break");
        if (vBreakEl) vBreakEl.textContent = `${breakVal} ms`;

        const maxSentenceVal = cfg.audio.max_sentence_duration_seconds ?? 7.0;
        const sMaxEl = document.getElementById("max_sentence_slider");
        if (sMaxEl) sMaxEl.value = maxSentenceVal;
        const vMaxEl = document.getElementById("val-max-sentence");
        if (vMaxEl) vMaxEl.textContent = `${maxSentenceVal}s`;

        const maxWordsVal = cfg.audio.max_sentence_words ?? 24;
        const sWordsEl = document.getElementById("max_words_slider");
        if (sWordsEl) sWordsEl.value = maxWordsVal;
        const vWordsEl = document.getElementById("val-max-words");
        if (vWordsEl) vWordsEl.textContent = `${maxWordsVal} words`;

        if (cfg.audio.suppress_music !== undefined) {
            const smEl = document.getElementById("suppress_music");
            if (smEl) smEl.checked = !!cfg.audio.suppress_music;
        }
        if (cfg.audio.suppress_music_strict !== undefined) {
            const smsEl = document.getElementById("suppress_music_strict");
            if (smsEl) smsEl.value = cfg.audio.suppress_music_strict ? "true" : "false";
        }
        if (cfg.audio.enable_agc !== undefined) {
            const agcEl = document.getElementById("enable_agc");
            if (agcEl) agcEl.checked = !!cfg.audio.enable_agc;
        }
    }
    if (cfg.google_stt) {
        document.getElementById("google_creds_path").value = cfg.google_stt.credentials_path || "";
    }
    if (cfg.gemini_live) {
        const geminiInput = document.getElementById("gemini_api_key");
        const geminiStatus = document.getElementById("gemini_key_status");
        if (geminiInput && document.activeElement !== geminiInput) {
            geminiInput.value = cfg.gemini_live.api_key || "";
        }
        if (geminiStatus) {
            if (cfg.gemini_live.api_key && cfg.gemini_live.api_key.length > 0) {
                const preview = cfg.gemini_live.api_key_preview ? ` (${cfg.gemini_live.api_key_preview})` : "";
                geminiStatus.textContent = `✓ Key Configured${preview}`;
                geminiStatus.style.display = "inline";
            } else {
                geminiStatus.style.display = "none";
            }
        }
        if (cfg.gemini_live.model) document.getElementById("gemini_model").value = cfg.gemini_live.model;
        if (cfg.gemini_live.fallback_model && document.getElementById("gemini_fallback_model")) {
            document.getElementById("gemini_fallback_model").value = cfg.gemini_live.fallback_model;
        }
        if (cfg.gemini_live.custom_vocabulary) {
            document.getElementById("gemini_custom_vocab").value = cfg.gemini_live.custom_vocabulary.join(", ");
            const biasingTextarea = document.getElementById("vocab-biasing-word-list");
            const biasingCount = document.getElementById("vocab-biasing-count");
            if (biasingTextarea && document.activeElement !== biasingTextarea) {
                biasingTextarea.value = cfg.gemini_live.custom_vocabulary.join("\n");
                if (biasingCount) {
                    biasingCount.textContent = `${cfg.gemini_live.custom_vocabulary.length} terms configured for speech biasing`;
                }
            }
        }
        if (document.getElementById("gemini_mode")) {
            document.getElementById("gemini_mode").value = cfg.gemini_live.mode || (cfg.gemini_live.smart_transcription !== false ? "SMART" : "VERBATIM");
        }
        if (document.getElementById("gemini_languages")) {
            document.getElementById("gemini_languages").value = (cfg.gemini_live.language_codes || []).join(", ");
        }
        if (document.getElementById("gemini_hybrid_vad")) {
            document.getElementById("gemini_hybrid_vad").checked = cfg.gemini_live.enable_hybrid_vad !== false;
        }
        if (document.getElementById("gemini_smart_transcription")) {
            document.getElementById("gemini_smart_transcription").checked = cfg.gemini_live.smart_transcription !== false;
        }
    }
    if (cfg.bandwidth) {
        const bwInput = document.getElementById("bandwidth_api_key");
        const bwStatus = document.getElementById("bandwidth_key_status");
        if (bwInput && document.activeElement !== bwInput) {
            bwInput.value = cfg.bandwidth.api_key || "";
        }
        if (bwStatus) {
            if (cfg.bandwidth.api_key && cfg.bandwidth.api_key.length > 0) {
                const preview = cfg.bandwidth.api_key_preview ? ` (${cfg.bandwidth.api_key_preview})` : "";
                bwStatus.textContent = `✓ Key Configured${preview}`;
                bwStatus.style.display = "inline";
            } else {
                bwStatus.style.display = "none";
            }
        }
    }
    if (cfg.local_whisper) {
        document.getElementById("whisper_model").value = cfg.local_whisper.model_size || "base.en";
        document.getElementById("whisper_device").value = cfg.local_whisper.device || "cuda";
        if (cfg.local_whisper.compute_type) document.getElementById("whisper_compute").value = cfg.local_whisper.compute_type;
        if (cfg.local_whisper.beam_size) document.getElementById("whisper_beam").value = cfg.local_whisper.beam_size;
        updateWhisperStats();
    }
    if (cfg.vosk) {
        document.getElementById("vosk_model").value = cfg.vosk.model_name || "small";
        document.getElementById("vosk_model_path").value = cfg.vosk.model_path || "";
    }
    if (cfg.moonshine) {
        document.getElementById("moonshine_model").value = cfg.moonshine.model_name || "moonshine/tiny";
    }
    if (cfg.sherpa) {
        const sm = document.getElementById("sherpa_model");
        if (sm && cfg.sherpa.model_name) sm.value = cfg.sherpa.model_name;
        const sd = document.getElementById("sherpa_device");
        if (sd && cfg.sherpa.device) sd.value = cfg.sherpa.device;
        const sp = document.getElementById("sherpa_model_path");
        if (sp) sp.value = cfg.sherpa.model_path || "";
        const st = document.getElementById("sherpa_threads");
        if (st && cfg.sherpa.num_threads) st.value = cfg.sherpa.num_threads;
    }
    if (cfg.parakeet) {
        const pm = document.getElementById("parakeet_model");
        if (pm && cfg.parakeet.model_name) pm.value = cfg.parakeet.model_name;
        const pd = document.getElementById("parakeet_device");
        if (pd && cfg.parakeet.device) pd.value = cfg.parakeet.device;
        const pt = document.getElementById("parakeet_threads");
        if (pt && cfg.parakeet.num_threads) pt.value = cfg.parakeet.num_threads;
        const pp = document.getElementById("parakeet_model_path");
        if (pp) pp.value = cfg.parakeet.model_path || "";
    }
    if (cfg.sensevoice) {
        const svm = document.getElementById("sensevoice_model");
        if (svm && cfg.sensevoice.model_name) svm.value = cfg.sensevoice.model_name;
        const svd = document.getElementById("sensevoice_device");
        if (svd && cfg.sensevoice.device) svd.value = cfg.sensevoice.device;
        const svt = document.getElementById("sensevoice_threads");
        if (svt && cfg.sensevoice.num_threads) svt.value = cfg.sensevoice.num_threads;
        const svl = document.getElementById("sensevoice_language");
        if (svl && cfg.sensevoice.language) svl.value = cfg.sensevoice.language;
        const sve = document.getElementById("sensevoice_detect_events");
        if (sve && cfg.sensevoice.detect_events !== undefined) sve.checked = !!cfg.sensevoice.detect_events;
    }

    // Projector & OBS Display Automation tab
    if (cfg.obs) {
        const obsHostEl = document.getElementById("obs_host");
        if (obsHostEl && cfg.obs.host) obsHostEl.value = cfg.obs.host;
        const obsPortEl = document.getElementById("obs_port");
        if (obsPortEl && cfg.obs.port) obsPortEl.value = cfg.obs.port;
        const obsPwEl = document.getElementById("obs_password");
        if (obsPwEl && cfg.obs.password) obsPwEl.value = cfg.obs.password;

        document.getElementById("obs_auto_projector").checked = !!cfg.obs.auto_open_projector;
        const ceaEl = document.getElementById("obs_send_cea608_captions");
        if (ceaEl && cfg.obs.send_cea608_captions !== undefined) {
            ceaEl.checked = !!cfg.obs.send_cea608_captions;
        }
        if (cfg.obs.projector_type) {
            document.getElementById("obs_projector_type").value = cfg.obs.projector_type;
            const qpt = document.getElementById("quick_projector_type");
            if (qpt) qpt.value = cfg.obs.projector_type;
        }
        if (cfg.obs.projector_monitor_index !== undefined) {
            document.getElementById("obs_projector_monitor").value = cfg.obs.projector_monitor_index;
            document.getElementById("quick_projector_monitor").value = cfg.obs.projector_monitor_index;
        }
        if (cfg.obs.projector_source_name) {
            document.getElementById("obs_projector_source_name").value = cfg.obs.projector_source_name;
            const qps = document.getElementById("quick_projector_source_name");
            if (qps) qps.value = cfg.obs.projector_source_name;
        }
        if (cfg.obs.scene_auto_mute_enabled !== undefined) {
            const samEl = document.getElementById("obs_scene_auto_mute_enabled");
            if (samEl) samEl.checked = !!cfg.obs.scene_auto_mute_enabled;
        }
        if (cfg.obs.scene_muted_names !== undefined) {
            const smnEl = document.getElementById("obs_scene_muted_names");
            if (smnEl) smnEl.value = (cfg.obs.scene_muted_names || []).join(", ");
        }
        if (cfg.obs.scene_active_names !== undefined) {
            const sanEl = document.getElementById("obs_scene_active_names");
            if (sanEl) sanEl.value = (cfg.obs.scene_active_names || []).join(", ");
        }

        // 24/7 Watchdog Keeper
        if (cfg.obs.projector_persistent_lock !== undefined) {
            const plEl = document.getElementById("obs_projector_persistent_lock");
            if (plEl) plEl.checked = !!cfg.obs.projector_persistent_lock;
        }
        if (cfg.obs.projector_lock_schedule_enabled !== undefined) {
            const modeEl = document.getElementById("obs_projector_lock_mode");
            if (modeEl) modeEl.value = cfg.obs.projector_lock_schedule_enabled ? "schedule" : "24_7";
            const schedCont = document.getElementById("obs-projector-schedule-container");
            if (schedCont) schedCont.style.display = cfg.obs.projector_lock_schedule_enabled ? "block" : "none";
        }
        if (cfg.obs.projector_lock_check_interval_seconds !== undefined) {
            const intEl = document.getElementById("obs_projector_lock_interval");
            if (intEl) intEl.value = String(cfg.obs.projector_lock_check_interval_seconds);
        }
        if (cfg.obs.projector_lock_schedule_days) {
            const cbs = document.querySelectorAll(".obs-projector-day-cb");
            cbs.forEach(cb => {
                cb.checked = (cfg.obs.projector_lock_schedule_days || []).includes(cb.value);
            });
        }
        if (cfg.obs.projector_lock_schedule_start) {
            const stEl = document.getElementById("obs_projector_schedule_start");
            if (stEl) stEl.value = cfg.obs.projector_lock_schedule_start;
        }
        if (cfg.obs.projector_lock_schedule_end) {
            const etEl = document.getElementById("obs_projector_schedule_end");
            if (etEl) etEl.value = cfg.obs.projector_lock_schedule_end;
        }

        toggleProjectorSourceField();
    }

    // Audience Display tab
    if (cfg.display) {
        const d = cfg.display;
        if (d.theme) setSelectValue(document.getElementById("display_theme"), d.theme);
        if (d.custom_title) {
            const el = document.getElementById("display_custom_title");
            if (el && document.activeElement !== el) el.value = d.custom_title;
        }
        if (d.font_family) setSelectValue(document.getElementById("display_font_family"), d.font_family);
        if (d.font_size) {
            const fs = parseInt(d.font_size, 10) || 48;
            const el = document.getElementById("display_font_size");
            if (el) el.value = fs;
            const valEl = document.getElementById("val-display-font-size");
            if (valEl) valEl.textContent = `${fs}px`;
        }
        if (d.line_height) {
            const lh = parseFloat(d.line_height) || 1.45;
            const el = document.getElementById("display_line_height");
            if (el) el.value = lh;
            const valEl = document.getElementById("val-display-line-height");
            if (valEl) valEl.textContent = lh.toFixed(2);
        }
        if (d.text_align) setSelectValue(document.getElementById("display_text_align"), d.text_align);
        if (d.vertical_align) setSelectValue(document.getElementById("display_vertical_align"), d.vertical_align);
        if (d.max_lines !== undefined) setSelectValue(document.getElementById("display_max_lines"), d.max_lines);
        if (d.show_interim !== undefined) {
            const el = document.getElementById("display_show_interim");
            if (el) el.checked = !!d.show_interim;
        }
        if (d.show_scripture !== undefined) {
            const el = document.getElementById("display_show_scripture");
            if (el) el.checked = !!d.show_scripture;
        }
        if (d.dyslexia_mode !== undefined) {
            const el = document.getElementById("display_dyslexia_mode");
            if (el) el.checked = !!d.dyslexia_mode;
        }
        if (d.welcome_banner_text !== undefined) {
            const el = document.getElementById("display_welcome_banner_text");
            if (el && document.activeElement !== el) el.value = d.welcome_banner_text || "";
        }
        if (d.welcome_banner_url !== undefined) {
            const el = document.getElementById("display_welcome_banner_url");
            if (el && document.activeElement !== el) el.value = d.welcome_banner_url || "";
        }
        if (typeof updateAudienceDisplayPreview === "function") {
            updateAudienceDisplayPreview();
        }
    }

    // Twitch tab
    if (cfg.twitch) {
        document.getElementById("twitch_enabled").checked = !!cfg.twitch.enabled;
        document.getElementById("twitch_channel").value = cfg.twitch.channel || "";
        document.getElementById("twitch_username").value = cfg.twitch.bot_username || "";
        const twitchInput = document.getElementById("twitch_oauth");
        const twitchStatus = document.getElementById("twitch_oauth_status");
        if (twitchInput && document.activeElement !== twitchInput) {
            twitchInput.value = cfg.twitch.oauth_token || "";
        }
        if (twitchStatus) {
            twitchStatus.style.display = (cfg.twitch.oauth_token && cfg.twitch.oauth_token.length > 0) ? "inline" : "none";
        }
    }

    // Bible / Scripture Studio tab
    if (cfg.bible) {
        const b = cfg.bible;
        const bEnabled = document.getElementById("bible_tab_enabled");
        if (bEnabled) bEnabled.checked = b.enabled !== false;

        const bVer = document.getElementById("bible_tab_version_select");
        if (bVer && b.default_version) bVer.value = b.default_version;

        const bMode = document.getElementById("bible_tab_display_mode");
        if (bMode && b.display_mode) bMode.value = b.display_mode;

        const bMaxVerses = document.getElementById("bible_tab_max_verses_per_slide");
        if (bMaxVerses && b.max_verses_per_slide !== undefined) {
            bMaxVerses.value = String(b.max_verses_per_slide);
        }

        const bDur = document.getElementById("bible_tab_duration_slider");
        const bDurVal = document.getElementById("val-bible-tab-duration");
        if (bDur && b.display_duration_seconds !== undefined) {
            bDur.value = b.display_duration_seconds;
            if (bDurVal) bDurVal.textContent = `${b.display_duration_seconds}s`;
        }

        const bFontFam = document.getElementById("bible_tab_font_family");
        if (bFontFam && b.font_family) setSelectValue(bFontFam, b.font_family);

        const bFontSz = document.getElementById("bible_tab_font_size");
        const bFontSzVal = document.getElementById("val-bible-tab-font-size");
        if (bFontSz && b.font_size) {
            bFontSz.value = b.font_size;
            if (bFontSzVal) bFontSzVal.textContent = `${b.font_size}px`;
        }

        const bTheme = document.getElementById("bible_tab_card_theme");
        if (bTheme && b.card_theme) bTheme.value = b.card_theme;

        const bVert = document.getElementById("bible_tab_vertical_align");
        if (bVert && b.vertical_align) bVert.value = b.vertical_align;

        const bItal = document.getElementById("bible_tab_use_italics");
        if (bItal) bItal.checked = !!b.use_italics;

        const bSpacing = document.getElementById("bible_tab_letter_spacing");
        if (bSpacing) bSpacing.checked = (b.letter_spacing === "0.05em");

        const bContrast = document.getElementById("bible_tab_high_contrast");
        if (bContrast) bContrast.checked = !!b.high_contrast_outline;

        const bStream = document.getElementById("bible_tab_show_on_stream_overlay");
        if (bStream) bStream.checked = !!b.show_on_stream_overlay;

        const bStage = document.getElementById("bible_tab_show_on_stage_display");
        if (bStage) {
            const isStageEnabled = (b.show_on_stage_display !== undefined) ? !!b.show_on_stage_display : (cfg.display ? !!cfg.display.show_scripture : true);
            bStage.checked = isStageEnabled;
        }

        if (typeof updateBibleTabPreviewStyling === "function") {
            updateBibleTabPreviewStyling();
        }
    }

    // Presentation Sync tab
    if (cfg.propresenter) {
        const pp = cfg.propresenter;
        const ppEnabled = document.getElementById("propresenter_enabled");
        if (ppEnabled) ppEnabled.checked = !!pp.enabled;
        const ppProvider = document.getElementById("propresenter_provider");
        if (ppProvider) ppProvider.value = pp.provider || "propresenter";
        const ppHost = document.getElementById("propresenter_host");
        if (ppHost) ppHost.value = pp.host || "127.0.0.1";
        const ppPort = document.getElementById("propresenter_port");
        if (ppPort) ppPort.value = pp.port ?? 1025;
        const ppPassword = document.getElementById("propresenter_password");
        if (ppPassword && document.activeElement !== ppPassword) ppPassword.value = pp.password || "";
        const pcHost = document.getElementById("proclaim_host");
        if (pcHost) pcHost.value = pp.proclaim_host || "auto";
        const pcPort = document.getElementById("proclaim_port");
        if (pcPort) pcPort.value = pp.proclaim_port ?? 52195;
        const pcPassword = document.getElementById("proclaim_password");
        if (pcPassword && document.activeElement !== pcPassword) pcPassword.value = pp.proclaim_password || "proclaim";
        const ppAutoMute = document.getElementById("propresenter_auto_mute");
        if (ppAutoMute) ppAutoMute.checked = pp.auto_mute_on_lyrics !== false;
        const ppKeywords = document.getElementById("propresenter_keywords");
        if (ppKeywords && document.activeElement !== ppKeywords) {
            ppKeywords.value = (pp.lyrics_keywords || []).join(", ");
        }
        const ppExempt = document.getElementById("propresenter_exempt_keywords");
        if (ppExempt && document.activeElement !== ppExempt) {
            ppExempt.value = (pp.exempt_keywords || []).join(", ");
        }
        if (typeof togglePresentationProviderGroups === "function") {
            togglePresentationProviderGroups();
        }
    }
}

// Live Preview Style Updates
let autoSaveStyleTimer = null;

function buildOverlayStylePayload() {
    const bgPicker = document.getElementById("bg_color_picker").value;
    const opacity = document.getElementById("bg_opacity_slider").value / 100.0;
    const r = parseInt(bgPicker.slice(1, 3), 16);
    const g = parseInt(bgPicker.slice(3, 5), 16);
    const b = parseInt(bgPicker.slice(5, 7), 16);

    const overlay = {
        font_size: `${document.getElementById("font_size_slider").value}px`,
        max_width: `${document.getElementById("max_width_slider").value}%`,
        max_lines: parseInt(document.getElementById("max_lines").value, 10) || 2,
        text_align: document.getElementById("text_align").value,
        vertical_align: document.getElementById("vertical_align") ? document.getElementById("vertical_align").value : "bottom",
        animation_style: document.getElementById("animation_style").value,
        auto_hide_seconds: parseFloat(document.getElementById("auto_hide_slider").value) || 0,
        min_display_seconds: parseFloat(document.getElementById("min_display_slider") ? document.getElementById("min_display_slider").value : 2.0) || 0,
        text_color: document.getElementById("text_color").value,
        interim_color: document.getElementById("interim_color").value,
        highlight_color: document.getElementById("highlight_color").value,
        background_box_color: `rgba(${r}, ${g}, ${b}, ${opacity})`,
        letter_spacing: (document.getElementById("a11y_toggle_letter_spacing") && document.getElementById("a11y_toggle_letter_spacing").checked) ? "0.05em" : "normal",
        high_contrast_outline: document.getElementById("a11y_toggle_contrast_outline") ? document.getElementById("a11y_toggle_contrast_outline").checked : false,
        reduce_motion: document.getElementById("a11y_toggle_reduce_motion") ? document.getElementById("a11y_toggle_reduce_motion").checked : false,
        use_italics: document.getElementById("overlay_use_italics") ? document.getElementById("overlay_use_italics").checked : false,
        final_only: document.getElementById("overlay_final_only") ? document.getElementById("overlay_final_only").checked : false,
        bottom_offset_px: parseInt(document.getElementById("bottom_offset_slider") ? document.getElementById("bottom_offset_slider").value : "40", 10) || 40,
        backdrop_blur: `${parseInt(document.getElementById("backdrop_blur_slider") ? document.getElementById("backdrop_blur_slider").value : "8", 10) || 8}px`,
        accent_line: document.getElementById("accent_line") ? document.getElementById("accent_line").value : "none",
        accent_color: document.getElementById("accent_color") ? document.getElementById("accent_color").value : "#38BDF8",
    };
    // Never persist an empty font family (e.g. a select in a transient state)
    const fontFamily = document.getElementById("font_family").value;
    if (fontFamily) overlay.font_family = fontFamily;
    return { overlay };
}

function autoSyncStyleChanges() {
    updatePreviewStyles();
    if (autoSaveStyleTimer) clearTimeout(autoSaveStyleTimer);
    // 800ms debounce: every sync writes config.json to disk and broadcasts to
    // all connected clients, so slider drags shouldn't fire dozens of them.
    autoSaveStyleTimer = setTimeout(async () => {
        try {
            await fetch("/api/config", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(buildOverlayStylePayload()),
            });
        } catch (e) {
            console.warn("Auto-sync visual settings failed:", e);
        }
    }, 800);
}

function updatePreviewStyles() {
    const font = document.getElementById("font_family").value;
    const fontSize = `${document.getElementById("font_size_slider").value}px`;
    const maxWidth = `${document.getElementById("max_width_slider").value}%`;
    const textAlign = document.getElementById("text_align").value;
    const textColor = document.getElementById("text_color").value;
    const interimColor = document.getElementById("interim_color").value;
    const bgPicker = document.getElementById("bg_color_picker").value;
    const opacity = document.getElementById("bg_opacity_slider").value / 100.0;
    const maxLines = parseInt(document.getElementById("max_lines")?.value) || 2;

    const r = parseInt(bgPicker.slice(1, 3), 16);
    const g = parseInt(bgPicker.slice(3, 5), 16);
    const b = parseInt(bgPicker.slice(5, 7), 16);
    const bgColorRgba = `rgba(${r}, ${g}, ${b}, ${opacity})`;

    const chkLetterSp = document.getElementById("a11y_toggle_letter_spacing");
    const chkStroke = document.getElementById("a11y_toggle_contrast_outline");
    const chkItal = document.getElementById("overlay_use_italics");

    const letterSpacing = (chkLetterSp && chkLetterSp.checked) ? "0.05em" : "normal";
    const fontStyle = (chkItal && chkItal.checked) ? "italic" : "normal";
    const textStroke = (chkStroke && chkStroke.checked) ? "3.5px #000000" : "1.5px #000000";

    previewBox.style.fontFamily = font;
    previewBox.style.maxWidth = maxWidth;
    previewBox.style.textAlign = textAlign;
    previewBox.style.background = bgColorRgba;
    previewBox.style.letterSpacing = letterSpacing;
    previewBox.style.fontStyle = fontStyle;

    const accentLine = document.getElementById("accent_line") ? document.getElementById("accent_line").value : "none";
    const accentColor = document.getElementById("accent_color") ? document.getElementById("accent_color").value : "#38BDF8";
    const blurVal = parseInt(document.getElementById("backdrop_blur_slider") ? document.getElementById("backdrop_blur_slider").value : "8", 10) || 8;

    previewBox.style.backdropFilter = `blur(${blurVal}px)`;
    previewBox.style.borderTop = (accentLine === "top_divider") ? `3.5px solid ${accentColor}` : "1px solid rgba(255, 255, 255, 0.1)";
    previewBox.style.borderBottom = (accentLine === "bottom_divider") ? `3.5px solid ${accentColor}` : "1px solid rgba(255, 255, 255, 0.1)";
    previewBox.style.borderLeft = (accentLine === "left_marker") ? `6px solid ${accentColor}` : "1px solid rgba(255, 255, 255, 0.1)";

    previewFinal.style.fontSize = fontSize;
    previewFinal.style.color = textColor;
    previewFinal.style.letterSpacing = letterSpacing;
    previewFinal.style.fontStyle = fontStyle;
    previewFinal.style.webkitTextStroke = textStroke;

    previewInterim.style.fontSize = fontSize;
    previewInterim.style.color = interimColor;
    previewInterim.style.letterSpacing = letterSpacing;
    previewInterim.style.fontStyle = fontStyle;
    previewInterim.style.webkitTextStroke = textStroke;

    // Show realistic lines in the preview according to max_lines
    if (maxLines === 1) {
        previewFinal.innerHTML = "";
        previewInterim.textContent = "Live speech displays here in a clean 1-line ticker.";
    } else if (maxLines === 2) {
        previewFinal.innerHTML = "<div>Welcome to the stream! Today we are exploring live captions.</div>";
        previewInterim.textContent = "Here is the second live interim sentence...";
    } else {
        const demoSentences = [
            "Welcome to the live stream broadcast.",
            "Captions are streaming in real-time with ultra-low latency.",
            "All previous speech history remains visible on screen.",
            "Multi-line paragraph view is active.",
            "Continuous rolling speech displays seamlessly without cutting off."
        ];
        const linesToShow = demoSentences.slice(0, Math.min(maxLines - 1, demoSentences.length));
        previewFinal.innerHTML = linesToShow.map(s => `<div style="margin-bottom: 4px;">${s}</div>`).join("");
        previewInterim.textContent = "Speaking next sentence here in real-time...";
    }
}

// Attach Input Listeners with Auto-Sync
const fontFamSelect = document.getElementById("font_family");
if (fontFamSelect) {
    fontFamSelect.addEventListener("change", () => {
        const chk = document.getElementById("a11y_toggle_opendyslexic");
        if (chk) {
            chk.checked = !!(fontFamSelect.value && fontFamSelect.value.toLowerCase().includes("opendyslexic"));
        }
        autoSyncStyleChanges();
    });
}
document.getElementById("max_lines").addEventListener("change", autoSyncStyleChanges);
document.getElementById("text_align").addEventListener("change", autoSyncStyleChanges);
document.getElementById("animation_style").addEventListener("change", autoSyncStyleChanges);
document.getElementById("text_color").addEventListener("input", autoSyncStyleChanges);
document.getElementById("interim_color").addEventListener("input", autoSyncStyleChanges);
document.getElementById("highlight_color").addEventListener("input", autoSyncStyleChanges);
document.getElementById("bg_color_picker").addEventListener("input", autoSyncStyleChanges);

document.getElementById("font_size_slider").addEventListener("input", (e) => {
    document.getElementById("val-font-size").textContent = `${e.target.value}px`;
    autoSyncStyleChanges();
});
document.getElementById("max_width_slider").addEventListener("input", (e) => {
    document.getElementById("val-max-width").textContent = `${e.target.value}%`;
    autoSyncStyleChanges();
});
document.getElementById("bg_opacity_slider").addEventListener("input", (e) => {
    document.getElementById("val-bg-opacity").textContent = `${e.target.value}%`;
    autoSyncStyleChanges();
});
document.getElementById("auto_hide_slider").addEventListener("input", (e) => {
    document.getElementById("val-auto-hide").textContent = `${e.target.value}s`;
    autoSyncStyleChanges();
});
const minDispSlider = document.getElementById("min_display_slider");
if (minDispSlider) {
    minDispSlider.addEventListener("input", (e) => {
        const v = document.getElementById("val-min-display");
        if (v) v.textContent = `${e.target.value}s`;
        autoSyncStyleChanges();
    });
}
const bOffsetSlider = document.getElementById("bottom_offset_slider");
if (bOffsetSlider) {
    bOffsetSlider.addEventListener("input", (e) => {
        const v = document.getElementById("val-bottom-offset");
        if (v) v.textContent = `${e.target.value}px`;
        autoSyncStyleChanges();
    });
}
const bBlurSlider = document.getElementById("backdrop_blur_slider");
if (bBlurSlider) {
    bBlurSlider.addEventListener("input", (e) => {
        const v = document.getElementById("val-backdrop-blur");
        if (v) v.textContent = `${e.target.value}px`;
        autoSyncStyleChanges();
    });
}
const accentLineSelect = document.getElementById("accent_line");
if (accentLineSelect) {
    accentLineSelect.addEventListener("change", () => autoSyncStyleChanges());
}
const accentColorInput = document.getElementById("accent_color");
if (accentColorInput) {
    accentColorInput.addEventListener("input", () => autoSyncStyleChanges());
}
document.getElementById("noise_gate_slider").addEventListener("input", (e) => {
    document.getElementById("val-noise-gate").textContent = `${e.target.value} dB`;
});
document.getElementById("vad_slider").addEventListener("input", (e) => {
    document.getElementById("val-vad").textContent = e.target.value;
});
const sBreakInput = document.getElementById("sentence_break_slider");
if (sBreakInput) {
    sBreakInput.addEventListener("input", (e) => {
        const v = document.getElementById("val-sentence-break");
        if (v) v.textContent = `${e.target.value} ms`;
    });
}
const sMaxInput = document.getElementById("max_sentence_slider");
if (sMaxInput) {
    sMaxInput.addEventListener("input", (e) => {
        const v = document.getElementById("val-max-sentence");
        if (v) v.textContent = `${e.target.value}s`;
    });
}
const sWordsInput = document.getElementById("max_words_slider");
if (sWordsInput) {
    sWordsInput.addEventListener("input", (e) => {
        const v = document.getElementById("val-max-words");
        if (v) v.textContent = `${e.target.value} words`;
    });
}

function toggleEngineFields(engine) {
    document.getElementById("google-stt-fields").style.display = engine === "google_stt" ? "block" : "none";
    document.getElementById("gemini-live-fields").style.display = engine === "gemini_live" ? "block" : "none";
    document.getElementById("whisper-fields").style.display = engine === "local_whisper" ? "block" : "none";
    document.getElementById("vosk-fields").style.display = (engine === "vosk" || engine === "local_vosk") ? "block" : "none";
    document.getElementById("moonshine-fields").style.display = (engine === "moonshine" || engine === "local_moonshine") ? "block" : "none";
    const bwFields = document.getElementById("bandwidth-fields");
    if (bwFields) bwFields.style.display = engine === "bandwidth" ? "block" : "none";
    const sherpaFields = document.getElementById("sherpa-fields");
    if (sherpaFields) sherpaFields.style.display = (engine === "sherpa" || engine === "sherpa_onnx" || engine === "zipformer") ? "block" : "none";
    const parakeetFields = document.getElementById("parakeet-fields");
    if (parakeetFields) parakeetFields.style.display = (engine === "parakeet" || engine === "nemo" || engine === "nemo_parakeet" || engine === "fastconformer") ? "block" : "none";
    const sensevoiceFields = document.getElementById("sensevoice-fields");
    if (sensevoiceFields) sensevoiceFields.style.display = (engine === "sensevoice" || engine === "funasr") ? "block" : "none";

    const langNote = document.getElementById("language-note");
    if (langNote) {
        if (engine === "parakeet" || engine === "nemo" || engine === "nemo_parakeet" || engine === "fastconformer" || engine === "moonshine" || engine === "local_moonshine" || engine === "vosk" || engine === "local_vosk") {
            langNote.textContent = "ℹ️ Note: This model is English-only. For multilingual transcription, choose Faster-Whisper, SenseVoice, or Google Web.";
        } else {
            langNote.textContent = "";
        }
    }
}

document.getElementById("engine_select").addEventListener("change", (e) => {
    toggleEngineFields(e.target.value);
});

// Faster-Whisper Hardware Preset Handlers
function updateWhisperStats() {
    const modelEl = document.getElementById("whisper_model");
    const deviceEl = document.getElementById("whisper_device");
    const computeEl = document.getElementById("whisper_compute");
    if (!modelEl || !deviceEl) return;
    const model = modelEl.value;
    const device = deviceEl.value;
    const compute = computeEl ? computeEl.value : "float16";

    let vram = "~1.8 GB";
    let latency = "~120ms";
    let headroom = "~4.2 GB Free (on 6GB GTX 1660)";

    if (model.includes("tiny")) {
        vram = "~500 MB";
        latency = "~40ms";
        headroom = "~5.5 GB Free";
    } else if (model === "base.en" || model === "base") {
        vram = "~900 MB";
        latency = "~70ms";
        headroom = "~5.1 GB Free";
    } else if (model.includes("distil-small")) {
        vram = "~1.2 GB";
        latency = "~90ms";
        headroom = "~4.8 GB Free";
    } else if (model.includes("small")) {
        vram = "~1.8 GB";
        latency = "~120ms";
        headroom = "~4.2 GB Free";
    } else if (model.includes("distil-medium")) {
        vram = "~2.2 GB";
        latency = "~160ms";
        headroom = "~3.8 GB Free";
    } else if (model.includes("medium")) {
        vram = "~3.8 GB";
        latency = "~280ms";
        headroom = "~2.2 GB Free";
    } else if (model.includes("distil-large") || model.includes("turbo")) {
        vram = "~1.5 GB";
        latency = "~110ms";
        headroom = "~4.5 GB Free";
    } else if (model.includes("large")) {
        vram = "~4.5 GB";
        latency = "~380ms";
        headroom = "~1.5 GB Free";
    }

    if (device === "cpu") {
        vram = "0 MB (CPU RAM: " + vram + ")";
        latency = "+50-150ms slower on CPU";
        headroom = "100% GPU free for Gaming/OBS";
    }

    const vramEl = document.getElementById("val-est-vram");
    const latEl = document.getElementById("val-est-latency");
    const headEl = document.getElementById("val-est-headroom");
    if (vramEl) vramEl.textContent = vram;
    if (latEl) latEl.textContent = latency;
    if (headEl) headEl.textContent = headroom;
}

document.getElementById("whisper_model").addEventListener("change", () => {
    updateWhisperStats();
    if (cachedBenchmarkData) {
        renderBenchmarkRankings(cachedBenchmarkData);
    }
});
document.getElementById("whisper_device").addEventListener("change", updateWhisperStats);
document.getElementById("whisper_compute").addEventListener("change", updateWhisperStats);

// 1-Click Preset Buttons
document.getElementById("preset-gtx1660").addEventListener("click", () => {
    document.getElementById("whisper_model").value = "small.en";
    document.getElementById("whisper_device").value = "cuda";
    document.getElementById("whisper_compute").value = "float16";
    document.getElementById("whisper_beam").value = "1";
    updateWhisperStats();
});

document.getElementById("preset-ultrafast").addEventListener("click", () => {
    document.getElementById("whisper_model").value = "base.en";
    document.getElementById("whisper_device").value = "cuda";
    document.getElementById("whisper_compute").value = "float16";
    document.getElementById("whisper_beam").value = "1";
    updateWhisperStats();
});

document.getElementById("preset-maxacc").addEventListener("click", () => {
    document.getElementById("whisper_model").value = "distil-medium.en";
    document.getElementById("whisper_device").value = "cuda";
    document.getElementById("whisper_compute").value = "float16";
    document.getElementById("whisper_beam").value = "2";
    updateWhisperStats();
});

document.getElementById("preset-cpu").addEventListener("click", () => {
    document.getElementById("whisper_model").value = "base.en";
    document.getElementById("whisper_device").value = "cpu";
    document.getElementById("whisper_compute").value = "int8";
    document.getElementById("whisper_beam").value = "1";
    updateWhisperStats();
});

// Preview Text Button
document.getElementById("btn-test-preview").addEventListener("click", () => {
    const txt = document.getElementById("preview-test-input").value.trim();
    if (txt) {
        previewFinal.textContent = txt;
        previewInterim.textContent = "";
    }
});

// Custom Glossary & Vocabulary Management
async function loadVocabularyState() {
    try {
        const res = await fetch("/api/vocabulary");
        if (res.ok) {
            const data = await res.json();
            renderVocabularyTable(data.terms || {});
        }
    } catch (e) {
        console.error("Error loading vocabulary:", e);
    }
}

function renderVocabularyTable(terms) {
    const tbody = document.querySelector("#table-vocabulary tbody");
    if (!tbody) return;
    const keys = Object.keys(terms);

    if (keys.length === 0) {
        tbody.innerHTML = '<tr><td colspan="3" style="text-align:center; color: var(--text-muted);">No custom glossary terms configured yet.</td></tr>';
    } else {
        tbody.innerHTML = keys.map(k => `
            <tr>
                <td><code>${escapeHtml(k)}</code></td>
                <td><strong style="color: #38BDF8;">${escapeHtml(terms[k])}</strong></td>
                <td><button class="btn-icon-del" data-del-vocab="${escapeHtml(k)}" title="Delete">🗑️</button></td>
            </tr>
        `).join("");

        tbody.querySelectorAll("[data-del-vocab]").forEach(btn => {
            btn.addEventListener("click", async () => {
                await fetch("/api/vocabulary/remove", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ original: btn.dataset.delVocab }),
                });
                await loadVocabularyState();
            });
        });
    }
}

const btnAddVocab = document.getElementById("btn-add-vocab");
if (btnAddVocab) {
    btnAddVocab.addEventListener("click", async () => {
        const orig = document.getElementById("new-vocab-orig").value.trim();
        const sub = document.getElementById("new-vocab-sub").value.trim();
        if (orig && sub) {
            await fetch("/api/vocabulary/set", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ original: orig, replacement: sub }),
            });
            document.getElementById("new-vocab-orig").value = "";
            document.getElementById("new-vocab-sub").value = "";
            await loadVocabularyState();
        }
    });
}


// Bulk CSV & File Import / Export Handlers
const vocabFileInput = document.getElementById("vocab-csv-file-input");
const vocabFileName = document.getElementById("vocab-file-name");
const vocabBulkTextarea = document.getElementById("vocab-bulk-textarea");
const btnImportVocabBulk = document.getElementById("btn-import-vocab-bulk");
const vocabBulkReplaceAll = document.getElementById("vocab-bulk-replace-all");
const vocabImportStatus = document.getElementById("vocab-import-status");
const btnCopyVocabCsv = document.getElementById("btn-copy-vocab-csv");
const btnClearVocab = document.getElementById("btn-clear-vocab");

if (vocabFileInput) {
    vocabFileInput.addEventListener("change", (e) => {
        const file = e.target.files[0];
        if (file) {
            vocabFileName.textContent = file.name;
            const reader = new FileReader();
            reader.onload = (evt) => {
                vocabBulkTextarea.value = evt.target.result;
            };
            reader.readAsText(file);
        }
    });
}

if (btnImportVocabBulk) {
    btnImportVocabBulk.addEventListener("click", async () => {
        const csvData = (vocabBulkTextarea ? vocabBulkTextarea.value : "").trim();
        if (!csvData) {
            alert("Please paste CSV/text or choose a file to import.");
            return;
        }

        const replaceAll = vocabBulkReplaceAll ? vocabBulkReplaceAll.checked : false;
        btnImportVocabBulk.disabled = true;
        btnImportVocabBulk.textContent = "Importing...";

        try {
            const res = await fetch("/api/vocabulary/bulk", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ csv_data: csvData, replace_all: replaceAll }),
            });

            if (res.ok) {
                const data = await res.json();
                if (vocabImportStatus) {
                    vocabImportStatus.style.display = "block";
                    vocabImportStatus.style.background = "rgba(16, 185, 129, 0.15)";
                    vocabImportStatus.style.color = "#10B981";
                    vocabImportStatus.textContent = `✅ Successfully imported ${data.imported_count} terms! (Total active: ${data.total_count})`;
                    setTimeout(() => { vocabImportStatus.style.display = "none"; }, 5000);
                }
                if (vocabBulkTextarea) vocabBulkTextarea.value = "";
                if (vocabFileName) vocabFileName.textContent = "No file selected";
                await loadVocabularyState();
            } else {
                const err = await res.json();
                alert(`Import failed: ${err.error || "Unknown error"}`);
            }
        } catch (e) {
            alert(`Import error: ${e}`);
        } finally {
            btnImportVocabBulk.disabled = false;
            btnImportVocabBulk.textContent = "📥 Import Terms";
        }
    });
}

if (btnCopyVocabCsv) {
    btnCopyVocabCsv.addEventListener("click", async () => {
        try {
            const res = await fetch("/api/vocabulary");
            if (res.ok) {
                const data = await res.json();
                const terms = data.terms || {};
                const rows = ["Misheard Phrase,Correct Replacement"];
                for (const [k, v] of Object.entries(terms)) {
                    rows.push(`"${k.replace(/"/g, '""')}","${v.replace(/"/g, '""')}"`);
                }
                await navigator.clipboard.writeText(rows.join("\n"));
                btnCopyVocabCsv.textContent = "✅ Copied CSV!";
                setTimeout(() => { btnCopyVocabCsv.textContent = "📋 Copy CSV"; }, 2000);
            }
        } catch (e) {
            console.error("Error copying glossary:", e);
        }
    });
}

if (btnClearVocab) {
    btnClearVocab.addEventListener("click", async () => {
        if (confirm("Are you sure you want to clear ALL custom glossary terms?")) {
            try {
                await fetch("/api/vocabulary/clear", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" }
                });
                await loadVocabularyState();
            } catch (e) {
                console.error("Error clearing glossary:", e);
            }
        }
    });
}

const btnRunVocabTest = document.getElementById("btn-run-vocab-test");
if (btnRunVocabTest) {
    btnRunVocabTest.addEventListener("click", async () => {
        const text = document.getElementById("vocab-test-text").value;
        const resultBox = document.getElementById("vocab-test-result");
        resultBox.textContent = "Testing...";

        try {
            const res = await fetch("/api/vocabulary/test", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ text }),
            });
            if (res.ok) {
                const data = await res.json();
                const tag = data.was_modified ? "✨ [REPLACED]" : "✓ [UNCHANGED]";
                resultBox.innerHTML = `<strong>${tag}</strong><br/>${escapeHtml(data.modified)}`;
            }
        } catch (e) {
            resultBox.textContent = `Error: ${e}`;
        }
    });
}

// Suggest terms from recent transcript
const btnScanTranscript = document.getElementById("btn-scan-transcript-terms");
const btnCloseSuggested = document.getElementById("btn-close-suggested-terms");
const suggestedBox = document.getElementById("transcript-suggested-terms-box");

if (btnCloseSuggested && suggestedBox) {
    btnCloseSuggested.addEventListener("click", () => {
        suggestedBox.style.display = "none";
    });
}

if (btnScanTranscript) {
    btnScanTranscript.addEventListener("click", async () => {
        const chipsContainer = document.getElementById("transcript-suggested-terms-chips") || document.getElementById("suggested-terms-chips");
        if (suggestedBox) suggestedBox.style.display = "block";
        if (!chipsContainer) return;
        chipsContainer.innerHTML = '<span style="font-size: 11px; color: var(--text-muted);">Scanning recent transcript history...</span>';
        try {
            const res = await fetch("/api/transcript/history");
            if (!res.ok) {
                chipsContainer.innerHTML = '<span style="font-size: 11px; color: #EF4444;">Failed to fetch transcript history.</span>';
                return;
            }
            const data = await res.json();
            const history = data.history || [];
            if (history.length === 0) {
                chipsContainer.innerHTML = '<span style="font-size: 11px; color: var(--text-muted);">No transcript records found. Start speaking first to scan words.</span>';
                return;
            }
            const fullText = history.map(item => item.text || item.caption || "").join(" ");
            const commonWords = new Set(["The", "A", "An", "In", "On", "At", "To", "For", "With", "By", "From", "About", "Against", "Between", "Into", "Through", "During", "Before", "After", "Above", "Below", "And", "Or", "But", "So", "If", "Because", "As", "Until", "While", "Of", "Although", "This", "That", "These", "Those", "My", "Your", "His", "Her", "Its", "Our", "Their", "We", "You", "They", "He", "She", "It", "I", "What", "Which", "Who", "Whom", "When", "Where", "Why", "How", "All", "Each", "Every", "Both", "Few", "More", "Most", "Other", "Some", "Such", "No", "Nor", "Not", "Only", "Own", "Same", "Than", "Too", "Very", "Can", "Will", "Just", "Should", "Now", "Amen", "God", "Lord", "Jesus", "Christ"]);
            const words = fullText.match(/\b[A-Z][a-zA-Z0-9'-]+\b/g) || [];
            const termCounts = {};
            for (const w of words) {
                if (w.length > 2 && !commonWords.has(w)) {
                    termCounts[w] = (termCounts[w] || 0) + 1;
                }
            }
            const sortedTerms = Object.keys(termCounts).sort((a, b) => termCounts[b] - termCounts[a]).slice(0, 15);
            if (sortedTerms.length === 0) {
                chipsContainer.innerHTML = '<span style="font-size: 11px; color: var(--text-muted);">No rare proper nouns found in recent transcript.</span>';
                return;
            }
            chipsContainer.innerHTML = "";
            sortedTerms.forEach(term => {
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "btn btn-sm";
                btn.style.cssText = "font-size: 11px; padding: 3px 9px; background: rgba(56, 189, 248, 0.12); color: #38BDF8; border: 1px solid rgba(56, 189, 248, 0.35); border-radius: 4px; cursor: pointer; display: inline-flex; align-items: center; gap: 4px;";
                btn.innerHTML = `<span>+ <strong>${escapeHtml(term)}</strong></span> <span style="opacity: 0.6; font-size: 9.5px;">(${termCounts[term]}x)</span>`;
                btn.title = `Click to prefill '${term}' into Glossary Correct Replacement`;
                btn.addEventListener("click", () => {
                    const repInput = document.getElementById("new-vocab-sub") || document.getElementById("vocab-replacement");
                    const misInput = document.getElementById("new-vocab-orig") || document.getElementById("vocab-misheard");
                    if (repInput) repInput.value = term;
                    if (misInput) {
                        misInput.value = term.toLowerCase();
                        misInput.focus();
                    }
                    showToast(`💡 Prefilled '${term}' into Glossary builder! Enter misheard pronunciation and save.`, "info", 3500);
                });
                chipsContainer.appendChild(btn);
            });
        } catch (e) {
            chipsContainer.innerHTML = '<span style="font-size: 11px; color: #EF4444;">Error scanning transcript terms.</span>';
        }
    });
}

// Filter CRUD Management
async function loadFilterState() {
    try {
        const res = await fetch("/api/filter/state");
        if (res.ok) {
            const data = await res.json();
            renderFilterTables(data);
        }
    } catch (e) {
        console.error("Error loading filter state:", e);
    }
}

function renderFilterTables(state) {
    // 1. Replacements Table
    const tbody = document.querySelector("#table-replacements tbody");
    const reps = state.custom_replacements || {};
    const repKeys = Object.keys(reps);

    if (repKeys.length === 0) {
        tbody.innerHTML = '<tr><td colspan="3" style="text-align:center; color: var(--text-muted);">No custom substitutions configured.</td></tr>';
    } else {
        tbody.innerHTML = repKeys.map(k => `
            <tr>
                <td><code>${escapeHtml(k)}</code></td>
                <td><strong>${escapeHtml(reps[k])}</strong></td>
                <td><button class="btn-icon-del" data-del-rep="${escapeHtml(k)}" title="Delete">🗑️</button></td>
            </tr>
        `).join("");

        tbody.querySelectorAll("[data-del-rep]").forEach(btn => {
            btn.addEventListener("click", async () => {
                await fetch("/api/filter/replacements/remove", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ original: btn.dataset.delRep }),
                });
                await loadFilterState();
            });
        });
    }

    // 2. Blacklist Tags
    const blackTags = document.getElementById("blacklist-tags");
    const bl = state.custom_blacklist || [];
    blackTags.innerHTML = bl.map(t => `
        <span class="tag-item">
            ${escapeHtml(t)}
            <span class="tag-remove" data-del-bl="${escapeHtml(t)}">&times;</span>
        </span>
    `).join("");
    blackTags.querySelectorAll("[data-del-bl]").forEach(span => {
        span.addEventListener("click", async () => {
            await fetch("/api/filter/blacklist/remove", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ term: span.dataset.delBl }),
            });
            await loadFilterState();
        });
    });

    // 3. Whitelist Tags
    const whiteTags = document.getElementById("whitelist-tags");
    const wl = state.custom_whitelist || [];
    whiteTags.innerHTML = wl.map(t => `
        <span class="tag-item">
            ${escapeHtml(t)}
            <span class="tag-remove" data-del-wl="${escapeHtml(t)}">&times;</span>
        </span>
    `).join("");
    whiteTags.querySelectorAll("[data-del-wl]").forEach(span => {
        span.addEventListener("click", async () => {
            await fetch("/api/filter/whitelist/remove", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ term: span.dataset.delWl }),
            });
            await loadFilterState();
        });
    });
    // 4. Tier 4 Counter
    const fTier4Count = document.getElementById("filter-tier4-count");
    if (fTier4Count) {
        const count = (state.custom_blacklist || []).length;
        fTier4Count.textContent = `${count} custom term${count === 1 ? "" : "s"}`;
    }
}

// Add Replacement Button
document.getElementById("btn-add-replacement").addEventListener("click", async () => {
    const orig = document.getElementById("new-rep-orig").value.trim();
    const sub = document.getElementById("new-rep-sub").value.trim();
    if (orig && sub) {
        await fetch("/api/filter/replacements/set", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ original: orig, replacement: sub }),
        });
        document.getElementById("new-rep-orig").value = "";
        document.getElementById("new-rep-sub").value = "";
        await loadFilterState();
    }
});

// Load Default Replacements into Table
const btnLoadDefaultReps = document.getElementById("btn-load-default-replacements");
if (btnLoadDefaultReps) {
    btnLoadDefaultReps.addEventListener("click", async () => {
        const defaultReps = {
            "fuck": "fudge", "fucking": "flipping", "fucked": "messed up", "fucker": "rascal", "motherfucker": "monster",
            "shit": "shoot", "shitty": "lousy", "bullshit": "nonsense",
            "bitch": "complainer", "bitches": "people", "bitching": "grumbling",
            "ass": "bottom", "asshole": "jerk", "dumbass": "silly person", "jackass": "fool",
            "bastard": "rogue", "cunt": "scoundrel", "dick": "pest", "dickhead": "fool",
            "cock": "rooster", "pussy": "wimp", "whore": "traitor", "slut": "wild one",
            "damn": "darn", "dammit": "drat", "damned": "blasted",
            "goddamn": "gosh darn", "goddammit": "gosh darn it", "god damn": "gosh darn",
            "holy shit": "holy cow", "holy fuck": "my word", "holy hell": "my goodness",
            "hell": "heck", "hellish": "rough"
        };
        if (confirm("Load all 35+ built-in wholesome substitutions into the table so you can customize or override them?")) {
            try {
                await fetch("/api/filter/import", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ replacements: defaultReps, replace_all: false })
                });
                await loadFilterState();
                showToast("Loaded built-in default substitutions into the table!", "success");
            } catch (e) {
                showToast(`Failed to load defaults: ${e.message}`, "error");
            }
        }
    });
}

// Add Blacklist Word
document.getElementById("btn-add-blacklist").addEventListener("click", async () => {
    const term = document.getElementById("new-blacklist-term").value.trim();
    if (term) {
        await fetch("/api/filter/blacklist/add", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ term }),
        });
        document.getElementById("new-blacklist-term").value = "";
        await loadFilterState();
    }
});

// Bulk Add Blacklist Words
const btnBulkAddBlacklist = document.getElementById("btn-bulk-add-blacklist");
if (btnBulkAddBlacklist) {
    btnBulkAddBlacklist.addEventListener("click", async () => {
        const textarea = document.getElementById("blacklist-bulk-textarea");
        const raw = (textarea ? textarea.value : "").trim();
        if (!raw) return;
        const terms = raw.split(/[\n,]+/).map(s => s.trim()).filter(Boolean);
        if (terms.length === 0) return;
        try {
            await fetch("/api/filter/import", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ blacklist: terms, replace_all: false })
            });
            if (textarea) textarea.value = "";
            await loadFilterState();
            showToast(`Added ${terms.length} terms to Tier 4 Blacklist!`, "success");
        } catch (e) {
            showToast(`Failed to add terms: ${e.message}`, "error");
        }
    });
}

// Add Whitelist Word
document.getElementById("btn-add-whitelist").addEventListener("click", async () => {
    const term = document.getElementById("new-whitelist-term").value.trim();
    if (term) {
        await fetch("/api/filter/whitelist/add", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ term }),
        });
        document.getElementById("new-whitelist-term").value = "";
        await loadFilterState();
    }
});

// Filter Sandbox Test
document.getElementById("btn-run-filter-test").addEventListener("click", async () => {
    const text = document.getElementById("filter-test-text").value;
    const resultBox = document.getElementById("filter-test-result");
    resultBox.textContent = "Testing...";

    try {
        const res = await fetch("/api/filter/test", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text }),
        });
        if (res.ok) {
            const data = await res.json();
            const tag = data.was_censored ? "🛡️ [FILTERED]" : "✓ [CLEAN]";
            resultBox.innerHTML = `<strong>${tag}</strong><br/>${escapeHtml(data.filtered || "(Dropped)")}`;
        }
    } catch (e) {
        resultBox.textContent = `Error: ${e}`;
    }
});

// Save Handlers
document.getElementById("btn-save-style").addEventListener("click", async () => {
    await saveConfigPayload(buildOverlayStylePayload(), "Visual settings saved successfully!");
});

document.getElementById("btn-save-filter").addEventListener("click", async () => {
    const payload = {
        censor: {
            enabled: document.getElementById("censor_enabled").checked,
            mode: document.getElementById("censor_mode").value,
            filter_standard_profanity: document.getElementById("filter_standard_profanity").checked,
            filter_church_blasphemy: document.getElementById("filter_church_blasphemy").checked,
            filter_crude_terms: document.getElementById("filter_crude_terms").checked,
            filter_custom_blacklist: document.getElementById("filter_custom_blacklist") ? document.getElementById("filter_custom_blacklist").checked : true,
        }
    };
    await saveConfigPayload(payload, "Filter categories saved successfully!");
});

// Import Filter Rules from JSON (asks whether to replace or merge)
const inputImportFilters = document.getElementById("input-import-filters");
if (inputImportFilters) {
    inputImportFilters.addEventListener("change", () => {
        const file = inputImportFilters.files && inputImportFilters.files[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = async () => {
            try {
                const parsed = JSON.parse(String(reader.result || "{}"));
                const replaceAll = confirm("Replace ALL existing filter rules with the imported file?\n\nOK = Replace everything\nCancel = Merge with existing rules");
                const res = await fetch("/api/filter/import", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ ...parsed, replace_all: replaceAll }),
                });
                if (res.ok) {
                    await loadFilterState();
                    showToast(replaceAll ? "Filter rules replaced from import!" : "Filter rules merged from import!", "success");
                } else {
                    const err = await res.json().catch(() => ({}));
                    showToast(`Filter import failed: ${err.message || err.error || "Unknown error"}`, "error");
                }
            } catch (e) {
                showToast(`Filter import failed: ${e.message}`, "error");
            } finally {
                inputImportFilters.value = "";
            }
        };
        reader.onerror = () => {
            showToast("Could not read the selected filter file.", "error");
            inputImportFilters.value = "";
        };
        reader.readAsText(file);
    });
}

document.getElementById("btn-save-translation").addEventListener("click", async () => {
    const payload = {
        translation: {
            enabled: document.getElementById("translation_enabled").checked,
            interpreter_mode: document.getElementById("translation_interpreter_mode") ? document.getElementById("translation_interpreter_mode").checked : false,
            provider: (() => {
                const isInterp = document.getElementById("translation_interpreter_mode") && document.getElementById("translation_interpreter_mode").checked;
                if (isInterp) return "gemini_live";
                return document.getElementById("translation_provider") ? document.getElementById("translation_provider").value : "google_free";
            })(),
            target_language: document.getElementById("translation_target").value,
            display_mode: document.getElementById("translation_mode").value,
            dual_subtitle_color: document.getElementById("translation_dual_color") ? document.getElementById("translation_dual_color").value : "#FFD700",
            dual_subtitle_scale: document.getElementById("translation_dual_scale") ? parseFloat(document.getElementById("translation_dual_scale").value) : 0.85,
            dual_subtitle_format: document.getElementById("translation_dual_format") ? document.getElementById("translation_dual_format").value : "clean",
            gemini_api_key: (() => {
                const el = document.getElementById("translation_gemini_key");
                const val = el ? el.value.trim() : "";
                if (!val || val === "•••") {
                    return (currentConfig && currentConfig.translation && currentConfig.translation.gemini_api_key) || "•••";
                }
                return val;
            })(),
        }
    };
    await saveConfigPayload(payload, "Translation settings saved successfully!");
});

const transProviderEl = document.getElementById("translation_provider");
if (transProviderEl) {
    transProviderEl.addEventListener("change", (e) => {
        const geminiFields = document.getElementById("translation-gemini-fields");
        if (geminiFields) {
            geminiFields.style.display = (e.target.value === "gemini" || e.target.value === "gemini_live") ? "block" : "none";
        }
        const nllbFields = document.getElementById("translation-nllb-fields");
        if (nllbFields) {
            nllbFields.style.display = (e.target.value === "nllb") ? "block" : "none";
            if (e.target.value === "nllb") {
                checkNllbStatus();
                // Trigger background pre-warming on selection
                fetch("/api/translation/prewarm", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ provider: "nllb" }),
                }).catch(() => {});
            }
        }
    });
}

const interpModeEl = document.getElementById("translation_interpreter_mode");
if (interpModeEl) {
    interpModeEl.addEventListener("change", (e) => {
        if (e.target.checked && transProviderEl) {
            transProviderEl.value = "gemini_live";
            transProviderEl.dispatchEvent(new Event("change"));
            showToast("🎙️ Switched translation provider to Gemini Live Audio Translation.", "info", 3000);
        }
    });
}

async function checkNllbStatus() {
    const badge = document.getElementById("nllb-cache-badge");
    const btn = document.getElementById("btn-download-nllb");
    if (!badge || !btn) return;
    try {
        const res = await fetch("/api/models/status");
        if (res.ok) {
            const data = await res.json();
            const nllbItem = (data.models || []).find(m => m.id === "nllb_200");
            if (nllbItem && nllbItem.is_cached) {
                badge.textContent = "✅ Downloaded & Ready (Offline)";
                badge.style.background = "rgba(16, 185, 129, 0.2)";
                badge.style.color = "#34D399";
                btn.textContent = "✅ Model Downloaded (~640 MB)";
                btn.disabled = true;
                btn.classList.remove("btn-secondary");
                btn.classList.add("btn-outline");
            } else {
                badge.textContent = "⚠️ Not Downloaded";
                badge.style.background = "rgba(245, 158, 11, 0.2)";
                badge.style.color = "#FBBF24";
                btn.textContent = "📥 Download Meta NLLB-200 (~640 MB)";
                btn.disabled = false;
                btn.classList.remove("btn-outline");
                btn.classList.add("btn-secondary");
            }
        }
    } catch (e) {
        console.debug("Failed to fetch NLLB status:", e);
    }
}

const btnDownloadNllb = document.getElementById("btn-download-nllb");
if (btnDownloadNllb) {
    btnDownloadNllb.addEventListener("click", async () => {
        const statusEl = document.getElementById("nllb-download-status");
        btnDownloadNllb.disabled = true;
        btnDownloadNllb.textContent = "⏳ Downloading (~640 MB)...";
        if (statusEl) statusEl.textContent = "Starting download from Hugging Face...";
        try {
            const res = await fetch("/api/models/download", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ model_id: "nllb_200" }),
            });
            if (res.ok) {
                showToast("📥 Started downloading Meta NLLB-200 in background.", "info");
                if (statusEl) statusEl.textContent = "Downloading in background...";
            } else {
                showToast("Failed to initiate download.", "error");
                btnDownloadNllb.disabled = false;
                btnDownloadNllb.textContent = "📥 Download Meta NLLB-200 (~640 MB)";
            }
        } catch (err) {
            showToast("Error starting download: " + err.message, "error");
            btnDownloadNllb.disabled = false;
            btnDownloadNllb.textContent = "📥 Download Meta NLLB-200 (~640 MB)";
        }
    });
}

const transModeEl = document.getElementById("translation_mode");
if (transModeEl) {
    transModeEl.addEventListener("change", (e) => {
        const dualCard = document.getElementById("dual-subtitle-appearance-card");
        if (dualCard) {
            dualCard.style.display = (e.target.value === "dual") ? "block" : "none";
        }
    });
}

const dualScaleEl = document.getElementById("translation_dual_scale");
if (dualScaleEl) {
    dualScaleEl.addEventListener("input", (e) => {
        const lbl = document.getElementById("translation_dual_scale_val");
        if (lbl) lbl.textContent = `${Math.round(parseFloat(e.target.value) * 100)}%`;
    });
}

document.querySelectorAll(".btn-color-chip").forEach(chip => {
    chip.addEventListener("click", () => {
        const colorInput = document.getElementById("translation_dual_color");
        if (colorInput && chip.dataset.color) {
            colorInput.value = chip.dataset.color;
        }
    });
});

document.getElementById("btn-save-audio").addEventListener("click", async () => {
    const engineSelect = document.getElementById("engine_select");
    const selectedEngine = engineSelect.value;
    const selectedEngineName = engineSelect.options[engineSelect.selectedIndex].text;

    showToast(`🔄 Switching recognition engine to ${selectedEngineName}...`, "info", 4000);

    const payload = {
        general: {
            preferred_gpu: document.getElementById("preferred_gpu_select") ? document.getElementById("preferred_gpu_select").value : "auto",
            engine: selectedEngine,
            fallback_engine: document.getElementById("fallback_engine_select") ? document.getElementById("fallback_engine_select").value : "vosk",
            enable_auto_fallback: document.getElementById("enable_auto_fallback") ? document.getElementById("enable_auto_fallback").checked : true,
            language: document.getElementById("language_select").value,
            auto_capitalization: document.getElementById("auto_capitalization").checked,
            auto_punctuation: document.getElementById("auto_punctuation").checked,
            church_mode: document.getElementById("church_mode").checked,
            church_name: (document.getElementById("church_name") ? document.getElementById("church_name").value.trim() : "") || "Waypoint Church",
        },
        audio: {
            device_name_filter: document.getElementById("audio_device_select").value,
            device_index: (() => {
                const sel = document.getElementById("audio_device_select");
                const opt = sel && sel.selectedOptions ? sel.selectedOptions[0] : null;
                if (!opt || opt.value === "default" || opt.dataset.deviceIndex === undefined) return null;
                const parsed = parseInt(opt.dataset.deviceIndex, 10);
                return isNaN(parsed) ? null : parsed;
            })(),
            device_settle_seconds: document.getElementById("device_settle_seconds") ? parseFloat(document.getElementById("device_settle_seconds").value) : 4.0,
            noise_gate_db: parseFloat(document.getElementById("noise_gate_slider").value),
            vad_threshold: parseFloat(document.getElementById("vad_slider").value),
            sentence_break_ms: parseInt(document.getElementById("sentence_break_slider").value, 10),
            max_sentence_duration_seconds: parseFloat(document.getElementById("max_sentence_slider").value),
            max_sentence_words: parseInt(document.getElementById("max_words_slider") ? document.getElementById("max_words_slider").value : "24", 10) || 24,
            suppress_music: document.getElementById("suppress_music") ? document.getElementById("suppress_music").checked : true,
            suppress_music_strict: document.getElementById("suppress_music_strict") ? (document.getElementById("suppress_music_strict").value === "true") : false,
            enable_agc: document.getElementById("enable_agc") ? document.getElementById("enable_agc").checked : true,
        },
        bandwidth: {
            api_key: (() => {
                const el = document.getElementById("bandwidth_api_key");
                const val = el ? el.value.trim() : "";
                if (!val || val === "•••") {
                    return (currentConfig && currentConfig.bandwidth && currentConfig.bandwidth.api_key) || "•••";
                }
                return val;
            })(),
        },
        google_stt: {
            credentials_path: document.getElementById("google_creds_path").value.trim(),
        },
        gemini_live: {
            api_key: (() => {
                const el = document.getElementById("gemini_api_key");
                const val = el ? el.value.trim() : "";
                if (!val || val === "•••") {
                    return (currentConfig && currentConfig.gemini_live && currentConfig.gemini_live.api_key) || "•••";
                }
                return val;
            })(),
            model: document.getElementById("gemini_model").value,
            fallback_model: (document.getElementById("gemini_fallback_model") ? document.getElementById("gemini_fallback_model").value : "") || "gemini-3.5-transcribe-live",
            mode: document.getElementById("gemini_mode") ? document.getElementById("gemini_mode").value : (document.getElementById("gemini_smart_transcription")?.checked ? "SMART" : "VERBATIM"),
            custom_vocabulary: document.getElementById("gemini_custom_vocab").value.split(",").map(s => s.trim()).filter(Boolean),
            language_codes: document.getElementById("gemini_languages") ? document.getElementById("gemini_languages").value.split(",").map(s => s.trim()).filter(Boolean) : [],
            smart_transcription: document.getElementById("gemini_mode") ? document.getElementById("gemini_mode").value === "SMART" : (document.getElementById("gemini_smart_transcription") ? document.getElementById("gemini_smart_transcription").checked : true),
            enable_hybrid_vad: document.getElementById("gemini_hybrid_vad") ? document.getElementById("gemini_hybrid_vad").checked : true,
        },
        local_whisper: {
            model_size: document.getElementById("whisper_model").value,
            device: document.getElementById("whisper_device").value,
            compute_type: document.getElementById("whisper_compute").value,
            beam_size: parseInt(document.getElementById("whisper_beam").value) || 1,
        },
        vosk: {
            model_name: document.getElementById("vosk_model").value,
            model_path: document.getElementById("vosk_model_path").value.trim(),
        },
        moonshine: {
            model_name: document.getElementById("moonshine_model").value,
        },
        sherpa: {
            model_name: document.getElementById("sherpa_model") ? document.getElementById("sherpa_model").value : "sherpa-onnx-streaming-zipformer-en-2023-06-26",
            device: document.getElementById("sherpa_device") ? document.getElementById("sherpa_device").value : "auto",
            model_path: document.getElementById("sherpa_model_path") ? document.getElementById("sherpa_model_path").value.trim() : "",
            num_threads: parseInt(document.getElementById("sherpa_threads") ? document.getElementById("sherpa_threads").value : "4", 10) || 4,
        },
        parakeet: {
            model_name: document.getElementById("parakeet_model") ? document.getElementById("parakeet_model").value : "parakeet-fastconformer-large-24500",
            device: document.getElementById("parakeet_device") ? document.getElementById("parakeet_device").value : "auto",
            num_threads: parseInt(document.getElementById("parakeet_threads") ? document.getElementById("parakeet_threads").value : "4", 10) || 4,
            model_path: document.getElementById("parakeet_model_path") ? document.getElementById("parakeet_model_path").value.trim() : "",
        },
        sensevoice: {
            model_name: document.getElementById("sensevoice_model") ? document.getElementById("sensevoice_model").value : "sensevoice-small",
            device: document.getElementById("sensevoice_device") ? document.getElementById("sensevoice_device").value : "auto",
            num_threads: parseInt(document.getElementById("sensevoice_threads") ? document.getElementById("sensevoice_threads").value : "4", 10) || 4,
            language: document.getElementById("sensevoice_language") ? document.getElementById("sensevoice_language").value : "auto",
            detect_events: document.getElementById("sensevoice_detect_events") ? document.getElementById("sensevoice_detect_events").checked : true,
        }
    };

    // Toast the new engine name when the backend broadcasts engine_changed
    // (the async hot-swap takes longer than any fixed timer). Fallback timeout
    // clears the flag if the engine didn't actually change.
    pendingEngineSwitchToast = true;
    setTimeout(() => { pendingEngineSwitchToast = false; }, 15000);

    await saveConfigPayload(payload, null);
    await refreshEngineStatus();
});

document.getElementById("btn-save-twitch").addEventListener("click", async () => {
    const payload = {
        twitch: {
            enabled: document.getElementById("twitch_enabled").checked,
            channel: document.getElementById("twitch_channel").value.trim(),
            bot_username: document.getElementById("twitch_username").value.trim(),
            oauth_token: (() => {
                const el = document.getElementById("twitch_oauth");
                const val = el ? el.value.trim() : "";
                if (!val || val === "•••") {
                    return (currentConfig && currentConfig.twitch && currentConfig.twitch.oauth_token) || "•••";
                }
                return val;
            })(),
        }
    };
    await saveConfigPayload(payload, "Twitch bot settings saved!");
});

// Projector Automation Handlers
function toggleProjectorSourceField() {
    const type = document.getElementById("obs_projector_type").value;
    const group = document.getElementById("group-projector-source-name");
    if (group) group.style.display = (type === "source") ? "block" : "none";
}

document.getElementById("obs_projector_type").addEventListener("change", toggleProjectorSourceField);

document.getElementById("btn-save-projector").addEventListener("click", async () => {
    const payload = {
        obs: {
            auto_open_projector: document.getElementById("obs_auto_projector").checked,
            projector_type: document.getElementById("obs_projector_type").value,
            projector_monitor_index: (() => {
                const p = parseInt(document.getElementById("obs_projector_monitor").value, 10);
                return isNaN(p) ? 0 : p;
            })(),
            projector_source_name: document.getElementById("obs_projector_source_name").value.trim(),
            send_cea608_captions: document.getElementById("obs_send_cea608_captions") ? document.getElementById("obs_send_cea608_captions").checked : true,
        }
    };
    await saveConfigPayload(payload, "Projector & Display automation settings saved!");
});

const ceaCheckbox = document.getElementById("obs_send_cea608_captions");
if (ceaCheckbox) {
    ceaCheckbox.addEventListener("change", async () => {
        const payload = {
            obs: {
                send_cea608_captions: ceaCheckbox.checked
            }
        };
        const statusMsg = ceaCheckbox.checked ? "🔴 CEA-608 Stream Captions enabled (YouTube/Twitch [CC])." : "⚪ CEA-608 Stream Captions disabled.";
        await saveConfigPayload(payload, statusMsg);
    });
}

// --- Presentation Display Sync (Read-Only Monitor + Settings) ---

function togglePresentationProviderGroups() {
    const provider = document.getElementById("propresenter_provider")?.value || "propresenter";
    const ppGroup = document.getElementById("group-propresenter-settings");
    const pcGroup = document.getElementById("group-proclaim-settings");
    if (ppGroup) ppGroup.style.display = (provider === "proclaim") ? "none" : "block";
    if (pcGroup) pcGroup.style.display = (provider === "propresenter") ? "none" : "block";
}

const propresenterProviderSelect = document.getElementById("propresenter_provider");
if (propresenterProviderSelect) {
    propresenterProviderSelect.addEventListener("change", togglePresentationProviderGroups);
}

const btnSavePresentation = document.getElementById("btn-save-presentation");
if (btnSavePresentation) {
    btnSavePresentation.addEventListener("click", async () => {
        const portVal = parseInt(document.getElementById("propresenter_port").value, 10);
        const proclaimPortVal = parseInt(document.getElementById("proclaim_port").value, 10);
        const payload = {
            propresenter: {
                enabled: document.getElementById("propresenter_enabled").checked,
                provider: document.getElementById("propresenter_provider").value,
                host: document.getElementById("propresenter_host").value.trim() || "127.0.0.1",
                port: isNaN(portVal) ? 1025 : portVal,
                password: document.getElementById("propresenter_password").value,
                proclaim_host: document.getElementById("proclaim_host").value.trim() || "auto",
                proclaim_port: isNaN(proclaimPortVal) ? 52195 : proclaimPortVal,
                proclaim_password: document.getElementById("proclaim_password").value,
                auto_mute_on_lyrics: document.getElementById("propresenter_auto_mute").checked,
                lyrics_keywords: document.getElementById("propresenter_keywords").value.split(",").map(s => s.trim()).filter(Boolean),
                exempt_keywords: (document.getElementById("propresenter_exempt_keywords")?.value || "").split(",").map(s => s.trim()).filter(Boolean),
            }
        };
        await saveConfigPayload(payload, "Presentation settings saved!");
    });
}

function updatePresentationMonitor(data) {
    if (!data) return;
    const connBadge = document.getElementById("presentation-connection-badge");
    if (connBadge) {
        const connected = !!data.is_connected;
        connBadge.textContent = connected ? "CONNECTED" : "DISCONNECTED";
        connBadge.style.background = connected ? "rgba(16, 185, 129, 0.2)" : "rgba(239, 68, 68, 0.2)";
        connBadge.style.color = connected ? "#34D399" : "#FCA5A5";
    }
    const provBadge = document.getElementById("presentation-provider-badge");
    if (provBadge) {
        provBadge.textContent = data.provider || data.source || "propresenter";
    }
    const lyricsBadge = document.getElementById("presentation-lyrics-badge");
    if (lyricsBadge) {
        const isLyrics = !!((data.is_lyrics_slide_active !== undefined) ? data.is_lyrics_slide_active : data.is_lyrics);
        lyricsBadge.textContent = isLyrics ? "🎵 Worship Lyrics Detected - Captions Auto-Muted" : "🎤 Speech Captions Active";
        lyricsBadge.style.background = isLyrics ? "rgba(245, 158, 11, 0.2)" : "rgba(16, 185, 129, 0.2)";
        lyricsBadge.style.color = isLyrics ? "#FCD34D" : "#34D399";
    }
    const slideLabel = document.getElementById("presentation-slide-label");
    if (slideLabel) {
        slideLabel.textContent = data.current_slide_label || data.slide_label || "—";
    }
    const slideText = document.getElementById("presentation-slide-text");
    if (slideText) {
        slideText.textContent = data.current_slide_text || data.slide_text || "Waiting for slide data…";
    }
}

async function refreshPresentationMonitor() {
    try {
        const res = await fetch("/api/presentation/status", { cache: "no-store" });
        if (res.ok) {
            updatePresentationMonitor(await res.json());
        }
    } catch (e) {
        // Offline or unreachable — keep the last known monitor state.
    }
}

// --- Audience Caption Display (/display) Studio & Defaults ---

const THEME_DISPLAY_PALETTES = {
    "oled": { bg: "#000000", text: "#FFFFFF", interim: "#93C5FD", card: "#1E293B", cardBorder: "rgba(245, 158, 11, 0.4)", cardText: "#F8FAFC", navBg: "rgba(22, 27, 34, 0.9)", border: "#243242" },
    "amber": { bg: "#050505", text: "#FFB703", interim: "#FB8500", card: "#1A1608", cardBorder: "rgba(255, 183, 3, 0.4)", cardText: "#FFD166", navBg: "rgba(26, 22, 8, 0.95)", border: "#382A0B" },
    "slate": { bg: "#0F172A", text: "#F8FAFC", interim: "#FBBF24", card: "#1E293B", cardBorder: "rgba(56, 189, 248, 0.4)", cardText: "#F8FAFC", navBg: "rgba(15, 23, 42, 0.95)", border: "#334155" },
    "light": { bg: "#F8FAFC", text: "#0F172A", interim: "#2563EB", card: "#FFFFFF", cardBorder: "rgba(203, 213, 225, 0.8)", cardText: "#0F172A", navBg: "rgba(241, 245, 249, 0.95)", border: "#CBD5E1" },
    "black-on-white": { bg: "#FFFFFF", text: "#000000", interim: "#374151", card: "#F3F4F6", cardBorder: "rgba(0, 0, 0, 0.25)", cardText: "#000000", navBg: "rgba(243, 244, 246, 0.95)", border: "#D1D5DB" },
    "high-vis": { bg: "#000000", text: "#FFFF00", interim: "#FEF08A", card: "#111111", cardBorder: "#FFFF00", cardText: "#FFFFFF", navBg: "rgba(17, 17, 17, 0.95)", border: "#FFFF00" },
    "pro-green": { bg: "#051A14", text: "#34D399", interim: "#6EE7B7", card: "#062E23", cardBorder: "rgba(52, 211, 153, 0.4)", cardText: "#ECFDF5", navBg: "rgba(5, 26, 20, 0.95)", border: "#047857" },
    "hacker": { bg: "#000000", text: "#00FF66", interim: "#66FF99", card: "#0A1A0F", cardBorder: "rgba(0, 255, 102, 0.4)", cardText: "#D1FAE5", navBg: "rgba(0, 0, 0, 0.95)", border: "#00AA44" },
    "dark": { bg: "#0D1117", text: "#C9D1D9", interim: "#58A6FF", card: "#161B22", cardBorder: "rgba(48, 54, 61, 0.8)", cardText: "#F0F6FC", navBg: "rgba(22, 27, 34, 0.95)", border: "#30363D" }
};

function updateAudienceDisplayPreview() {
    const themeKey = document.getElementById("display_theme")?.value || "oled";
    const palette = THEME_DISPLAY_PALETTES[themeKey] || THEME_DISPLAY_PALETTES["oled"];
    
    const viewport = document.getElementById("audience-preview-viewport");
    const frame = document.getElementById("audience-preview-phone-frame");
    const navbar = document.getElementById("audience-preview-navbar");
    const titleEl = document.getElementById("audience-preview-title");
    const captionBox = document.getElementById("audience-preview-caption-box");
    const finalLine = document.getElementById("audience-preview-final-line");
    const interimLine = document.getElementById("audience-preview-interim-line");
    const scriptureCard = document.getElementById("audience-preview-scripture-card");
    
    if (viewport) {
        viewport.style.backgroundColor = palette.bg;
        viewport.style.color = palette.text;
    }
    if (frame) {
        frame.style.borderColor = palette.border;
    }
    if (navbar) {
        navbar.style.backgroundColor = palette.navBg;
    }
    if (titleEl) {
        const customTitle = document.getElementById("display_custom_title")?.value.trim();
        titleEl.textContent = customTitle || "Live Audience Captions";
    }
    
    // Typography
    const fontFamily = document.getElementById("display_font_family")?.value || "'Inter', sans-serif";
    const fontSize = parseInt(document.getElementById("display_font_size")?.value, 10) || 48;
    const lineHeight = parseFloat(document.getElementById("display_line_height")?.value) || 1.45;
    const textAlign = document.getElementById("display_text_align")?.value || "center";
    const vertAlign = document.getElementById("display_vertical_align")?.value || "bottom";
    const showInterim = document.getElementById("display_show_interim")?.checked ?? true;
    const showScripture = document.getElementById("display_show_scripture")?.checked ?? true;
    const dyslexiaMode = document.getElementById("display_dyslexia_mode")?.checked ?? false;
    
    // Update value badges
    const valSize = document.getElementById("val-display-font-size");
    if (valSize) valSize.textContent = `${fontSize}px`;
    const valLh = document.getElementById("val-display-line-height");
    if (valLh) valLh.textContent = lineHeight.toFixed(2);
    
    if (captionBox) {
        captionBox.style.fontFamily = fontFamily;
        // Scale font size proportionally for phone preview mockup
        const scaledSize = Math.max(16, Math.min(42, Math.round(fontSize * 0.58)));
        captionBox.style.fontSize = `${scaledSize}px`;
        captionBox.style.lineHeight = `${lineHeight}`;
        captionBox.style.textAlign = textAlign;
        
        if (dyslexiaMode) {
            captionBox.style.letterSpacing = "0.06em";
            captionBox.style.wordSpacing = "0.15em";
        } else {
            captionBox.style.letterSpacing = "normal";
            captionBox.style.wordSpacing = "normal";
        }
    }
    
    if (finalLine) {
        finalLine.style.color = palette.text;
    }
    
    if (interimLine) {
        interimLine.style.color = palette.interim;
        interimLine.style.display = showInterim ? "block" : "none";
    }
    
    if (scriptureCard) {
        scriptureCard.style.display = showScripture ? "block" : "none";
        scriptureCard.style.backgroundColor = palette.card;
        scriptureCard.style.borderColor = palette.cardBorder;
        scriptureCard.style.color = palette.cardText;
    }
    
    if (viewport) {
        if (vertAlign === "top") {
            viewport.style.justifyContent = "flex-start";
        } else if (vertAlign === "middle") {
            viewport.style.justifyContent = "center";
        } else {
            viewport.style.justifyContent = "flex-end";
        }
    }
}

function initAudienceDisplayTab() {
    // 1. Copy URL Button
    const btnCopyUrl = document.getElementById("btn-copy-audience-url");
    if (btnCopyUrl) {
        btnCopyUrl.addEventListener("click", () => {
            const url = `${getMachineBaseUrl()}/display`;
            navigator.clipboard.writeText(url).then(() => {
                showToast("📋 Copied Audience Display URL to clipboard!", "success", 3000);
            }).catch(() => {
                showToast(`Audience URL: ${url}`, "info", 6000);
            });
        });
    }

    // 2. Show QR Button
    const btnShowQr = document.getElementById("btn-show-audience-qr");
    if (btnShowQr) {
        btnShowQr.addEventListener("click", () => {
            if (typeof openDisplayQrModal === "function") {
                openDisplayQrModal();
            }
        });
    }

    // 3. Live Preview Listeners
    const previewInputs = [
        "display_theme", "display_custom_title", "display_font_family",
        "display_font_size", "display_line_height", "display_text_align",
        "display_vertical_align", "display_max_lines", "display_show_interim",
        "display_show_scripture", "display_dyslexia_mode"
    ];
    previewInputs.forEach(id => {
        const el = document.getElementById(id);
        if (el) {
            el.addEventListener("input", updateAudienceDisplayPreview);
            el.addEventListener("change", updateAudienceDisplayPreview);
        }
    });

    // 4. Test Text Input in Preview
    const btnTestPreview = document.getElementById("btn-test-audience-preview");
    const testInput = document.getElementById("audience-preview-test-input");
    if (btnTestPreview && testInput) {
        btnTestPreview.addEventListener("click", () => {
            const val = testInput.value.trim();
            const finalEl = document.getElementById("audience-preview-final-line");
            if (finalEl && val) {
                finalEl.textContent = val;
                showToast("Updated preview text!", "info", 2000);
            }
        });
        testInput.addEventListener("keydown", (e) => {
            if (e.key === "Enter") btnTestPreview.click();
        });
    }

    // 5. Save Default Display Settings
    const btnSaveDisplay = document.getElementById("btn-save-display-config");
    if (btnSaveDisplay) {
        btnSaveDisplay.addEventListener("click", async () => {
            const payload = {
                display: {
                    theme: document.getElementById("display_theme")?.value || "oled",
                    custom_title: document.getElementById("display_custom_title")?.value.trim() || "Live Audience Captions",
                    font_family: document.getElementById("display_font_family")?.value || "'Inter', system-ui, -apple-system, sans-serif",
                    font_size: parseInt(document.getElementById("display_font_size")?.value, 10) || 48,
                    line_height: parseFloat(document.getElementById("display_line_height")?.value) || 1.45,
                    text_align: document.getElementById("display_text_align")?.value || "center",
                    vertical_align: document.getElementById("display_vertical_align")?.value || "bottom",
                    max_lines: parseInt(document.getElementById("display_max_lines")?.value, 10) || 3,
                    show_interim: document.getElementById("display_show_interim") ? document.getElementById("display_show_interim").checked : true,
                    show_scripture: document.getElementById("display_show_scripture") ? document.getElementById("display_show_scripture").checked : true,
                    dyslexia_mode: document.getElementById("display_dyslexia_mode") ? document.getElementById("display_dyslexia_mode").checked : false,
                    welcome_banner_text: document.getElementById("display_welcome_banner_text")?.value.trim() || "",
                    welcome_banner_url: document.getElementById("display_welcome_banner_url")?.value.trim() || "",
                },
                bible: {
                    show_on_stage_display: document.getElementById("display_show_scripture") ? document.getElementById("display_show_scripture").checked : true,
                }
            };
            await saveConfigPayload(payload, "Audience Display default settings saved successfully!");
        });
    }
}

// Scene-Aware Auto-Mute Handlers
const btnSaveSceneMute = document.getElementById("btn-save-scene-mute");
if (btnSaveSceneMute) {
    btnSaveSceneMute.addEventListener("click", async () => {
        const payload = {
            obs: {
                scene_auto_mute_enabled: document.getElementById("obs_scene_auto_mute_enabled") ? document.getElementById("obs_scene_auto_mute_enabled").checked : false,
                scene_muted_names: (document.getElementById("obs_scene_muted_names")?.value || "").split(",").map(s => s.trim()).filter(Boolean),
                scene_active_names: (document.getElementById("obs_scene_active_names")?.value || "").split(",").map(s => s.trim()).filter(Boolean),
            }
        };
        await saveConfigPayload(payload, "OBS Scene-Aware Auto-Mute settings saved!");
    });
}

const btnRefreshObsScenes = document.getElementById("btn-refresh-obs-scenes");
async function refreshObsScenesList() {
    try {
        const res = await fetch("/api/obs/scenes");
        if (!res.ok) return;
        const data = await res.json();
        const scNameEl = document.getElementById("obs-current-scene-name");
        if (scNameEl && data.current_scene) {
            scNameEl.textContent = data.current_scene;
        }
        const scenes = data.scenes || [];
        const mutedChips = document.getElementById("obs-scene-muted-chips");
        const activeChips = document.getElementById("obs-scene-active-chips");
        if (mutedChips) {
            mutedChips.innerHTML = "";
            scenes.forEach(s => {
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "btn btn-sm";
                btn.style.cssText = "font-size: 11px; padding: 2px 8px; background: rgba(239, 68, 68, 0.12); color: #FCA5A5; border: 1px solid rgba(239, 68, 68, 0.3); border-radius: 4px; cursor: pointer;";
                btn.textContent = `+ ${s}`;
                btn.title = `Click to toggle '${s}' in Muted Scenes`;
                btn.addEventListener("click", () => {
                    const input = document.getElementById("obs_scene_muted_names");
                    if (!input) return;
                    let list = input.value.split(",").map(x => x.trim()).filter(Boolean);
                    if (list.includes(s)) {
                        list = list.filter(x => x !== s);
                    } else {
                        list.push(s);
                    }
                    input.value = list.join(", ");
                });
                mutedChips.appendChild(btn);
            });
        }
        if (activeChips) {
            activeChips.innerHTML = "";
            scenes.forEach(s => {
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "btn btn-sm";
                btn.style.cssText = "font-size: 11px; padding: 2px 8px; background: rgba(16, 185, 129, 0.12); color: #6EE7B7; border: 1px solid rgba(16, 185, 129, 0.3); border-radius: 4px; cursor: pointer;";
                btn.textContent = `+ ${s}`;
                btn.title = `Click to toggle '${s}' in Speaking Scenes`;
                btn.addEventListener("click", () => {
                    const input = document.getElementById("obs_scene_active_names");
                    if (!input) return;
                    let list = input.value.split(",").map(x => x.trim()).filter(Boolean);
                    if (list.includes(s)) {
                        list = list.filter(x => x !== s);
                    } else {
                        list.push(s);
                    }
                    input.value = list.join(", ");
                });
                activeChips.appendChild(btn);
            });
        }
        const availBox = document.getElementById("obs-available-scenes-box");
        const availChips = document.getElementById("obs-available-scenes-chips");
        if (availChips) {
            availChips.innerHTML = "";
            scenes.forEach(s => {
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "btn btn-sm";
                btn.style.cssText = "font-size: 11px; padding: 2px 8px; background: rgba(56, 189, 248, 0.12); color: #38BDF8; border: 1px solid rgba(56, 189, 248, 0.3); border-radius: 4px; cursor: pointer;";
                btn.textContent = `+ ${s}`;
                btn.title = `Click to add '${s}' to Speaking Scenes`;
                btn.addEventListener("click", () => {
                    const input = document.getElementById("obs_scene_active_names");
                    if (!input) return;
                    let list = input.value.split(",").map(x => x.trim()).filter(Boolean);
                    if (!list.includes(s)) {
                        list.push(s);
                        input.value = list.join(", ");
                        showToast(`Added '${s}' to Speaking Scenes`, "info", 1500);
                    }
                });
                availChips.appendChild(btn);
            });
            if (availBox) availBox.style.display = (scenes.length > 0) ? "block" : "none";
        }
        if (scenes.length > 0) {
            showToast(`✅ Loaded ${scenes.length} OBS scenes! Click chips to add.`, "success");
        } else {
            showToast("ℹ️ Connected to OBS, but no scenes returned or OBS is idle.", "info");
        }
    } catch (e) {
        console.warn("Error refreshing OBS scenes:", e);
    }
}
if (btnRefreshObsScenes) {
    btnRefreshObsScenes.addEventListener("click", refreshObsScenesList);
}

// --- OBS WebSocket Connection & Status Diagnostics ---

async function parseResponseJson(res) {
    const text = await res.text();
    try {
        return text ? JSON.parse(text) : {};
    } catch (_) {
        const fallbackMsg = (res.status === 404)
            ? "API route not found (HTTP 404). Please restart VoxStream to load the updated server."
            : (res.status === 401 ? "Unauthorized (HTTP 401). Please check your credentials." : (text || `Server returned HTTP ${res.status}`));
        return { status: res.ok ? "success" : "error", message: fallbackMsg };
    }
}

async function loadObsStatus() {
    try {
        const res = await fetch("/api/obs/status");
        if (res.ok) {
            const data = await parseResponseJson(res);
            const badge = document.getElementById("obs-ws-status-badge");
            const text = document.getElementById("obs-ws-status-text");
            const feedback = document.getElementById("obs-connection-feedback");

            if (badge && text) {
                if (data.connected) {
                    badge.style.background = "rgba(16, 185, 129, 0.15)";
                    badge.style.borderColor = "rgba(16, 185, 129, 0.4)";
                    badge.style.color = "#34D399";
                    const dot = badge.querySelector(".status-dot");
                    if (dot) dot.style.background = "#10B981";
                    text.textContent = `OBS Connected (Port ${data.port || 4455})`;
                    if (feedback) {
                        feedback.style.display = "none";
                    }
                } else {
                    badge.style.background = "rgba(239, 68, 68, 0.15)";
                    badge.style.borderColor = "rgba(239, 68, 68, 0.4)";
                    badge.style.color = "#F87171";
                    const dot = badge.querySelector(".status-dot");
                    if (dot) dot.style.background = "#EF4444";
                    text.textContent = "OBS Disconnected";
                    if (feedback) {
                        feedback.style.display = "block";
                        feedback.style.color = "#FCA5A5";
                        const err = data.last_connect_error || "OBS WebSocket is not reachable.";
                        feedback.innerHTML = `⚠️ <strong>OBS Connection Notice:</strong> ${err}<br><span style="color: #94A3B8;">1. Open OBS Studio ➔ <em>Tools ➔ WebSocket Server Settings</em>.<br>2. Check <strong>Enable WebSocket server</strong> (Port: <code>${data.port || 4455}</code>).<br>3. If password protected, enter the server password above and click <em>Connect / Test Connection</em>.</span>`;
                    }
                }
            }

            // Watchdog telemetry updates
            const wdBadge = document.getElementById("projector-watchdog-badge");
            const wdBadgeText = document.getElementById("projector-watchdog-badge-text");
            const wdCount = document.getElementById("watchdog-verifications-count");
            const wdLastCheck = document.getElementById("watchdog-last-check");
            const wdLastStatus = document.getElementById("watchdog-last-status");

            if (wdBadge && wdBadgeText) {
                if (data.watchdog_active) {
                    wdBadge.style.background = "rgba(16, 185, 129, 0.15)";
                    wdBadge.style.borderColor = "rgba(16, 185, 129, 0.4)";
                    wdBadge.style.color = "#34D399";
                    const dot = wdBadge.querySelector(".status-dot");
                    if (dot) dot.style.background = "#10B981";
                    const monIdx = data.projector_monitor_index !== undefined ? data.projector_monitor_index : 1;
                    const monLabel = monIdx === -1 ? "Windowed" : `Screen ${monIdx + 1}`;
                    const modeLabel = data.projector_lock_schedule_enabled ? "Schedule Active" : `24/7 Lock (${monLabel})`;
                    wdBadgeText.textContent = `Active • ${modeLabel}`;
                    if (wdLastStatus) {
                        wdLastStatus.style.color = "#34D399";
                        wdLastStatus.textContent = "Locked & Enforcing";
                    }
                } else if (data.projector_persistent_lock) {
                    wdBadge.style.background = "rgba(245, 158, 11, 0.15)";
                    wdBadge.style.borderColor = "rgba(245, 158, 11, 0.4)";
                    wdBadge.style.color = "#FBBF24";
                    const dot = wdBadge.querySelector(".status-dot");
                    if (dot) dot.style.background = "#F59E0B";
                    wdBadgeText.textContent = "Schedule Inactive (Standby)";
                    if (wdLastStatus) {
                        wdLastStatus.style.color = "#FBBF24";
                        wdLastStatus.textContent = "Standby (Outside Schedule)";
                    }
                } else {
                    wdBadge.style.background = "rgba(100, 116, 139, 0.2)";
                    wdBadge.style.borderColor = "rgba(100, 116, 139, 0.4)";
                    wdBadge.style.color = "#94A3B8";
                    const dot = wdBadge.querySelector(".status-dot");
                    if (dot) dot.style.background = "#64748B";
                    wdBadgeText.textContent = "Watchdog Off";
                    if (wdLastStatus) {
                        wdLastStatus.style.color = "#94A3B8";
                        wdLastStatus.textContent = "Disabled";
                    }
                }
            }
            if (wdCount && data.watchdog_verifications_count !== undefined) {
                wdCount.textContent = `${data.watchdog_verifications_count} checks`;
            }
            if (wdLastCheck && data.last_watchdog_check) {
                wdLastCheck.textContent = data.last_watchdog_check;
            }

            return data;
        }
    } catch (e) {
        console.debug("Could not query OBS status:", e);
    }
    return null;
}

const btnObsReconnect = document.getElementById("btn-obs-reconnect");
if (btnObsReconnect) {
    btnObsReconnect.addEventListener("click", async () => {
        btnObsReconnect.disabled = true;
        btnObsReconnect.textContent = "🔄 Connecting...";
        const host = (document.getElementById("obs_host")?.value || "127.0.0.1").trim();
        const port = parseInt(document.getElementById("obs_port")?.value, 10) || 4455;
        const pw = document.getElementById("obs_password")?.value || "";

        try {
            const res = await fetch("/api/obs/reconnect", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ host, port, password: pw, enabled: true }),
            });
            const data = await parseResponseJson(res);
            if (res.ok && data.connected) {
                showToast(data.message || "Connected to OBS WebSocket!", "success");
                await loadObsStatus();
                await loadObsMonitors();
                await refreshObsScenesList();
            } else {
                showToast(data.message || "Failed to connect to OBS.", "error", 6000);
                await loadObsStatus();
            }
        } catch (e) {
            showToast(`Connection error: ${e.message}`, "error");
        } finally {
            btnObsReconnect.disabled = false;
            btnObsReconnect.textContent = "🔌 Connect / Test Connection";
        }
    });
}

const btnSaveObsConn = document.getElementById("btn-save-obs-connection");
if (btnSaveObsConn) {
    btnSaveObsConn.addEventListener("click", async () => {
        const host = (document.getElementById("obs_host")?.value || "127.0.0.1").trim();
        const port = parseInt(document.getElementById("obs_port")?.value, 10) || 4455;
        const pw = document.getElementById("obs_password")?.value || "";

        const payload = {
            obs: {
                enabled: true,
                host: host,
                port: port,
                password: pw,
            }
        };
        await saveConfigPayload(payload, "OBS connection settings saved!");
        await loadObsStatus();
    });
}

const btnToggleObsPw = document.getElementById("btn-toggle-obs-pw");
if (btnToggleObsPw) {
    btnToggleObsPw.addEventListener("click", () => {
        const input = document.getElementById("obs_password");
        if (!input) return;
        if (input.type === "password") {
            input.type = "text";
            btnToggleObsPw.textContent = "🔒";
        } else {
            input.type = "password";
            btnToggleObsPw.textContent = "👁️";
        }
    });
}

const quickProjTypeEl = document.getElementById("quick_projector_type");
if (quickProjTypeEl) {
    quickProjTypeEl.addEventListener("change", () => {
        const grp = document.getElementById("group-quick-projector-source");
        if (grp) grp.style.display = (quickProjTypeEl.value === "source") ? "block" : "none";
    });
}

const btnRefreshObsMonitors = document.getElementById("btn-refresh-obs-monitors");
if (btnRefreshObsMonitors) {
    btnRefreshObsMonitors.addEventListener("click", async () => {
        btnRefreshObsMonitors.disabled = true;
        btnRefreshObsMonitors.textContent = "🔄 Refreshing...";
        await loadObsMonitors();
        await loadObsStatus();
        btnRefreshObsMonitors.disabled = false;
        btnRefreshObsMonitors.textContent = "🔄 Refresh Displays";
        showToast("Connected displays refreshed from OBS!", "info");
    });
}

const btnQuickOpenProjector = document.getElementById("btn-quick-open-projector");
if (btnQuickOpenProjector) {
    btnQuickOpenProjector.addEventListener("click", async () => {
        const rawVal = document.getElementById("quick_projector_monitor")?.value;
        const parsed = parseInt(rawVal, 10);
        const monitorIndex = isNaN(parsed) ? 1 : parsed;
        const mixType = document.getElementById("quick_projector_type")?.value || "preview";
        const sourceName = document.getElementById("quick_projector_source_name")?.value.trim() || "";

        const statusMsg = document.getElementById("projector-status-msg");
        if (statusMsg) {
            statusMsg.style.display = "block";
            statusMsg.style.color = "#38BDF8";
            const targetLabel = monitorIndex === -1 ? "Windowed Projector" : `Screen ${monitorIndex + 1} (Monitor ${monitorIndex})`;
            statusMsg.textContent = `🔄 Opening ${mixType.toUpperCase()} projector on ${targetLabel}...`;
        }

        try {
            const res = await fetch("/api/obs/projector/open", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    mix_type: mixType,
                    monitor_index: monitorIndex,
                    source_name: sourceName,
                }),
            });
            const data = await parseResponseJson(res);
            if (res.ok && data.status === "success") {
                if (statusMsg) {
                    statusMsg.style.color = "#34D399";
                    statusMsg.textContent = `✅ ${data.message || "Successfully opened projector!"}`;
                }
                showToast(data.message || "Projector opened!", "success");
            } else {
                if (statusMsg) {
                    statusMsg.style.color = "#F87171";
                    statusMsg.textContent = `❌ ${data.message || "Failed to open projector. Check OBS WebSocket connection."}`;
                }
                showToast(data.message || "Failed to open projector", "error", 6000);
            }
        } catch (e) {
            if (statusMsg) {
                statusMsg.style.color = "#F87171";
                statusMsg.textContent = `❌ Connection Error: ${e.message}`;
            }
            showToast(`Error: ${e.message}`, "error");
        }
    });
}

const lockModeSelect = document.getElementById("obs_projector_lock_mode");
if (lockModeSelect) {
    lockModeSelect.addEventListener("change", () => {
        const schedCont = document.getElementById("obs-projector-schedule-container");
        if (schedCont) {
            schedCont.style.display = (lockModeSelect.value === "schedule") ? "block" : "none";
        }
    });
}

const btnSaveWatchdog = document.getElementById("btn-save-projector-watchdog");
if (btnSaveWatchdog) {
    btnSaveWatchdog.addEventListener("click", async () => {
        const persistentLock = document.getElementById("obs_projector_persistent_lock")?.checked ?? false;
        const lockMode = document.getElementById("obs_projector_lock_mode")?.value || "24_7";
        const intervalSec = parseInt(document.getElementById("obs_projector_lock_interval")?.value || "15", 10);
        const scheduleEnabled = (lockMode === "schedule");

        const selectedDays = [];
        document.querySelectorAll(".obs-projector-day-cb:checked").forEach(cb => {
            selectedDays.push(cb.value);
        });
        const startTime = document.getElementById("obs_projector_schedule_start")?.value || "07:00";
        const endTime = document.getElementById("obs_projector_schedule_end")?.value || "14:00";

        const payload = {
            obs: {
                projector_persistent_lock: persistentLock,
                projector_lock_check_interval_seconds: intervalSec,
                projector_lock_schedule_enabled: scheduleEnabled,
                projector_lock_schedule_days: selectedDays.length > 0 ? selectedDays : ["Sun", "Wed"],
                projector_lock_schedule_start: startTime,
                projector_lock_schedule_end: endTime,
            }
        };

        await saveConfigPayload(payload, "24/7 Projector Monitor Keeper & Watchdog settings saved!");
        await loadObsStatus();
    });
}

async function loadObsMonitors() {
    try {
        const res = await fetch("/api/obs/monitors");
        if (res.ok) {
            const data = await parseResponseJson(res);
            if (data.monitors && data.monitors.length > 0) {
                const populate = (id) => {
                    const sel = document.getElementById(id);
                    if (!sel) return;
                    const prev = sel.value;
                    sel.innerHTML = "";
                    data.monitors.forEach((m, idx) => {
                        const opt = document.createElement("option");
                        const monIdx = (m.monitorIndex !== undefined) ? m.monitorIndex : idx;
                        opt.value = monIdx;
                        const name = m.monitorName || `Display ${monIdx + 1}`;
                        const dim = (m.monitorWidth && m.monitorHeight) ? ` (${m.monitorWidth}x${m.monitorHeight})` : '';
                        opt.textContent = `Screen ${monIdx + 1}: ${name}${dim}`;
                        sel.appendChild(opt);
                    });
                    const windowedOpt = document.createElement("option");
                    windowedOpt.value = "-1";
                    windowedOpt.textContent = "🪟 Windowed Projector (Floating Window)";
                    sel.appendChild(windowedOpt);

                    if (prev !== undefined && prev !== "") {
                        sel.value = prev;
                    }
                };
                populate("quick_projector_monitor");
                populate("obs_projector_monitor");
            }
        }
    } catch (e) {
        console.debug("Could not query OBS monitors:", e);
    }
}

async function saveConfigPayload(payload, successMsg) {
    try {
        const res = await fetch("/api/config", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        if (res.ok) {
            if (successMsg) {
                showToast(successMsg, "success");
            }
            // Update in-memory currentConfig without resetting UI fields
            if (currentConfig) {
                for (const [sec, vals] of Object.entries(payload)) {
                    if (typeof vals === "object" && vals !== null && !Array.isArray(vals)) {
                        currentConfig[sec] = { ...(currentConfig[sec] || {}), ...vals };
                    } else {
                        currentConfig[sec] = vals;
                    }
                }
            }
        } else {
            const errData = await res.json().catch(() => ({}));
            showToast("⚠️ Error saving configuration: " + (errData.message || errData.error || res.statusText || "Request failed"), "error", 5000);
        }
    } catch (e) {
        showToast(`❌ Error saving configuration: ${e.message || e}`, "error");
    }
}

// Toast Notification System
function showToast(message, type = "success", durationMs = 4000) {
    const container = document.getElementById("toast-container");
    if (!container) return;

    const toast = document.createElement("div");
    toast.className = `toast toast-${type}`;
    toast.textContent = message;

    container.appendChild(toast);

    setTimeout(() => {
        toast.style.opacity = "0";
        toast.style.transform = "translateY(20px)";
        setTimeout(() => toast.remove(), 350);
    }, durationMs);
}

// Persistent Start / Reopen Screen Emergency Button (Header)
const btnReopenProjector = document.getElementById("btn-reopen-projector");
if (btnReopenProjector) {
    btnReopenProjector.addEventListener("click", async () => {
        btnReopenProjector.disabled = true;
        btnReopenProjector.textContent = "🔄 Reopening...";
        showToast("🔄 Connecting to OBS and sending preview to Screen...", "info", 3000);

        try {
            // 1. Determine target monitor index (default to 0)
            const rawMon = document.getElementById("obs_projector_monitor")?.value || document.getElementById("quick_projector_monitor")?.value;
            const parsedMon = parseInt(rawMon, 10);
            const targetMon = isNaN(parsedMon) ? 0 : parsedMon;

            // 2. Trigger OBS Projector Open
            const projRes = await fetch("/api/obs/projector/open", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    mix_type: "preview",
                    monitor_index: targetMon,
                }),
            });
            const projData = await projRes.json();

            // 3. Ensure live captions are also active
            if (!isRunning) {
                await fetch("/api/control/start", { method: "POST" });
                isRunning = true;
                updateStatusUI();
            }

            if (projRes.ok && projData.status === "success") {
                showToast(`✅ LONTIUM Screen (Monitor ${targetMon}) & Captions Active!`, "success", 5000);
            } else {
                showToast(`⚠️ Projector sent. (If screen is dark, verify OBS WebSocket is enabled on port 4455).`, "info", 5000);
            }
        } catch (e) {
            showToast(`❌ Error triggering screen: ${e.message}`, "error", 5000);
        } finally {
            setTimeout(() => {
                btnReopenProjector.disabled = false;
                btnReopenProjector.textContent = "📺 Start / Reopen Screen";
            }, 1000);
        }
    });
}

// Toggle Start / Stop Engine
btnToggleEngine.addEventListener("click", async () => {
    const endpoint = isRunning ? "/api/control/stop" : "/api/control/start";
    btnToggleEngine.disabled = true;
    try {
        const res = await fetch(endpoint, { method: "POST" });
        if (res.ok) {
            isRunning = !isRunning;
            updateStatusUI();
            showToast(isRunning ? "▶ Captioning started." : "⏹ Captioning stopped.", "info", 2500);
        } else {
            showToast("⚠️ Could not toggle captioning (server rejected the request).", "error");
        }
    } catch (e) {
        console.error("Error toggling engine:", e);
        showToast("❌ Could not reach the server to toggle captioning.", "error");
    } finally {
        btnToggleEngine.disabled = false;
    }
});

function updateStatusUI() {
    if (isRunning) {
        statusPill.querySelector(".status-dot").className = "status-dot online";
        statusText.textContent = "Active";
        btnToggleEngine.textContent = "⏹ Stop Captions";
        btnToggleEngine.className = "btn btn-danger";
    } else {
        statusPill.querySelector(".status-dot").className = "status-dot offline";
        statusText.textContent = "Stopped";
        btnToggleEngine.textContent = "▶ Start Captions";
        btnToggleEngine.className = "btn btn-primary";
        resetVuMeterLevel();
    }
}

// Live Active Engine & Status Manager
let currentModelDetail = "";
let currentEngineName = "";
let currentInstanceId = null;

// Restart Application Handler
const btnRestartApp = document.getElementById("btn-restart-app");
const btnRestartRetry = document.getElementById("btn-restart-retry");

if (btnRestartRetry) {
    btnRestartRetry.addEventListener("click", () => {
        window.location.reload();
    });
}

let restartMonitorActive = false;

// Shows the restart modal and polls /api/status until a NEW backend instance
// answers (instance-ID change or fresh uptime). Used by the restart button and
// by the server_restarting broadcast (so restarts triggered elsewhere — a
// second dashboard tab, a Stream Deck — also show progress here).
function beginRestartMonitor(targetOldInstanceId) {
    if (restartMonitorActive) return;
    restartMonitorActive = true;

    const modal = document.getElementById("restart-modal");
    const modalTitle = document.getElementById("restart-modal-title");
    const modalSub = document.getElementById("restart-modal-sub");
    const modalIcon = document.getElementById("restart-modal-icon");
    const progressBar = document.getElementById("restart-progress-bar");
    const stepStatus = document.getElementById("restart-step-status");
    const manualActions = document.getElementById("restart-manual-actions");

    modal.style.display = "flex";
    modalTitle.textContent = "Restarting VoxStream...";
    modalSub.textContent = "Re-initializing speech recognition engines, audio capture, and web services...";
    modalIcon.textContent = "🔄";
    modalIcon.style.animation = "spin 1.5s linear infinite";
    if (progressBar) progressBar.style.width = "25%";
    if (stepStatus) stepStatus.textContent = "Step 1/3: Sending restart signal to backend...";
    if (manualActions) manualActions.style.display = "none";

    // Cosmetic step advancement
    setTimeout(() => {
        if (progressBar) progressBar.style.width = "60%";
        if (stepStatus) stepStatus.textContent = "Step 2/3: Reloading audio streams and AI models...";
    }, 800);
    setTimeout(() => {
        if (progressBar) progressBar.style.width = "85%";
        if (stepStatus) stepStatus.textContent = "Step 3/3: Reconnecting to new server instance...";
    }, 1600);

    let attempts = 0;
    const maxAttempts = 35;
    const pollInterval = setInterval(async () => {
        attempts++;
        try {
            const res = await fetch("/api/status", { cache: "no-store" });
            if (res.ok) {
                const data = await res.json();
                // Only a genuinely new instance counts as success — no
                // attempt-count escape hatch that fakes a completed restart.
                const isNewInstance = targetOldInstanceId ? (data.instance_id !== targetOldInstanceId) : false;
                const isFreshUptime = data.uptime_seconds !== undefined && data.uptime_seconds < 8.0;

                if (isNewInstance || isFreshUptime) {
                    clearInterval(pollInterval);
                    restartMonitorActive = false;
                    modalTitle.textContent = "✅ VoxStream Ready!";
                    modalSub.textContent = `Connected to active instance (${data.engine_name || 'Speech Engine'}). Reloading interface...`;
                    modalIcon.textContent = "✨";
                    modalIcon.style.animation = "none";
                    if (progressBar) {
                        progressBar.style.width = "100%";
                        progressBar.style.background = "#10B981";
                    }
                    if (stepStatus) stepStatus.textContent = "Restart complete!";
                    setTimeout(() => {
                        window.location.reload();
                    }, 500);
                    return;
                }
            }
            // Non-OK responses (429/500 while the server cycles) fall through
            // to the attempts check below instead of polling forever.
        } catch (e) {
            // Network failure while the server cycles — keep polling
        }
        if (attempts >= maxAttempts) {
            clearInterval(pollInterval);
            restartMonitorActive = false;
            modalTitle.textContent = "⚠️ Restart Taking Longer";
            modalSub.textContent = "The server is taking longer than expected to reload. You can refresh manually.";
            modalIcon.textContent = "⏳";
            modalIcon.style.animation = "none";
            if (manualActions) manualActions.style.display = "block";
        }
    }, 600);
}

if (btnRestartApp) {
    btnRestartApp.addEventListener("click", async () => {
        if (!confirm("Are you sure you want to restart the VoxStream backend?")) {
            return;
        }

        const targetOldInstanceId = currentInstanceId;
        beginRestartMonitor(targetOldInstanceId);

        try {
            await fetch("/api/control/restart", { method: "POST" });
        } catch (e) {
            console.debug("Restart request sent (server cycling)");
        }
    });
}

// Shutdown Application Handler
const btnShutdownApp = document.getElementById("btn-shutdown-app");
if (btnShutdownApp) {
    btnShutdownApp.addEventListener("click", async () => {
        if (!confirm("Are you sure you want to completely shut down VoxStream? The web server and live captions will stop.")) {
            return;
        }

        const modal = document.getElementById("restart-modal");
        const modalTitle = document.getElementById("restart-modal-title");
        const modalSub = document.getElementById("restart-modal-sub");
        const modalIcon = document.getElementById("restart-modal-icon");
        const progressBar = document.getElementById("restart-progress-bar");
        const stepStatus = document.getElementById("restart-step-status");

        modal.style.display = "flex";
        modalTitle.textContent = "VoxStream Stopped";
        modalSub.textContent = "The application has been shut down cleanly. You can close this browser tab.";
        modalIcon.textContent = "🛑";
        modalIcon.style.animation = "none";
        if (progressBar) progressBar.style.width = "100%";
        if (stepStatus) stepStatus.textContent = "All services stopped.";

        try {
            await fetch("/api/control/shutdown", { method: "POST" });
        } catch (e) {
            console.debug("Shutdown request sent");
        }
    });
}

function updateGeminiPingUI(pingMs, isGeminiActive) {
    const pill = document.getElementById("gemini-ping-pill");
    const text = document.getElementById("gemini-ping-text");
    const dot = document.getElementById("gemini-ping-dot");
    const prevBadge = document.getElementById("preview-gemini-ping");
    const settPill = document.getElementById("gemini-settings-ping-pill");
    const settVal = document.getElementById("gemini-settings-ping-val");

    if (!isGeminiActive || pingMs === null || pingMs === undefined || typeof pingMs !== "number" || !isRunning) {
        if (pill) pill.style.display = "none";
        if (prevBadge) prevBadge.style.display = "none";
        if (settPill) settPill.style.display = "none";
        return;
    }

    const ms = Math.round(pingMs);
    let color = "#34D399";      // < 120ms (Optimal/Green)
    let dotColor = "#10B981";
    let bgBadge = "rgba(16, 185, 129, 0.15)";
    let borderBadge = "rgba(16, 185, 129, 0.3)";
    let statusDesc = "Optimal";

    if (ms > 250) {
        color = "#F87171";      // > 250ms (High latency/Red)
        dotColor = "#EF4444";
        bgBadge = "rgba(239, 68, 68, 0.15)";
        borderBadge = "rgba(239, 68, 68, 0.35)";
        statusDesc = "High Latency (May fall behind)";
    } else if (ms > 120) {
        color = "#FBBF24";      // 120-250ms (Moderate/Amber)
        dotColor = "#F59E0B";
        bgBadge = "rgba(245, 158, 11, 0.15)";
        borderBadge = "rgba(245, 158, 11, 0.35)";
        statusDesc = "Moderate";
    }

    if (pill) {
        pill.style.display = "inline-flex";
        pill.title = `Google Gemini Live API round-trip network ping: ${ms} ms (${statusDesc}). Normal is < 150 ms.`;
    }
    if (text) {
        text.textContent = `${ms} ms`;
        text.style.color = color;
    }
    if (dot) {
        dot.style.background = dotColor;
    }
    if (prevBadge) {
        prevBadge.style.display = "inline-block";
        prevBadge.textContent = `📡 Ping: ${ms} ms`;
        prevBadge.style.color = color;
        prevBadge.style.background = bgBadge;
        prevBadge.style.borderColor = borderBadge;
        prevBadge.title = `Network round-trip latency to Gemini API: ${ms} ms (${statusDesc})`;
    }
    if (settPill) {
        settPill.style.display = "inline-flex";
        settPill.style.color = color;
        settPill.style.background = bgBadge;
        settPill.style.borderColor = borderBadge;
        settPill.title = `Active network round-trip ping to Gemini API: ${ms} ms (${statusDesc})`;
    }
    if (settVal) {
        settVal.textContent = `${ms} ms`;
    }
}

function updateTokenUsageUI(tu) {
    if (!tu) return;
    const p = tu.prompt_tokens || 0;
    const r = tu.response_tokens || 0;
    const total = (tu.total_tokens !== undefined && tu.total_tokens !== null) ? tu.total_tokens : (p + r);
    const cost = tu.estimated_cost_usd || 0;
    const secs = tu.audio_seconds || 0;
    const rate = tu.cost_rate_per_hour || "~$0.54 / hr";

    const totalEl = document.getElementById("token_usage_total");
    const breakdownEl = document.getElementById("token_usage_breakdown");
    const costEl = document.getElementById("token_usage_cost");
    const rateEl = document.getElementById("token_usage_rate");
    const durationEl = document.getElementById("token_usage_duration");
    const heroCostEl = document.getElementById("hero-token-cost");
    const heroCountEl = document.getElementById("hero-token-count");

    if (totalEl) totalEl.textContent = Number(total).toLocaleString();
    if (breakdownEl) breakdownEl.textContent = `In: ${Number(p).toLocaleString()} • Out: ${Number(r).toLocaleString()}`;
    if (durationEl) durationEl.textContent = `${Math.floor(secs / 60)}m ${Math.floor(secs % 60)}s`;
    if (tu.is_offline) {
        if (costEl) costEl.textContent = "$0.0000 (Offline • 100% Free)";
        if (rateEl) rateEl.textContent = "Rate: $0.00 / hr (Offline)";
        if (heroCostEl) heroCostEl.textContent = "$0.0000";
        if (heroCountEl) heroCountEl.textContent = "0 tokens (Offline • 100% Free)";
    } else {
        if (costEl) costEl.textContent = `$${Number(cost).toFixed(4)} USD`;
        if (rateEl) rateEl.textContent = `Rate: ${rate}`;
        if (heroCostEl) heroCostEl.textContent = `$${Number(cost).toFixed(4)}`;
        if (heroCountEl) heroCountEl.textContent = `${Number(total).toLocaleString()} tokens (${rate})`;
    }
}

function initTokenCounterResetHandler() {
    const btn = document.getElementById("btn-reset-token-counter");
    if (!btn) return;
    btn.addEventListener("click", async () => {
        btn.disabled = true;
        try {
            await fetch("/api/engine/reset_tokens", { method: "POST" });
        } catch (e) {
            console.debug("Token counter reset error:", e);
        }
        updateTokenUsageUI({
            prompt_tokens: 0,
            response_tokens: 0,
            total_tokens: 0,
            estimated_cost_usd: 0,
            cost_rate_per_hour: "~$0.54 / hr",
            audio_seconds: 0,
            is_offline: false,
        });
        btn.disabled = false;
        refreshEngineStatus();
    });
}

async function refreshEngineStatus() {
    try {
        const res = await fetch("/api/status", { cache: "no-store" });
        if (res.ok) {
            const data = await res.json();
            updateNetworkUrls(data);
            const footerVerEl = document.getElementById("footerAppVersion");
            const statusVer = data.app_version || data.current_version || data.version;
            if (footerVerEl && statusVer) {
                const normalized = String(statusVer).replace(/^v/i, "");
                const commitSuffix = data.current_commit ? ` (${data.current_commit})` : "";
                if (commitSuffix || !footerVerEl.dataset.hasCommit || !footerVerEl.textContent.startsWith(`v${normalized}`)) {
                    footerVerEl.textContent = `v${normalized}${commitSuffix}`;
                }
            }
            if (data.instance_id) {
                currentInstanceId = data.instance_id;
            }
            isRunning = !!data.is_running;
            updateStatusUI();

            if (data.recording) {
                updateRecordingUI(data.recording);
            }

            if (data.audio_recovering !== undefined) {
                isAudioRecovering = !!data.audio_recovering;
            }

            if (!controlWs || controlWs.readyState !== WebSocket.OPEN) {
                if (!isRunning) {
                    resetVuMeterLevel();
                } else if (typeof data.audio_level_db === "number") {
                    applyVuMeterLevel(data.audio_level_db);
                }
            }

            currentEngineName = data.engine_name || data.engine || "Unknown";
            currentModelDetail = data.model_detail || data.engine_name || currentEngineName;

            // Update top header badge
            const badgeText = document.getElementById("active-engine-badge-text");
            const engineDot = document.getElementById("active-engine-dot");
            const engineTag = document.getElementById("active-engine-status-tag");
            const activePill = document.getElementById("active-engine-pill");
            const fallbackTag = document.getElementById("active-engine-fallback-tag");

            if (data.fallback_active) {
                if (badgeText) {
                    badgeText.textContent = currentModelDetail;
                }
                if (fallbackTag) {
                    fallbackTag.style.display = "inline-block";
                }
                if (activePill) {
                    activePill.classList.add("is-fallback");
                    activePill.title = `⚠️ Primary engine (${data.primary_engine || 'Primary'}) offline — Running on Fallback (${currentModelDetail}).\nAuto-reconnecting in background... Click to configure.`;
                }
                if (engineDot) {
                    engineDot.className = "status-dot pulse-fallback";
                }
            } else {
                if (badgeText) {
                    badgeText.textContent = currentModelDetail;
                }
                if (fallbackTag) {
                    fallbackTag.style.display = "none";
                }
                if (activePill) {
                    activePill.classList.remove("is-fallback");
                    activePill.title = `Currently Active Speech Model: ${currentModelDetail}\nStatus: ${data.is_running ? 'Running & Listening' : 'Paused'}\nClick to configure in Audio & Engine settings.`;
                }

                if (data.is_switching_engine) {
                    if (engineDot) engineDot.className = "status-dot pulse-loading";
                    if (engineTag) {
                        engineTag.textContent = "LOADING...";
                        engineTag.style.background = "rgba(245, 158, 11, 0.2)";
                        engineTag.style.color = "#F59E0B";
                    }
                } else if (!data.is_running) {
                    if (engineDot) engineDot.className = "status-dot offline";
                    if (engineTag) {
                        engineTag.textContent = "PAUSED";
                        engineTag.style.background = "rgba(239, 68, 68, 0.2)";
                        engineTag.style.color = "#FCA5A5";
                    }
                } else if (!isActivelyTranscribing) {
                    if (engineDot) engineDot.className = "status-dot pulse-active";
                    if (engineTag) {
                        engineTag.textContent = "LISTENING";
                        engineTag.style.background = "rgba(16, 185, 129, 0.2)";
                        engineTag.style.color = "#34D399";
                    }
                }
            }

            // Update Tab 1 Live Preview Model Status Bar
            const previewModelName = document.getElementById("preview-model-name");
            const previewModelDot = document.getElementById("preview-model-dot");
            const previewModelState = document.getElementById("preview-model-state");
            if (previewModelName) {
                if (data.fallback_active) {
                    previewModelName.textContent = `Model: ${currentModelDetail} (⚠️ Backup)`;
                } else {
                    previewModelName.textContent = `Model: ${currentModelDetail}`;
                }
            }
            if (previewModelDot && !isActivelyTranscribing) {
                previewModelDot.className = data.is_switching_engine ? "status-dot pulse-loading" : (!data.is_running ? "status-dot offline" : "status-dot pulse-active");
            }
            if (previewModelState && !isActivelyTranscribing) {
                previewModelState.textContent = data.is_switching_engine ? "⏳ Loading Model..." : (!data.is_running ? "⏸️ Captions Paused" : "🟢 Listening");
                previewModelState.style.color = data.is_switching_engine ? "#F59E0B" : (!data.is_running ? "#94A3B8" : "#34D399");
            }

            // Update hero card in Audio & Engine tab
            const heroName = document.getElementById("hero-active-model-name");
            const heroDesc = document.getElementById("hero-active-model-desc");
            const heroBadge = document.getElementById("hero-active-badge");
            const heroInput = document.getElementById("hero-input-device");
            const heroCaptions = document.getElementById("hero-total-captions");
            const heroState = document.getElementById("hero-live-state");

            if (heroName) {
                heroName.textContent = currentEngineName;
            }
            if (heroDesc) {
                const deviceLabel = (data.gpu && data.gpu.has_gpu) ? `${data.gpu.name} (${data.gpu.backend})` : 'CPU';
                const isGemini = data.engine === "gemini_live" ||
                    (typeof data.engine_name === "string" && data.engine_name.toLowerCase().includes("gemini")) ||
                    (typeof currentEngineName === "string" && currentEngineName.toLowerCase().includes("gemini"));
                let latencyText = 'Real-Time';
                if (isGemini && typeof data.gemini_ping_ms === 'number') {
                    latencyText = `${Math.round(data.gemini_ping_ms)} ms (Cloud Ping)`;
                }
                heroDesc.textContent = `${currentModelDetail} • Device: ${deviceLabel} • Latency: ${latencyText}`;
            }
            if (heroInput) {
                heroInput.textContent = data.audio_device || 'Default Mic';
            }
            if (heroCaptions) {
                heroCaptions.textContent = `${data.total_captions || 0} sentences`;
            }
            if (heroState && !isActivelyTranscribing) {
                heroState.textContent = data.is_switching_engine ? "⏳ Initializing Model..." : (!data.is_running ? "⏸️ Engine Paused" : "🟢 Model Active & Working");
                heroState.style.color = data.is_switching_engine ? "#F59E0B" : (!data.is_running ? "#94A3B8" : "#34D399");
            }
            if (data.is_switching_engine) {
                handleEngineSwitchProgress({
                    is_switching: true,
                    status_text: data.engine_switch_status || "Downloading model weights...",
                    target_name: data.engine_switch_target || data.engine,
                    is_error: !!data.engine_switch_error,
                });
            }

            if (heroBadge) {
                if (data.is_switching_engine) {
                    heroBadge.style.background = "rgba(245, 158, 11, 0.2)";
                    heroBadge.style.color = "#F59E0B";
                    heroBadge.style.borderColor = "rgba(245, 158, 11, 0.4)";
                    heroBadge.innerHTML = `<span style="display:inline-block;width:6px;height:6px;border-radius:50%;background:#F59E0B;"></span> DOWNLOADING...`;
                } else {
                    heroBadge.style.background = "rgba(16, 185, 129, 0.2)";
                    heroBadge.style.color = "#10B981";
                    heroBadge.style.borderColor = "rgba(16, 185, 129, 0.4)";
                    heroBadge.innerHTML = `<span style="display:inline-block;width:6px;height:6px;border-radius:50%;background:#10B981;"></span> MODEL ACTIVE & WORKING`;
                }
            }

            // Update Hardware GPU & RAM footprint badges
            const gpuText = document.getElementById("hardware-gpu-text");
            const ramText = document.getElementById("hardware-ram-text");
            if (gpuText && data.gpu) {
                const vendorEmoji = (data.gpu.vendor === "AMD") ? "🔴" : (data.gpu.vendor === "NVIDIA") ? "🟢" : (data.gpu.vendor === "Apple") ? "🍎" : (data.gpu.vendor === "Intel") ? "🔷" : "💻";
                gpuText.textContent = `${vendorEmoji} ${data.gpu.name || 'CPU'}`;
                gpuText.title = `Compute Device: ${data.gpu.name} (${data.gpu.backend || 'CPU'}) • VRAM: ${data.gpu.vram_mb || 0} MB • Click to select GPU`;
            }
            if (ramText && data.ram_usage_mb !== undefined) {
                ramText.textContent = `🧠 ${data.ram_usage_mb} MB`;
            }
            const heroRamText = document.getElementById("hero-ram-text");
            if (heroRamText && data.ram_usage_mb !== undefined) {
                heroRamText.textContent = `${data.ram_usage_mb} MB`;
            }

            if (cachedBenchmarkData && data.engine) {
                renderBenchmarkRankings(cachedBenchmarkData, data.engine);
            }

            // Update WPM & Speaking Analytics
            if (data.current_wpm !== undefined || data.session_wpm !== undefined) {
                updateWpmUI(data);
            }

            // Update Gemini Live API ping latency
            const isGeminiEngine = data.engine === "gemini_live" ||
                (typeof data.engine_name === "string" && data.engine_name.toLowerCase().includes("gemini")) ||
                (typeof currentEngineName === "string" && currentEngineName.toLowerCase().includes("gemini"));
            updateGeminiPingUI(data.gemini_ping_ms, isGeminiEngine);

            // Update Live Token Usage & Cost Estimator
            if (data.token_usage) {
                updateTokenUsageUI(data.token_usage);
            }
        }
    } catch (e) {
        console.debug("Status poll error:", e);
    }
}

// On-demand RAM Flush Handlers (Header Badge & Audio Tab Hero Card)
function initTrimRamHandlers() {
    const trimButtons = document.querySelectorAll(".btn-trim-ram, #btn-trim-ram");
    trimButtons.forEach(btn => {
        btn.addEventListener("click", async () => {
            trimButtons.forEach(b => {
                b.textContent = "Purging...";
                b.disabled = true;
            });
            try {
                const res = await fetch("/api/system/trim_memory", { method: "POST" });
                if (res.ok) {
                    const trimData = await res.json();
                    const ramText = document.getElementById("hardware-ram-text");
                    if (ramText && trimData.current_ram_mb !== undefined) {
                        ramText.textContent = `🧠 ${trimData.current_ram_mb} MB`;
                    }
                    const heroRamText = document.getElementById("hero-ram-text");
                    if (heroRamText && trimData.current_ram_mb !== undefined) {
                        heroRamText.textContent = `${trimData.current_ram_mb} MB`;
                    }
                    trimButtons.forEach(b => {
                        if (trimData.freed_mb > 0) {
                            b.textContent = `✅ Freed ${trimData.freed_mb} MB!`;
                        } else {
                            b.textContent = `✅ Cleaned (${trimData.current_ram_mb} MB)`;
                        }
                    });
                    setTimeout(() => {
                        trimButtons.forEach(b => {
                            b.textContent = b.getAttribute("data-default-text") || "Flush RAM";
                            b.disabled = false;
                        });
                    }, 2500);
                } else {
                    trimButtons.forEach(b => {
                        b.textContent = b.getAttribute("data-default-text") || "Flush RAM";
                        b.disabled = false;
                    });
                }
            } catch (e) {
                trimButtons.forEach(b => {
                    b.textContent = b.getAttribute("data-default-text") || "Flush RAM";
                    b.disabled = false;
                });
            }
        });
    });
}
initTrimRamHandlers();

function updateWpmUI(stats) {
    if (!stats) return;
    const currentWpm = Math.round(stats.current_wpm || 0);
    const sessionWpm = Math.round(stats.session_wpm || 0);
    const totalWords = stats.total_words || 0;
    const speakingSecs = Math.round(stats.active_speaking_seconds || 0);
    const paceRating = stats.pace_rating || (currentWpm > 0 ? "Active" : "Idle");
    const paceColor = stats.pace_color || (currentWpm > 0 ? "#10B981" : "#94A3B8");

    // Format active speaking time (MM:SS or HH:MM:SS)
    const mins = Math.floor(speakingSecs / 60);
    const secs = speakingSecs % 60;
    const timeStr = mins >= 60 
        ? `${Math.floor(mins / 60)}h ${mins % 60}m` 
        : `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;

    // 1. Header WPM Pill
    const liveWpmText = document.getElementById("live-wpm-badge-text");
    const wpmDot = document.getElementById("wpm-dot");
    if (liveWpmText) {
        if (currentWpm > 0) {
            liveWpmText.textContent = `⚡ ${currentWpm} WPM (${paceRating.split(' ')[0]})`;
        } else if (sessionWpm > 0) {
            liveWpmText.textContent = `⚡ ${sessionWpm} Avg WPM`;
        } else {
            liveWpmText.textContent = `⚡ 0 WPM (Idle)`;
        }
    }
    if (wpmDot) {
        wpmDot.style.background = currentWpm > 0 ? paceColor : (sessionWpm > 0 ? "#38BDF8" : "#94A3B8");
    }

    // 2. Transcript Tab WPM Analytics Card
    const currentValEl = document.getElementById("wpm-current-val");
    const sessionValEl = document.getElementById("wpm-session-val");
    const totalWordsEl = document.getElementById("wpm-total-words");
    const speakingTimeEl = document.getElementById("wpm-speaking-time");
    const paceBadgeEl = document.getElementById("wpm-pace-rating-badge");

    if (currentValEl) currentValEl.innerHTML = `${currentWpm} <span style="font-size: 14px; font-weight: 600; color: var(--text-muted);">WPM</span>`;
    if (sessionValEl) sessionValEl.innerHTML = `${sessionWpm} <span style="font-size: 14px; font-weight: 600; color: var(--text-muted);">WPM</span>`;
    if (totalWordsEl) totalWordsEl.textContent = Number(totalWords).toLocaleString();
    if (speakingTimeEl) speakingTimeEl.textContent = timeStr;
    if (paceBadgeEl) {
        paceBadgeEl.textContent = paceRating;
        paceBadgeEl.style.color = paceColor;
        paceBadgeEl.style.borderColor = paceColor;
        paceBadgeEl.style.background = `${paceColor}22`;
    }
}

// WebSockets
let micSilenceStartTime = null;
function updateMicSilenceWarning(db) {
    const warnBadge = document.getElementById("mic-silence-warning");
    if (!warnBadge) return;
    const running = (typeof isRunning !== "undefined") ? isRunning : false;
    if (running && (db <= -55.0 || db === -100)) {
        if (!micSilenceStartTime) micSilenceStartTime = Date.now();
        if (Date.now() - micSilenceStartTime >= 5000) {
            warnBadge.style.display = "inline-flex";
        }
    } else {
        micSilenceStartTime = null;
        warnBadge.style.display = "none";
    }
}

let controlReconnectAttempts = 0;
let lastVuMeterTimestamp = 0;
let isAudioRecovering = false;
let vuMeterDecayInterval = null;

function ensureVuMeterDecayWatchdog() {
    if (vuMeterDecayInterval) return;
    vuMeterDecayInterval = setInterval(() => {
        if (Date.now() - lastVuMeterTimestamp > 600) {
            if (vuBar) vuBar.style.width = "0%";
            if (vuDbText) {
                vuDbText.textContent = "-∞ dB";
                vuDbText.style.color = "#64748B";
            }
            const tabVu = document.getElementById("audio-tab-vu-meter");
            if (tabVu) tabVu.style.width = "0%";
            const tabVuDb = document.getElementById("audio-vu-db-text");
            if (tabVuDb) {
                tabVuDb.textContent = "-∞ dB";
                tabVuDb.style.color = "#64748B";
            }
            const previewMic = document.getElementById("preview-mic-indicator");
            if (previewMic) {
                if (!controlWs || controlWs.readyState !== WebSocket.OPEN) {
                    previewMic.textContent = isRunning ? "🎙️ Mic: Reconnecting..." : "🎙️ Mic: Idle";
                    previewMic.style.color = "#94A3B8";
                } else if (isAudioRecovering) {
                    previewMic.textContent = "🎙️ Mic: Recovering...";
                    previewMic.style.color = "#F59E0B";
                } else {
                    previewMic.textContent = "🎙️ Mic: Idle";
                    previewMic.style.color = "#64748B";
                }
            }
        }
    }, 100);
}

function connectControlWs() {
    ensureVuMeterDecayWatchdog();
    if (controlReconnectTimer !== null) {
        clearTimeout(controlReconnectTimer);
        controlReconnectTimer = null;
    }
    if (controlWs) {
        controlWs.onopen = null;
        controlWs.onmessage = null;
        controlWs.onerror = null;
        controlWs.onclose = null;
        try { controlWs.close(); } catch (e) {}
        controlWs = null;
    }
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${protocol}//${window.location.host}/api/control/ws${apiKeyQuerySuffix()}`;
    controlWs = new WebSocket(wsUrl);

    controlWs.onopen = () => { controlReconnectAttempts = 0; };
    controlWs.onmessage = (event) => {
        try {
            const msg = JSON.parse(event.data);
            if (msg.type === "vu_meter") {
                lastVuMeterTimestamp = Date.now();
                // 0 dB (full scale) is falsy — must not collapse to -100
                const db = (typeof msg.level_db === "number") ? msg.level_db : -100;
                applyVuMeterLevel(db);

                const previewMic = document.getElementById("preview-mic-indicator");
                if (previewMic) {
                    if (db > -42.0) {
                        previewMic.textContent = `🎙️ Mic: Speaking (${Math.round(db)} dB)`;
                        previewMic.style.color = "#34D399";
                    } else if (db > -55.0) {
                        previewMic.textContent = `🎙️ Mic: Ambient (${Math.round(db)} dB)`;
                        previewMic.style.color = "#94A3B8";
                    } else {
                        previewMic.textContent = `🎙️ Mic: Idle`;
                        previewMic.style.color = "#64748B";
                    }
                }
                updateMicSilenceWarning(db);
            } else if (msg.type === "stats_update") {
                updateWpmUI(msg);
            } else if (msg.type === "model_cache_updated") {
                loadModelsStatus();
            } else if (msg.type === "model_download_progress") {
                handleModelDownloadProgressEvent(msg);
            } else if (msg.type === "engine_switching_status") {
                handleEngineSwitchProgress(msg);
            } else if (msg.type === "engine_changed") {
                if (pendingEngineSwitchToast) {
                    pendingEngineSwitchToast = false;
                    showToast(`✅ Active recognition engine: ${msg.engine_name || msg.engine || "ready"}`, "success", 4000);
                }
                refreshEngineStatus();
            } else if (msg.type === "config_updated") {
                refreshEngineStatus();
            } else if (msg.type === "ram_trimmed") {
                const ramText = document.getElementById("hardware-ram-text");
                if (ramText && msg.current_ram_mb !== undefined) {
                    ramText.textContent = `🧠 ${msg.current_ram_mb} MB`;
                }
                const heroRamText = document.getElementById("hero-ram-text");
                if (heroRamText && msg.current_ram_mb !== undefined) {
                    heroRamText.textContent = `${msg.current_ram_mb} MB`;
                }
            } else if (msg.type === "gemini_ping") {
                const isGeminiEngine = (typeof currentEngineName === "string" && currentEngineName.toLowerCase().includes("gemini")) ||
                    (typeof currentModelDetail === "string" && currentModelDetail.toLowerCase().includes("gemini"));
                updateGeminiPingUI(msg.ping_ms, isGeminiEngine);
            } else if (msg.type === "server_restarting") {
                // Restart triggered elsewhere (another tab, API, Stream Deck)
                beginRestartMonitor(msg.instance_id || currentInstanceId);
            } else if (msg.type === "update_available") {
                if (msg.status) {
                    currentUpdateStatus = msg.status;
                    renderUpdateUI(msg.status);
                    showToast(`🚀 New VoxStream update available (${msg.status.latest_commit || 'New'})! Check Advanced Settings.`, "info", 5000);
                }
            } else if (msg.type === "recording_state_changed") {
                updateRecordingUI(msg.recording);
            } else if (msg.type === "updater_progress") {
                handleUpdaterProgress(msg.message);
            } else if (msg.type === "obs_scene_auto_mute") {
                const scNameEl = document.getElementById("obs-current-scene-name");
                if (scNameEl) scNameEl.textContent = msg.scene_name || "Unknown";
                const badge = document.getElementById("obs-scene-mute-status-badge");
                if (badge) {
                    if (msg.is_paused) {
                        badge.textContent = "Auto-Muted (Paused)";
                        badge.style.background = "rgba(239, 68, 68, 0.2)";
                        badge.style.color = "#FCA5A5";
                    } else {
                        badge.textContent = "Active";
                        badge.style.background = "rgba(16, 185, 129, 0.2)";
                        badge.style.color = "#34D399";
                    }
                }
            } else if (msg.type === "audio_recovery_status") {
                isAudioRecovering = (msg.status === "recovering");
                const previewMic = document.getElementById("preview-mic-indicator");
                if (msg.status === "recovering") {
                    if (previewMic) {
                        previewMic.textContent = "🎙️ Mic: Recovering...";
                        previewMic.style.color = "#F59E0B";
                    }
                    resetVuMeterLevel();
                    showToast(`⚠️ Audio interface '${msg.device || "mic"}' disconnected. Auto-watchdog recovering...`, "warning", 4000);
                } else if (msg.status === "recovered") {
                    isAudioRecovering = false;
                    showToast(`✅ Audio interface '${msg.device || "mic"}' restored!`, "success", 4000);
                }
            } else if (msg.type === "emergency_fallback_activated") {
                showToast(`⚠️ Primary engine (${msg.primary_engine}) offline: Emergency fallback active (${msg.fallback_engine || 'Vosk'})`, "warning", 6000);
                const badge = document.getElementById("status-badge");
                if (badge) {
                    badge.textContent = `Backup (${msg.fallback_engine || 'Vosk'})`;
                    badge.style.background = "rgba(245, 158, 11, 0.2)";
                    badge.style.color = "#FCD34D";
                }
                currentModelDetail = msg.fallback_model_detail || msg.fallback_name || msg.fallback_engine || "Backup";
                const badgeText = document.getElementById("active-engine-badge-text");
                if (badgeText) badgeText.textContent = currentModelDetail;
                const fallbackTag = document.getElementById("active-engine-fallback-tag");
                if (fallbackTag) fallbackTag.style.display = "inline-block";
                const activePill = document.getElementById("active-engine-pill");
                if (activePill) {
                    activePill.classList.add("is-fallback");
                    activePill.title = `⚠️ Primary engine (${msg.primary_engine || 'Primary'}) offline — Running on Fallback (${currentModelDetail}).\nAuto-reconnecting in background... Click to configure.`;
                }
                const engineDot = document.getElementById("active-engine-dot");
                if (engineDot) engineDot.className = "status-dot pulse-fallback";
                const previewModelName = document.getElementById("preview-model-name");
                if (previewModelName) previewModelName.textContent = `Model: ${currentModelDetail} (⚠️ Backup)`;
            } else if (msg.type === "emergency_fallback_restored") {
                showToast(`✅ Primary engine connection restored! Reconnected to ${msg.primary_name || msg.primary_engine}.`, "success", 5000);
                const badge = document.getElementById("status-badge");
                if (badge) {
                    badge.textContent = "Live Captions Active";
                    badge.style.background = "rgba(16, 185, 129, 0.2)";
                    badge.style.color = "#34D399";
                }
                currentModelDetail = msg.primary_model_detail || msg.primary_name || msg.primary_engine;
                const badgeText = document.getElementById("active-engine-badge-text");
                if (badgeText) badgeText.textContent = currentModelDetail;
                const fallbackTag = document.getElementById("active-engine-fallback-tag");
                if (fallbackTag) fallbackTag.style.display = "none";
                const activePill = document.getElementById("active-engine-pill");
                if (activePill) {
                    activePill.classList.remove("is-fallback");
                    activePill.title = `Currently Active Speech Model: ${currentModelDetail}\nStatus: Running & Listening\nClick to configure in Audio & Engine settings.`;
                }
                const engineDot = document.getElementById("active-engine-dot");
                if (engineDot) engineDot.className = "status-dot pulse-active";
                const previewModelName = document.getElementById("preview-model-name");
                if (previewModelName) previewModelName.textContent = `Model: ${currentModelDetail}`;
            } else if (msg.type === "propresenter_lyrics_state" || msg.type === "presentation_status") {
                if (msg.current_slide_text !== undefined || msg.current_slide_label !== undefined || msg.is_lyrics_slide_active !== undefined) {
                    updatePresentationMonitor(msg);
                } else {
                    refreshPresentationMonitor();
                }
            }
        } catch (e) {}
    };

    controlWs.onerror = () => {
        resetVuMeterLevel();
        const previewMic = document.getElementById("preview-mic-indicator");
        if (previewMic) {
            previewMic.textContent = isRunning ? "🎙️ Mic: Reconnecting..." : "🎙️ Mic: Disconnected";
            previewMic.style.color = "#F59E0B";
        }
    };

    controlWs.onclose = () => {
        resetVuMeterLevel();
        const previewMic = document.getElementById("preview-mic-indicator");
        if (previewMic) {
            previewMic.textContent = isRunning ? "🎙️ Mic: Reconnecting..." : "🎙️ Mic: Disconnected";
            previewMic.style.color = "#F59E0B";
        }
        controlReconnectTimer = setTimeout(connectControlWs, Math.min(10000, (++controlReconnectAttempts) * 3000));
    };
}

let captionReconnectAttempts = 0;
let captionLastSeq = 0;
let captionLastFinalUtterance = 0;
function connectCaptionWs() {
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${protocol}//${window.location.host}/ws`;
    captionWs = new WebSocket(wsUrl);

    captionWs.onopen = () => { captionReconnectAttempts = 0; };
    captionWs.onmessage = (event) => {
        try {
            const data = JSON.parse(event.data);
            if (data.type === "snapshot") {
                // Show the most recent line from the replayed history, if any
                // Adopt the snapshot's high-water marks wholesale: it is the first
                // message on a fresh connection, so after a server restart
                // (seq/utterance ids reset to 1) stale old marks would otherwise
                // discard every new caption.
                captionLastSeq = 0;
                captionLastFinalUtterance = 0;
                const lines = data.lines || [];
                for (const l of lines) {
                    if (l && typeof l.seq === "number" && l.seq > captionLastSeq) captionLastSeq = l.seq;
                    if (l && typeof l.utterance_id === "number" && l.utterance_id > captionLastFinalUtterance) captionLastFinalUtterance = l.utterance_id;
                }
                const last = lines[lines.length - 1];
                if (last && last.text) previewFinal.textContent = last.text;
                previewInterim.textContent = "";
                return;
            }
            if (typeof data.seq === "number" && data.seq > 0) {
                if (data.seq <= captionLastSeq) return;
                captionLastSeq = data.seq;
            }
            if (!data.is_final && typeof data.utterance_id === "number" && data.utterance_id > 0
                && data.utterance_id <= captionLastFinalUtterance) return;
            if (data.is_final && typeof data.utterance_id === "number" && data.utterance_id > 0) {
                captionLastFinalUtterance = Math.max(captionLastFinalUtterance, data.utterance_id);
            }
            if (data.is_final) {
                if (!data.text?.trim()) {
                    previewInterim.textContent = "";
                    return;
                }
                triggerModelTranscribingActivity(data.text);
                let displayText = data.text;
                if (data.translated_text) {
                    displayText = `${data.text} (${data.translated_text})`;
                }
                previewFinal.textContent = displayText;
                previewInterim.textContent = "";
                if (data.replace_last) {
                    const list = document.getElementById("transcript-list");
                    const firstItem = list ? list.querySelector(".transcript-item") : null;
                    if (firstItem) {
                        firstItem.innerHTML = transcriptItemHtml("Just now", data);
                    } else {
                        appendTranscriptItem(data);
                    }
                } else {
                    appendTranscriptItem(data);
                }
            } else {
                triggerModelTranscribingActivity(data.text);
                const chkFinal = document.getElementById("overlay_final_only");
                if (chkFinal && chkFinal.checked) {
                    previewInterim.textContent = "";
                } else {
                    previewInterim.textContent = data.text;
                }
            }
        } catch (e) {}
    };

    captionWs.onclose = () => setTimeout(connectCaptionWs, Math.min(10000, (++captionReconnectAttempts) * 3000));
}

// Transcript History
async function loadTranscriptHistory() {
    const search = document.getElementById("transcript-search").value;
    try {
        const res = await fetch(`/api/transcript/history?search=${encodeURIComponent(search)}`);
        if (res.ok) {
            const data = await res.json();
            renderTranscriptList(data.history);
        }
    } catch (e) {}
}

// Shared markup for one transcript row. Server history entries provide
// {relative_time, text, is_censored}; live caption events provide {text, is_censored}.
function transcriptItemHtml(timeLabel, entry) {
    return `
        <span class="transcript-time">[${escapeHtml(timeLabel)}]</span>
        <span class="transcript-text">${escapeHtml(entry.text)}</span>
        ${entry.is_censored ? '<span title="This line was filtered" style="margin-left: 6px;">🛡️</span>' : ''}
    `;
}

function renderTranscriptList(entries) {
    const list = document.getElementById("transcript-list");
    if (!entries || entries.length === 0) {
        list.innerHTML = '<div class="empty-state">No transcript lines found.</div>';
        return;
    }

    list.innerHTML = entries.map(e => `
        <div class="transcript-item">${transcriptItemHtml(e.relative_time || "", e)}</div>
    `).join("");
}

const MAX_LIVE_TRANSCRIPT_ITEMS = 200;

function appendTranscriptItem(entry) {
    const list = document.getElementById("transcript-list");
    const empty = list.querySelector(".empty-state");
    if (empty) empty.remove();

    const div = document.createElement("div");
    div.className = "transcript-item";
    div.innerHTML = transcriptItemHtml("Just now", entry);
    list.prepend(div);

    // Cap DOM growth: a multi-hour service would otherwise accumulate
    // thousands of nodes in a dock that stays open all day.
    while (list.children.length > MAX_LIVE_TRANSCRIPT_ITEMS) {
        list.removeChild(list.lastChild);
    }
}

document.getElementById("transcript-search").addEventListener("input", () => {
    loadTranscriptHistory();
});

document.getElementById("btn-clear-transcript").addEventListener("click", async () => {
    if (confirm("Clear transcript history?")) {
        await fetch("/api/transcript/clear", { method: "POST" });
        loadTranscriptHistory();
        loadYouTubeChapters();
    }
});

// YouTube Chapters Handling
async function loadYouTubeChapters(forcedEngine = null) {
    checkSummaryStatus();
    const chaptersTextEl = document.getElementById("youtube-chapters-text");
    if (!chaptersTextEl) return;

    const engineEl = document.getElementById("select-chapter-engine");
    if (forcedEngine && engineEl) {
        engineEl.value = forcedEngine;
    }
    const engine = forcedEngine || (engineEl ? engineEl.value : "gemini");
    try {
        localStorage.setItem("voxstream_chapter_engine", engine);
    } catch (e) {}

    const anchorEl = document.getElementById("select-chapter-anchor");
    const intervalEl = document.getElementById("select-chapter-interval");
    const offsetEl = document.getElementById("input-chapter-offset");
    const formatEl = document.getElementById("select-chapter-format");
    const badgeEl = document.getElementById("youtube-chapters-badge");
    const countEl = document.getElementById("youtube-chapters-char-count");

    const anchor = anchorEl ? anchorEl.value : "first_speech";
    const interval = intervalEl ? intervalEl.value : "45";
    const offset = offsetEl ? (parseFloat(offsetEl.value) || 0) : 0;
    const format = formatEl ? formatEl.value : "hhmmss";

    const modelEl = document.getElementById("select-summary-model");
    const model = modelEl ? modelEl.value : "gemini-3.8-flash";

    try {
        const url = `/api/transcript/chapters?anchor=${encodeURIComponent(anchor)}&min_interval=${encodeURIComponent(interval)}&offset=${encodeURIComponent(offset)}&format=${encodeURIComponent(format)}&engine=${encodeURIComponent(engine)}&model=${encodeURIComponent(model)}`;
        const res = await fetch(url);
        if (res.ok) {
            const data = await res.json();
            chaptersTextEl.value = data.formatted || "00:00:00 - Introduction & Welcome";
            
            const isGemini = data.provider_used === "gemini" || data.provider_used === "ai";
            const engineLabel = isGemini ? "Gemini AI" : "Offline Heuristics";

            // Update YouTube Compliance Badge
            if (badgeEl) {
                if (data.youtube_compliant) {
                    if (isGemini) {
                        badgeEl.textContent = `✨ Gemini AI Ready (${data.count} Chapters)`;
                        badgeEl.style.background = "rgba(99, 102, 241, 0.18)";
                        badgeEl.style.color = "#818CF8";
                        badgeEl.style.border = "1px solid rgba(99, 102, 241, 0.4)";
                    } else {
                        badgeEl.textContent = `⚡ Offline Ready (${data.count} Chapters)`;
                        badgeEl.style.background = "rgba(16, 185, 129, 0.15)";
                        badgeEl.style.color = "#10B981";
                        badgeEl.style.border = "1px solid rgba(16, 185, 129, 0.35)";
                    }
                } else {
                    badgeEl.textContent = `⚠️ YouTube requires ≥ 3 chapters (${data.count} found via ${engineLabel})`;
                    badgeEl.style.background = "rgba(245, 158, 11, 0.15)";
                    badgeEl.style.color = "#F59E0B";
                    badgeEl.style.border = "1px solid rgba(245, 158, 11, 0.35)";
                }
            }

            // Update line count
            if (countEl) {
                const lines = (chaptersTextEl.value || "").split("\n").filter(l => l.trim().length > 0);
                countEl.textContent = `${lines.length} chapter${lines.length === 1 ? "" : "s"} (${engineLabel})`;
            }
            return data;
        }
    } catch (e) {
        console.debug("Could not query chapters:", e);
    }
}

// Restore saved chapter engine preference if available
try {
    const savedChapterEngine = localStorage.getItem("voxstream_chapter_engine");
    const chapterEngineEl = document.getElementById("select-chapter-engine");
    if (savedChapterEngine && chapterEngineEl) {
        chapterEngineEl.value = savedChapterEngine;
    }
} catch (e) {}

// Restore saved summary/chapter Gemini model preference if available
try {
    let savedSummaryModel = localStorage.getItem("voxstream_summary_model");
    if (["gemini-2.0-flash", "gemini-2.0-flash-001", "gemini-1.5-flash", "gemini-2.5-flash", "gemini-3.6-flash"].includes(savedSummaryModel)) {
        savedSummaryModel = "gemini-3.8-flash";
        localStorage.setItem("voxstream_summary_model", "gemini-3.8-flash");
    }
    const summaryModelEl = document.getElementById("select-summary-model");
    if (savedSummaryModel && summaryModelEl) {
        summaryModelEl.value = savedSummaryModel;
    }
} catch (e) {}

const summaryModelEl = document.getElementById("select-summary-model");
if (summaryModelEl) {
    summaryModelEl.addEventListener("change", async (e) => {
        try {
            localStorage.setItem("voxstream_summary_model", e.target.value);
        } catch (err) {}
        const chapterEngine = document.getElementById("select-chapter-engine")?.value;
        if (chapterEngine === "gemini") {
            await loadYouTubeChapters();
            showToast("🔄 Chapter markers updated with new Gemini model!", "info", 1500);
        }
    });
}

// Re-generate chapters on control adjustments
["select-chapter-engine", "select-chapter-anchor", "select-chapter-interval", "select-chapter-format"].forEach(id => {
    const el = document.getElementById(id);
    if (el) {
        el.addEventListener("change", async () => {
            await loadYouTubeChapters();
            showToast("🔄 Chapter markers recalculated!", "info", 1500);
        });
    }
});

const offsetInput = document.getElementById("input-chapter-offset");
if (offsetInput) {
    let offsetTimeout = null;
    offsetInput.addEventListener("input", () => {
        clearTimeout(offsetTimeout);
        offsetTimeout = setTimeout(async () => {
            await loadYouTubeChapters();
            showToast("⏱️ Preshow offset applied!", "info", 1500);
        }, 500);
    });
}

// Live line counter when user edits chapter text directly
const chaptersTextarea = document.getElementById("youtube-chapters-text");
if (chaptersTextarea) {
    chaptersTextarea.addEventListener("input", () => {
        const countEl = document.getElementById("youtube-chapters-char-count");
        const badgeEl = document.getElementById("youtube-chapters-badge");
        if (countEl) {
            const lines = (chaptersTextarea.value || "").split("\n").filter(l => l.trim().length > 0);
            countEl.textContent = `${lines.length} chapter${lines.length === 1 ? "" : "s"} (edited)`;
            
            if (badgeEl) {
                const validTimecodes = lines.filter(l => /^\s*\d+:\d+/.test(l));
                if (validTimecodes.length >= 3 && /^\s*0{1,2}:00/.test(lines[0] || "")) {
                    badgeEl.textContent = `✅ YouTube Ready (${validTimecodes.length} Chapters)`;
                    badgeEl.style.background = "rgba(16, 185, 129, 0.15)";
                    badgeEl.style.color = "#10B981";
                    badgeEl.style.border = "1px solid rgba(16, 185, 129, 0.35)";
                } else {
                    badgeEl.textContent = `⚠️ YouTube requires ≥ 3 chapters starting at 00:00 (${validTimecodes.length} valid)`;
                    badgeEl.style.background = "rgba(245, 158, 11, 0.15)";
                    badgeEl.style.color = "#F59E0B";
                    badgeEl.style.border = "1px solid rgba(245, 158, 11, 0.35)";
                }
            }
        }
    });
}

const btnRefreshChapters = document.getElementById("btn-refresh-chapters");
if (btnRefreshChapters) {
    btnRefreshChapters.addEventListener("click", async () => {
        await loadYouTubeChapters();
        showToast("🔄 YouTube chapter markers refreshed!", "info", 2000);
    });
}

const btnCopyChapters = document.getElementById("btn-copy-chapters");
if (btnCopyChapters) {
    btnCopyChapters.addEventListener("click", async () => {
        const chaptersTextEl = document.getElementById("youtube-chapters-text");
        if (chaptersTextEl && chaptersTextEl.value) {
            try {
                await navigator.clipboard.writeText(chaptersTextEl.value);
                showToast("📋 YouTube chapters copied to clipboard!", "success", 3000);
            } catch (err) {
                chaptersTextEl.select();
                document.execCommand("copy");
                showToast("📋 YouTube chapters copied to clipboard!", "success", 3000);
            }
        }
    });
}

const btnDownloadChapters = document.getElementById("btn-download-chapters");
if (btnDownloadChapters) {
    btnDownloadChapters.addEventListener("click", () => {
        const chaptersTextEl = document.getElementById("youtube-chapters-text");
        if (!chaptersTextEl || !chaptersTextEl.value.trim()) {
            showToast("No chapters to download yet.", "warning", 2000);
            return;
        }
        const text = chaptersTextEl.value.trim();
        const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
        const now = new Date();
        const dateStr = now.toISOString().slice(0, 10);
        const fileName = `youtube_chapters_${dateStr}.txt`;

        const link = document.createElement("a");
        link.href = URL.createObjectURL(blob);
        link.download = fileName;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        URL.revokeObjectURL(link.href);
        showToast(`💾 Downloaded ${fileName}!`, "success", 3000);
    });
}

// --- Dual Engine Chapter Generation (Gemini AI vs Offline Heuristics) ---
const btnGenerateAIChapters = document.getElementById("btn-generate-ai-chapters");
if (btnGenerateAIChapters) {
    btnGenerateAIChapters.addEventListener("click", async () => {
        const origText = btnGenerateAIChapters.innerHTML;
        btnGenerateAIChapters.innerHTML = "✨ Analyzing with Gemini...";
        btnGenerateAIChapters.disabled = true;

        const engineEl = document.getElementById("select-chapter-engine");
        if (engineEl) engineEl.value = "gemini";

        try {
            const data = await loadYouTubeChapters("gemini");
            if (data && (data.provider_used === "gemini" || data.provider_used === "ai")) {
                showToast(`✨ Generated ${data.count || 0} smart chapters with Gemini AI!`, "success", 3000);
            } else {
                showToast(`⚡ Generated ${data?.count || 0} chapters (fallback to offline heuristics)`, "info", 3000);
            }
        } catch (err) {
            console.error("AI chapter generation failed:", err);
            showToast("Failed to generate AI chapters.", "error", 3000);
        } finally {
            btnGenerateAIChapters.innerHTML = origText;
            btnGenerateAIChapters.disabled = false;
        }
    });
}

const btnGenerateHeuristicChapters = document.getElementById("btn-generate-heuristic-chapters");
if (btnGenerateHeuristicChapters) {
    btnGenerateHeuristicChapters.addEventListener("click", async () => {
        const origText = btnGenerateHeuristicChapters.innerHTML;
        btnGenerateHeuristicChapters.innerHTML = "⚡ Calculating...";
        btnGenerateHeuristicChapters.disabled = true;

        const engineEl = document.getElementById("select-chapter-engine");
        if (engineEl) engineEl.value = "heuristic";

        try {
            const data = await loadYouTubeChapters("heuristic");
            showToast(`⚡ Generated ${data?.count || 0} offline heuristic chapters!`, "success", 2500);
        } catch (err) {
            console.error("Offline chapter generation failed:", err);
            showToast("Failed to generate offline chapters.", "error", 3000);
        } finally {
            btnGenerateHeuristicChapters.innerHTML = origText;
            btnGenerateHeuristicChapters.disabled = false;
        }
    });
}

// --- AI Sermon Summary & Bulletin Recap ---
let currentSummaryData = null;

const btnGenerateSummary = document.getElementById("btn-generate-summary");
if (btnGenerateSummary) {
    btnGenerateSummary.addEventListener("click", async () => {
        const loadingEl = document.getElementById("summary-loading");
        const previewEl = document.getElementById("summary-preview");
        const actionBarEl = document.getElementById("summary-action-bar");
        const badgeEl = document.getElementById("summary-provider-badge");
        const provider = document.getElementById("select-summary-provider")?.value || "auto";
        const model = document.getElementById("select-summary-model")?.value || "gemini-3.8-flash";

        const origBtnText = btnGenerateSummary.innerHTML;
        btnGenerateSummary.innerHTML = "✨ Generating...";
        btnGenerateSummary.disabled = true;

        if (loadingEl) loadingEl.style.display = "block";
        if (previewEl) previewEl.style.display = "none";
        if (actionBarEl) actionBarEl.style.display = "none";

        try {
            const resp = await fetch("/api/transcript/summary", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ provider: provider, model: model }),
            });
            if (!resp.ok) {
                throw new Error(`HTTP ${resp.status}`);
            }
            const data = await resp.json();
            currentSummaryData = data;

            if (badgeEl) {
                badgeEl.textContent = `✨ ${(data.provider_used || "READY").toUpperCase()}`;
                badgeEl.style.background = "rgba(16, 185, 129, 0.15)";
                badgeEl.style.color = "#10B981";
                badgeEl.style.border = "1px solid rgba(16, 185, 129, 0.35)";
            }

            // Render Preview HTML
            if (previewEl) {
                let html = `
                    <div style="margin-bottom: 14px;">
                        <h3 style="margin: 0 0 6px 0; color: #F8FAFC; font-size: 18px;">📖 ${escapeHtml(data.title || "Sunday Sermon Message")}</h3>
                        <div style="display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 10px;">
                `;

                if (data.scriptures && data.scriptures.length > 0) {
                    data.scriptures.forEach(s => {
                        html += `<span class="badge" style="background: rgba(99, 102, 241, 0.2); color: #A5B4FC; border: 1px solid rgba(99, 102, 241, 0.3); font-size: 11px; padding: 2px 8px; border-radius: 4px;">📜 ${escapeHtml(s)}</span>`;
                    });
                }

                html += `
                        </div>
                        <div style="background: rgba(255, 255, 255, 0.04); border-left: 3px solid #8B5CF6; padding: 8px 12px; border-radius: 0 6px 6px 0; margin-bottom: 14px;">
                            <strong style="color: #C084FC; font-size: 12px; text-transform: uppercase; letter-spacing: 0.05em; display: block;">The Big Idea:</strong>
                            <div style="color: #E2E8F0; font-size: 13.5px; margin-top: 2px;">${escapeHtml(data.big_idea || "")}</div>
                        </div>
                `;

                if (data.overview) {
                    html += `
                        <div style="background: rgba(99, 102, 241, 0.05); border: 1px solid rgba(99, 102, 241, 0.18); border-radius: 6px; padding: 12px 14px; margin-bottom: 14px; line-height: 1.6; color: #E2E8F0; font-size: 13px;">
                            <strong style="color: #A5B4FC; font-size: 11.5px; text-transform: uppercase; letter-spacing: 0.05em; display: block; margin-bottom: 4px;">📝 Message Overview:</strong>
                            <div>${escapeHtml(data.overview).replace(/\n/g, "<br>")}</div>
                        </div>
                    `;
                }

                html += `</div>`;

                if (data.key_points && data.key_points.length > 0) {
                    html += `<h4 style="margin: 14px 0 8px 0; color: #94A3B8; font-size: 12px; text-transform: uppercase; letter-spacing: 0.05em;">📌 Key Teaching Points:</h4><ul style="margin: 0 0 14px 0; padding-left: 20px;">`;
                    data.key_points.forEach(p => {
                        const scripBadge = p.scripture ? ` <span style="color: #818CF8; font-size: 11px;">(${escapeHtml(p.scripture)})</span>` : "";
                        const appLine = p.practical_application ? `<div style="color: #34D399; font-size: 12px; margin-top: 3px;">💡 <strong>Application:</strong> ${escapeHtml(p.practical_application)}</div>` : "";
                        html += `
                            <li style="margin-bottom: 10px;">
                                <strong style="color: #F1F5F9;">[${escapeHtml(p.timecode || "")}] ${escapeHtml(p.title || "")}</strong>${scripBadge}
                                ${p.description ? `<div style="color: #CBD5E1; font-size: 12.5px; margin-top: 2px; line-height: 1.5;">${escapeHtml(p.description)}</div>` : ""}
                                ${appLine}
                            </li>
                        `;
                    });
                    html += `</ul>`;
                }

                if (data.action_steps && data.action_steps.length > 0) {
                    html += `<h4 style="margin: 14px 0 8px 0; color: #34D399; font-size: 12px; text-transform: uppercase; letter-spacing: 0.05em;">🎯 Life Applications &amp; Weekly Steps:</h4><ol style="margin: 0 0 14px 0; padding-left: 20px;">`;
                    data.action_steps.forEach(step => {
                        html += `<li style="margin-bottom: 4px; color: #E2E8F0; font-size: 12.5px;">${escapeHtml(step)}</li>`;
                    });
                    html += `</ol>`;
                }

                if (data.quotes && data.quotes.length > 0) {
                    html += `<h4 style="margin: 14px 0 8px 0; color: #94A3B8; font-size: 12px; text-transform: uppercase; letter-spacing: 0.05em;">💬 Notable Quotes:</h4>`;
                    data.quotes.forEach(q => {
                        html += `<blockquote style="margin: 0 0 8px 0; border-left: 2px solid #EC4899; padding-left: 10px; color: #CBD5E1; font-style: italic;">${escapeHtml(q)}</blockquote>`;
                    });
                }

                if (data.discussion_questions && data.discussion_questions.length > 0) {
                    html += `<h4 style="margin: 14px 0 8px 0; color: #94A3B8; font-size: 12px; text-transform: uppercase; letter-spacing: 0.05em;">🤝 Small Group Questions:</h4><ol style="margin: 0; padding-left: 20px;">`;
                    data.discussion_questions.forEach(q => {
                        html += `<li style="margin-bottom: 4px; color: #E2E8F0;">${escapeHtml(q)}</li>`;
                    });
                    html += `</ol>`;
                }

                previewEl.innerHTML = html;
            }

            if (actionBarEl) actionBarEl.style.display = data.provider_used === "none" ? "none" : "flex";
            if (data.provider_used === "none") {
                showToast("ℹ️ No spoken transcript recorded yet. Speak into your mic or record audio to generate a summary.", "warning", 3500);
            } else {
                showToast(`📖 Sermon recap generated via ${(data.provider_used || "engine").toUpperCase()}!`, "success", 3000);
            }
        } catch (err) {
            console.error("Sermon summary generation failed:", err);
            showToast("Failed to generate sermon summary. Please check speech transcript.", "error", 3000);
            if (previewEl) {
                previewEl.innerHTML = `<div style="color: #EF4444; padding: 12px; text-align: center;">Error generating summary. Ensure at least a few spoken sentences have been recorded.</div>`;
            }
        } finally {
            if (loadingEl) loadingEl.style.display = "none";
            if (previewEl) previewEl.style.display = "block";
            btnGenerateSummary.innerHTML = origBtnText;
            btnGenerateSummary.disabled = false;
        }
    });
}

// Summary Action Buttons
const copyHelper = async (text, successMsg) => {
    if (!text) {
        showToast("No summary content to copy.", "warning", 2000);
        return;
    }
    try {
        await navigator.clipboard.writeText(text);
        showToast(successMsg, "success", 3000);
    } catch (e) {
        showToast("Clipboard access failed.", "error", 2000);
    }
};

document.getElementById("btn-copy-summary-markdown")?.addEventListener("click", () => {
    if (currentSummaryData) copyHelper(currentSummaryData.markdown, "📋 Full recap copied to clipboard (Markdown)!");
});

document.getElementById("btn-copy-summary-youtube")?.addEventListener("click", () => {
    if (currentSummaryData) copyHelper(currentSummaryData.youtube_description, "📋 YouTube description block copied to clipboard!");
});

document.getElementById("btn-copy-summary-bulletin")?.addEventListener("click", () => {
    if (currentSummaryData) copyHelper(currentSummaryData.bulletin_text, "📋 Bulletin outline copied to clipboard!");
});

document.getElementById("btn-print-bulletin-summary")?.addEventListener("click", () => {
    if (!currentSummaryData) {
        showToast("No summary generated yet. Click 'Generate AI Summary' first.", "warning", 3000);
        return;
    }
    const title = currentSummaryData.title || "Sermon Summary & Bulletin Outline";
    const keyTakeaways = currentSummaryData.key_takeaways || [];
    const scriptures = currentSummaryData.scriptures_referenced || [];
    const outline = currentSummaryData.bulletin_text || currentSummaryData.markdown || "";

    const printWindow = window.open("", "_blank", "width=800,height=900");
    if (!printWindow) {
        showToast("Popup blocked. Please allow popups to print bulletin.", "error");
        return;
    }
    printWindow.document.write(`
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="utf-8">
            <title>${escapeHtml(title)}</title>
            <style>
                body { font-family: 'Segoe UI', system-ui, -apple-system, sans-serif; padding: 40px; color: #1e293b; line-height: 1.6; max-width: 720px; margin: 0 auto; }
                h1 { font-size: 24px; color: #0f172a; border-bottom: 2px solid #e2e8f0; padding-bottom: 8px; margin-bottom: 16px; }
                h2 { font-size: 16px; color: #334155; margin-top: 24px; margin-bottom: 8px; text-transform: uppercase; letter-spacing: 0.5px; }
                p { margin: 0 0 12px 0; }
                ul { margin: 0 0 16px 0; padding-left: 20px; }
                li { margin-bottom: 6px; }
                .meta { color: #64748b; font-size: 13px; margin-bottom: 24px; }
                .scriptures { background: #f8fafc; border-left: 4px solid #f59e0b; padding: 10px 14px; border-radius: 4px; font-weight: 500; }
                .outline { white-space: pre-wrap; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 16px; font-size: 14px; }
                @media print {
                    body { padding: 0; }
                    .no-print { display: none; }
                }
            </style>
        </head>
        <body>
            <div class="no-print" style="margin-bottom: 20px; text-align: right;">
                <button onclick="window.print()" style="padding: 8px 18px; font-size: 14px; font-weight: 600; background: #3b82f6; color: #fff; border: none; border-radius: 6px; cursor: pointer;">🖨️ Print Now</button>
            </div>
            <h1>${escapeHtml(title)}</h1>
            <div class="meta">Generated by VoxStream Live Captions • ${new Date().toLocaleDateString(undefined, { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' })}</div>
            ${scriptures.length > 0 ? `<h2>📖 Scripture References</h2><div class="scriptures">${scriptures.map(s => escapeHtml(s)).join(' • ')}</div>` : ''}
            ${keyTakeaways.length > 0 ? `<h2>✨ Key Takeaways</h2><ul>${keyTakeaways.map(t => `<li>${escapeHtml(t)}</li>`).join('')}</ul>` : ''}
            <h2>📋 Bulletin Outline & Notes</h2>
            <div class="outline">${escapeHtml(outline)}</div>
        </body>
        </html>
    `);
    printWindow.document.close();
    printWindow.focus();
});

document.getElementById("btn-download-summary")?.addEventListener("click", () => {
    if (!currentSummaryData || !currentSummaryData.markdown) {
        showToast("No summary to download yet.", "warning", 2000);
        return;
    }
    const text = currentSummaryData.markdown;
    const blob = new Blob([text], { type: "text/markdown;charset=utf-8" });
    const now = new Date();
    const dateStr = now.toISOString().slice(0, 10);
    const fileName = `sermon_summary_${dateStr}.md`;

    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = fileName;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(link.href);
    showToast(`💾 Downloaded ${fileName}!`, "success", 3000);
});

async function checkSummaryStatus() {
    try {
        const resp = await fetch("/api/transcript/summary/status");
        if (resp.ok) {
            const data = await resp.json();
            const badgeEl = document.getElementById("summary-provider-badge");
            if (badgeEl) {
                if (data.gemini_available) {
                    badgeEl.textContent = "✨ Gemini Flash Ready";
                    badgeEl.style.background = "rgba(16, 185, 129, 0.15)";
                    badgeEl.style.color = "#10B981";
                    badgeEl.style.border = "1px solid rgba(16, 185, 129, 0.35)";
                } else {
                    badgeEl.textContent = "⚡ Offline Engine Ready";
                    badgeEl.style.background = "rgba(99, 102, 241, 0.15)";
                    badgeEl.style.color = "#818CF8";
                    badgeEl.style.border = "1px solid rgba(99, 102, 241, 0.35)";
                }
            }
            const promptEl = document.getElementById("summary-gemini-key-prompt");
            if (promptEl) {
                promptEl.style.display = data.gemini_available ? "none" : "block";
            }
        }
    } catch (e) {
        console.debug("Could not query summary status:", e);
    }
}

function escapeHtml(str) {
    if (str === null || str === undefined) return "";
    return String(str)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#039;");
}

// --- Speech Engine Benchmark & Rankings (Church Sermon Stress Test) ---
let cachedBenchmarkData = null;

async function loadBenchmarkRankings() {
    const tbody = document.getElementById("benchmark-rankings-tbody");
    if (!tbody) return;

    try {
        const resp = await fetch("/api/engine/benchmark");
        if (!resp.ok) {
            tbody.innerHTML = '<tr><td colspan="7" style="padding: 20px; text-align: center; color: var(--text-muted);">Benchmark rankings not available.</td></tr>';
            return;
        }
        const data = await resp.json();
        cachedBenchmarkData = data;
        const activeEng = (currentAppStatus && (currentAppStatus.engine || currentAppStatus.engine_name)) ||
                          (currentConfig && currentConfig.general && currentConfig.general.engine) ||
                          "local_whisper";
        renderBenchmarkRankings(data, activeEng);
    } catch (e) {
        console.warn("Failed to load benchmark rankings:", e);
        tbody.innerHTML = '<tr><td colspan="7" style="padding: 20px; text-align: center; color: var(--text-muted);">Error loading rankings.</td></tr>';
    }
}

function renderBenchmarkRankings(data, activeEngineId) {
    const tbody = document.getElementById("benchmark-rankings-tbody");
    if (!tbody || !data || !data.rankings) return;

    const currentEngine = (activeEngineId || (currentConfig && currentConfig.general && currentConfig.general.engine) || "local_whisper").toLowerCase();
    const activeWhisperModel = (document.getElementById("whisper_model")?.value || (currentConfig && currentConfig.local_whisper && currentConfig.local_whisper.model_size) || "base.en").toLowerCase();

    tbody.innerHTML = data.rankings.map(e => {
        let isMatch = false;
        if (e.engine_id.toLowerCase() === currentEngine) {
            if (currentEngine === "local_whisper") {
                const spec = (e.model_spec || "").toLowerCase();
                if (spec.includes("distil-large-v3")) {
                    isMatch = activeWhisperModel.includes("distil-large-v3");
                } else if (spec.includes("large-v3-turbo")) {
                    isMatch = activeWhisperModel.includes("large-v3-turbo");
                } else if (spec.includes("base.en")) {
                    isMatch = activeWhisperModel.includes("base.en") || (!activeWhisperModel.includes("distil-large-v3") && !activeWhisperModel.includes("large-v3-turbo"));
                } else {
                    isMatch = spec.includes(activeWhisperModel);
                }
            } else {
                isMatch = true;
            }
        }

        const rankMedals = { 1: "🥇", 2: "🥈", 3: "🥉" };
        const medal = rankMedals[e.rank] || `#${e.rank}`;
        
        const accuracyColor = e.overall_accuracy_pct >= 95 ? "#10B981" : (e.overall_accuracy_pct >= 90 ? "#60A5FA" : "#F59E0B");
        const privacyBadge = e.privacy.includes("100% Offline") 
            ? '<span style="background: rgba(16, 185, 129, 0.12); color: #10B981; border: 1px solid rgba(16, 185, 129, 0.3); padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 600;">🔒 Offline</span>'
            : '<span style="background: rgba(99, 102, 241, 0.12); color: #818CF8; border: 1px solid rgba(99, 102, 241, 0.3); padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 600;">☁️ Cloud</span>';

        const actionBtn = isMatch
            ? `<span style="background: rgba(16, 185, 129, 0.18); color: #10B981; border: 1px solid #10B981; padding: 4px 10px; border-radius: 6px; font-size: 11px; font-weight: 700; display: inline-flex; align-items: center; gap: 5px;">
                 <span style="display:inline-block;width:6px;height:6px;border-radius:50%;background:#10B981;"></span> Active
               </span>`
            : `<button class="btn btn-secondary btn-sm" onclick="selectEngineFromLeaderboard('${e.engine_id}', '${escapeHtml(e.model_spec || '')}')" style="padding: 4px 10px; font-size: 11px; border-radius: 6px; cursor: pointer;">
                 Select
               </button>`;

        return `
            <tr style="border-bottom: 1px solid rgba(255, 255, 255, 0.05); ${isMatch ? 'background: rgba(99, 102, 241, 0.08);' : ''}">
                <td style="padding: 12px 10px; font-weight: 700; font-size: 14px; white-space: nowrap;">
                    <span style="display: inline-flex; align-items: center; gap: 4px;">${medal} <span style="font-size: 11px; color: var(--text-muted);">(${e.composite_score} pts)</span></span>
                </td>
                <td style="padding: 12px 10px;">
                    <div style="font-weight: 700; color: var(--text-main); font-size: 13.5px;">${escapeHtml(e.engine_name)}</div>
                    <div style="font-size: 11px; color: var(--text-muted); font-family: monospace;">${escapeHtml(e.model_spec)}</div>
                </td>
                <td style="padding: 12px 10px;">
                    <div style="display: flex; align-items: center; gap: 8px;">
                        <div style="font-weight: 700; color: ${accuracyColor}; font-size: 13px;">${e.overall_accuracy_pct}%</div>
                        <div style="flex: 1; min-width: 50px; max-width: 80px; height: 5px; background: rgba(255,255,255,0.1); border-radius: 3px; overflow: hidden;">
                            <div style="width: ${e.overall_accuracy_pct}%; height: 100%; background: ${accuracyColor}; border-radius: 3px;"></div>
                        </div>
                    </div>
                    <div style="font-size: 10.5px; color: var(--text-muted);">WER: ${e.overall_wer}</div>
                </td>
                <td style="padding: 12px 10px; font-size: 12px;">
                    <div style="font-weight: 600; color: var(--text-main);">${e.avg_latency_ms}ms</div>
                    <div style="font-size: 10.5px; color: var(--text-muted);">${e.avg_rtf}x RTF</div>
                </td>
                <td style="padding: 12px 10px;">
                    ${privacyBadge}
                </td>
                <td style="padding: 12px 10px; font-size: 12px; color: #E2E8F0; max-width: 280px; line-height: 1.35;">
                    ${escapeHtml(e.church_fit_summary)}
                </td>
                <td style="padding: 12px 10px; text-align: right; white-space: nowrap;">
                    ${actionBtn}
                </td>
            </tr>
        `;
    }).join("");
}

async function selectEngineFromLeaderboard(engineId, modelSpec) {
    const engineSelect = document.getElementById("engine_select");
    if (engineSelect) {
        engineSelect.value = engineId;
        engineSelect.dispatchEvent(new Event("change"));
    }

    let selectedWhisperModel = null;
    if (engineId === "local_whisper" && modelSpec) {
        const whisperModel = document.getElementById("whisper_model");
        if (whisperModel) {
            const spec = modelSpec.toLowerCase();
            if (spec.includes("distil-large-v3")) selectedWhisperModel = "distil-large-v3";
            else if (spec.includes("large-v3-turbo")) selectedWhisperModel = "large-v3-turbo";
            else if (spec.includes("base.en")) selectedWhisperModel = "base.en";
            if (selectedWhisperModel) {
                whisperModel.value = selectedWhisperModel;
                whisperModel.dispatchEvent(new Event("change"));
            }
        }
    }

    if (engineId === "gemini_live") {
        const keyInput = document.getElementById("gemini_api_key");
        const hasKey = keyInput && keyInput.value && keyInput.value.trim() && keyInput.value.trim() !== "•••";
        const hasConfigKey = currentConfig && currentConfig.gemini_live && currentConfig.gemini_live.api_key;
        if (!hasKey && !hasConfigKey) {
            showToast("🔑 Gemini 3.5 Live requires a Google AI Studio API key. Please enter your key below.", "warning", 6000);
            const geminiSection = document.getElementById("engine-fields-gemini") || document.getElementById("gemini_api_key");
            if (geminiSection) {
                geminiSection.scrollIntoView({ behavior: "smooth", block: "center" });
                if (keyInput) keyInput.focus();
            }
            return;
        }
    } else if (engineId === "bandwidth") {
        const keyInput = document.getElementById("bandwidth_api_key");
        const hasKey = keyInput && keyInput.value && keyInput.value.trim() && keyInput.value.trim() !== "•••";
        const hasConfigKey = currentConfig && currentConfig.bandwidth && currentConfig.bandwidth.api_key;
        if (!hasKey && !hasConfigKey) {
            showToast("🔑 Bandwidth Labs requires an API key. Please enter your key below.", "warning", 6000);
            const bwSection = document.getElementById("engine-fields-bandwidth") || document.getElementById("bandwidth_api_key");
            if (bwSection) {
                bwSection.scrollIntoView({ behavior: "smooth", block: "center" });
                if (keyInput) keyInput.focus();
            }
            return;
        }
    }

    showToast(`🔄 Switching recognition engine to ${engineId}...`, "info", 3000);
    const payload = {
        general: {
            engine: engineId
        }
    };
    if (engineId === "local_whisper" && selectedWhisperModel) {
        payload.local_whisper = {
            model_size: selectedWhisperModel
        };
    }
    await saveConfigPayload(payload, `Switched engine to ${engineId}!`);
    if (cachedBenchmarkData) {
        renderBenchmarkRankings(cachedBenchmarkData, engineId);
    }
}

// --- Software Updater Engine ---
let currentUpdateStatus = null;
let isCheckingUpdates = false;

function renderUpdateUI(status) {
    if (!status) return;
    const versionEl = document.getElementById("updater-version-info");
    const currentV = status.current_version || "1.1.0";
    const latestV = status.latest_version || currentV;
    const currentC = status.current_commit ? ` (${status.current_commit})` : "";
    if (versionEl) {
        versionEl.textContent = `Current: v${currentV}${currentC}`;
    }
    const footerVerEl = document.getElementById("footerAppVersion");
    if (footerVerEl && status.current_version) {
        footerVerEl.textContent = `v${currentV}${currentC}`;
        if (currentC) footerVerEl.dataset.hasCommit = "1";
    }

    const headerBadge = document.getElementById("btn-header-update");
    const banner = document.getElementById("updater-status-banner");
    const bannerText = document.getElementById("updater-banner-text");

    if (status.update_available) {
        const updateType = (status.update_type || "minor").toLowerCase();
        let typeBadge = "";
        if (updateType === "major") {
            typeBadge = '<span style="background:rgba(239,68,68,0.2);color:#FCA5A5;border:1px solid rgba(239,68,68,0.4);padding:1px 6px;border-radius:4px;font-size:10px;font-weight:700;">MAJOR UPDATE</span>';
        } else if (updateType === "minor") {
            typeBadge = '<span style="background:rgba(56,189,248,0.2);color:#7DD3FC;border:1px solid rgba(56,189,248,0.4);padding:1px 6px;border-radius:4px;font-size:10px;font-weight:700;">MEDIUM UPDATE</span>';
        } else if (updateType === "patch") {
            typeBadge = '<span style="background:rgba(16,185,129,0.2);color:#A7F3D0;border:1px solid rgba(16,185,129,0.4);padding:1px 6px;border-radius:4px;font-size:10px;font-weight:700;">PATCH</span>';
        }

        if (headerBadge) {
            headerBadge.style.display = "inline-flex";
            const targetLabel = (latestV !== currentV) ? `v${latestV}` : (status.latest_commit || "New");
            headerBadge.innerHTML = `<span>🚀 Update Available (${escapeHtml(targetLabel)})</span>`;
        }
        if (banner) {
            banner.style.display = "block";
        }
        if (bannerText) {
            const commitMsg = escapeHtml(status.commit_message || "Latest enhancements, bug fixes, and improvements");
            const commitAuthor = status.commit_author ? ` • by ${escapeHtml(status.commit_author)}` : "";
            const commitHash = escapeHtml(status.latest_commit || "");
            const versionTransition = (latestV !== currentV)
                ? `v${escapeHtml(currentV)} ➔ <strong style="color: #A7F3D0; font-size: 13px;">v${escapeHtml(latestV)}</strong>`
                : `<code style="background: rgba(16, 185, 129, 0.2); color: #A7F3D0; padding: 1px 6px; border-radius: 4px; font-size: 11px;">${commitHash}</code>`;

            bannerText.innerHTML = `
                <div style="font-weight: 700; display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
                    <span>✨ New Update Available:</span>
                    <span>${versionTransition}</span>
                    ${typeBadge}
                </div>
                <div style="font-size: 11.5px; opacity: 0.9; margin-top: 3px; max-width: 460px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;" title="${commitMsg}">
                    ${commitMsg}${commitAuthor}
                </div>
            `;
        }
    } else {
        if (headerBadge) headerBadge.style.display = "none";
        if (banner) banner.style.display = "none";
    }
}

async function loadUpdateStatus(force = false) {
    if (isCheckingUpdates) return;
    isCheckingUpdates = true;

    const btnCheck = document.getElementById("btn-check-updates");
    const spinner = document.getElementById("check-updates-spinner");
    const label = document.getElementById("check-updates-label");

    if (force) {
        if (btnCheck) btnCheck.disabled = true;
        if (spinner) spinner.style.display = "inline-block";
        if (label) label.textContent = "Checking...";
    }

    try {
        const url = force ? "/api/updater/check" : "/api/updater/status";
        const method = force ? "POST" : "GET";
        const res = await fetch(url, { method });
        if (res.ok) {
            const data = await res.json();
            currentUpdateStatus = data;
            renderUpdateUI(data);
            if (force) {
                if (data.update_available) {
                    showToast(`🚀 Update found: ${data.latest_commit || 'New version'}!`, "success", 4000);
                } else {
                    showToast("✅ VoxStream is up to date!", "info", 3000);
                }
            }
        } else if (force) {
            showToast("⚠️ Could not check for updates. Check server logs or internet connection.", "warning", 4000);
        }
    } catch (err) {
        console.debug("Update check error:", err);
        if (force) {
            showToast("⚠️ Error checking updates: " + err.message, "error", 4000);
        }
    } finally {
        isCheckingUpdates = false;
        if (force) {
            if (btnCheck) btnCheck.disabled = false;
            if (spinner) spinner.style.display = "none";
            if (label) label.textContent = "Check for Updates";
        }
    }
}

function handleUpdaterProgress(message) {
    const updateModal = document.getElementById("update-modal");
    if (updateModal) {
        updateModal.style.display = "flex";
        // Close any underlying settings or scheduler dialogs so the progress screen is unobstructed
        const featuresModal = document.getElementById("modal-feature-settings");
        if (featuresModal) featuresModal.style.display = "none";
        const schedulerModal = document.getElementById("modal-scheduler");
        if (schedulerModal) schedulerModal.style.display = "none";
    }

    const updateStepStatus = document.getElementById("update-step-status");
    const updateProgressBar = document.getElementById("update-progress-bar");

    if (updateStepStatus && message) {
        updateStepStatus.textContent = message;
    }
    if (updateProgressBar && message) {
        const lower = message.toLowerCase();
        if (lower.includes("preserving") || lower.includes("step 1")) {
            updateProgressBar.style.width = "25%";
        } else if (lower.includes("downloading") || lower.includes("pulling") || lower.includes("step 2")) {
            updateProgressBar.style.width = "50%";
        } else if (lower.includes("dependencies") || lower.includes("pip") || lower.includes("step 3")) {
            updateProgressBar.style.width = "75%";
        } else if (lower.includes("finalizing") || lower.includes("normalizing") || lower.includes("step 4")) {
            updateProgressBar.style.width = "90%";
        } else if (lower.includes("restarting") || lower.includes("successfully") || lower.includes("100%")) {
            updateProgressBar.style.width = "100%";
        }
    }
}

async function applyVoxStreamUpdate() {
    const curV = currentUpdateStatus?.current_version || "1.1.0";
    const newV = currentUpdateStatus?.latest_version || curV;
    const versionLabel = (newV !== curV) ? `v${newV}` : (currentUpdateStatus?.latest_commit ? `(${currentUpdateStatus.latest_commit})` : "latest");
    const confirmMsg = `Are you sure you want to download and install VoxStream ${versionLabel}?\n\n` +
        `VoxStream will upgrade from v${curV} to ${versionLabel}, sync dependencies, and restart automatically.\n` +
        `Your audio settings, AI models, custom vocabulary, and credentials will be preserved.`;

    if (!confirm(confirmMsg)) {
        return;
    }

    // Automatically close settings modal and any open sub-modals so the update progress page is front and center
    const featuresModal = document.getElementById("modal-feature-settings");
    if (featuresModal) featuresModal.style.display = "none";
    const schedulerModal = document.getElementById("modal-scheduler");
    if (schedulerModal) schedulerModal.style.display = "none";
    document.querySelectorAll(".modal-backdrop").forEach(m => {
        if (m.id !== "update-modal" && m.id !== "restart-modal") {
            m.style.display = "none";
        }
    });

    const btnApply = document.getElementById("btn-apply-update");
    if (btnApply) btnApply.disabled = true;

    const updateModal = document.getElementById("update-modal");
    const updateTitle = document.getElementById("update-modal-title");
    const updateSub = document.getElementById("update-modal-sub");
    const updateProgressBar = document.getElementById("update-progress-bar");
    const updateStepStatus = document.getElementById("update-step-status");

    if (updateModal) updateModal.style.display = "flex";
    if (updateTitle) updateTitle.textContent = "Updating VoxStream...";
    if (updateSub) updateSub.textContent = "Downloading latest release from GitHub and syncing dependencies...";
    if (updateProgressBar) {
        updateProgressBar.style.width = "20%";
        updateProgressBar.style.background = "linear-gradient(90deg, #10B981, #38BDF8)";
    }
    if (updateStepStatus) updateStepStatus.textContent = "💾 Step 1/4: Preserving local configs...";

    let progressPollInterval = null;
    try {
        // Poll status every 1s while update is applying so progress is visible even if WebSocket drops
        progressPollInterval = setInterval(async () => {
            try {
                const sRes = await fetch("/api/updater/status");
                if (sRes.ok) {
                    const sData = await sRes.json();
                    if (sData && sData.is_updating && sData.progress_message) {
                        handleUpdaterProgress(sData.progress_message);
                    }
                }
            } catch (pollErr) {}
        }, 1000);

        const targetOldInstanceId = currentInstanceId;
        const res = await fetch("/api/updater/apply", { method: "POST" });
        const text = await res.text();
        let data = null;
        try {
            data = JSON.parse(text);
        } catch (parseErr) {
            if (res.ok) {
                data = { status: "restarting", message: "Update initiated, restarting..." };
            } else {
                throw new Error(text || `Server returned HTTP ${res.status}`);
            }
        }

        if (!res.ok || (data && data.status === "error")) {
            throw new Error((data && data.message) || `Update installation failed (HTTP ${res.status})`);
        }

        if (updateProgressBar) updateProgressBar.style.width = "95%";
        if (updateStepStatus) updateStepStatus.textContent = "🔄 Step 4/4: Backend restarting to finalize update...";

        // Begin polling for backend recovery
        pollForUpdateRestartSuccess(targetOldInstanceId);
    } catch (err) {
        console.error("Update apply error:", err);
        if (updateModal) updateModal.style.display = "none";
        if (btnApply) btnApply.disabled = false;
        showToast(`❌ Update failed: ${err.message}`, "error", 6000);
    } finally {
        if (progressPollInterval) {
            clearInterval(progressPollInterval);
        }
    }
}

function pollForUpdateRestartSuccess(targetOldInstanceId = currentInstanceId) {
    const updateModal = document.getElementById("update-modal");
    const updateTitle = document.getElementById("update-modal-title");
    const updateSub = document.getElementById("update-modal-sub");
    const updateProgressBar = document.getElementById("update-progress-bar");
    const updateStepStatus = document.getElementById("update-step-status");

    let attempts = 0;
    const maxAttempts = 90;

    // Wait 2.5s before initial ping to let the old backend process exit cleanly
    setTimeout(() => {
        const interval = setInterval(async () => {
            attempts++;
            if (updateStepStatus) {
                updateStepStatus.textContent = `Attempt ${attempts}/90: Waiting for new VoxStream instance...`;
            }
            try {
                const res = await fetch("/api/status", { cache: "no-store" });
                if (res.ok) {
                    const data = await res.json();
                    const isNewInstance = targetOldInstanceId ? (data.instance_id && data.instance_id !== targetOldInstanceId) : false;
                    const isFreshUptime = typeof data.uptime_seconds === "number" && data.uptime_seconds < 8.0;
                    if (isNewInstance || isFreshUptime) {
                        clearInterval(interval);
                        if (updateTitle) updateTitle.textContent = "✅ VoxStream Updated Successfully!";
                        if (updateSub) updateSub.textContent = `New backend is active (${data.engine_name || 'Speech Engine'}). Reloading dashboard...`;
                        if (updateProgressBar) {
                            updateProgressBar.style.width = "100%";
                            updateProgressBar.style.background = "#10B981";
                        }
                        if (updateStepStatus) updateStepStatus.textContent = "Reloading...";
                        setTimeout(() => {
                            window.location.reload();
                        }, 600);
                        return;
                    }
                }
            } catch (e) {
                // Server cycling down/up
            }

            if (attempts >= maxAttempts) {
                clearInterval(interval);
                if (updateTitle) updateTitle.textContent = "⚠️ Restart Taking Longer Than Expected";
                if (updateSub) updateSub.textContent = "The updated backend is still starting. Please refresh the page manually once the server window is up.";
                if (updateStepStatus) {
                    updateStepStatus.innerHTML = `<button type="button" class="btn btn-primary btn-sm" onclick="window.location.reload()">🔄 Refresh Dashboard</button>`;
                }
            }
        }, 1000);
    }, 2500);
}

function initUpdaterHandlers() {
    const btnCheck = document.getElementById("btn-check-updates");
    if (btnCheck) {
        btnCheck.addEventListener("click", () => loadUpdateStatus(true));
    }

    const btnHeader = document.getElementById("btn-header-update");
    if (btnHeader) {
        btnHeader.addEventListener("click", () => {
            const modal = document.getElementById("modal-feature-settings");
            if (modal) {
                modal.style.display = "flex";
                const banner = document.getElementById("updater-status-banner");
                const card = document.getElementById("updater-version-info");
                const target = (banner && banner.style.display !== "none") ? banner : card;
                if (target) {
                    setTimeout(() => target.scrollIntoView({ behavior: "smooth", block: "center" }), 100);
                }
            }
        });
    }

    const btnApply = document.getElementById("btn-apply-update");
    if (btnApply) {
        btnApply.addEventListener("click", applyVoxStreamUpdate);
    }
}

// Handlers to explicitly clear API keys & secrets
function initSecretClearHandlers() {
    const btnClearGemini = document.getElementById("btn-clear-gemini-key");
    if (btnClearGemini) {
        btnClearGemini.addEventListener("click", async () => {
            if (confirm("Are you sure you want to remove the saved Gemini API key?")) {
                const input = document.getElementById("gemini_api_key");
                if (input) input.value = "";
                const badge = document.getElementById("gemini_key_status");
                if (badge) badge.style.display = "none";
                if (currentConfig && currentConfig.gemini_live) {
                    currentConfig.gemini_live.api_key = "";
                }
                await saveConfigPayload({ gemini_live: { api_key: "__CLEAR__" } }, "🔑 Gemini API key removed.");
            }
        });
    }

    const btnClearTrans = document.getElementById("btn-clear-translation-key");
    if (btnClearTrans) {
        btnClearTrans.addEventListener("click", async () => {
            if (confirm("Are you sure you want to remove the dedicated translation API key?")) {
                const input = document.getElementById("translation_gemini_key");
                if (input) input.value = "";
                const badge = document.getElementById("translation_key_status");
                if (badge) badge.style.display = "none";
                if (currentConfig && currentConfig.translation) {
                    currentConfig.translation.gemini_api_key = "";
                }
                await saveConfigPayload({ translation: { gemini_api_key: "__CLEAR__" } }, "🔑 Dedicated translation API key removed.");
            }
        });
    }

    const btnSyncTrans = document.getElementById("btn-sync-translation-key");
    if (btnSyncTrans) {
        btnSyncTrans.addEventListener("click", async () => {
            const liveKey = currentConfig && currentConfig.gemini_live && currentConfig.gemini_live.api_key;
            const isPlaceholder = !liveKey || liveKey === "•••" || /^[•*·\s]+$/.test(String(liveKey));
            if (!isPlaceholder) {
                const input = document.getElementById("translation_gemini_key");
                if (input) input.value = liveKey;
                await saveConfigPayload({ translation: { gemini_api_key: liveKey } }, "✓ Synced Gemini Live key to Translation!");
            } else {
                const typedKey = (document.getElementById("gemini_api_key") || {}).value || "";
                if (typedKey && typedKey.trim() && typedKey.trim() !== "•••") {
                    const input = document.getElementById("translation_gemini_key");
                    if (input) input.value = typedKey.trim();
                    await saveConfigPayload({ translation: { gemini_api_key: typedKey.trim() } }, "✓ Synced Gemini Live key to Translation!");
                } else {
                    showToast("⚠️ No Gemini Live key is set. Enter a key in Audio & Engine first.", "error");
                }
            }
        });
    }

    const btnClearBw = document.getElementById("btn-clear-bandwidth-key");
    if (btnClearBw) {
        btnClearBw.addEventListener("click", async () => {
            if (confirm("Are you sure you want to remove the saved Bandwidth API key?")) {
                const input = document.getElementById("bandwidth_api_key");
                if (input) input.value = "";
                const badge = document.getElementById("bandwidth_key_status");
                if (badge) badge.style.display = "none";
                if (currentConfig && currentConfig.bandwidth) {
                    currentConfig.bandwidth.api_key = "";
                }
                await saveConfigPayload({ bandwidth: { api_key: "__CLEAR__" } }, "🔑 Bandwidth API key removed.");
            }
        });
    }

    const btnClearTwitch = document.getElementById("btn-clear-twitch-key");
    if (btnClearTwitch) {
        btnClearTwitch.addEventListener("click", async () => {
            if (confirm("Are you sure you want to remove the saved Twitch OAuth token?")) {
                const input = document.getElementById("twitch_oauth");
                if (input) input.value = "";
                const badge = document.getElementById("twitch_oauth_status");
                if (badge) badge.style.display = "none";
                if (currentConfig && currentConfig.twitch) {
                    currentConfig.twitch.oauth_token = "";
                }
                await saveConfigPayload({ twitch: { oauth_token: "__CLEAR__" } }, "🔑 Twitch OAuth token removed.");
            }
        });
    }
}

// Dynamic Gemini Model Scanner & Sunsetting Awareness
let latestGeminiModelData = null;

async function fetchGeminiModels(forceScan = false) {
    const spinner = document.getElementById("gemini-scan-spinner");
    const scanBtn = document.getElementById("btn-scan-gemini-models");
    if (forceScan && spinner) spinner.textContent = "⏳";
    if (forceScan && scanBtn) scanBtn.disabled = true;

    try {
        const endpoint = forceScan ? "/api/gemini/scan" : "/api/gemini/models";
        const keyInput = document.getElementById("gemini_api_key");
        const customKey = keyInput ? keyInput.value.trim() : "";
        const body = (forceScan && customKey && customKey !== "•••") ? JSON.stringify({ api_key: customKey }) : undefined;

        const res = await fetch(endpoint, {
            method: forceScan ? "POST" : "GET",
            headers: forceScan ? { "Content-Type": "application/json" } : {},
            body: body
        });
        if (!res.ok) return;

        const data = await res.json();
        latestGeminiModelData = data;

        const modelSelect = document.getElementById("gemini_model");
        const fallbackSelect = document.getElementById("gemini_fallback_model");
        const currentSelected = (modelSelect ? modelSelect.value : "") || (currentConfig?.gemini_live?.model) || "gemini-3.5-transcribe-live";

        if (modelSelect) {
            modelSelect.innerHTML = "";

            // 1. Transcribe models group
            const grpTranscribe = document.createElement("optgroup");
            grpTranscribe.label = "🎙️ Real-Time Transcription Models (Live WebSockets)";
            (data.transcribe_models || []).forEach(m => {
                const opt = document.createElement("option");
                opt.value = m.id;
                let label = m.name || m.id;
                if (m.is_deprecated) label += " (⚠️ Deprecated)";
                opt.textContent = label;
                grpTranscribe.appendChild(opt);
            });
            modelSelect.appendChild(grpTranscribe);

            // 2. Translate models group
            const grpTranslate = document.createElement("optgroup");
            grpTranslate.label = "🌐 Real-Time Translation Models";
            (data.translate_models || []).forEach(m => {
                const opt = document.createElement("option");
                opt.value = m.id;
                let label = m.name || m.id;
                if (m.is_deprecated) label += " (⚠️ Deprecated)";
                opt.textContent = label;
                grpTranslate.appendChild(opt);
            });
            modelSelect.appendChild(grpTranslate);

            // 3. General generation models group
            const grpGen = document.createElement("optgroup");
            grpGen.label = "✨ General Generation Models (Legacy/Hybrid)";
            (data.general_models || []).forEach(m => {
                const opt = document.createElement("option");
                opt.value = m.id;
                let label = m.name || m.id;
                if (m.is_deprecated) label += " (⚠️ Deprecated)";
                opt.textContent = label;
                grpGen.appendChild(opt);
            });
            modelSelect.appendChild(grpGen);

            // Restore selection or default
            modelSelect.value = currentSelected;
            if (!modelSelect.value && modelSelect.options.length > 0) {
                modelSelect.selectedIndex = 0;
            }
        }

        // Also populate fallback dropdown
        if (fallbackSelect) {
            const currentFb = fallbackSelect.value || currentConfig?.gemini_live?.fallback_model || "gemini-3.5-transcribe-live";
            fallbackSelect.innerHTML = "";
            (data.transcribe_models || []).concat(data.translate_models || []).forEach(m => {
                if (!m.is_deprecated) {
                    const opt = document.createElement("option");
                    opt.value = m.id;
                    opt.textContent = `${m.id} (${m.name || m.id})`;
                    fallbackSelect.appendChild(opt);
                }
            });
            fallbackSelect.value = currentFb;
        }

        updateGeminiDeprecationStatus(modelSelect ? modelSelect.value : currentSelected);

        if (forceScan) {
            const countTrans = (data.transcribe_models || []).length;
            const countTranslat = (data.translate_models || []).length;
            showToast(`✅ Scanned Google AI Studio: ${countTrans} transcribe & ${countTranslat} translation models ready!`, "success", 5000);
        }
    } catch (e) {
        console.warn("Failed to load Gemini models: ", e);
        if (forceScan) showToast(`Scan error: ${e.message}`, "error");
    } finally {
        if (spinner) spinner.textContent = "🔍";
        if (scanBtn) scanBtn.disabled = false;
    }
}

function updateGeminiDeprecationStatus(selectedModelId) {
    if (!latestGeminiModelData) return;
    const banner = document.getElementById("gemini_model_deprecation_banner");
    const msgEl = document.getElementById("gemini_deprecation_message");
    const btnUpgrade = document.getElementById("btn-upgrade-gemini-model");
    const badge = document.getElementById("gemini_model_badge");

    const cleanId = (selectedModelId || "").replace("models/", "").trim();
    const depInfo = latestGeminiModelData.deprecations ? latestGeminiModelData.deprecations[cleanId] : null;

    if (depInfo) {
        if (banner) banner.style.display = "block";
        if (msgEl) msgEl.textContent = `Model '${cleanId}' is ${depInfo.status} (Shutdown: ${depInfo.shutdown_date}). ${depInfo.notice}`;
        if (btnUpgrade) {
            btnUpgrade.textContent = `🚀 Upgrade to ${depInfo.recommended_replacement}`;
            btnUpgrade.onclick = () => {
                const modelSel = document.getElementById("gemini_model");
                if (modelSel) {
                    modelSel.value = depInfo.recommended_replacement;
                    updateGeminiDeprecationStatus(modelSel.value);
                    showToast(`Updated model selection to ${depInfo.recommended_replacement}. Click 'Save Settings' to apply.`, "info", 5000);
                }
            };
        }
        if (badge) {
            badge.style.display = "inline-block";
            badge.textContent = "⚠️ Deprecated";
            badge.style.background = "rgba(239, 68, 68, 0.2)";
            badge.style.color = "#FCA5A5";
        }
    } else {
        if (banner) banner.style.display = "none";
        if (badge) {
            badge.style.display = "inline-block";
            badge.textContent = "✓ Active";
            badge.style.background = "rgba(34, 197, 94, 0.15)";
            badge.style.color = "#4ADE80";
        }
    }
}

function initGeminiModelScanner() {
    const btnScan = document.getElementById("btn-scan-gemini-models");
    if (btnScan) {
        btnScan.addEventListener("click", () => fetchGeminiModels(true));
    }

    const modelSelect = document.getElementById("gemini_model");
    if (modelSelect) {
        modelSelect.addEventListener("change", (e) => {
            updateGeminiDeprecationStatus(e.target.value);
        });
    }

    // Initial silent load of models catalog
    fetchGeminiModels(false);
}

// --- Modular Organization Profiles Management ---
let cachedProfilesMeta = [];
let activeProfileSlug = "";

function updateProfileExportHref() {
    const select = document.getElementById("profile_select");
    const btnExport = document.getElementById("btn-export-profile");
    if (btnExport && select && select.value) {
        btnExport.href = `/api/profiles/export?slug=${encodeURIComponent(select.value)}`;
    }
}

async function loadProfiles() {
    try {
        const res = await fetch("/api/profiles");
        if (!res.ok) return;
        const data = await res.json();
        const select = document.getElementById("profile_select");
        const btnDelete = document.getElementById("btn-delete-profile");
        const churchInput = document.getElementById("church_name");

        if (!select) return;

        cachedProfilesMeta = data.profiles || [];
        activeProfileSlug = data.active_profile || "";

        select.innerHTML = "";
        cachedProfilesMeta.forEach(p => {
            const opt = document.createElement("option");
            opt.value = p.id;
            const icon = p.church_mode ? "⛪" : "🏢";
            opt.textContent = `${icon} ${p.name}`;
            if (p.id === activeProfileSlug) {
                opt.selected = true;
            }
            select.appendChild(opt);
        });

        if (!select.value && select.options.length > 0) {
            select.selectedIndex = 0;
            activeProfileSlug = select.value;
        }

        const currentProfile = cachedProfilesMeta.find(p => p.id === select.value);
        if (btnDelete) {
            btnDelete.style.display = (currentProfile && !currentProfile.is_builtin) ? "inline-block" : "none";
        }

        if (data.profile && data.profile.name && churchInput && document.activeElement !== churchInput) {
            churchInput.value = data.profile.name;
        }

        updateChurchModeLabels(data.profile ? data.profile.church_mode : true);

        const brandEl = document.getElementById("brand-church-title");
        if (brandEl && data.profile && data.profile.name) {
            const shortName = data.profile.name.replace(/\s+church$/i, "").trim();
            brandEl.textContent = shortName ? `${shortName} VoxStream` : "VoxStream";
        }
        const vBadgeEl = document.getElementById("vocab-active-church-name");
        if (vBadgeEl && data.profile && data.profile.name) {
            vBadgeEl.textContent = data.profile.name;
        }
        if (data.profile) {
            const words = data.profile.speech_biasing_words || [];
            const biasingTextarea = document.getElementById("vocab-biasing-word-list");
            if (biasingTextarea && document.activeElement !== biasingTextarea) {
                biasingTextarea.value = words.join("\n");
            }
            const countEl = document.getElementById("vocab-biasing-count");
            if (countEl) countEl.textContent = `${words.length} terms configured for speech biasing`;
            const geminiVocabInput = document.getElementById("gemini_custom_vocab");
            if (geminiVocabInput && document.activeElement !== geminiVocabInput) {
                geminiVocabInput.value = words.join(", ");
            }
        }
        updateProfileExportHref();
        await loadVocabularyState();
    } catch (e) {
        console.error("Error loading profiles:", e);
    }
}

function initProfileHandlers() {
    const select = document.getElementById("profile_select");
    const btnOpenModal = document.getElementById("btn-open-new-profile-modal");
    const modal = document.getElementById("modal-new-profile");
    const btnCloseModal = document.getElementById("btn-close-new-profile-modal");
    const btnCancel = document.getElementById("btn-cancel-new-profile");
    const btnCreate = document.getElementById("btn-create-new-profile");
    const btnDelete = document.getElementById("btn-delete-profile");
    const nameInput = document.getElementById("new_profile_name");
    const churchModeCheckbox = document.getElementById("new_profile_church_mode");
    const templateSelect = document.getElementById("new_profile_template");

    if (select) {
        select.addEventListener("change", async () => {
            const selectedSlug = select.value;
            updateProfileExportHref();
            try {
                const res = await fetch("/api/profiles", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ action: "select", name: selectedSlug }),
                });
                if (res.ok) {
                    const data = await res.json();
                    activeProfileSlug = data.active_profile;
                    await loadProfiles();
                    await loadVocabularyState();
                    showToast(`Switched profile to "${data.profile ? data.profile.name : selectedSlug}"!`, "success");
                }
            } catch (e) {
                showToast(`Failed to switch profile: ${e.message}`, "error");
            }
        });
    }

    if (btnOpenModal && modal) {
        btnOpenModal.addEventListener("click", () => {
            if (nameInput) nameInput.value = "";
            if (churchModeCheckbox) churchModeCheckbox.checked = true;
            if (templateSelect) templateSelect.value = "waypoint";
            modal.style.display = "flex";
            if (nameInput) setTimeout(() => nameInput.focus(), 50);
        });
    }

    const hideModal = () => {
        if (modal) modal.style.display = "none";
    };

    if (btnCloseModal) btnCloseModal.addEventListener("click", hideModal);
    if (btnCancel) btnCancel.addEventListener("click", hideModal);
    if (modal) {
        modal.addEventListener("click", (e) => {
            if (e.target === modal) hideModal();
        });
    }

    if (btnCreate) {
        btnCreate.addEventListener("click", async () => {
            const name = nameInput ? nameInput.value.trim() : "";
            if (!name) {
                showToast("Please enter a profile name.", "warning");
                if (nameInput) nameInput.focus();
                return;
            }
            const isChurch = churchModeCheckbox ? churchModeCheckbox.checked : true;
            const templateVal = templateSelect ? templateSelect.value : "waypoint";

            btnCreate.disabled = true;
            btnCreate.textContent = "Creating...";

            try {
                const res = await fetch("/api/profiles", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        action: "create",
                        name: name,
                        church_mode: isChurch,
                        copy_from: templateVal,
                    }),
                });
                if (res.ok) {
                    const data = await res.json();
                    hideModal();
                    await loadProfiles();
                    showToast(`Created profile "${name}" successfully!`, "success");
                } else {
                    const err = await res.json();
                    showToast(`Error creating profile: ${err.message || "Unknown error"}`, "error");
                }
            } catch (e) {
                showToast(`Failed to create profile: ${e.message}`, "error");
            } finally {
                btnCreate.disabled = false;
                btnCreate.textContent = "Create Profile";
            }
        });
    }

    if (btnDelete) {
        btnDelete.addEventListener("click", async () => {
            const currentSlug = select ? select.value : activeProfileSlug;
            const currentMeta = cachedProfilesMeta.find(p => p.id === currentSlug);
            const profName = currentMeta ? currentMeta.name : currentSlug;

            if (confirm(`Are you sure you want to delete the custom profile "${profName}"?`)) {
                btnDelete.disabled = true;
                try {
                    const res = await fetch("/api/profiles", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ action: "delete", slug: currentSlug }),
                    });
                    if (res.ok) {
                        await loadProfiles();
                        showToast(`Deleted custom profile "${profName}".`, "info");
                    } else {
                        const err = await res.json();
                        showToast(`Failed to delete profile: ${err.message || "Unknown error"}`, "error");
                    }
                } catch (e) {
                    showToast(`Error deleting profile: ${e.message}`, "error");
                } finally {
                    btnDelete.disabled = false;
                }
            }
        });
    }

    const inputImportProfile = document.getElementById("input-import-profile");
    if (inputImportProfile) {
        inputImportProfile.addEventListener("change", () => {
            const file = inputImportProfile.files && inputImportProfile.files[0];
            if (!file) return;
            const reader = new FileReader();
            reader.onload = async () => {
                try {
                    const parsed = JSON.parse(String(reader.result || "{}"));
                    const res = await fetch("/api/profiles/import", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(parsed),
                    });
                    if (res.ok) {
                        await loadProfiles();
                        await loadVocabularyState();
                        showToast("Profile imported successfully!", "success");
                    } else {
                        const err = await res.json().catch(() => ({}));
                        showToast(`Profile import failed: ${err.message || err.error || "Unknown error"}`, "error");
                    }
                } catch (e) {
                    showToast(`Profile import failed: ${e.message}`, "error");
                } finally {
                    inputImportProfile.value = "";
                }
            };
            reader.onerror = () => {
                showToast("Could not read the selected profile file.", "error");
                inputImportProfile.value = "";
            };
            reader.readAsText(file);
        });
    }
}

function initSystemBackupHandlers() {
    const fileInputs = document.querySelectorAll(".input-import-system-backup, #input-import-system-backup, #input-import-system-backup-tab");
    fileInputs.forEach(input => {
        input.addEventListener("change", () => {
            const file = input.files && input.files[0];
            if (!file) return;
            const reader = new FileReader();
            reader.onload = async () => {
                try {
                    const parsed = JSON.parse(String(reader.result || "{}"));
                    if (!parsed.voxstream_backup && !parsed.config && !parsed.profiles) {
                        showToast("❌ Invalid VoxStream backup file format.", "error", 4000);
                        return;
                    }
                    const confirmed = confirm("⚠️ Restore Full System Backup?\n\nThis will restore all organization profiles, vocabulary glossaries, speech biasing lists, API keys, and settings. Current settings will be replaced.\n\nDo you want to proceed?");
                    if (!confirmed) return;

                    showToast("Restoring system backup...", "info", 3000);
                    const res = await fetch("/api/system/backup/import", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(parsed),
                    });
                    if (res.ok) {
                        showToast("✅ Full system backup restored successfully! Reloading...", "success", 4000);
                        await loadProfiles();
                        await loadConfig();
                        await loadFilterState();
                        await loadVocabularyState();
                        const featModal = document.getElementById("modal-feature-settings");
                        if (featModal) featModal.style.display = "none";
                    } else {
                        const err = await res.json().catch(() => ({}));
                        showToast(`❌ Failed to restore backup: ${err.message || err.error || "Server error"}`, "error", 5000);
                    }
                } catch (e) {
                    showToast(`❌ Failed to restore backup: ${e.message}`, "error", 5000);
                } finally {
                    input.value = "";
                }
            };
            reader.onerror = () => {
                showToast("❌ Could not read the selected backup file.", "error", 4000);
                input.value = "";
            };
            reader.readAsText(file);
        });
    });
}


function initChurchNameHandlers() {
    const btnSaveChurch = document.getElementById("btn-save-church-name");
    const churchInput = document.getElementById("church_name");

    async function doSaveChurch() {
        const churchName = (churchInput ? churchInput.value.trim() : "") || "Waypoint Church";
        if (churchInput) churchInput.value = churchName;

        // Update UI immediately
        const brandEl = document.getElementById("brand-church-title");
        if (brandEl) {
            const shortName = churchName.replace(/\s+church$/i, "").trim();
            brandEl.textContent = shortName ? `${shortName} VoxStream` : "VoxStream";
        }
        const vBadgeEl = document.getElementById("vocab-active-church-name");
        if (vBadgeEl) {
            vBadgeEl.textContent = churchName;
        }

        if (currentConfig && currentConfig.general) {
            currentConfig.general.church_name = churchName;
        }

        await saveConfigPayload(
            {
                general: {
                    ...(currentConfig && currentConfig.general ? currentConfig.general : {}),
                    church_name: churchName,
                }
            },
            `⛪ Church name set to "${churchName}"! Auto-corrections updated.`
        );
        await loadProfiles();
        await loadVocabularyState();
    }

    if (btnSaveChurch) {
        btnSaveChurch.addEventListener("click", doSaveChurch);
    }
    if (churchInput) {
        churchInput.addEventListener("keydown", (e) => {
            if (e.key === "Enter") {
                e.preventDefault();
                doSaveChurch();
            }
        });
    }
}

// Initialize on page load
window.addEventListener("DOMContentLoaded", async () => {
    // Connect WebSockets immediately for instant live telemetry and controls
    connectControlWs();
    connectCaptionWs();
    // Dynamic church lexicon badge on Gemini settings
    const churchModeToggle = document.getElementById("church_mode");
    if (churchModeToggle) {
        churchModeToggle.addEventListener("change", (e) => {
            const geminiChurchBadge = document.getElementById("gemini_church_lexicon_badge");
            if (geminiChurchBadge) {
                geminiChurchBadge.style.display = e.target.checked ? "flex" : "none";
            }
            updateChurchModeLabels(e.target.checked);
        });
    }

    // Save Biased Word List for Gemini Live & STT via active profile biasing endpoint
    const btnSaveVocabBiasing = document.getElementById("btn-save-vocab-biasing");
    if (btnSaveVocabBiasing) {
        btnSaveVocabBiasing.addEventListener("click", async () => {
            const text = (document.getElementById("vocab-biasing-word-list")?.value || "").trim();
            const terms = text.split(/[\n,]+/).map(s => s.trim()).filter(Boolean);
            try {
                const res = await fetch("/api/profiles/biasing", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ words: terms }),
                });
                if (res.ok) {
                    const countEl = document.getElementById("vocab-biasing-count");
                    if (countEl) countEl.textContent = `${terms.length} terms configured for speech biasing`;
                    const geminiVocabInput = document.getElementById("gemini_custom_vocab");
                    if (geminiVocabInput) geminiVocabInput.value = terms.join(", ");
                    if (currentConfig && currentConfig.gemini_live) {
                        currentConfig.gemini_live.custom_vocabulary = terms;
                    }
                    showToast(`✅ Saved ${terms.length} terms to active profile speech biasing!`, "success");
                } else {
                    const err = await res.json().catch(() => ({}));
                    showToast(`Failed to save speech biasing words: ${err.error || err.message || "Server error"}`, "error");
                }
            } catch (e) {
                showToast(`Failed to save speech biasing words: ${e.message}`, "error");
            }
        });
    }

    // Export Biased Word List as a portable .txt file
    const btnExportVocabBiasing = document.getElementById("btn-export-vocab-biasing");
    if (btnExportVocabBiasing) {
        btnExportVocabBiasing.addEventListener("click", () => {
            const text = (document.getElementById("vocab-biasing-word-list")?.value || "").trim();
            const blob = new Blob([text], { type: "text/plain" });
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = `${(activeProfileSlug || 'profile')}_speech_biasing.txt`;
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            URL.revokeObjectURL(url);
            showToast("Biased word list exported!", "success");
        });
    }

    // Import Biased Word List from .txt/.csv (merges into the textarea)
    const inputImportBiasing = document.getElementById("input-import-biasing");
    if (inputImportBiasing) {
        inputImportBiasing.addEventListener("change", () => {
            const file = inputImportBiasing.files && inputImportBiasing.files[0];
            if (!file) return;
            const reader = new FileReader();
            reader.onload = () => {
                try {
                    const incoming = String(reader.result || "").split(/[\n,]+/).map(s => s.trim()).filter(Boolean);
                    const textarea = document.getElementById("vocab-biasing-word-list");
                    const existing = ((textarea && textarea.value) || "").split(/[\n,]+/).map(s => s.trim()).filter(Boolean);
                    const merged = [...existing];
                    let added = 0;
                    incoming.forEach(t => {
                        if (!merged.some(e => e.toLowerCase() === t.toLowerCase())) {
                            merged.push(t);
                            added++;
                        }
                    });
                    if (textarea) textarea.value = merged.join("\n");
                    const countEl = document.getElementById("vocab-biasing-count");
                    if (countEl) countEl.textContent = `${merged.length} terms configured for speech biasing`;
                    showToast(`Imported ${added} new term${added === 1 ? "" : "s"} into the biased word list! Remember to Save.`, "success");
                } catch (e) {
                    showToast(`Biasing list import failed: ${e.message}`, "error");
                } finally {
                    inputImportBiasing.value = "";
                }
            };
            reader.onerror = () => {
                showToast("Could not read the selected biasing file.", "error");
                inputImportBiasing.value = "";
            };
            reader.readAsText(file);
        });
    }

    // Render Church Mode built-in terms list in the inspector
    const builtInListEl = document.getElementById("biasing-built-in-terms-list");
    if (builtInListEl) {
        builtInListEl.innerHTML = `<strong>[📖 Books of the Bible (66)]</strong><br>Genesis, Exodus, Leviticus, Numbers, Deuteronomy, Joshua, Judges, Ruth, 1 Samuel, 2 Samuel, 1 Kings, 2 Kings, 1 Chronicles, 2 Chronicles, Ezra, Nehemiah, Esther, Job, Psalms, Proverbs, Ecclesiastes, Song of Solomon, Isaiah, Jeremiah, Lamentations, Ezekiel, Daniel, Hosea, Joel, Amos, Obadiah, Jonah, Micah, Nahum, Habakkuk, Zephaniah, Haggai, Zechariah, Malachi, Matthew, Mark, Luke, John, Acts, Romans, 1 Corinthians, 2 Corinthians, Galatians, Ephesians, Philippians, Colossians, 1 Thessalonians, 2 Thessalonians, 1 Timothy, 2 Timothy, Titus, Philemon, Hebrews, James, 1 Peter, 2 Peter, 1 John, 2 John, 3 John, Jude, Revelation<br><br><strong>[👑 Sacred Titles & Deity]</strong><br>King of Kings, Lord of Lords, Lord Jesus Christ, Jesus Christ, Christ Jesus, Holy Spirit, Holy Ghost, Heavenly Father, Almighty God, Son of God, Son of Man, Lamb of God, Prince of Peace, Light of the World, Bread of Life, Good Shepherd, Alpha and Omega, Yahweh, Jehovah, Emmanuel, Immanuel, Messiah, Savior, Triune God, the Great I Am, the Most High, the Father, the Son, the Godhead<br><br><strong>[📜 Biblical People]</strong><br>Abraham, Moses, Noah, Elijah, Elisha, David, Solomon, Joseph, Paul, Peter, Stephen, Barnabas, Timothy, Titus, Lazarus, Mary, Mary Magdalene, the Virgin Mary, the Apostle Paul, the Apostle Peter<br><br><strong>[🗺️ Holy Places & Biblical Geography]</strong><br>Jerusalem, Nazareth, Bethlehem, Galilee, Zion, Mount Zion, Sinai, Mount Sinai, Bethany, Jericho, Canaan, Jordan, River Jordan, Mount of Olives, Garden of Eden, Calvary, Golgotha, Gethsemane, Road to Emmaus<br><br><strong>[🕊️ Doctrines, Liturgy & Phrases]</strong><br>Justification, Sanctification, Propitiation, Righteousness, Atonement, Regeneration, Predestination, Eschatology, Hermeneutics, Exegesis, Soteriology, Dispensationalism, Premillennial, Postmillennial, Rapture, Tribulation, Millennium, Second Coming, Incarnation, Trinity, Ark of the Covenant, Holy of Holies, Sermon on the Mount, Ten Commandments, the Lord's Supper, the Lord's Prayer, Apostles' Creed, Old Testament, New Testament, Gospel, Scripture, Bible, Communion, Eucharist, Baptism, Pentecost, Benediction, Doxology, Agnus Dei, Way Maker, born again, Great Commission, Great Commandment, fear of the Lord, grace of God, mercy of God, love of God, peace of God, fruits of the Spirit, armor of God`;
    }

    // Render Built-in Filter Category Word Lists
    const fTier1 = document.getElementById("filter-tier1-terms-list");
    if (fTier1) {
        fTier1.textContent = "fuck, fucking, fucked, fucker, fuckers, motherfucker, motherfucking, shit, shitty, shitting, bullshit, horseshit, bitch, bitches, bitching, bitchy, ass, asshole, assholes, dumbass, jackass, badass, bastard, bastards, cunt, cunts, dick, dicks, dickhead, cock, cocks, cocksucker, pussy, pussies, slut, sluts, whore, whores, prick, pricks, twat, twats, wanker, wankers";
    }

    const fTier2 = document.getElementById("filter-tier2-terms-list");
    if (fTier2) {
        fTier2.textContent = "goddamn, goddammit, god damn, god dammit, god damned, holy shit, holy fuck, holy hell, damn, dammit, damned, damning, hell, hellish (Note: in Church Mode, 'hell' and 'damned' are permitted in sermon context)";
    }

    const fTier3 = document.getElementById("filter-tier3-terms-list");
    if (fTier3) {
        fTier3.textContent = "tits, boobs, boner, dildo, blowjob, handjob, cum, cumming, orgasm, masturbate, masturbation, horny, retard, retarded, nigger, nigga, faggot, fag, dyke, kike, chink, spic";
    }

    const fDefaultReps = document.getElementById("filter-default-replacements-list");
    if (fDefaultReps) {
        fDefaultReps.textContent = "fuck -> fudge, fucking -> flipping, fucked -> messed up, fucker -> rascal, motherfucker -> monster, shit -> shoot, shitty -> lousy, bullshit -> nonsense, bitch -> complainer, bitches -> people, bitching -> grumbling, ass -> bottom, asshole -> jerk, dumbass -> silly person, jackass -> fool, bastard -> rogue, cunt -> scoundrel, dick -> pest, dickhead -> fool, cock -> rooster, pussy -> wimp, whore -> traitor, slut -> wild one, damn -> darn, dammit -> drat, damned -> blasted, goddamn -> gosh darn, goddammit -> gosh darn it, holy shit -> holy cow, holy fuck -> my word, holy hell -> my goodness, hell -> heck, hellish -> rough";
    }


    // Initialize Models Status
    const btnDeleteAll = document.getElementById("btn-delete-all-models");
    if (btnDeleteAll) {
        btnDeleteAll.addEventListener("click", async () => {
            if (confirm("Are you sure you want to delete ALL cached offline AI models from disk to free storage space?")) {
                await triggerModelDelete("all", "All Models");
            }
        });
    }

    const btnDlAll = document.getElementById("btn-download-all-models");
    if (btnDlAll) {
        btnDlAll.addEventListener("click", () => triggerModelDownload("all"));
    }
    const btnCancelDl = document.getElementById("btn-cancel-models-download");
    if (btnCancelDl) {
        btnCancelDl.addEventListener("click", async () => {
            await fetch("/api/models/cancel", { method: "POST" });
            showToast("⚠️ Model download canceled.", "info", 3000);
        });
    }
    const btnRefModels = document.getElementById("btn-refresh-models-status");
    if (btnRefModels) {
        btnRefModels.addEventListener("click", async () => {
            await loadModelsStatus();
            showToast("🔄 Model cache status refreshed.", "info", 2000);
        });
    }
    const activePill = document.getElementById("active-engine-pill");
    if (activePill) {
        activePill.addEventListener("click", () => {
            const audioTabBtn = document.querySelector('.tab-btn[data-tab="audio"]');
            if (audioTabBtn) audioTabBtn.click();
        });
    }

    const hardwarePill = document.getElementById("hardware-pill");
    if (hardwarePill) {
        hardwarePill.style.cursor = "pointer";
        hardwarePill.addEventListener("click", (e) => {
            if (e.target && (e.target.id === "btn-trim-ram" || e.target.closest("#btn-trim-ram"))) return;
            const audioTabBtn = document.querySelector('.tab-btn[data-tab="audio"]');
            if (audioTabBtn) audioTabBtn.click();
            const gpuSel = document.getElementById("preferred_gpu_select");
            if (gpuSel) {
                setTimeout(() => {
                    gpuSel.scrollIntoView({ behavior: "smooth", block: "center" });
                    gpuSel.focus();
                }, 100);
            }
        });
    }

    await loadConfig();
    setupPresetCategoryFilters();
    await loadThemes();
    initBibleHandlers();
    initFeatureManagerHandlers();
    setupA11yPresets();
    initSecretClearHandlers();
    initChurchNameHandlers();
    initProfileHandlers();
    initSystemBackupHandlers();
    await loadProfiles();
    await loadAudioDevices();
    await loadAvailableGpus();
    initGpuSelector();
    await loadObsMonitors();
    await loadObsStatus();
    await loadVocabularyState();
    await loadFilterState();
    await refreshEngineStatus();
    await loadBenchmarkRankings();
    await loadYouTubeChapters();
    initUpdaterHandlers();
    loadUpdateStatus(false);

    // Setup copy buttons for stream and API links
    document.querySelectorAll(".btn-copy-code").forEach(btn => {
        btn.addEventListener("click", () => {
            const targetId = btn.dataset.target;
            const targetEl = document.getElementById(targetId);
            if (targetEl) {
                const text = targetEl.textContent.trim();
                navigator.clipboard.writeText(text).then(() => {
                    showToast(`📋 Copied ${text} to clipboard!`, "success", 3000);
                }).catch(() => {
                    showToast(`URL: ${text}`, "info", 4000);
                });
            }
        });
    });

    // Caddy Reverse Proxy Status & Controls
    async function checkCaddyStatus() {
        const badge = document.getElementById("caddy-status-badge");
        const toggleBtn = document.getElementById("btn-caddy-toggle");
        const caLink = document.getElementById("btn-caddy-ca-download");
        const urlBox = document.getElementById("caddy-url-box");
        const httpsUrl = document.getElementById("caddy-https-url");
        if (!badge || !toggleBtn) return;

        try {
            const res = await fetch("/api/caddy/status");
            if (res.ok) {
                const data = await res.json();
                if (data.running) {
                    badge.textContent = data.ssl_enabled ? "🟢 Active (SSL Ports 443 & 80)" : "🟢 Active (Port 80)";
                    badge.style.background = "rgba(16, 185, 129, 0.2)";
                    badge.style.color = "#34D399";
                    toggleBtn.textContent = "⏹ Stop Caddy";
                    toggleBtn.className = "btn btn-danger btn-sm";
                    if (urlBox && httpsUrl) {
                        urlBox.style.display = "block";
                        httpsUrl.textContent = data.preferred_display_url || data.https_display_url;
                    }
                    if (caLink && data.ca_installed) {
                        caLink.style.display = "inline-flex";
                    }
                } else {
                    badge.textContent = data.installed ? "⚪ Inactive (Ready)" : "⚠️ Not Downloaded";
                    badge.style.background = "rgba(100, 116, 139, 0.2)";
                    badge.style.color = "#94A3B8";
                    toggleBtn.textContent = data.installed ? "▶ Start Caddy" : "⬇ Download Caddy";
                    toggleBtn.className = "btn btn-secondary btn-sm";
                    if (urlBox) urlBox.style.display = "none";
                    if (caLink) caLink.style.display = "none";
                }
            }
        } catch (e) {}
    }

    const btnCaddyToggle = document.getElementById("btn-caddy-toggle");
    if (btnCaddyToggle) {
        btnCaddyToggle.addEventListener("click", async () => {
            const isStop = btnCaddyToggle.textContent.includes("Stop");
            const isDownload = btnCaddyToggle.textContent.includes("Download");
            btnCaddyToggle.disabled = true;
            btnCaddyToggle.textContent = "Working...";
            try {
                if (isDownload) {
                    const res = await fetch("/api/caddy/download", { method: "POST" });
                    const d = await res.json();
                    if (d.success) showToast("✓ Caddy binary downloaded successfully!", "success");
                    else showToast(`Download failed: ${d.message}`, "error");
                } else if (isStop) {
                    const res = await fetch("/api/caddy/stop", { method: "POST" });
                    const d = await res.json();
                    if (d.success) showToast("Caddy reverse proxy stopped.", "info");
                } else {
                    const res = await fetch("/api/caddy/start", { method: "POST" });
                    const d = await res.json();
                    if (d.success) showToast("🚀 Caddy reverse proxy started with SSL!", "success");
                    else showToast(`Start failed: ${d.message}`, "error");
                }
            } catch (e) {
                showToast(`Error: ${e.message}`, "error");
            } finally {
                btnCaddyToggle.disabled = false;
                await checkCaddyStatus();
                try {
                    const nRes = await fetch("/api/network/info");
                    if (nRes.ok) updateNetworkUrls(await nRes.json());
                } catch (e) {}
            }
        });
    }

    await checkCaddyStatus();
    initGeminiModelScanner();
    initTokenCounterResetHandler();
    initAudienceDisplayTab();

    // Periodic status poll (every 4s)
    setInterval(refreshEngineStatus, 4000);

    // Presentation slide monitor poll (every 2.5s)
    refreshPresentationMonitor();
    setInterval(refreshPresentationMonitor, 2500);
});
