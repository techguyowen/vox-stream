"""Music Detection and Caption Suppression for VoxStream.

Dual-layer detection:
1. Text/Token Guard: Recognizes musical note characters (♪, ♫), bracketed music tags ([music], [singing]),
   flanked song lyrics, and repetitive autoregressive hallucination loops.
2. Acoustic Guard: Sliding-window spectral flatness, harmonic concentration, and zero-crossing rate
   to identify sustained church organ, piano chords, and worship pads in the absence of speech formants.
"""

from __future__ import annotations

import collections
import logging
import math
import re
from typing import Deque, List, Optional, Tuple

try:
    import numpy as np
except ImportError:
    np = None

logger = logging.getLogger("obs_captioner.music")

# Module-level Hanning window cache to eliminate repeated allocations per chunk
_HANNING_WINDOWS: dict[int, np.ndarray] = {}
_BIN_RANGES: dict[tuple[int, int], tuple[int, int]] = {}


def _get_hanning_window(size: int) -> np.ndarray:
    w = _HANNING_WINDOWS.get(size)
    if w is None:
        w = np.hanning(size).astype(np.float32)
        _HANNING_WINDOWS[size] = w
    return w


def _get_bin_range(sample_rate: int, freq_bins: int) -> tuple[int, int]:
    r = _BIN_RANGES.get((sample_rate, freq_bins))
    if r is None:
        min_bin = max(1, int(100.0 * freq_bins / (sample_rate / 2)))
        max_bin = min(freq_bins, int(4000.0 * freq_bins / (sample_rate / 2)))
        r = (min_bin, max_bin)
        _BIN_RANGES[(sample_rate, freq_bins)] = r
    return r

# Musical symbols emitted by Whisper, Moonshine, and other ASR models
MUSIC_SYMBOLS = set("♪♫♩♬♭♯")

# Regex patterns for music tags and musical descriptions.
# Note: crowd sounds (applause/cheering/laughter) are sound effects, not music;
# SenseVoice event captions such as "[Applause]" must stay visible.
MUSIC_TAG_PATTERNS = [
    re.compile(
        r"\[[^\]]*(?:music|singing|chords|instrumental|choir|organ|piano|guitar|hymn)[^\]]*\]",
        re.IGNORECASE,
    ),
    re.compile(
        r"\([^)]*(?:music|singing|chords|instrumental|choir|organ|piano|guitar|hymn)[^)]*\)",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*[♪♫♩♬♭♯].*[♪♫♩♬♭♯]\s*$",
        re.IGNORECASE,
    ),
]

# Symbols pattern
MUSIC_CHAR_PATTERN = re.compile(r"[♪♫♩♬♭♯]")

# Known neural ASR hallucination patterns (YouTube subtitle artifacts, silence phantoms)
HALLUCINATION_PHRASES = [
    "satsang with mooji",
    "amara.org",
    "thank you for watching",
    "thanks for watching",
    "please subscribe",
    "subscribe to our channel",
    "subtitles by",
    "transcribed by",
    "translated by",
    "english subtitles",
    "like and subscribe",
]

# Single-word sacred chants ("amen amen amen") are worship refrains, not
# autoregressive loops, so short runs of these words are exempt from the
# 1-gram repetition check (long runaway loops are still suppressed).
SACRED_CHANT_WORDS = {
    "amen", "hallelujah", "alleluia", "holy", "hosanna",
    "jesus", "christ", "god", "lord", "glory",
}


# Orphan function words / click noise phonemes emitted during silence/breaths
ORPHAN_NOISE_WORDS = {
    "it", "and", "in", "to", "the", "a", "an", "s", "sun", "so",
    "i", "or", "of", "on", "at", "by", "as", "is", "it's", "its",
    "he", "she", "we", "they", "that", "this", "uh", "um", "ah", "oh",
}


def is_repetition_loop(text: str) -> bool:
    """Detect autoregressive repetition loops typical of Whisper/Moonshine during music or sustained tones.

    Examples:
      'Thank you. Thank you. Thank you. Thank you.' -> True
      'you you you you you' -> True
      'Hallelujah Amen Hallelujah Amen Hallelujah Amen' -> True
      'everything dot everything dot dot' -> True
      'other in other other in other other' -> True
    """
    if not text:
        return False

    words = re.findall(r"\b\w+\b", text.lower())
    total_words = len(words)
    if total_words < 3:
        return False

    # Check for hallucinated punctuation dictation loops like 'everything dot everything dot dot'
    if "dot" in words and words.count("dot") >= 2:
        return True

    # Check for vocabulary collapse / low entropy (e.g. 'other in other other in other other').
    # Thresholds stay above short liturgical refrains ("Holy holy holy is the Lord").
    counts = collections.Counter(words)
    most_common_word, most_common_count = counts.most_common(1)[0]
    if total_words >= 6 and (most_common_count / total_words) >= 0.6:
        return True
    if total_words >= 7 and len(counts) <= 2:
        return True

    # Check 1-gram, 2-gram, 3-gram, 4-gram repetitions
    max_gram = min(4, total_words // 3)
    for n in range(1, max_gram + 1):
        for i in range(total_words - n * 3 + 1):
            ngram = words[i : i + n]
            count = 1
            j = i + n
            while j + n <= total_words and words[j : j + n] == ngram:
                count += 1
                j += n
            # Single-word chants of sacred words ("amen amen amen") are worship,
            # not decoder loops, unless they run away past a short refrain.
            if (
                n == 1
                and ngram[0] in SACRED_CHANT_WORDS
                and total_words <= 8
            ):
                continue
            # If repeated at least 3 times and covers at least 50% of the utterance
            if count >= 3 and (count * n) >= (total_words * 0.5):
                return True

    return False


def is_orphan_noise(text: str, strict: bool = False) -> bool:
    """Detect isolated 1-2 word noise fragments/clicks during pauses or music (e.g. 'It.', 'Sun.', 'S new.', 'In.')."""
    if not text:
        return False
    words = re.findall(r"\b\w+\b", text.lower())
    if not words:
        return False

    if len(words) == 1:
        if strict:
            # In strict mode, single orphan words (except sacred essentials) are dropped during music
            if words[0] in {"amen", "hallelujah", "jesus", "christ", "god", "pray", "praying", "prayer", "bible"}:
                return False
            return True
        return words[0] in ORPHAN_NOISE_WORDS

    if len(words) <= 3 and strict:
        # In strict mode, drop fragmented 2-3 word lyric mutterings
        if all(w in ORPHAN_NOISE_WORDS or w in {"friend", "liar", "water", "speak", "wait", "side", "bye", "sigh", "now", "glory", "thee"} for w in words):
            return True

    if len(words) == 2:
        phrase = " ".join(words)
        if phrase in {"s new", "in other", "and so", "it is", "that the"}:
            return True
        if all(w in ORPHAN_NOISE_WORDS for w in words):
            return True

    return False


def is_music_text(text: str, strict: bool = False) -> bool:
    """Return True if the transcript is identified as music, singing, or a music hallucination."""
    if not text:
        return False

    stripped = text.strip()
    if not stripped:
        return False

    lower_text = stripped.lower()

    # 1. Known neural ASR hallucination phrases (silence / sustained tone artifacts).
    # Only when they dominate the utterance: a sermon sentence that merely
    # contains such a phrase ("Thank you for watching online, see you Sunday")
    # is legitimate speech and must be kept.
    matched_hallucinations = [h for h in HALLUCINATION_PHRASES if h in lower_text]
    if matched_hallucinations:
        total_words = len(re.findall(r"\b\w+\b", lower_text))
        remainder = lower_text
        for h in sorted(matched_hallucinations, key=len, reverse=True):
            remainder = remainder.replace(h, " ")
        remaining_words = len(re.findall(r"\b\w+\b", remainder))
        if total_words and (total_words - remaining_words) / total_words >= 0.5:
            return True

    # 2. Direct musical note symbols (if note is present at start/end or dominates)
    if any(c in MUSIC_SYMBOLS for c in stripped):
        # Clean out notes and punctuation: if nothing left, it's 100% music symbol
        no_notes = re.sub(r"[♪♫♩♬♭♯\s.,!?:;\"'()\[\]\-_]", "", stripped)
        if not no_notes:
            return True
        # If starts with or ends with a music symbol (typical of transcribed lyrics: '♪ Amazing grace ♪')
        if stripped[0] in MUSIC_SYMBOLS or stripped[-1] in MUSIC_SYMBOLS:
            return True
        # If text contains musical notes anywhere
        return True

    # 3. Bracketed or parenthesized music/sound tags
    for pat in MUSIC_TAG_PATTERNS:
        if pat.search(stripped):
            return True

    # 4. Autoregressive hallucination loop check (repetition loops, dot loops, low entropy)
    if is_repetition_loop(stripped):
        return True

    # 5. Orphan single-token noise click artifacts (e.g. 'It.', 'Sun.', 'S new.', 'And.')
    if is_orphan_noise(stripped, strict=strict):
        return True

    return False


class AcousticMusicDetector:
    """Sliding-window acoustic music and tonality detector.

    Analyzes spectral flatness and zero-crossing rates over 1.0–1.5s sliding windows.
    Sustained musical chords (organ, worship synth pads, piano decay) exhibit near-zero
    spectral flatness and harmonic stability without the rapid consonant transients of speech.
    Supports a Strict mode that accommodates full worship band percussion and introduces a
    3-second hold hangover so singing between bars is completely silenced.
    """

    def __init__(self, window_frames: int = 12):
        self.window_frames = window_frames
        # Each entry: (rms_db, spectral_flatness, zcr)
        self._history: Deque[Tuple[float, float, float]] = collections.deque(maxlen=window_frames)
        self.music_detected: bool = False
        self._music_hold_counter: int = 0

    def reset(self) -> None:
        """Clear analysis history."""
        self._history.clear()
        self.music_detected = False
        self._music_hold_counter = 0

    def process_chunk(
        self,
        audio_chunk_bytes: bytes,
        sample_rate: int = 16000,
        noise_gate_db: float = -45.0,
        strict: bool = False,
        precomputed_rms_db: Optional[float] = None,
    ) -> bool:
        """Process one 100ms PCM chunk and return True if sustained acoustic music is detected."""
        if np is None or not audio_chunk_bytes:
            return False

        try:
            even_len = len(audio_chunk_bytes) & ~1
            if even_len == 0:
                return False

            samples = np.frombuffer(audio_chunk_bytes[:even_len], dtype=np.int16).astype(np.float32)
            if len(samples) < 128:
                return False

            # 1. RMS Energy
            if precomputed_rms_db is not None:
                rms_db = precomputed_rms_db
            else:
                mean_sq = float(np.dot(samples, samples) / len(samples))
                if mean_sq <= 0:
                    rms_db = -100.0
                else:
                    rms_db = 10.0 * math.log10(mean_sq / 1073676289.0)

            if rms_db < noise_gate_db:
                # Below noise gate -> silence/inactive
                self._history.append((rms_db, 1.0, 0.0))
                if self._music_hold_counter > 0:
                    self._music_hold_counter -= 1
                    return True
                self.music_detected = False
                return False

            # 2. Zero-Crossing Rate (ZCR)
            zero_crossings = np.count_nonzero((samples[:-1] > 0) != (samples[1:] > 0))
            zcr = float(zero_crossings) / len(samples)

            # 3. Spectral Flatness (Wiener entropy)
            # Apply cached Hanning window to reduce spectral leakage
            window = _get_hanning_window(len(samples))
            windowed = samples * window
            rfft = np.fft.rfft(windowed)
            # Calculate power spectrum (real^2 + imag^2) directly without intermediate sqrt
            spectrum = (rfft.real * rfft.real + rfft.imag * rfft.imag) + 1e-10

            # Focus on 100 Hz - 4000 Hz where musical harmonics and speech reside
            min_bin, max_bin = _get_bin_range(sample_rate, len(spectrum))
            sub_spectrum = spectrum[min_bin:max_bin]

            geo_mean = float(np.exp(np.mean(np.log(sub_spectrum))))
            arith_mean = float(np.mean(sub_spectrum))
            spectral_flatness = geo_mean / arith_mean if arith_mean > 0 else 1.0

            self._history.append((rms_db, spectral_flatness, zcr))

            # Need at least 6 frames (~600ms) of history to evaluate stability
            if len(self._history) < 6:
                if self._music_hold_counter > 0:
                    self._music_hold_counter -= 1
                    return True
                return False

            # Filter for active frames (above noise gate)
            active_frames = [f for f in self._history if f[0] >= noise_gate_db]
            n_active = len(active_frames)
            if n_active < 5:
                if self._music_hold_counter > 0:
                    self._music_hold_counter -= 1
                    return True
                self.music_detected = False
                return False

            # Single-pass fast statistics over active window (5-12 frames)
            sum_flatness = 0.0
            sum_sq_flatness = 0.0
            sum_zcr = 0.0
            max_zcr = -1.0

            for f in active_frames:
                fl = f[1]
                zc = f[2]
                sum_flatness += fl
                sum_sq_flatness += fl * fl
                sum_zcr += zc
                if zc > max_zcr:
                    max_zcr = zc

            mean_flatness = sum_flatness / n_active
            var_flatness = max(0.0, (sum_sq_flatness / n_active) - (mean_flatness * mean_flatness))
            std_flatness = math.sqrt(var_flatness)
            mean_zcr = sum_zcr / n_active

            # Acoustic music signature:
            # In strict mode: thresholds are broader to reliably detect full worship bands with drums/percussion
            flatness_limit = 0.085 if strict else 0.045
            std_flatness_limit = 0.038 if strict else 0.025
            zcr_limit = 0.24 if strict else 0.16
            max_zcr_limit = 0.32 if strict else 0.25

            is_tonal_music = (
                mean_flatness < flatness_limit
                and std_flatness < std_flatness_limit
                and mean_zcr < zcr_limit
                and max_zcr < max_zcr_limit
            )

            if is_tonal_music:
                # Hold hangover: 30 frames (3.0s) in strict mode, 10 frames (1.0s) in standard mode
                self._music_hold_counter = 30 if strict else 10
                self.music_detected = True
                return True

            if self._music_hold_counter > 0:
                self._music_hold_counter -= 1
                self.music_detected = True
                return True

            self.music_detected = False
            return False

        except Exception as e:
            logger.debug(f"Acoustic music analysis error: {e}")
            return False
