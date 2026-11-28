// VoxStream display: caption rendering, word streaming, scroll, and history.

// Silence Timer handling for Live Prompter mode
function triggerSilenceTimer(timeoutMs = TIMING.IDLE_PAUSE_MARKER_MS) {
    if (silenceHideTimer) clearTimeout(silenceHideTimer);
    if (currentMode === 'live') {
        silenceHideTimer = setTimeout(() => {
            if (transcriptContent) transcriptContent.classList.add('faded');
        }, timeoutMs);
    }
}

function wakeLiveDisplay() {
    if (silenceHideTimer) {
        clearTimeout(silenceHideTimer);
        silenceHideTimer = null;
    }
    if (transcriptContent) {
        transcriptContent.classList.remove('faded');
    }
}

// -------------------------------------------------------------
// 🛡️ Incremental Caption Rendering Engine
// -------------------------------------------------------------
function getInterimNode() {
    let node = document.getElementById("liveInterimNode");
    if (!node && transcriptContent) {
        node = document.createElement("div");
        node.id = "liveInterimNode";
        node.className = "caption-sentence interim";
        node.style.display = "none";
        transcriptContent.appendChild(node);
    }
    return node;
}

function scrollToBottom(smooth = false) {
    if (!stageContainer) return;
    if (smooth) {
        pendingScrollSmooth = true;
    }
    if (scrollRafPending) return;
    scrollRafPending = true;

    requestAnimationFrame(() => {
        scrollRafPending = false;
        const useSmooth = pendingScrollSmooth || isSmoothScrollingToBottom;
        pendingScrollSmooth = false;
        if (!stageContainer) return;

        if (useSmooth) {
            isSmoothScrollingToBottom = true;
            if (smoothScrollTimer) clearTimeout(smoothScrollTimer);
            stageContainer.scrollTo({
                top: stageContainer.scrollHeight,
                behavior: 'smooth'
            });
            smoothScrollTimer = setTimeout(() => {
                isSmoothScrollingToBottom = false;
                const dist = stageContainer.scrollHeight - stageContainer.scrollTop - stageContainer.clientHeight;
                autoScroll = dist <= 45;
                updateFloatingButtons();
            }, 400);
        } else {
            if (smoothScrollTimer) {
                clearTimeout(smoothScrollTimer);
                smoothScrollTimer = null;
            }
            isSmoothScrollingToBottom = false;
            stageContainer.scrollTop = stageContainer.scrollHeight;
        }
    });
}

function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text || '';
    return div.innerHTML;
}

if (stageContainer) {
    stageContainer.addEventListener('touchstart', (e) => {
        if (e.touches && e.touches.length > 0) {
            touchStartY = e.touches[0].clientY;
        }
    }, { passive: true });

    stageContainer.addEventListener('touchmove', (e) => {
        if (e.touches && e.touches.length > 0) {
            const touchY = e.touches[0].clientY;
            // Dragging downward on touch means scrolling upward into history
            if (touchY - touchStartY > 12) {
                lastUserScrollUpGestureAt = performance.now();
                isSmoothScrollingToBottom = false;
                if (smoothScrollTimer) clearTimeout(smoothScrollTimer);
                autoScroll = false;
                updateFloatingButtons();
            }
        }
    }, { passive: true });

    stageContainer.addEventListener('wheel', (e) => {
        if (e.deltaY < 0) {
            lastUserScrollUpGestureAt = performance.now();
            isSmoothScrollingToBottom = false;
            if (smoothScrollTimer) clearTimeout(smoothScrollTimer);
            autoScroll = false;
            updateFloatingButtons();
        }
    }, { passive: true });

    stageContainer.addEventListener('pointerdown', (e) => {
        const rect = stageContainer.getBoundingClientRect();
        if (e.clientX > rect.right - 24) {
            lastUserScrollUpGestureAt = performance.now();
        }
    }, { passive: true });

    window.addEventListener('keydown', (e) => {
        if (['ArrowUp', 'PageUp', 'Home'].includes(e.key)) {
            const tag = document.activeElement ? document.activeElement.tagName.toLowerCase() : '';
            if (tag !== 'input' && tag !== 'textarea' && tag !== 'select') {
                lastUserScrollUpGestureAt = performance.now();
                autoScroll = false;
                updateFloatingButtons();
            }
        }
    });

    stageContainer.addEventListener('scroll', () => {
        if (isSmoothScrollingToBottom) return;
        const dist = stageContainer.scrollHeight - stageContainer.scrollTop - stageContainer.clientHeight;
        if (dist <= 30) {
            autoScroll = true;
            updateFloatingButtons();
        } else if (dist > 55) {
            const timeSinceGesture = performance.now() - lastUserScrollUpGestureAt;
            if (timeSinceGesture < 600) {
                autoScroll = false;
                updateFloatingButtons();
            } else if (autoScroll && wordStreamQueue.length === 0) {
                // Spontaneous DOM height growth or layout shift while autoScroll was intended: keep pinned to bottom!
                stageContainer.scrollTop = stageContainer.scrollHeight;
            }
        }
    }, { passive: true });
}

function removeEmptyIndicator() {
    const emptyEl = transcriptContent ? transcriptContent.querySelector('.empty-indicator') : null;
    if (emptyEl) emptyEl.remove();
}

function clearInterimLine() {
    resetInterimGate();
    interimText = "";
    pendingInterimText = null;
    lastInterimUtteranceId = 0;
    interimGen++;
    resetSmoothInterimStream(true);
    const node = document.getElementById("liveInterimNode");
    if (node) {
        node.textContent = '';
        node.style.display = 'none';
    }
}

function stripFinalizedFromInterim(interimStr, finalStr) {
    if (!interimStr || !finalStr) return "";
    const normWord = (w) => (w || "").replace(/[^\w']/g, "").toLowerCase();
    const interimMatches = [];
    const wordRe = /\S+/g;
    let m;
    while ((m = wordRe.exec(interimStr)) !== null) {
        const nw = normWord(m[0]);
        if (nw) interimMatches.push({ raw: m[0], norm: nw, index: m.index, end: m.index + m[0].length });
    }
    const finalWords = (finalStr.match(/\S+/g) || []).map(normWord).filter(Boolean);
    if (interimMatches.length === 0 || finalWords.length === 0) return "";

    if (interimMatches.length > finalWords.length) {
        const nFinal = finalWords.length;
        let matches = 0;
        for (let i = 0; i < nFinal; i++) {
            if (interimMatches[i].norm === finalWords[i]) matches++;
        }
        if (matches === nFinal || (matches / nFinal) >= 0.75) {
            const cutPos = interimMatches[nFinal - 1].end;
            return interimStr.slice(cutPos).replace(/^[\s.,;!?:"')\]—\-]+/, "").trim();
        }
    }
    return "";
}

function resetSmoothInterimStream(removeNode = false) {
    smoothInterimTargetWords = [];
    smoothInterimRenderedWords = [];
    smoothInterimSpans = [];
    if (removeNode && smoothInterimNode && smoothInterimNode.parentNode) {
        smoothInterimNode.remove();
    }
    if (removeNode) {
        smoothInterimNode = null;
    }
}

function flushWordStreamQueue() {
    if (wordStreamTimer) {
        clearTimeout(wordStreamTimer);
        wordStreamTimer = null;
    }
    resetSmoothInterimStream(false);
    while (wordStreamQueue.length > 0) {
        const item = wordStreamQueue.shift();
        if (item && item.node && item.node.parentNode) {
            item.node.style.display = '';
            item.node.classList.remove('streaming-active');
            item.node.innerHTML = formatBionicReading(item.fullText);
        }
    }
}

function buildPreallocatedWordSpans(node, words, visibleCount = 0) {
    node.innerHTML = '';
    const spans = [];
    for (let i = 0; i < words.length; i++) {
        const span = document.createElement('span');
        span.className = i < visibleCount ? 'word-reveal visible' : 'word-reveal';
        span.innerHTML = formatBionicReading(words[i]);
        node.appendChild(span);
        if (i < words.length - 1) {
            node.appendChild(document.createTextNode(' '));
        }
        spans.push(span);
    }
    return spans;
}

function scrollActiveWordIntoView(wordSpan, isLastWord = false) {
    if (!autoScroll || !stageContainer || !wordSpan) return;
    if (isLastWord) {
        stageContainer.scrollTop = stageContainer.scrollHeight;
        return;
    }
    const containerRect = stageContainer.getBoundingClientRect();
    const spanRect = wordSpan.getBoundingClientRect();
    const bottomPadding = (isTeleprompterAnchorEnabled && currentMode === 'smooth')
        ? Math.min(340, Math.max(110, Math.round(containerRect.height * 0.34)))
        : Math.min(160, Math.max(68, Math.round(containerRect.height * 0.18)));
    const visibleBottom = containerRect.bottom - bottomPadding;
    if (spanRect.bottom > visibleBottom) {
        stageContainer.scrollTop += (spanRect.bottom - visibleBottom);
    }
}

function getWordProsodyMultiplier(word, remainingQueuedWords) {
    if (!word || remainingQueuedWords > 14) return 1.0;
    const trimmed = String(word).trim();
    if (/[.?!]["')\]]*$/.test(trimmed)) return 1.6;
    if (/[,;:—–\-]["')\]]*$/.test(trimmed)) return 1.32;
    const bare = trimmed.replace(/[^\w']/g, '');
    if (bare.length > 0 && bare.length <= 3) return 0.88;
    return 1.0;
}

function processWordStreamTick() {
    wordStreamTimer = null;

    const hasQueuedFinal = wordStreamQueue.length > 0;
    const hasSmoothInterim = !isFinalOnlyMode && (currentMode === 'smooth' || isPacedReadingEnabled) &&
        smoothInterimNode && smoothInterimNode.parentNode &&
        smoothInterimRenderedWords.length < smoothInterimTargetWords.length;

    if (!hasQueuedFinal && !hasSmoothInterim) return;

    let revealedWordText = '';

    if (hasQueuedFinal) {
        // Count total remaining words across all queued sentences
        let totalRemaining = 0;
        for (let i = 0; i < wordStreamQueue.length; i++) {
            totalRemaining += Math.max(0, wordStreamQueue[i].words.length - wordStreamQueue[i].renderedCount);
        }

        // Dynamic catch-up: if remaining words > 65 and multiple sentences are queued,
        // immediately complete older sentences so the display never falls far behind live speech!
        if (totalRemaining > 65 && wordStreamQueue.length > 1) {
            while (wordStreamQueue.length > 1) {
                const old = wordStreamQueue.shift();
                if (old && old.node && old.node.parentNode) {
                    old.node.style.display = '';
                    old.node.classList.add('previous');
                    old.node.classList.remove('streaming-active');
                    old.node.innerHTML = formatBionicReading(old.fullText);
                }
            }
            totalRemaining = Math.max(0, wordStreamQueue[0].words.length - wordStreamQueue[0].renderedCount);
        }

        const currentItem = wordStreamQueue[0];
        if (!currentItem || !currentItem.node || !currentItem.node.parentNode) {
            wordStreamQueue.shift();
            if (wordStreamQueue.length > 0 || hasSmoothInterim) {
                processWordStreamTick();
            }
            return;
        }

        if (currentItem.renderedCount === 0) {
            currentItem.node.style.display = '';
            currentItem.node.classList.add('streaming-active');
            currentItem.spans = buildPreallocatedWordSpans(currentItem.node, currentItem.words, 0);
            const allFinals = transcriptContent ? transcriptContent.querySelectorAll('.caption-sentence:not(#liveInterimNode)') : [];
            allFinals.forEach((node) => {
                if (node !== currentItem.node && node !== smoothInterimNode && node.style.display !== 'none') {
                    node.classList.add('previous');
                    node.classList.remove('streaming-active');
                }
            });
            updateSentenceAges();
        }

        if (currentItem.renderedCount < currentItem.words.length) {
            revealedWordText = currentItem.words[currentItem.renderedCount] || '';
            const activeSpan = currentItem.spans && currentItem.spans[currentItem.renderedCount];
            if (activeSpan) {
                activeSpan.classList.add('visible');
            }
            currentItem.renderedCount++;
            const isLast = currentItem.renderedCount >= currentItem.words.length;
            if (activeSpan) {
                scrollActiveWordIntoView(activeSpan, isLast && !hasSmoothInterim);
            }
        }

        // Finished current sentence
        if (currentItem.renderedCount >= currentItem.words.length) {
            currentItem.node.innerHTML = formatBionicReading(currentItem.fullText);
            if (smoothInterimNode && smoothInterimNode.parentNode) {
                currentItem.node.classList.add('previous');
                currentItem.node.classList.remove('streaming-active');
            }
            wordStreamQueue.shift();
            updateSentenceAges();
            if (autoScroll && wordStreamQueue.length === 0 && !hasSmoothInterim && stageContainer) {
                stageContainer.scrollTop = stageContainer.scrollHeight;
            }
        }
    } else if (hasSmoothInterim) {
        const nextIdx = smoothInterimRenderedWords.length;
        const nextWord = smoothInterimTargetWords[nextIdx];
        if (nextWord !== undefined) {
            revealedWordText = nextWord;
            if (smoothInterimRenderedWords.length > 0) {
                smoothInterimNode.appendChild(document.createTextNode(' '));
            }
            const span = document.createElement('span');
            span.className = 'word-reveal visible';
            span.innerHTML = formatSmoothInterimWordAt(smoothInterimTargetWords, nextIdx);
            smoothInterimNode.appendChild(span);
            smoothInterimRenderedWords.push(nextWord);
            smoothInterimSpans.push(span);
            scrollActiveWordIntoView(span, false);
        }
    }

    const remainingFinalWords = wordStreamQueue.reduce((acc, item) => acc + Math.max(0, item.words.length - item.renderedCount), 0);
    const remainingInterimWords = (!isFinalOnlyMode && (currentMode === 'smooth' || isPacedReadingEnabled) && smoothInterimNode)
        ? Math.max(0, smoothInterimTargetWords.length - smoothInterimRenderedWords.length)
        : 0;
    const remaining = remainingFinalWords + remainingInterimWords;

    if (remaining > 0) {
        // Base interval per word from per-device slider (default 285 WPM = 210ms/word)
        const baseInterval = getBaseWordIntervalMs();
        let interval = baseInterval;

        // Smooth queue pacing: keep steady base word pace for up to 18 queued words;
        // only accelerate proportionally when remaining queued words > 18, and faster tier at > 32 words
        if (remaining > 32) {
            interval = Math.max(60, Math.round(baseInterval * 0.45));
        } else if (remaining > 18) {
            interval = Math.max(85, Math.round(baseInterval * 0.68));
        } else {
            interval = Math.max(70, Math.round(baseInterval * getWordProsodyMultiplier(revealedWordText, remaining)));
        }

        wordStreamTimer = setTimeout(processWordStreamTick, interval);
    }
}

function computeAlignedVisibleCount(renderedWords, finalWords) {
    if (!Array.isArray(renderedWords) || !Array.isArray(finalWords) || renderedWords.length === 0 || finalWords.length === 0) {
        return 0;
    }
    const norm = (w) => (w || '').replace(/[^\w']/g, '').toLowerCase();
    const rNorm = renderedWords.map(norm);
    const fNorm = finalWords.map(norm);
    const lastIdx = rNorm.length - 1;
    const lastWord = rNorm[lastIdx];
    if (!lastWord) return Math.min(renderedWords.length, finalWords.length);

    // Check near the expected index (handles 1-3 word leading filler removals or insertions by ASR)
    const expected = Math.min(lastIdx, fNorm.length - 1);
    for (let delta = 0; delta <= 3; delta++) {
        for (const dir of (delta === 0 ? [0] : [-delta, delta])) {
            const cand = expected + dir;
            if (cand >= 0 && cand < fNorm.length && fNorm[cand] === lastWord) {
                // If multi-word, verify predecessor also matches when available
                if (cand === 0 || lastIdx === 0 || fNorm[cand - 1] === rNorm[lastIdx - 1]) {
                    return cand + 1;
                }
            }
        }
    }
    return Math.min(renderedWords.length, finalWords.length);
}

function queueSentenceForWordStreaming(el, text, initialVisibleCount = 0) {
    const rawWords = (text || '').trim().split(/\s+/).filter(Boolean);
    if (rawWords.length === 0) {
        el.style.display = '';
        el.classList.remove('streaming-active');
        el.innerHTML = formatBionicReading(text);
        return;
    }

    const startRendered = Math.max(0, Math.min(rawWords.length, initialVisibleCount));
    if (startRendered >= rawWords.length) {
        el.style.display = '';
        el.classList.add('streaming-active');
        el.innerHTML = formatBionicReading(text);
        const allFinals = transcriptContent ? transcriptContent.querySelectorAll('.caption-sentence:not(#liveInterimNode)') : [];
        allFinals.forEach((node) => {
            if (node !== el && node !== smoothInterimNode && node.style.display !== 'none') {
                node.classList.add('previous');
                node.classList.remove('streaming-active');
            }
        });
        return;
    }

    let preSpans = null;
    if (startRendered > 0) {
        el.style.display = '';
        el.classList.add('streaming-active');
        preSpans = buildPreallocatedWordSpans(el, rawWords, startRendered);
    } else if (wordStreamQueue.length > 0) {
        el.style.display = 'none';
    }

    wordStreamQueue.push({
        node: el,
        fullText: text,
        words: rawWords,
        spans: preSpans,
        renderedCount: startRendered
    });

    if (!wordStreamTimer) {
        processWordStreamTick();
    }
}

// -------------------------------------------------------------
// 📖 Readability Enhancements: paragraph sync, history fade ages,
// interim filler dimming, pause marker, stable-start interim gate
// -------------------------------------------------------------
function syncParagraphStartIndices() {
    while (paragraphStartFlags.length > finalSentences.length) paragraphStartFlags.shift();
    while (paragraphStartFlags.length < finalSentences.length) paragraphStartFlags.push(false);
    paragraphStartIndices = new Set();
    for (let i = 0; i < paragraphStartFlags.length; i++) {
        if (paragraphStartFlags[i]) paragraphStartIndices.add(i);
    }
}

function updateSentenceAges() {
    if (!transcriptContent) return;
    const nodes = transcriptContent.querySelectorAll('.caption-sentence:not(#liveInterimNode)');
    const finals = Array.from(nodes).filter((n) => n !== smoothInterimNode);
    for (let i = 0; i < finals.length; i++) {
        const node = finals[i];
        node.classList.remove('age-1', 'age-2', 'age-old');
        const fromEnd = finals.length - 1 - i;
        if (fromEnd === 1) node.classList.add('age-1');
        else if (fromEnd === 2) node.classList.add('age-2');
        else if (fromEnd >= 3) node.classList.add('age-old');
    }
}

// Single-word interim fillers (matched case-insensitively, punctuation-tolerant).
function isInterimFillerToken(token) {
    if (!token) return false;
    const lower = String(token).toLowerCase();
    const bare = lower.replace(/^[^a-z0-9']+|[^a-z0-9']+$/g, '');
    return INTERIM_FILLER_SINGLE.indexOf(bare) !== -1;
}

// True when words[idx] participates in a multi-word filler ("you know", "i mean").
function isInterimFillerPairAt(words, idx) {
    const bare = (w) => String(w || '').toLowerCase().replace(/^[^a-z0-9']+|[^a-z0-9']+$/g, '');
    const cur = bare(words[idx]);
    const prev = idx > 0 ? bare(words[idx - 1]) : '';
    const next = idx < words.length - 1 ? bare(words[idx + 1]) : '';
    return ((prev === 'you' && cur === 'know') || (cur === 'you' && next === 'know') ||
            (prev === 'i' && cur === 'mean') || (cur === 'i' && next === 'mean'));
}

function formatSmoothInterimWordAt(words, idx) {
    const html = formatBionicReading(words[idx]);
    if (isInterimFillerToken(words[idx]) || isInterimFillerPairAt(words, idx)) {
        return '<span class="filler-word">' + html + '</span>';
    }
    return html;
}

// Full-string interim rendering with filler dimming (Bionic-safe: formats word by word).
function formatInterimWithFillers(text) {
    const cleaned = normalizePunctuationSpacing(text || '');
    if (!cleaned) return '';
    const tokens = cleaned.split(/\s+/).filter(Boolean);
    const bare = (w) => String(w || '').toLowerCase().replace(/^[^a-z0-9']+|[^a-z0-9']+$/g, '');
    const parts = [];
    for (let i = 0; i < tokens.length; i++) {
        const bareCur = bare(tokens[i]);
        const bareNxt = i + 1 < tokens.length ? bare(tokens[i + 1]) : '';
        if ((bareCur === 'you' && bareNxt === 'know') || (bareCur === 'i' && bareNxt === 'mean')) {
            parts.push('<span class="filler-word">' + formatBionicReading(tokens[i]) + ' ' + formatBionicReading(tokens[i + 1]) + '</span>');
            i++;
            continue;
        }
        const html = formatBionicReading(tokens[i]);
        parts.push(isInterimFillerToken(tokens[i]) ? '<span class="filler-word">' + html + '</span>' : html);
    }
    return parts.join(' ');
}

function formatInterimText(text) {
    return formatInterimWithFillers(text);
}

function removePauseMarker() {
    if (!transcriptContent) return;
    const marker = transcriptContent.querySelector('#pauseMarker');
    if (marker) marker.remove();
}

function schedulePauseMarker() {
    if (pauseMarkerTimer) {
        clearTimeout(pauseMarkerTimer);
        pauseMarkerTimer = null;
    }
    removePauseMarker();
    pauseMarkerTimer = setTimeout(() => {
        pauseMarkerTimer = null;
        if (currentMode === 'live') return;
        if (finalSentences.length === 0) return;
        if (!transcriptContent) return;
        if (!transcriptContent.querySelector('.caption-sentence:not(#liveInterimNode)')) return;
        if (wordStreamQueue.length !== 0) return;
        if (transcriptContent.querySelector('#pauseMarker')) return;
        const marker = document.createElement('div');
        marker.id = 'pauseMarker';
        marker.className = 'pause-marker';
        marker.setAttribute('aria-hidden', 'true');
        marker.textContent = '· · ·';
        transcriptContent.appendChild(marker);
        if (autoScroll) scrollToBottom(true);
    }, TIMING.IDLE_PAUSE_MARKER_MS);
}

function resetInterimGate() {
    interimGateUnlocked = false;
    interimGateFirstWords = "";
    if (interimGateTimer) {
        clearTimeout(interimGateTimer);
        interimGateTimer = null;
    }
}

function appendFinalSentence(text, utteranceId) {
    if (!text || !transcriptContent) return;
    interimGen++;
    removeEmptyIndicator();
    wakeLiveDisplay();

    const nowAppended = Date.now();
    const isParagraphStart = lastFinalAppendedAt > 0 && (nowAppended - lastFinalAppendedAt) > TIMING.PROSODY_PAUSE_MS && finalSentences.length > 0;
    lastFinalAppendedAt = nowAppended;

    const isStreaming = (currentMode === 'smooth' || isPacedReadingEnabled);
    const interimNode = getInterimNode();

    let remainingInterim = pendingInterimText
        ? stripFinalizedFromInterim(pendingInterimText, text)
        : (interimText ? stripFinalizedFromInterim(interimText, text) : "");
    if (utteranceId && lastInterimUtteranceId && utteranceId > lastInterimUtteranceId && !remainingInterim) {
        remainingInterim = "";
    }
    pendingInterimText = remainingInterim || null;
    interimText = remainingInterim || "";

    let el = null;
    let initialVisibleCount = 0;
    let promotedInPlace = false;

    if (isStreaming && !isFinalOnlyMode && smoothInterimNode && smoothInterimNode.parentNode) {
        // Promote the live streaming node directly into the finalized sentence node
        // so already-streamed words are NEVER re-loaded a second time!
        el = smoothInterimNode;
        const rawFinalWords = (text || '').trim().split(/\s+/).filter(Boolean);
        initialVisibleCount = computeAlignedVisibleCount(smoothInterimRenderedWords, rawFinalWords);
        resetSmoothInterimStream(false);
        smoothInterimNode = null;
    } else if (!isStreaming && interimNode && interimNode.parentNode === transcriptContent && interimNode.style.display !== 'none' && !pendingInterimText) {
        el = interimNode;
        el.removeAttribute('id');
        el.className = 'caption-sentence';
        el.style.display = '';
        el.innerHTML = formatBionicReading(text);
        promotedInPlace = true;
        getInterimNode();
    } else {
        el = document.createElement('div');
        el.className = 'caption-sentence';
        if (isStreaming) {
            el.innerHTML = '';
        } else {
            el.innerHTML = formatBionicReading(text);
        }
        transcriptContent.insertBefore(el, interimNode);
    }

    if (isParagraphStart) {
        el.classList.add('paragraph-start');
        el.dataset.paragraphStart = '1';
    }

    if (!isStreaming && !isFinalOnlyMode && currentMode !== 'live') {
        if (justFinalizedTimer) {
            clearTimeout(justFinalizedTimer);
            justFinalizedTimer = null;
        }
        const prevJustFinalized = transcriptContent.querySelectorAll('.caption-sentence.just-finalized');
        prevJustFinalized.forEach(node => node.classList.remove('just-finalized'));
        el.classList.add('just-finalized');
        const targetEl = el;
        justFinalizedTimer = setTimeout(() => {
            if (targetEl) targetEl.classList.remove('just-finalized');
            justFinalizedTimer = null;
        }, TIMING.JUST_FINALIZED_HOLD_MS);
    }

    if (!isStreaming || wordStreamQueue.length === 0) {
        const existing = transcriptContent.querySelectorAll('.caption-sentence:not(#liveInterimNode)');
        existing.forEach((node) => {
            if (node !== el && node !== smoothInterimNode) {
                node.classList.add('previous');
                node.classList.remove('streaming-active');
            }
        });
    }

    const allFinals = transcriptContent.querySelectorAll('.caption-sentence:not(#liveInterimNode)');
    if (allFinals.length > maxHistorySentences) {
        allFinals[0].remove();
    }

    finalSentences.push(text);
    while (finalSentences.length > maxHistorySentences) finalSentences.shift();
    paragraphStartFlags.push(isParagraphStart);
    while (paragraphStartFlags.length > maxHistorySentences) paragraphStartFlags.shift();
    syncParagraphStartIndices();

    if (!autoScroll) {
        missedSentencesWhileScrolledUp++;
        updateFloatingButtons();
    }

    // When streaming mode is active, interim speech streams through smoothInterimNode instead of #liveInterimNode
    const activeInterimNode = getInterimNode();
    if (activeInterimNode) {
        if (pendingInterimText && !isFinalOnlyMode && !isStreaming) {
            activeInterimNode.innerHTML = formatInterimWithFillers(pendingInterimText);
            activeInterimNode.style.display = 'block';
        } else {
            activeInterimNode.innerHTML = '';
            activeInterimNode.style.display = 'none';
            lastInterimLineHeight = 0;
        }
    }

    if (isStreaming) {
        queueSentenceForWordStreaming(el, text, initialVisibleCount);
        if (pendingInterimText && !isFinalOnlyMode) {
            updateSmoothInterimTarget(pendingInterimText);
        }
    } else if (autoScroll) {
        if (promotedInPlace && !pendingInterimText) {
            if (stageContainer && (stageContainer.scrollHeight - stageContainer.scrollTop - stageContainer.clientHeight > 10)) {
                scrollToBottom(true);
            }
        } else {
            scrollToBottom(false);
        }
    }

    triggerSilenceTimer(isPacedReadingEnabled ? 12000 : TIMING.IDLE_PAUSE_MARKER_MS);
    updateSentenceAges();
}

function replaceLastFinalSentence(text) {
    if (!text || !transcriptContent) return;
    interimGen++;
    removeEmptyIndicator();
    wakeLiveDisplay();

    if (finalSentences.length > 0) {
        finalSentences[finalSentences.length - 1] = text;
    } else {
        finalSentences.push(text);
    }

    const finals = transcriptContent.querySelectorAll('.caption-sentence:not(#liveInterimNode)');
    const lastNode = finals.length > 0 ? finals[finals.length - 1] : null;

    if (lastNode) {
        const streamingItem = wordStreamQueue.find(item => item.node === lastNode);
        if (streamingItem) {
            const updatedWords = (text || '').trim().split(/\s+/).filter(Boolean);
            streamingItem.fullText = text;
            streamingItem.words = updatedWords;
            if (streamingItem.renderedCount >= updatedWords.length) {
                lastNode.style.display = '';
                lastNode.innerHTML = formatBionicReading(text);
                wordStreamQueue = wordStreamQueue.filter(item => item !== streamingItem);
            } else if (streamingItem.spans) {
                streamingItem.spans = buildPreallocatedWordSpans(lastNode, updatedWords, streamingItem.renderedCount);
            }
        } else {
            lastNode.innerHTML = formatBionicReading(text);
        }
    } else {
        renderCaptions();
    }

    if (autoScroll && wordStreamQueue.length === 0) scrollToBottom(false);

    triggerSilenceTimer(isPacedReadingEnabled ? 12000 : TIMING.IDLE_PAUSE_MARKER_MS);
}

function updateSmoothInterimTarget(text) {
    if (!transcriptContent) return;
    const cleaned = normalizePunctuationSpacing(text || '');
    const targetWords = cleaned.split(/\s+/).filter(Boolean);
    if (targetWords.length === 0) {
        resetSmoothInterimStream(true);
        return;
    }

    if (!smoothInterimNode || !smoothInterimNode.parentNode) {
        smoothInterimNode = document.createElement('div');
        smoothInterimNode.className = 'caption-sentence streaming-active';
        const interimNode = getInterimNode();
        transcriptContent.insertBefore(smoothInterimNode, interimNode);
        smoothInterimRenderedWords = [];
        smoothInterimSpans = [];
        if (wordStreamQueue.length === 0) {
            const existing = transcriptContent.querySelectorAll('.caption-sentence:not(#liveInterimNode)');
            existing.forEach((node) => {
                if (node !== smoothInterimNode) {
                    node.classList.add('previous');
                    node.classList.remove('streaming-active');
                }
            });
        }
    }

    smoothInterimTargetWords = targetWords;

    // Update any already-rendered words in-place if ASR refined spelling/punctuation,
    // without re-animating or duplicating!
    const commonLen = Math.min(smoothInterimRenderedWords.length, targetWords.length);
    for (let i = 0; i < commonLen; i++) {
        if (smoothInterimRenderedWords[i] !== targetWords[i]) {
            smoothInterimRenderedWords[i] = targetWords[i];
            if (smoothInterimSpans[i]) {
                smoothInterimSpans[i].innerHTML = formatSmoothInterimWordAt(targetWords, i);
            }
        }
    }
    if (smoothInterimRenderedWords.length > targetWords.length) {
        // Interim shrank slightly on ASR revision: trim excess spans cleanly
        smoothInterimNode.innerHTML = '';
        smoothInterimRenderedWords = targetWords.slice();
        smoothInterimSpans = [];
        for (let i = 0; i < smoothInterimRenderedWords.length; i++) {
            if (i > 0) smoothInterimNode.appendChild(document.createTextNode(' '));
            const span = document.createElement('span');
            span.className = 'word-reveal visible';
            span.innerHTML = formatSmoothInterimWordAt(targetWords, i);
            smoothInterimNode.appendChild(span);
            smoothInterimSpans.push(span);
        }
    }

    if (!wordStreamTimer && smoothInterimRenderedWords.length < smoothInterimTargetWords.length) {
        processWordStreamTick();
    }
}

function updateInterimSpeech(text) {
    if (isFinalOnlyMode) return;
    if (!transcriptContent) return;
    pendingInterimText = text;
    if (interimRafPending) return;
    interimRafPending = true;

    requestAnimationFrame(() => {
        interimRafPending = false;
        const curText = pendingInterimText;
        if (curText === null || curText === undefined) return;
        removeEmptyIndicator();
        wakeLiveDisplay();

        const isStreaming = (currentMode === 'smooth' || isPacedReadingEnabled);
        const interimNode = getInterimNode();

        if (isStreaming) {
            if (interimNode) {
                interimNode.innerHTML = '';
                interimNode.style.display = 'none';
            }
            if (curText && !isFinalOnlyMode) {
                updateSmoothInterimTarget(curText);
            } else {
                resetSmoothInterimStream(true);
            }
            return;
        }

        if (curText && !isFinalOnlyMode) {
            if (justFinalizedTimer) {
                clearTimeout(justFinalizedTimer);
                justFinalizedTimer = null;
            }
            const prevJustFinalized = transcriptContent.querySelectorAll('.caption-sentence.just-finalized');
            prevJustFinalized.forEach(node => node.classList.remove('just-finalized'));
            interimNode.innerHTML = formatInterimWithFillers(curText);
            interimNode.style.display = 'block';
        } else {
            interimNode.innerHTML = '';
            interimNode.style.display = 'none';
            lastInterimLineHeight = 0;
        }

        const newHeight = interimNode ? interimNode.offsetHeight : 0;
        if (autoScroll && wordStreamQueue.length === 0) {
            if (newHeight !== lastInterimLineHeight) {
                lastInterimLineHeight = newHeight;
                scrollToBottom(true);
            } else {
                scrollToBottom(false);
            }
        }
    });
}

function clearAllCaptions() {
    if (wordStreamTimer) {
        clearTimeout(wordStreamTimer);
        wordStreamTimer = null;
    }
    resetSmoothInterimStream(true);
    wordStreamQueue = [];
    finalSentences = [];
    interimText = "";
    lastFinalAppendedAt = 0;
    hasFullHistoryLoaded = false;
    awaitingLangSnapshot = false;
    forceSyncToken++;
    forceSyncInFlight = false;
    pendingReconnectSnapshot = null;
    paragraphStartIndices = new Set();
    paragraphStartFlags = [];
    missedSentencesWhileScrolledUp = 0;
    if (pauseMarkerTimer) {
        clearTimeout(pauseMarkerTimer);
        pauseMarkerTimer = null;
    }
    removePauseMarker();
    resetInterimGate();
    if (transcriptContent) {
        transcriptContent.innerHTML = '<div class="empty-indicator">' + escapeHtml(getUiStrings(currentLang).waiting_speech) + '</div>';
    }
    getInterimNode();
}

function renderCaptions() {
    flushWordStreamQueue();
    resetSmoothInterimStream(true);
    if (!transcriptContent) return;
    transcriptContent.innerHTML = '';
    if (finalSentences.length === 0 && !interimText) {
        transcriptContent.innerHTML = '<div class="empty-indicator">' + escapeHtml(getUiStrings(currentLang).waiting_speech) + '</div>';
        getInterimNode();
        return;
    }

    syncParagraphStartIndices();
    finalSentences.forEach((sentence, idx) => {
        const el = document.createElement('div');
        el.className = 'caption-sentence';
        if (idx < finalSentences.length - 1) el.classList.add('previous');
        if (paragraphStartFlags[idx]) {
            el.classList.add('paragraph-start');
            el.dataset.paragraphStart = '1';
        }
        el.innerHTML = formatBionicReading(sentence);
        transcriptContent.appendChild(el);
    });

    const isStreaming = (currentMode === 'smooth' || isPacedReadingEnabled);
    const interimNode = getInterimNode();
    if (!isFinalOnlyMode && interimText) {
        if (isStreaming) {
            interimNode.innerHTML = '';
            interimNode.style.display = 'none';
            updateSmoothInterimTarget(interimText);
        } else {
            interimNode.innerHTML = formatInterimWithFillers(interimText);
            interimNode.style.display = 'block';
        }
    } else {
        interimNode.innerHTML = '';
        interimNode.style.display = 'none';
    }

    if (autoScroll && wordStreamQueue.length === 0) scrollToBottom(false);
    updateSentenceAges();
}

function mergeSnapshotTailEntries(entries, cap) {
    if (!Array.isArray(entries) || entries.length === 0) return false;
    const tailWindow = finalSentences.slice(-Math.max(30, entries.length));
    const existingTailSet = new Set(tailWindow.map(s => (s || '').trim()));
    let added = 0;
    for (const item of entries) {
        if (!item || !item.text || existingTailSet.has(item.text)) continue;
        finalSentences.push(item.text);
        paragraphStartFlags.push(Boolean(item.isParagraphStart));
        added++;
    }
    if (added === 0) return false;
    while (finalSentences.length > cap) finalSentences.shift();
    while (paragraphStartFlags.length > cap) paragraphStartFlags.shift();
    syncParagraphStartIndices();
    renderCaptions();
    scrollToBottom(false);
    return true;
}

// Fetch session transcript history from server so Scrollable History is immediately populated
async function loadServerHistory(forceSync = false) {
    if (currentMode === 'live' && !forceSync) return;
    const requestedLang = currentLang;
    const wasForceSync = Boolean(forceSync);
    let myToken = 0;
    if (wasForceSync) {
        forceSyncInFlight = true;
        myToken = ++forceSyncToken;
        pendingReconnectSnapshot = null;
    }
    try {
        const langParam = (requestedLang && requestedLang !== 'en')
            ? `&lang=${encodeURIComponent(requestedLang)}`
            : '';
        const sinceId = (wasForceSync && lastHistoryId > 0) ? lastHistoryId : 0;
        const sinceParam = sinceId > 0 ? `&since_id=${encodeURIComponent(sinceId)}` : '';
        let res = await fetch(`/api/history?limit=300${sinceParam}${langParam}`);
        if (!res.ok) {
            res = await fetch(`/api/transcript/history?limit=300${sinceParam}${langParam}`);
        }
        if (currentLang !== requestedLang) return;
        if (wasForceSync && myToken !== forceSyncToken) return;
        if (res.ok) {
            const data = await res.json();
            if (currentLang !== requestedLang) return;
            if (wasForceSync && myToken !== forceSyncToken) return;
            let populatedFromEntries = false;
            if (Array.isArray(data.history) && data.history.length > 0) {
                const chronological = [...data.history].reverse();
                const entries = [];
                for (const e of chronological) {
                    if (!e) continue;
                    const txt = (e.text || '').trim();
                    if (!txt) continue;
                    const histId = (typeof e.history_id === 'number' && e.history_id > 0)
                        ? e.history_id
                        : (typeof e.id === 'number' && e.id > 0 ? e.id : 0);
                    if (histId > lastHistoryId) {
                        lastHistoryId = histId;
                    }
                    entries.push({
                        text: txt,
                        isParagraphStart: Boolean(e.is_paragraph_start),
                    });
                }
                if (entries.length > 0) {
                    populatedFromEntries = true;
                    const cap = (currentMode === 'live') ? 2 : maxHistorySentences;
                    if (wasForceSync && finalSentences.length > 0) {
                        if (!mergeSnapshotTailEntries(entries, cap)) return;
                    } else {
                        const sliced = entries.slice(-cap);
                        finalSentences = sliced.map(item => item.text);
                        paragraphStartFlags = sliced.map(item => item.isParagraphStart);
                        if (currentMode !== 'live') {
                            hasFullHistoryLoaded = true;
                            historyLoadedLang = requestedLang;
                            awaitingLangSnapshot = false;
                        }
                        syncParagraphStartIndices();
                        renderCaptions();
                        scrollToBottom(false);
                    }
                }
            }
            if (!populatedFromEntries && !wasForceSync && currentMode !== 'live') {
                historyLoadedLang = requestedLang;
                awaitingLangSnapshot = false;
            }
        }
    } catch (e) {
        console.error("Failed to load server transcript history:", e);
    } finally {
        if (wasForceSync && myToken === forceSyncToken) {
            forceSyncInFlight = false;
            const deferred = pendingReconnectSnapshot;
            pendingReconnectSnapshot = null;
            if (Array.isArray(deferred) && deferred.length > 0 && currentLang === requestedLang) {
                const cap = (currentMode === 'live') ? 2 : maxHistorySentences;
                mergeSnapshotTailEntries(deferred, cap);
            }
        }
    }
}
