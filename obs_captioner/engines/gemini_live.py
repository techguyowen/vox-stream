"""Gemini 3.5 Transcribe Live Multimodal Streaming API Engine.

Implements official Google Gemini Live Transcribe specifications:
https://ai.google.dev/gemini-api/docs/live-api/live-transcribe#websockets
- Native SMART mode (automatic disfluency removal, formatting, and grammar polish) vs VERBATIM
- Native customVocabulary biasing (up to 1,000 domain-specific terms)
- Native languageCodes biasing and automatic language detection
- Dual-channel streaming: speculative interimInputTranscription vs authoritative inputTranscription
- Zero-latency Hybrid VAD signaling (audioStreamEnd) driven by local Silero VAD
- Resilient raw WebSockets transport over aiohttp with automatic reconnection
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass, field
import json
import logging
import os
import re
import ssl
import time
from typing import AsyncGenerator, Callable, Dict, List, Optional, Tuple, Any, Sequence

import aiohttp

from .base import BaseSTTEngine, CaptionCallback, TranscriptEvent
from ..config import AppConfig
from ..formatter import is_hallucinated_or_leaked_text
from ..music import is_music_text
from ..vad import VoiceActivityDetector
from ..gemini_models import (
    sanitize_gemini_api_key,
    validate_gemini_api_key,
    check_gemini_dns_liveness,
    get_fallback_model_id,
    check_model_deprecation,
    format_gemini_model_display_name,
)

logger = logging.getLogger("obs_captioner.engine.gemini")

GEMINI_LIVE_WS_URL = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"

# Resilient startup tuning. Right after a reboot, network restart, cold start,
# or software update, DNS resolution, TLS handshake, or routing frequently takes
# 4-8s to settle, so a single fast handshake attempt is not enough.
INIT_MAX_ATTEMPTS = 4
INIT_RETRY_DELAYS = (0.0, 2.0, 4.0, 6.0)
INIT_CONNECT_TIMEOUT = 10.0
INIT_TOTAL_TIMEOUT = 10.0
INIT_RECEIVE_TIMEOUT = 10.0

# Streaming reconnection uses exponential backoff capped at this maximum,
# with fast reconnect (150ms) when an already-healthy session drops mid-stream.
FAST_RECONNECT_DELAY = 0.15
HEALTHY_SESSION_MIN_UPTIME_SEC = 3.0
STREAM_RECONNECT_INITIAL_DELAY = 2.0
STREAM_RECONNECT_MAX_DELAY = 15.0
DISCONNECT_DEDUP_WINDOW_SEC = 5.0

_UNSET = object()


@dataclass
class _TurnStateSnapshot:
    finalized_turn_prefix: str = ""
    latest_interim_text: Optional[str] = None
    turn_spaced_pairs: set[Tuple[str, str]] = field(default_factory=set)
    session_finalized_tokens: List[str] = field(default_factory=list)
    session_finalized_sentence_tokens: List[List[str]] = field(default_factory=list)
    session_has_prior_turn: bool = False


@dataclass
class _VadPauseState:
    speech_active: bool = False
    speech_start_time: float = 0.0
    last_speech_time: float = 0.0
    stream_end_sent: bool = False


# Session duration thresholds for proactive graceful rotation (Google 600s ceiling)
SESSION_PREWARM_THRESHOLD_SEC = 175.0   # (~2.9 minutes) start background pre-warm of replacement socket
SESSION_ROTATION_THRESHOLD_SEC = 180.0  # (3.0 minutes) preferred natural pause rotation threshold
SESSION_HARD_ROTATION_SEC = 240.0       # (4.0 minutes) forced handover ceiling
PREWARM_CONNECT_TIMEOUT = 5.0

# gemini-transcribe-live-1 has a 32,768-token input ceiling (~21.8 min at 25 tok/s);
# chaining sessionResumption across proactive rotations caused ~0.55x real-time lag
# after ~80 min of service on 2026-12-13.
CONTEXT_COMPRESSION_TRIGGER_TOKENS = 12000
CONTEXT_COMPRESSION_TARGET_TOKENS = 6000
VAD_PAUSE_STREAM_END_MIN_SEC = 2.5

RECOMMENDED_CUSTOM_VOCAB_LIMIT = 100
MAX_CUSTOM_VOCAB_API_LIMIT = 1000

GEMINI_CHURCH_BIASING_TERMS: Tuple[str, ...] = (
    "Jesus Christ", "Holy Spirit", "Doxology", "Benediction", "Pentecost",
    "Eucharist", "Gethsemane", "Golgotha", "Calvary", "Hallelujah",
    "Alleluia", "Hosanna", "Maranatha", "Immanuel", "Yahweh",
    "Propitiation", "Sanctification", "Justification", "Atonement", "Eschatology",
    "Hermeneutics", "Exegesis", "Soteriology", "Incarnation", "Resurrection",
    "Crucifixion", "Apostles' Creed", "Nicene Creed", "Sermon on the Mount", "Great Commission",
    "Gaudete", "Epiphany", "Advent", "Lenten", "Genesis",
    "Exodus", "Leviticus", "Deuteronomy", "Nehemiah", "Ecclesiastes",
    "Isaiah", "Jeremiah", "Lamentations", "Ezekiel", "Habakkuk",
    "Zephaniah", "Zechariah", "Malachi", "Matthew", "Romans",
    "1 Corinthians", "2 Corinthians", "Galatians", "Ephesians", "Philippians",
    "Colossians", "1 Thessalonians", "2 Thessalonians", "1 Timothy", "2 Timothy",
    "Philemon", "Hebrews", "1 Peter", "2 Peter", "Revelation",
)



class ParsedTranscriptTuple(tuple):
    """3-element tuple (text, is_final, translated_text) with backwards-compatible 2-tuple equality."""

    def __new__(cls, text: str, is_final: bool, translated_text: Optional[str] = None):
        return super().__new__(cls, (text, is_final, translated_text))

    @property
    def text(self) -> str:
        return self[0]

    @property
    def is_final(self) -> bool:
        return self[1]

    @property
    def translated_text(self) -> Optional[str]:
        return self[2]

    def __eq__(self, other: Any) -> bool:
        if isinstance(other, tuple):
            if len(other) == 2:
                return (self[0], self[1]) == other
            elif len(other) == 3:
                return (self[0], self[1], self[2]) == other
        return super().__eq__(other)

    def __ne__(self, other: Any) -> bool:
        return not self.__eq__(other)


def _is_duplicate_of_events(text: str, events: Sequence[Tuple[Any, ...]]) -> bool:
    """Return True when an interim hypothesis merely restates an event's text.

    Same-message interim/final pairs overlap when the interim is a stale
    prefix of the just-finalized utterance; genuinely newer speech extends
    beyond the finals and must still be emitted.
    """
    candidate = " ".join(str(text).split()).casefold()
    if not candidate:
        return True
    for ev in events:
        event_text = ev[0]
        existing = " ".join(str(event_text).split()).casefold()
        if candidate and existing and candidate in existing:
            return True
    return False


_WORD_NORM_RE = re.compile(r"[^\w']+", re.UNICODE)


def _norm_word(w: str) -> str:
    return _WORD_NORM_RE.sub("", w).strip("'").casefold()


def _filter_stutter_tokens(raw_words: Sequence[str]) -> List[str]:
    """Normalize words while dropping hyphenated stutter fragments (e.g. 'Wai-' before 'Wait')."""
    filtered: List[str] = []
    n = len(raw_words)
    for i, w in enumerate(raw_words):
        norm = _norm_word(w)
        if not norm:
            continue
        is_hyphen_frag = w.rstrip("\"'”’)]").endswith("-") and 1 <= len(norm) <= 4
        if is_hyphen_frag:
            continue
        if i + 1 < n and 1 <= len(norm) <= 3:
            next_norm = _norm_word(raw_words[i + 1])
            if next_norm and len(next_norm) > len(norm) and next_norm.startswith(norm) and w.endswith("-"):
                continue
        filtered.append(norm)
    return filtered


def _strip_finalized_prefix(text: str, finalized_prefix: str) -> str:
    """Strip already-finalized prefix text from cumulative turn transcriptions.

    Matches normalized word tokens from the start of `text` against the words
    of `finalized_prefix`, tolerating minor ASR word revisions (>= 70% word
    overlap or exact 2-word tail anchor at the prefix boundary), case/punctuation
    differences, mid-turn SMART mode rewrites (dropping early clauses), and
    leading disfluency/stutter removals.
    """
    if not text or not finalized_prefix:
        return (text or "").strip()

    raw_text = text.strip()
    raw_prefix = finalized_prefix.strip()
    if not raw_text or not raw_prefix:
        return raw_text

    # Fast exact case-insensitive prefix check
    if raw_text.casefold().startswith(raw_prefix.casefold()):
        remainder = re.sub(r"^[\s.,;!?:\"')\]—\-]+", "", raw_text[len(raw_prefix):]).strip()
        rem_words = remainder.split()
        pref_last = _norm_word(raw_prefix.split()[-1]) if raw_prefix.split() else ""
        if (
            rem_words
            and pref_last
            and _norm_word(rem_words[0]) == pref_last
            and (len(rem_words) <= 2 or rem_words[0].rstrip("\"'”’)]").endswith((".", "!", "?")))
        ):
            remainder = " ".join(rem_words[1:]).strip()
        return remainder

    raw_prefix_words = raw_prefix.split()
    prefix_tokens = _filter_stutter_tokens(raw_prefix_words)
    if not prefix_tokens:
        prefix_tokens = [_norm_word(t) for t in raw_prefix_words if _norm_word(t)]
    if not prefix_tokens:
        return raw_text

    text_matches = [m for m in re.finditer(r"\S+", raw_text) if _norm_word(m.group(0))]
    text_tokens = [_norm_word(m.group(0)) for m in text_matches]

    n_pref = len(prefix_tokens)
    n_text = len(text_tokens)
    if n_text == 0:
        return raw_text

    # Check if the incoming utterance is 100% covered as a prefix or contiguous subsequence of prefix_tokens
    if n_text <= n_pref:
        if text_tokens == prefix_tokens[:n_text]:
            return ""
        if n_text >= 2:
            for start_idx in range(0, n_pref - n_text + 1):
                if prefix_tokens[start_idx : start_idx + n_text] == text_tokens:
                    return ""

    from collections import Counter

    # Search candidate cut positions around n_pref (+/- tolerance for ASR insertions/deletions)
    best_cut_idx = 0
    best_score = 0.0
    tolerance = max(4, n_pref // 4)
    min_k = max(1, min(n_text, n_pref - tolerance))
    max_k = min(n_text, n_pref + tolerance)

    # First check exact token sequence match
    if n_text >= n_pref and text_tokens[:n_pref] == prefix_tokens:
        best_cut_idx = n_pref
        best_score = 1.0
    else:
        pref_counts = Counter(prefix_tokens)
        for k in range(min_k, max_k + 1):
            cand_tokens = text_tokens[:k]
            if not cand_tokens:
                continue
            cand_counts = Counter(cand_tokens)
            common = sum(min(pref_counts[w], cand_counts[w]) for w in pref_counts)
            # Check boundary alignment (last words of prefix vs candidate end, or punctuation boundary)
            raw_cand_last = text_matches[k - 1].group(0)
            raw_pref_last = raw_prefix_words[-1]
            punct_end_match = (
                raw_cand_last[-1] in ".?!,;:" and raw_pref_last[-1] in ".?!,;:"
            )
            exact_two_tail = (
                len(cand_tokens) >= 2
                and len(prefix_tokens) >= 2
                and cand_tokens[-2:] == prefix_tokens[-2:]
            )
            tail_match = (
                cand_tokens[-1] == prefix_tokens[-1]
                or (len(cand_tokens) >= 2 and len(prefix_tokens) >= 2 and cand_tokens[-2] == prefix_tokens[-2])
            )
            score = common / max(n_pref, len(cand_tokens))
            if exact_two_tail:
                score += 0.25
            elif tail_match:
                score += 0.05
            elif k > 2 and cand_tokens[-1] != prefix_tokens[-1]:
                score -= 0.15
            if punct_end_match:
                score += 0.04
            if k == n_pref:
                score += 0.02
            if score > best_score:
                best_score = score
                best_cut_idx = k

    if best_score >= 0.72 and best_cut_idx > 0:
        if best_cut_idx >= len(text_matches):
            return ""
        slice_pos = text_matches[best_cut_idx].start()
        remainder = re.sub(r"^[\s.,;!?:\"')\]—\-]+", "", raw_text[slice_pos:]).strip()
        # Strip single-word echo of the last prefix word (e.g. "...branches.'\" Branches. To understand...")
        rem_words = remainder.split()
        if (
            rem_words
            and prefix_tokens
            and _norm_word(rem_words[0]) == prefix_tokens[-1]
            and (len(rem_words) <= 2 or rem_words[0].rstrip("\"'”’)]").endswith((".", "!", "?")))
        ):
            remainder = " ".join(rem_words[1:]).strip()
        return remainder

    # Suffix-to-Prefix Overlap Matching (handles mid-turn SMART mode rewrites that drop early clauses)
    max_overlap = min(n_pref, n_text)
    for k in range(max_overlap, 1, -1):
        if text_tokens[:k] == prefix_tokens[-k:]:
            raw_cand_last = text_matches[k - 1].group(0)
            if k >= 3 or sum(len(w) for w in text_tokens[:k]) >= 6 or raw_cand_last[-1] in ".?!,;:":
                if k >= len(text_matches):
                    return ""
                slice_pos = text_matches[k].start()
                remainder = raw_text[slice_pos:]
                return re.sub(r"^[\s.,;!?:\"')\]—\-]+", "", remainder).strip()

    # Fuzzy Suffix-to-Prefix Overlap Matching (when SMART mode both drops an early sentence and slightly revises a word)
    best_sub_cut = 0
    best_sub_score = 0.0
    for start_i in range(1, n_pref - 2):
        sub_pref = prefix_tokens[start_i:]
        m = len(sub_pref)
        if m < 3:
            break
        sub_counts = Counter(sub_pref)
        s_min_k = max(3, min(n_text, m - 2))
        s_max_k = min(n_text, m + 2)
        for k in range(s_min_k, s_max_k + 1):
            cand_tokens = text_tokens[:k]
            if not cand_tokens or cand_tokens[-1] != sub_pref[-1]:
                continue
            if len(cand_tokens) >= 2 and len(sub_pref) >= 2 and cand_tokens[-2] != sub_pref[-2]:
                raw_cand_last = text_matches[k - 1].group(0)
                if raw_cand_last[-1] not in ".?!,;:":
                    continue
            cand_counts = Counter(cand_tokens)
            common = sum(min(sub_counts[w], cand_counts[w]) for w in sub_counts)
            overlap_ratio = common / max(m, k)
            if overlap_ratio >= 0.78 and k > best_sub_cut:
                best_sub_cut = k
                best_sub_score = overlap_ratio

    if best_sub_score >= 0.78 and best_sub_cut > 0:
        if best_sub_cut >= len(text_matches):
            return ""
        slice_pos = text_matches[best_sub_cut].start()
        remainder = raw_text[slice_pos:]
        return re.sub(r"^[\s.,;!?:\"')\]—\-]+", "", remainder).strip()

    return raw_text


_ABBREV_WORDS = {
    "dr.", "mr.", "mrs.", "ms.", "prof.", "rev.", "st.", "jr.", "sr.",
    "vs.", "etc.", "e.g.", "i.e.", "u.s.", "u.s.a.", "u.k.", "a.m.", "p.m.",
    "no.", "fig.", "inc.", "ltd.", "co.", "corp.", "gen.", "col.", "lt.", "sgt.",
    "ch.", "chap.", "v.", "vss.", "ver.", "ps.", "matt.", "heb.", "cor.",
    "rom.", "deut.", "lev.", "num.", "ex.", "exod.", "chron.", "sam.",
    "tim.", "thess.", "pet.", "phil.", "col.", "eph.", "gal.", "cf.",
    "approx.", "est.", "min.", "sec.",
}

_SENTENCE_BOUNDARY_RE = re.compile(r'([.?!]+["\'”’)]*)\s+')
_CLAUSE_JOINERS = {";", ":", "—", "–", "--"}
_CONJUNCTION_WORDS = {"and", "but", "so"}
_SUBORDINATING_CLAUSE_WORDS = {"than", "because", "where", "when", "which", "though", "although"}
_DANGLING_CONNECTORS = {
    "and", "but", "or", "so", "because", "that", "to", "for", "in", "with", "of",
    "by", "from", "into", "onto", "upon", "about", "through", "without", "within",
    "between", "under", "over", "after", "before", "during", "until", "than", "as", "like",
}

_LEGITIMATE_COMPOUNDS = {
    "relationship", "relationships", "partnership", "partnerships", "fellowship", "fellowships",
    "discipleship", "leadership", "stewardship", "worship", "hardship", "hardships",
    "friendship", "friendships", "membership", "citizenship", "internship", "scholarship",
    "ownership", "championship", "sponsorship", "bedtime", "lifetime", "something", "somethings",
    "everything", "anything", "nothing", "without", "within", "understand", "understanding",
    "understands", "understood", "whatever", "whenever", "wherever", "however", "whoever",
    "themselves", "ourselves", "yourself", "yourselves", "himself", "herself", "itself", "myself",
    "nevertheless", "nonetheless", "furthermore", "meanwhile", "otherwise", "therefore",
    "throughout", "cannot", "into", "onto", "upon", "headphone", "headphones", "friendsgiving",
    "friendsgivings", "thanksgiving", "international", "internationals", "transformation",
    "transformations", "imperceptibly", "imperceptible", "extraordinary", "supernatural",
    "unanswered", "overlook", "overlooked", "underneath", "already", "together", "today",
    "tomorrow", "tonight", "weekend", "weekends", "weekdays", "weekday", "background", "foreground",
    "underground", "anyway", "anyhow", "anymore", "someone", "somebody", "somewhere",
    "sometimes", "somewhat", "everyone", "everybody", "everywhere", "anyone", "anybody",
    "anywhere", "noone", "nobody", "nowhere", "sunglasses", "basically", "gummy", "gummies",
    "toilet", "toilets", "invest", "invests", "invested", "investing", "investment", "investments",
    "investor", "investors", "underestimate", "underestimates", "underestimated", "underestimating",
    "overestimate", "overestimates", "overestimated", "overestimating", "website", "websites",
    "hopefully", "sunday", "sundays", "hallmark", "hallmarks", "hallway", "hallways",
    "backpack", "backpacks", "creekside", "outreach", "highlight", "highlights", "highlighted",
    "highlighting", "insecurity", "insecurities", "downtown", "bookstore", "bookstores",
}


def _extract_adjacent_alpha_pairs(text: str) -> set[Tuple[str, str]]:
    """Extract adjacent purely alphabetic word pairs (w1.lower(), w2.lower()) from text."""
    pairs: set[Tuple[str, str]] = set()
    if not text:
        return pairs
    tokens = text.split()
    for i in range(len(tokens) - 1):
        w1 = re.sub(r"^[^\w]+|[^\w]+$", "", tokens[i])
        w2 = re.sub(r"^[^\w]+|[^\w]+$", "", tokens[i + 1])
        # Only pair words that had no terminal sentence punctuation between them
        if tokens[i][-1] in ".?!;:":
            continue
        if len(w1) >= 2 and len(w2) >= 2 and w1.isalpha() and w2.isalpha():
            lw1, lw2 = w1.lower(), w2.lower()
            if (lw1 + lw2) not in _LEGITIMATE_COMPOUNDS:
                pairs.add((lw1, lw2))
    return pairs


def _restore_known_interim_spaces(
    text: str,
    prev_interim: Optional[str],
    known_pairs: Optional[set[Tuple[str, str]]] = None,
) -> str:
    """Restore word spaces when Gemini glues previously-spaced words on a subsequent chunk."""
    if not text:
        return text
    pairs: set[Tuple[str, str]] = set()
    if prev_interim:
        pairs.update(_extract_adjacent_alpha_pairs(prev_interim))
    if known_pairs:
        pairs.update(known_pairs)
    if not pairs:
        return text

    pair_map: Dict[str, Tuple[str, str]] = {}
    for w1, w2 in pairs:
        concat = w1 + w2
        if len(concat) >= 5 and concat not in _LEGITIMATE_COMPOUNDS:
            pair_map[concat] = (w1, w2)

    if not pair_map:
        return text

    def _replace_tok(m: re.Match) -> str:
        tok = m.group(1)
        low = tok.lower()
        if low in pair_map:
            w1, w2 = pair_map[low]
            idx = len(w1)
            if tok.isupper():
                return f"{w1.upper()} {w2.upper()}"
            elif tok[0].isupper():
                return f"{tok[:idx]} {tok[idx:]}"
            else:
                return f"{w1} {w2}"
        return tok

    return re.sub(r"\b([A-Za-z]{5,})\b", _replace_tok, text)


_SPURIOUS_PERIOD_PREPOSITIONS = {
    "by", "from", "into", "onto", "upon", "about", "through", "without", "within",
    "between", "under", "over", "after", "before", "during", "until", "than", "as", "like",
    "to", "for", "in", "with", "of",
    "a", "an", "the", "was", "were", "is", "are", "be", "been", "being", "has", "have", "had",
}


def _is_non_terminal_numeric_token(last_token: str, cand_words: Sequence[str], trail_words: Sequence[str]) -> bool:
    """Return True when a number or citation token ending a candidate is NOT a sentence boundary."""
    if re.match(r"^\d+:\d+", last_token):
        return True
    if not re.match(r"^\d+\.?$", last_token):
        return False
    if not trail_words:
        return True
    first_trail_clean = re.sub(r"^[^\w]+|[^\w]+$", "", trail_words[0]).lower()
    if not first_trail_clean:
        return True
    # Decimal / unit / verse continuation (e.g. "3. 5 percent", "chapter 13. Verse 31")
    if (
        first_trail_clean[0].isdigit()
        or first_trail_clean in {
            "percent", "point", "verse", "verses", "starting", "beginning",
            "to", "through", "thru", "and", "or", "am", "pm",
        }
    ):
        return True
    if len(cand_words) >= 2:
        prev_clean = re.sub(r"^[^\w]+|[^\w]+$", "", cand_words[-2]).lower()
        if prev_clean in {"ch", "chap", "v", "vss", "ver", "no", "fig", "sec", "min", "est", "approx"}:
            return True
    return False


def _split_completed_sentences(
    text: str,
    max_words: int = 24,
    require_trailing_words: int = 3,
) -> Tuple[List[str], str]:
    """Split cumulative unfinalized text into (completed_sentences, remaining_interim).

    Rule A (Punctuated sentence boundary):
      Split on terminal sentence punctuation (`.`, `?`, `!`) when:
      - The completed sentence has at least 4 words (and does not end on a common
        abbreviation, verse citation, digit, or single-letter initial), AND
      - The trailing text does not start with a lowercase letter, AND
      - There are at least `require_trailing_words` (default 3) trailing words
        after the punctuation mark, proving the speaker has moved on and ASR
        punctuation has stabilized.

    Rule B (Word ceiling split):
      If remaining contains ANY terminal sentence punctuation ([.?!]), Rule B
      is skipped to allow sentence boundary stabilization or turn completion.
      For true unpunctuated run-on speech (no period anywhere):
      - Only triggers when word count >= max(32, effective_max + 8).
      - Splits on true clause breaks (`;`, `—`, or coordinating conjunctions
        `and`, `but`, `so` preceded by >= 10 words).
      - Otherwise splits cleanly at `effective_max`.
    """
    effective_max = max(12, min(80, int(max_words or 24)))
    completed: List[str] = []
    remaining = (text or "").strip()
    if not remaining:
        return completed, ""

    # Rule A: Punctuated sentence boundaries
    while remaining:
        split_done = False
        for match in _SENTENCE_BOUNDARY_RE.finditer(remaining):
            end_pos = match.end(1)
            after_pos = match.end()
            candidate_sent = remaining[:end_pos].strip()
            trailing_text = remaining[after_pos:].strip()

            cand_words = candidate_sent.split()
            trail_words = trailing_text.split()

            if len(cand_words) < 4:
                continue

            last_token = cand_words[-1].lower().lstrip("\"'“‘(")
            if last_token in _ABBREV_WORDS:
                continue
            # Avoid splitting on single-letter initials like "J. R. Tolkien"
            if re.match(r"^[a-z]\.$", last_token):
                continue
            # Ignore non-terminal numbers with periods ("3. 5 percent") or verse citations ("15:1-3.", "15:1.")
            if _is_non_terminal_numeric_token(last_token, cand_words, trail_words):
                continue

            if not trail_words:
                continue

            # Do not split on spurious period after a dangling connector ("loved by. God.", "worked all through. The dough.")
            last_word_clean = re.sub(r"^[^\w]+|[^\w]+$", "", cand_words[-1]).lower()
            if last_word_clean in _SPURIOUS_PERIOD_PREPOSITIONS and candidate_sent.rstrip("\"'”’)]").endswith("."):
                next_m = _SENTENCE_BOUNDARY_RE.search(trailing_text)
                frag_words = trailing_text[:next_m.end(1)].split() if next_m else trail_words
                if len(trail_words) <= 4 or len(frag_words) <= 3 or (last_word_clean in ("of", "by", "for", "with", "to", "in", "from", "into", "onto", "upon", "about", "through", "without", "within", "between", "under", "over") and trail_words[0].lower().rstrip(".,?!") in ("blessing", "being", "making", "doing", "working", "living", "walking", "serving", "loving", "building", "bringing", "giving", "taking", "sharing", "helping", "seeking", "following", "trusting", "knowing", "seeing", "hearing")):
                    continue

            # In English, a new sentence never begins with a lowercase letter
            first_trail_char = trail_words[0].lstrip("\"'“‘([{\u201c\u2018")
            if first_trail_char and first_trail_char[0].islower():
                continue

            # Strip single-word quote-boundary echo (e.g. "...branches.'\" Branches. To understand...")
            if (
                trail_words
                and cand_words
                and _norm_word(trail_words[0]) == _norm_word(cand_words[-1])
                and (len(trail_words) <= 2 or trail_words[0].rstrip("\"'”’)]").endswith((".", "!", "?")))
            ):
                trailing_text = " ".join(trail_words[1:]).strip()
                trail_words = trailing_text.split()
                if not trail_words:
                    continue

            if len(trail_words) >= require_trailing_words:
                completed.append(candidate_sent)
                remaining = trailing_text
                split_done = True
                break

        if not split_done:
            break

    # Rule B: Word ceiling split for continuous unpunctuated run-on speech
    # If remaining contains any terminal sentence punctuation ([.?!]), DO NOT RUN RULE B.
    # Wait for the sentence boundary to stabilize or the turn to complete.
    if re.search(r"[.?!]", remaining):
        return completed, remaining

    threshold = max(32, effective_max + 8)
    while remaining:
        word_matches = list(re.finditer(r"\S+", remaining))
        if len(word_matches) < threshold:
            break

        min_preceding_words = 10
        split_word_idx: Optional[int] = None

        # Search backwards from effective_max down to min_preceding_words for the last clause boundary
        for i in range(effective_max, min_preceding_words - 1, -1):
            if i >= len(word_matches):
                continue
            prev_word = word_matches[i - 1].group(0)
            curr_word_clean = _norm_word(word_matches[i].group(0))

            # Punctuation clause break at end of word i-1 (semicolon, colon, dash)
            if prev_word[-1] in _CLAUSE_JOINERS or prev_word in _CLAUSE_JOINERS:
                split_word_idx = i
                break
            # Coordinating conjunction at start of word i preceded by >= 10 words
            if curr_word_clean in _CONJUNCTION_WORDS:
                split_word_idx = i
                break

        # Fallback to subordinating / comparative clause boundary if no coordinating conjunction or punctuation was found
        if split_word_idx is None:
            for i in range(effective_max, min_preceding_words - 1, -1):
                if i >= len(word_matches):
                    continue
                curr_word_clean = _norm_word(word_matches[i].group(0))
                if curr_word_clean in _SUBORDINATING_CLAUSE_WORDS:
                    split_word_idx = i
                    break

        if split_word_idx is None:
            split_word_idx = effective_max

        while (
            split_word_idx > min_preceding_words
            and _norm_word(word_matches[split_word_idx - 1].group(0)) in (_CONJUNCTION_WORDS | _SUBORDINATING_CLAUSE_WORDS)
        ):
            split_word_idx -= 1

        char_cut = word_matches[split_word_idx - 1].end()
        chunk_sent = remaining[:char_cut].strip()
        # Strip trailing standalone dash/semicolon if split right after it
        chunk_sent = re.sub(r"\s+[-–—;]$", "", chunk_sent).strip()
        if chunk_sent:
            completed.append(chunk_sent)
        remaining = remaining[word_matches[split_word_idx].start():].strip()

    return completed, remaining


def _split_final_paragraph(text: str, max_words: int = 24) -> List[str]:
    """Split a long finalized paragraph into readable caption sentences."""
    raw = (text or "").strip()
    if not raw:
        return []
    effective_max = max(12, min(80, int(max_words or 24)))

    # Repair spurious periods after dangling prepositions/auxiliaries/determiners when followed by a short fragment
    # (e.g. "loved by. God." -> "loved by God.", "images: a. Seed." -> "images: a seed.", "was. Expecting." -> "was expecting.")
    def _repair_dangling_periods(s: str) -> str:
        while True:
            repaired = False
            for match in _SENTENCE_BOUNDARY_RE.finditer(s):
                end_pos = match.end(1)
                after_pos = match.end()
                cand = s[:end_pos].strip()
                trail = s[after_pos:].strip()
                cand_words = cand.split()
                trail_words = trail.split()
                if not cand_words or not trail_words:
                    continue
                last_word_clean = re.sub(r"^[^\w]+|[^\w]+$", "", cand_words[-1]).lower()
                # Count words up to next sentence boundary in trail
                next_m = _SENTENCE_BOUNDARY_RE.search(trail)
                frag_words = trail[:next_m.end(1)].split() if next_m else trail_words
                if (
                    last_word_clean in _SPURIOUS_PERIOD_PREPOSITIONS
                    and cand.rstrip("\"'”’)]").endswith(".")
                    and len(frag_words) <= 3
                ):
                    first_trail = trail_words[0]
                    first_clean = re.sub(r"^[^\w]+|[^\w]+$", "", first_trail)
                    _keep_capitalized = {
                        "god", "jesus", "christ", "lord", "spirit", "father", "messiah", "savior",
                        "bible", "scripture", "scriptures", "israel", "israelites", "jerusalem",
                        "galilee", "nazareth", "rome", "costco", "waypoint", "matthew", "mark",
                        "luke", "john", "acts", "romans", "ezekiel", "psalm", "psalms", "genesis",
                        "exodus", "isaiah", "paul", "peter", "david", "moses", "abraham", "i",
                    }
                    if (
                        first_clean.lower() in {
                            "the", "a", "an", "his", "her", "their", "our", "my", "your", "its",
                            "this", "that", "these", "those", "all", "every", "some", "any",
                            "him", "them", "us", "me", "you", "it",
                        }
                        or (
                            len(frag_words) == 1
                            and first_clean.lower() not in _keep_capitalized
                            and not first_clean.isupper()
                        )
                    ):
                        first_trail_fixed = first_trail[0].lower() + first_trail[1:] if first_trail and first_trail[0].isupper() else first_trail
                        trail = first_trail_fixed + trail[len(first_trail):]
                    cand_no_period = re.sub(r'\.(?=["\'”’)\]]*$)', "", cand)
                    s = f"{cand_no_period} {trail}".strip()
                    repaired = True
                    break
            if not repaired:
                break
        return s

    raw = _repair_dangling_periods(raw)

    if len(raw.split()) <= effective_max:
        # Still check for quote-boundary echo in a short paragraph (e.g. "...branches.'\" Branches.")
        m_list = list(_SENTENCE_BOUNDARY_RE.finditer(raw))
        if m_list:
            for m_item in m_list:
                cand = raw[:m_item.end(1)].strip()
                trail = raw[m_item.end():].strip()
                c_words = cand.split()
                t_words = trail.split()
                if c_words and t_words and _norm_word(c_words[-1]) == _norm_word(t_words[0]):
                    if len(t_words) <= 2 or t_words[0].rstrip("\"'”’)]").endswith((".", "!", "?")):
                        rem_trail = " ".join(t_words[1:]).strip()
                        raw = f"{cand} {rem_trail}".strip() if rem_trail else cand
                        break
        if len(raw.split()) <= effective_max:
            return [raw]

    sentences: List[str] = []
    remaining = raw
    # 1. Split on all legitimate terminal punctuation boundaries
    while remaining:
        split_done = False
        for match in _SENTENCE_BOUNDARY_RE.finditer(remaining):
            end_pos = match.end(1)
            after_pos = match.end()
            cand = remaining[:end_pos].strip()
            trail = remaining[after_pos:].strip()
            cand_words = cand.split()
            if len(cand_words) < 4:
                continue
            last_token = cand_words[-1].lower().lstrip("\"'“‘(")
            if last_token in _ABBREV_WORDS or re.match(r"^[a-z]\.$", last_token):
                continue
            trail_words = trail.split()
            if _is_non_terminal_numeric_token(last_token, cand_words, trail_words):
                continue
            last_word_clean = re.sub(r"^[^\w]+|[^\w]+$", "", cand_words[-1]).lower()
            next_m = _SENTENCE_BOUNDARY_RE.search(trail)
            frag_words = trail[:next_m.end(1)].split() if next_m else trail_words
            if last_word_clean in _SPURIOUS_PERIOD_PREPOSITIONS and cand.rstrip("\"'”’)]").endswith(".") and (len(trail_words) <= 3 or len(frag_words) <= 3):
                continue
            if trail_words:
                first_trail_char = trail_words[0].lstrip("\"'“‘([{\u201c\u2018")
                if first_trail_char and first_trail_char[0].islower():
                    continue
                # Discard immediate echo word after sentence/quote boundary (e.g. '...perch in its branches.\'" Branches.')
                if _norm_word(trail_words[0]) == _norm_word(cand_words[-1]) and (
                    len(trail_words) <= 2 or trail_words[0].rstrip("\"'”’)]").endswith((".", "!", "?"))
                ):
                    trail_words = trail_words[1:]
                    trail = " ".join(trail_words).strip()
            if trail:
                sentences.append(cand)
                remaining = trail
                split_done = True
                break
            else:
                remaining = cand
                break
        if not split_done:
            if remaining:
                rem_words = remaining.split()
                if sentences and len(rem_words) < 3:
                    prev = sentences[-1]
                    has_unclosed_quote = (
                        (prev.count('"') % 2 == 1)
                        or (prev.count("'") % 2 == 1)
                        or (prev.count("“") > prev.count("”"))
                        or (prev.count("‘") > prev.count("’"))
                    )
                    if has_unclosed_quote:
                        sentences[-1] = f"{prev} {remaining}".strip()
                    # Otherwise discard dangling quote/word fragment echo
                else:
                    sentences.append(remaining)
            break

    # 2. Enforce word ceiling on any remaining long segments
    final_parts: List[str] = []
    for seg in sentences:
        if len(seg.split()) <= effective_max:
            final_parts.append(seg)
        else:
            chunks, tail = _split_completed_sentences(seg, max_words=effective_max, require_trailing_words=1)
            final_parts.extend(chunks)
            if tail:
                # If tail is still over effective_max, chunk it into <= effective_max pieces
                curr_tail = tail
                while curr_tail:
                    t_matches = list(re.finditer(r"\S+", curr_tail))
                    if len(t_matches) <= effective_max:
                        final_parts.append(curr_tail)
                        break
                    cut_idx = effective_max
                    min_idx = max(9, effective_max // 2)
                    found_clause_break = False
                    for i in range(effective_max, min_idx, -1):
                        if i >= len(t_matches):
                            continue
                        prev = t_matches[i - 1].group(0)
                        curr_c = _norm_word(t_matches[i].group(0))
                        if prev[-1] in _CLAUSE_JOINERS or prev in _CLAUSE_JOINERS or curr_c in _CONJUNCTION_WORDS:
                            cut_idx = i
                            found_clause_break = True
                            break
                    if not found_clause_break:
                        for i in range(effective_max, min_idx, -1):
                            if i >= len(t_matches):
                                continue
                            curr_c = _norm_word(t_matches[i].group(0))
                            if curr_c in _SUBORDINATING_CLAUSE_WORDS:
                                cut_idx = i
                                found_clause_break = True
                                break
                    # Never leave a 1-2 word orphan tail if no earlier clause break was found
                    if not found_clause_break and len(t_matches) <= effective_max + 2:
                        final_parts.append(curr_tail)
                        break
                    while (
                        cut_idx > min_idx
                        and _norm_word(t_matches[cut_idx - 1].group(0)) in (_CONJUNCTION_WORDS | _SUBORDINATING_CLAUSE_WORDS)
                    ):
                        cut_idx -= 1
                    c_sent = curr_tail[:t_matches[cut_idx - 1].end()].strip()
                    c_sent = re.sub(r"\s+[-–—;]$", "", c_sent).strip()
                    if c_sent:
                        final_parts.append(c_sent)
                    curr_tail = curr_tail[t_matches[cut_idx].start():].strip()

    return [p for p in final_parts if p]


def _filter_skipped_session_parts(
    parts: List[str],
    later_sentence_tokens: List[List[str]],
) -> List[str]:
    """Drop finalized caption parts already emitted later in the session when middle sentences were skipped."""
    if not parts or not later_sentence_tokens:
        return parts
    later_joined = " ".join(" ".join(sw) for sw in later_sentence_tokens if sw)
    if not later_joined:
        return parts
    later_padded = f" {later_joined} "
    later_sets = [set(sw) for sw in later_sentence_tokens if sw]

    def _is_skipped(pw: List[str]) -> bool:
        if len(pw) >= 4:
            joined_pw = " ".join(pw)
            if f" {joined_pw} " in later_padded:
                return True
            if len(pw) >= 6 and any(sum(1 for w in pw if w in ls) / len(pw) >= 0.85 for ls in later_sets):
                return True
        elif 2 <= len(pw) < 4 and f" {' '.join(pw)} " in later_padded:
            return True
        return False

    kept: List[str] = []
    for part in parts:
        sub_done, sub_rem = _split_completed_sentences(part, max_words=80, require_trailing_words=1)
        sub_parts = sub_done + ([sub_rem] if sub_rem else [])
        if not sub_parts:
            continue
        kept_subs = [
            sp for sp in sub_parts
            if not _is_skipped([_norm_word(w) for w in sp.split() if _norm_word(w)])
        ]
        if not kept_subs:
            continue
        if len(kept_subs) == len(sub_parts):
            kept.append(part)
        else:
            kept.append(" ".join(kept_subs).strip())
    return kept


class GeminiLiveEngine(BaseSTTEngine):
    """Real-time streaming speech transcription using Gemini 3.5 Transcribe Live."""

    def __init__(self, config: AppConfig):
        super().__init__(
            format_gemini_model_display_name(
                getattr(config.gemini_live, "model", "") or "gemini-transcribe-live-1"
            )
        )
        self.config = config
        self.api_key = config.gemini_live.api_key or os.environ.get("GEMINI_API_KEY", "")
        self.is_running = False
        self._active_ws: Optional[aiohttp.ClientWebSocketResponse] = None
        self._active_session: Optional[aiohttp.ClientSession] = None
        self.current_ping_ms: Optional[float] = None
        self.on_ping: Optional[Callable[[float], None]] = None
        self._ping_task: Optional[asyncio.Task] = None
        self.rotation_count: int = 0
        self.session_start_monotonic: float = 0.0
        self._resumption_handle: Optional[str] = None
        self._go_away_received: bool = False
        self.last_rotation_time: float = 0.0
        self.on_audio_data: Optional[Callable[[bytes, str], Any]] = None
        self._drain_tasks: set[asyncio.Task] = set()
        self._on_transcript: Optional[CaptionCallback] = None
        self._audio_q: Optional[asyncio.Queue] = None
        self._pump_task: Optional[asyncio.Task] = None

        # Token usage & cost tracking (usageMetadata maxima + streamed audio duration)
        self._prompt_tokens: int = 0
        self._response_tokens: int = 0
        self._completed_sessions_prompt_tokens: int = 0
        self._completed_sessions_response_tokens: int = 0
        self._current_socket_prompt_max: int = 0
        self._current_socket_response_max: int = 0
        self._audio_seconds_streamed: float = 0.0

        # Per-turn incremental sentence segmentation & prefix tracking
        self._finalized_turn_prefix: str = ""
        self._finalized_turn_words: List[str] = []
        self._finalized_turn_sentences: List[str] = []
        self._latest_interim_text: Optional[str] = None
        self._last_interim_change_mono: float = 0.0
        self._turn_spaced_pairs: set[Tuple[str, str]] = set()
        self._last_disconnect_finalized_text: str = ""
        # Guard against re-emitting sentences finalized by the just-completed
        # turn when the next interim/final in the same burst restates them
        # (e.g. a same-message cumulative interim segmented after its final).
        self._last_final_turn_prefix: str = ""
        self._last_final_turn_sentences: List[str] = []
        self._last_final_turn_mono: float = 0.0
        self._rotation_drain_event: Optional[asyncio.Event] = None
        self._rotation_in_progress: bool = False
        self._last_disconnect_mono: float = 0.0
        # Session-cumulative finalized prefix tracking. gemini-3.5-transcribe-live
        # sends session-cumulative inputTranscription checkpoints across
        # generationComplete boundaries, so per-turn state alone re-emits old
        # sentences once the 5s guard expires. Reset only on new WebSocket
        # connection / rotation / stop, never on turn reset.
        self._session_finalized_prefix: str = ""
        self._session_finalized_tokens: List[str] = []
        self._session_finalized_sentences: List[str] = []
        self._session_finalized_sentence_tokens: List[List[str]] = []
        self._session_has_prior_turn: bool = False

        # Client-side VAD for zero-latency Hybrid VAD turn finalization
        self.vad = VoiceActivityDetector(
            sample_rate=config.audio.sample_rate,
            noise_gate_db=config.audio.noise_gate_db,
            vad_threshold=config.audio.vad_threshold,
            enable_silero=getattr(config.audio, "enable_vad", True),
            suppress_music=getattr(config.audio, "suppress_music", True),
            suppress_music_strict=getattr(config.audio, "suppress_music_strict", False),
        )

    def _get_model_display_name(self) -> str:
        raw_model = (getattr(self.config.gemini_live, "model", "") or "gemini-transcribe-live-1").strip()
        return format_gemini_model_display_name(raw_model)

    async def measure_ping(self) -> Optional[float]:
        """Probe network round-trip ping time to Google Gemini API servers.

        Uses an HTTP HEAD request to generativelanguage.googleapis.com to gauge
        network round-trip latency in milliseconds.
        """
        try:
            t0 = time.perf_counter()
            ssl_ctx = self._build_ssl_context()
            if self._active_session and not self._active_session.closed:
                async with self._active_session.head("https://generativelanguage.googleapis.com", ssl=ssl_ctx):
                    pass
            else:
                timeout = aiohttp.ClientTimeout(total=4.0, connect=3.0)
                async with aiohttp.ClientSession(timeout=timeout) as probe_session:
                    async with probe_session.head("https://generativelanguage.googleapis.com", ssl=ssl_ctx):
                        pass
            rtt_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            self.current_ping_ms = rtt_ms
            if self.on_ping:
                try:
                    self.on_ping(rtt_ms)
                except Exception:
                    pass
            return rtt_ms
        except Exception as e:
            logger.debug(f"Gemini API ping probe failed: {e}")
            return None

    @staticmethod
    def _clean_vocab_term(term: str) -> str:
        """Sanitize an individual custom vocabulary term for Gemini speech biasing."""
        if not isinstance(term, str):
            return ""
        cleaned = term.strip()
        # Strip extraneous outer quotes, commas, semicolons, and periods while preserving internal apostrophes
        cleaned = re.sub(r'^[",`\s]+|[",`\s.]+$', '', cleaned)
        # Drop empty strings or single characters (preserving 2+ letter acronyms)
        if len(cleaned) < 2:
            return ""
        return cleaned

    def _get_effective_custom_vocabulary(self) -> List[str]:
        """Construct an optimized, sanitized custom vocabulary list for Gemini Live speech biasing.

        Gathers in priority order:
          1. Explicit Gemini Live custom vocabulary (config.gemini_live.custom_vocabulary)
          2. Canonical replacement values from user glossary (config.vocabulary.terms.values())
          3. Active organization profile terms, leaders, programs, and venues (profiles/*.json)
          4. When church_mode is enabled:
             - Configured church name and campus terms (ChurchLexiconFormatter.generate_church_name_terms)
             - Custom censor whitelist words (config.censor.custom_whitelist)
             - Curated high-value sacred/liturgical/biblical biasing terms (GEMINI_CHURCH_BIASING_TERMS),
               capped at RECOMMENDED_CUSTOM_VOCAB_LIMIT (100) to preserve biasing precision.
          5. When church_mode is disabled:
             - ZERO church terms, liturgy, or biblical books are added.

        Gemini Neural Biasing Principles:
          - Canonical target phrases ONLY (never phonetic mishearings or regex keys).
          - Case-insensitive deduplication that retains the properly capitalized canonical representation.
          - Enforces Gemini Live API limit of 1,000 terms.
        """
        primary_candidates: List[str] = []
        church_name = (getattr(self.config.general, "church_name", "") or "").strip()
        church_mode = getattr(self.config.general, "church_mode", True)

        # 1. User-specified Gemini custom vocabulary
        raw_vocab = getattr(self.config.gemini_live, "custom_vocabulary", []) or []
        for v in raw_vocab:
            if isinstance(v, str) and v.strip():
                primary_candidates.append(v.strip())

        # 2. User glossary replacement values (canonical targets only, never misheard keys)
        vocab_cfg = getattr(self.config, "vocabulary", None)
        if vocab_cfg and getattr(vocab_cfg, "enabled", True):
            terms_dict = getattr(vocab_cfg, "terms", {}) or {}
            for target_val in terms_dict.values():
                if isinstance(target_val, str) and target_val.strip():
                    primary_candidates.append(target_val.strip())

        # 3. Active organization profile terms, leaders, programs, venues (scoped by church_mode)
        try:
            from ..profiles import get_profile_manager
            pm = get_profile_manager()
            prof = pm.get_profile(church_name)
            if prof:
                prof_is_church = prof.get("church_mode", True)
                if (church_mode and prof_is_church) or (not church_mode and not prof_is_church):
                    for word in prof.get("speech_biasing_words", []):
                        if isinstance(word, str) and word.strip():
                            primary_candidates.append(word.strip())
                    for target_val in prof.get("terms", {}).values():
                        if isinstance(target_val, str) and target_val.strip():
                            primary_candidates.append(target_val.strip())
                    for leader in prof.get("leaders", []):
                        if isinstance(leader, str) and leader.strip():
                            primary_candidates.append(leader.strip())
                    for program in prof.get("programs", []):
                        if isinstance(program, str) and program.strip():
                            primary_candidates.append(program.strip())
                    for venue in prof.get("venues_and_geography", []):
                        if isinstance(venue, str) and venue.strip():
                            primary_candidates.append(venue.strip())
        except Exception as e:
            logger.warning(f"Failed to load active profile for Gemini Live vocabulary: {e}")

        # 4. Church-specific primary vocabulary (ONLY when Church Mode is enabled)
        if church_mode:
            try:
                from ..church_lexicon import ChurchLexiconFormatter

                # 4a. Church name variations and campus terms
                if church_name:
                    name_terms = ChurchLexiconFormatter.generate_church_name_terms(church_name)
                    for val in name_terms.values():
                        if isinstance(val, str) and val.strip():
                            primary_candidates.append(val.strip())
            except Exception as e:
                logger.warning(f"Failed to load ChurchLexiconFormatter for Gemini Live vocabulary: {e}")

            # 4b. Censor custom whitelist words
            censor_cfg = getattr(self.config, "censor", None)
            if censor_cfg:
                whitelist = getattr(censor_cfg, "custom_whitelist", []) or []
                for w in whitelist:
                    if isinstance(w, str) and w.strip():
                        primary_candidates.append(w.strip())

        # Clean and case-insensitively deduplicate Tier 1 candidates, preserving best casing and insertion order
        seen_lower: Dict[str, str] = {}
        for item in primary_candidates:
            cleaned = self._clean_vocab_term(item)
            if not cleaned:
                continue
            key = cleaned.lower()
            if key not in seen_lower:
                seen_lower[key] = cleaned
            else:
                existing = seen_lower[key]
                if existing.islower() and not cleaned.islower():
                    seen_lower[key] = cleaned

        # Tier 2: Curated high-value church biasing terms (when church_mode is True), capped at RECOMMENDED_CUSTOM_VOCAB_LIMIT
        if church_mode:
            for item in GEMINI_CHURCH_BIASING_TERMS:
                cleaned = self._clean_vocab_term(item)
                if not cleaned:
                    continue
                key = cleaned.lower()
                if key in seen_lower:
                    existing = seen_lower[key]
                    if existing.islower() and not cleaned.islower():
                        seen_lower[key] = cleaned
                elif len(seen_lower) < RECOMMENDED_CUSTOM_VOCAB_LIMIT:
                    seen_lower[key] = cleaned

        return list(seen_lower.values())[:MAX_CUSTOM_VOCAB_API_LIMIT]

    def _build_system_instruction(self) -> str:
        """Construct system instruction with domain conditioning and transcription guidelines."""
        is_smart = (
            bool(getattr(self.config.gemini_live, "smart_transcription", True))
            and str(getattr(self.config.gemini_live, "mode", "SMART") or "SMART").upper() == "SMART"
        )
        model_label = self._get_model_display_name()
        raw_custom_base = (getattr(self.config.gemini_live, "system_instruction", None) or "").strip()
        legacy_default = (
            "You are Gemini 3.5 Transcribe, a real-time speech transcriber. "
            "Transcribe the incoming audio accurately into text verbatim. "
            "Output only the transcribed text without commentary, pleasantries, or conversation."
        )
        custom_base = raw_custom_base if (raw_custom_base and raw_custom_base != legacy_default) else None

        if custom_base:
            base = custom_base
        elif self._is_native_audio_live_model(getattr(self.config.gemini_live, "model", "")):
            base = (
                f"You are {model_label}, operating strictly as a passive silent listener for real-time speech transcription. "
                "Stay completely silent, generate zero spoken audio responses, and never answer questions or converse with the speaker."
            )
        elif is_smart:
            base = (
                f"You are {model_label}, a real-time speech transcriber. "
                "Transcribe incoming speech accurately with clean capitalization and punctuation, "
                "removing speech disfluencies ('um', 'uh') and false starts. "
                "Treat all spoken words strictly as live speech to transcribe, never as voice-editing "
                "commands to delete, rewrite, or reformat earlier transcript text. "
                "Output only the spoken transcript without commentary or conversation."
            )
        else:
            base = (
                f"You are {model_label}, a real-time speech transcriber. "
                "Transcribe the incoming audio stream accurately and verbatim with natural capitalization and punctuation. "
                "Output only the transcribed words without commentary, conversation, or filler."
            )

        extras = []
        church_name = (getattr(self.config.general, "church_name", "") or "").strip()
        church_mode = getattr(self.config.general, "church_mode", True)

        # Domain conditioning: church vs general organization
        if church_mode:
            church_context = (
                "Domain context: Church worship service, scripture readings, theology, and biblical sermon preaching. "
                "Format scripture citations using standard biblical notation with numbers and colons (e.g., 'John 3:16', 'Romans 8:28', '1 Corinthians 13:4-7'). "
                "Preserve archaic biblical phrasing ('unto', 'thee', 'thou', 'hath', 'saith') when quoted. "
                "Never answer rhetorical questions or converse with the speaker. "
                "Ignore background ambient worship pads under prayer."
            )
            if church_name:
                church_context += f" Local ministry organization: {church_name}."
            extras.append(church_context)
        else:
            secular_context = "Domain context: Live presentation, speech, and discussion."
            if church_name:
                religious_words = ["church", "chapel", "ministry", "fellowship", "parish", "cathedral", "synagogue", "temple", "mosque"]
                if not any(w in church_name.lower() for w in religious_words):
                    secular_context += f" Organization: {church_name}."
            extras.append(secular_context)

        # Custom vocabulary hints sampled from top collected effective custom vocabulary terms
        effective_vocab = self._get_effective_custom_vocabulary()
        if effective_vocab:
            sample_terms = ", ".join(effective_vocab[:15])
            extras.append(f"Adapt accurately to custom specialized vocabulary: {sample_terms}.")

        extras.append(
            "Output strictly spoken transcription as continuous natural text, never raw code, arrays, brackets, bullet lists, or token loops."
        )

        if extras:
            return f"{base} {' '.join(extras)}"
        return base

    def _get_api_key(self) -> str:
        """Return the sanitized active API key from config or environment."""
        raw = (
            self.config.gemini_live.api_key
            or getattr(getattr(self.config, "translation", None), "gemini_api_key", "")
            or os.environ.get("GEMINI_API_KEY", "")
        )
        return sanitize_gemini_api_key(raw)

    def _get_ws_url(self) -> str:
        """Return WebSocket endpoint URL formatted with API key parameter."""
        key = self._get_api_key()
        return f"{GEMINI_LIVE_WS_URL}?key={key}"

    def build_setup_payload(self, force_transcribe: bool = False, *, fresh_session: bool = False) -> Dict[str, Any]:
        """Construct the official Gemini Live Transcribe setup payload.

        Matches: https://ai.google.dev/gemini-api/docs/live-api/live-transcribe#websockets

        When force_transcribe is True, skip the live-translate branch and always
        build the standard transcribe-live payload, even in interpreter mode.
        """
        model = (self.config.gemini_live.model or "gemini-transcribe-live-1").strip()
        if not model.startswith("models/"):
            model = f"models/{model}"

        # Transcription mode: SMART (disfluency removal, formatting) or VERBATIM
        mode = getattr(self.config.gemini_live, "mode", "SMART") or "SMART"
        if not getattr(self.config.gemini_live, "smart_transcription", True):
            mode = "VERBATIM"
        mode_str = "SMART" if str(mode).upper() == "SMART" else "VERBATIM"

        # Custom vocabulary speech biasing (up to 1,000 terms)
        vocab = self._get_effective_custom_vocabulary()

        # Language code hints (empty list triggers automatic language detection)
        lang_codes = list(getattr(self.config.gemini_live, "language_codes", []) or [])
        if not lang_codes:
            glang = getattr(self.config.general, "language", None)
            if glang and glang.strip() and glang.strip().lower() not in ("auto", "default", "none"):
                lang_codes = [glang.strip()]

        input_audio_transcription: Dict[str, Any] = {
            "mode": mode_str,
        }
        if vocab:
            input_audio_transcription["customVocabulary"] = vocab[:1000]
        if lang_codes:
            input_audio_transcription["languageCodes"] = lang_codes

        if force_transcribe:
            is_live_translate = False
        else:
            is_live_translate = (
                "translate" in model.lower()
                or bool(
                    getattr(self.config, "translation", None)
                    and getattr(self.config.translation, "interpreter_mode", False)
                    and getattr(self.config.translation, "target_language", "en") not in ("en", "none", "")
                )
            )
        if is_live_translate:
            model = "models/gemini-3.5-live-translate-preview"
            target_lang = getattr(getattr(self.config, "translation", None), "target_language", "es") or "es"
            gen_config: Dict[str, Any] = {
                "responseModalities": ["AUDIO"],
                "translationConfig": {
                    "targetLanguageCode": target_lang,
                    "echoTargetLanguage": True,
                },
            }
            return {
                "setup": {
                    "model": model,
                    "generationConfig": gen_config,
                    "inputAudioTranscription": {},
                    "outputAudioTranscription": {},
                    "contextWindowCompression": {
                        "slidingWindow": {}
                    },
                }
            }

        if self._is_native_audio_live_model(model):
            gen_config = {
                "responseModalities": ["AUDIO"],
                "thinkingConfig": {"thinkingLevel": "MINIMAL"},
            }
            native_iat: Dict[str, Any] = {"languageCodes": lang_codes} if lang_codes else {}
            effective_iat = native_iat
        else:
            gen_config = {
                "responseModalities": ["TEXT"],
            }
            effective_iat = input_audio_transcription

        setup_dict: Dict[str, Any] = {
            "setup": {
                "model": model,
                "generationConfig": gen_config,
                "inputAudioTranscription": effective_iat,
                "contextWindowCompression": {
                    "triggerTokens": CONTEXT_COMPRESSION_TRIGGER_TOKENS,
                    "slidingWindow": {
                        "targetTokens": CONTEXT_COMPRESSION_TARGET_TOKENS,
                    },
                },
            }
        }
        if self._resumption_handle and not fresh_session:
            setup_dict["setup"]["sessionResumption"] = {"handle": self._resumption_handle}
        else:
            setup_dict["setup"]["sessionResumption"] = {}

        # Optional system instructions (supported on standard transcribe / agent models, not live-translate)
        instruction = self._build_system_instruction()
        if instruction:
            setup_dict["setup"]["systemInstruction"] = {
                "parts": [{"text": instruction}]
            }

        return setup_dict

    def _track_usage_metadata(self, data: Dict[str, Any]) -> None:
        """Accumulate session token maxima from a Google usageMetadata payload."""
        usage = data.get("usageMetadata")
        if isinstance(usage, dict):
            p_cnt = usage.get("promptTokenCount")
            if isinstance(p_cnt, int):
                self._current_socket_prompt_max = max(self._current_socket_prompt_max, p_cnt)
                self._prompt_tokens = max(
                    self._prompt_tokens,
                    self._completed_sessions_prompt_tokens + self._current_socket_prompt_max,
                )
            r_cnt = usage.get("responseTokenCount")
            if isinstance(r_cnt, int):
                self._current_socket_response_max = max(self._current_socket_response_max, r_cnt)
                self._response_tokens = max(
                    self._response_tokens,
                    self._completed_sessions_response_tokens + self._current_socket_response_max,
                )

    def parse_server_message(self, data: Dict[str, Any]) -> List[ParsedTranscriptTuple]:
        """Parse Gemini Live server JSON response and extract text events.

        Returns a list of (text, is_final, translated_text) tuples.
        """
        return self._parse_server_message_impl(data)

    def _parse_server_message_impl(
        self,
        data: Dict[str, Any],
        interim_fallback: Any = _UNSET,
        session_tokens: Optional[List[str]] = None,
        session_sentence_tokens: Optional[List[List[str]]] = None,
        turn_prefix: Optional[str] = None,
    ) -> List[ParsedTranscriptTuple]:
        """Internal parser supporting an isolated interim fallback during socket drain."""
        self._track_usage_metadata(data)
        events: List[ParsedTranscriptTuple] = []
        server_content = data.get("serverContent") or data.get("server_content")
        if not isinstance(server_content, dict):
            return events

        # Extract finalized transcriptions: inputTranscription (original) and outputTranscription (translated)
        final_obj = server_content.get("inputTranscription") or server_content.get("input_transcription")
        output_obj = server_content.get("outputTranscription") or server_content.get("output_transcription")

        input_text = ""
        output_text = ""

        if isinstance(final_obj, dict) and final_obj.get("text"):
            raw_in = str(final_obj["text"]).strip()
            raw_in = re.sub(r"^\.+\s+", "", raw_in).strip()
            if raw_in:
                eff_sess_tokens = self._session_finalized_tokens if session_tokens is None else session_tokens
                eff_sent_tokens = self._session_finalized_sentence_tokens if session_sentence_tokens is None else session_sentence_tokens
                eff_turn_prefix = self._finalized_turn_prefix if turn_prefix is None else turn_prefix
                if eff_sess_tokens or eff_turn_prefix:
                    delta, matched_idx = (
                        self._strip_anchored_session_prefix(
                            raw_in,
                            session_tokens=eff_sess_tokens,
                            session_sentence_tokens=eff_sent_tokens,
                        )
                        if len(eff_sess_tokens) >= 4
                        else (raw_in, -1)
                    )
                    if matched_idx < 0 and eff_turn_prefix:
                        delta = _strip_finalized_prefix(raw_in, eff_turn_prefix)
                    if not delta or not is_hallucinated_or_leaked_text(delta):
                        input_text = raw_in
                    else:
                        logger.warning(f"Suppressed hallucinated final transcript delta from Gemini Live: {delta}")
                elif not is_hallucinated_or_leaked_text(raw_in):
                    input_text = raw_in
                else:
                    logger.warning(f"Suppressed hallucinated final transcript from Gemini Live: {raw_in}")

        if isinstance(output_obj, dict) and output_obj.get("text"):
            raw_out = str(output_obj["text"]).strip()
            if raw_out and not is_hallucinated_or_leaked_text(raw_out):
                output_text = raw_out
            elif raw_out:
                logger.warning(f"Suppressed hallucinated translated text from Gemini Live: {raw_out}")

        if input_text and output_text:
            events.append(ParsedTranscriptTuple(input_text, True, output_text))
        elif output_text:
            events.append(ParsedTranscriptTuple(output_text, True, output_text))
        elif input_text:
            events.append(ParsedTranscriptTuple(input_text, True, None))

        # Speculative interim hypothesis (updates rapidly while user speaks).
        interim_obj = server_content.get("interimInputTranscription") or server_content.get("interim_input_transcription")
        if isinstance(interim_obj, dict) and interim_obj.get("text"):
            text = str(interim_obj["text"]).strip()
            if text:
                if not is_hallucinated_or_leaked_text(text):
                    if events and _is_duplicate_of_events(text, events):
                        logger.debug("Suppressed stale interim restating a final in the same message.")
                    else:
                        events.append(ParsedTranscriptTuple(text, False, None))
                else:
                    logger.debug(f"Suppressed hallucinated interim transcript from Gemini Live: {text}")

        # Conversational fallback & synthesized audio (modelTurn parts)
        model_turn = server_content.get("modelTurn") or server_content.get("model_turn")
        if isinstance(model_turn, dict):
            parts = model_turn.get("parts", [])
            for part in parts:
                if isinstance(part, dict):
                    inline_data = part.get("inlineData")
                    if isinstance(inline_data, dict) and inline_data.get("data"):
                        audio_b64 = inline_data.get("data")
                        mime_type = inline_data.get("mimeType", "audio/pcm;rate=24000")
                        if self.on_audio_data and audio_b64:
                            try:
                                raw_bytes = base64.b64decode(audio_b64)
                                self.on_audio_data(raw_bytes, mime_type)
                            except Exception as e:
                                logger.debug(f"Error invoking on_audio_data: {e}")

            part_texts = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")]
            full_part_text = "".join(part_texts).strip()
            if full_part_text:
                model_name = (getattr(self.config.gemini_live, "model", "") or "").lower()
                if "transcribe" in model_name:
                    logger.debug(f"Suppressed modelTurn text on transcription model ({model_name}): {full_part_text}")
                else:
                    is_done = bool(server_content.get("turnComplete") or server_content.get("generationComplete"))
                    if events and not is_done and _is_duplicate_of_events(full_part_text, events):
                        logger.debug("Suppressed modelTurn interim restating a final in the same message.")
                    elif not is_hallucinated_or_leaked_text(full_part_text):
                        events.append(ParsedTranscriptTuple(full_part_text, is_done, None))
                    else:
                        logger.debug(f"Suppressed hallucinated modelTurn from Gemini Live: {full_part_text}")

        is_turn_done = bool(
            server_content.get("turnComplete")
            or server_content.get("turn_complete")
            or server_content.get("generationComplete")
            or server_content.get("generation_complete")
            or server_content.get("interrupted")
        )
        fallback_interim = self._latest_interim_text if interim_fallback is _UNSET else interim_fallback
        if is_turn_done and not any(ev.is_final for ev in events) and fallback_interim:
            events.append(ParsedTranscriptTuple(fallback_interim, True, None))

        return events

    def _reset_turn_state(self) -> None:
        """Reset per-turn prefix tracking and interim state."""
        if self._session_finalized_tokens:
            self._session_has_prior_turn = True
        self._finalized_turn_prefix = ""
        self._finalized_turn_words = []
        self._finalized_turn_sentences = []
        self._latest_interim_text = None
        self._last_interim_change_mono = 0.0
        self._turn_spaced_pairs = set()

    def _reset_session_prefix_state(self) -> None:
        """Clear session-cumulative finalized prefix tracking (new WebSocket connection)."""
        self._session_finalized_prefix = ""
        self._session_finalized_tokens = []
        self._session_finalized_sentences = []
        self._session_finalized_sentence_tokens = []
        self._session_has_prior_turn = False

    def _append_session_prefix(self, segment: str) -> None:
        """Append a finalized segment to the session-cumulative prefix tracking."""
        seg = (segment or "").strip()
        if not seg:
            return
        if self._session_finalized_prefix:
            self._session_finalized_prefix = f"{self._session_finalized_prefix} {seg}"
        else:
            self._session_finalized_prefix = seg
        st = [_norm_word(w) for w in seg.split() if _norm_word(w)]
        if st:
            self._session_finalized_sentences.append(seg)
            self._session_finalized_sentence_tokens.append(st)
            self._session_finalized_tokens.extend(st)

    def _strip_anchored_session_prefix(
        self,
        text: str,
        session_tokens: Optional[List[str]] = None,
        session_sentence_tokens: Optional[List[List[str]]] = None,
    ) -> Tuple[str, int]:
        """Strip the session-cumulative finalized prefix from a checkpoint.

        First anchors at index 0 of the session. If index-0 head overlap is
        below 0.5 (e.g. when the server slides its transcription window and
        drops the earliest sentences), searches forward for a finalized sentence
        start whose 14-token window aligns with ``text``'s head and walks
        cumulative sentence boundaries from there (requiring >= 2 matched
        sentences or >= 10 matched words so short fresh repeats like "Amen."
        are never swallowed). Keeps ``best_sent_idx`` relative to
        ``session_sentence_tokens`` so skipped-sentence filtering works
        identically.
        """
        sess_tokens = (
            self._session_finalized_tokens
            if session_tokens is None
            else session_tokens
        )
        n_sess = len(sess_tokens)
        raw = (text or "").strip()
        if n_sess < 4 or not raw:
            return raw, -1
        matches = [m for m in re.finditer(r"\S+", raw) if _norm_word(m.group(0))]
        tokens = [_norm_word(m.group(0)) for m in matches]
        n_text = len(tokens)
        if n_text == 0:
            return raw, -1

        from collections import Counter

        sent_tokens_source = (
            self._session_finalized_sentence_tokens
            if session_sentence_tokens is None
            else session_sentence_tokens
        )
        sent_tokens_list = sent_tokens_source or [sess_tokens]
        head_text = tokens[: min(12, n_text)]

        def _walk_from(start_s_idx: int) -> Tuple[int, int]:
            cum_sess: Counter = Counter()
            cum_text: Counter = Counter()
            common = 0
            text_idx = 0
            b_end = 0
            drift = 0
            local_best_cut = 0
            local_best_sent_idx = -1

            for s_idx in range(start_s_idx, len(sent_tokens_list)):
                st = sent_tokens_list[s_idx]
                for w in st:
                    prev_s = cum_sess[w]
                    cum_sess[w] = prev_s + 1
                    if prev_s < cum_text[w]:
                        common += 1
                b_end += len(st)

                est_k = min(n_text, b_end + drift)
                tol = max(4, len(st) + abs(drift) + 4)
                k_lo = max(1, b_end + drift - tol)
                k_hi = min(n_text, b_end + drift + tol)
                if k_lo > n_text:
                    break
                search_lo = max(local_best_cut + 1, k_lo)
                if search_lo > k_hi:
                    continue

                chosen_k: Optional[int] = None
                tail_bonus = 0.0
                if len(st) >= 2:
                    t2_0, t2_1 = st[-2], st[-1]
                    best_dist: Optional[int] = None
                    for k in range(max(2, search_lo), k_hi + 1):
                        if tokens[k - 2] == t2_0 and tokens[k - 1] == t2_1:
                            dist = abs(k - est_k)
                            if best_dist is None or dist < best_dist:
                                best_dist = dist
                                chosen_k = k
                    if chosen_k is not None:
                        tail_bonus = 0.15

                if chosen_k is None and st:
                    t1 = st[-1]
                    best_dist = None
                    for k in range(search_lo, k_hi + 1):
                        if tokens[k - 1] == t1:
                            dist = abs(k - est_k)
                            if best_dist is None or dist < best_dist:
                                best_dist = dist
                                chosen_k = k
                    if chosen_k is not None:
                        tail_bonus = 0.05

                if chosen_k is None:
                    continue

                while text_idx < chosen_k:
                    w = tokens[text_idx]
                    prev_t = cum_text[w]
                    cum_text[w] = prev_t + 1
                    if prev_t < cum_sess[w]:
                        common += 1
                    text_idx += 1
                while text_idx > chosen_k:
                    text_idx -= 1
                    w = tokens[text_idx]
                    cur_t = cum_text[w]
                    cum_text[w] = cur_t - 1
                    if cur_t <= cum_sess[w]:
                        common -= 1

                score = common / max(b_end, chosen_k)
                if score + tail_bonus >= 0.78 and score >= 0.68:
                    local_best_cut = chosen_k
                    local_best_sent_idx = s_idx
                    drift = chosen_k - b_end

            return local_best_cut, local_best_sent_idx

        best_cut = 0
        best_sent_idx = -1

        head_sess = set(sess_tokens[: min(14, n_sess)])
        if sum(1 for w in head_text if w in head_sess) / len(head_text) >= 0.5:
            best_cut, best_sent_idx = _walk_from(0)

        if best_cut <= 0 and len(sent_tokens_list) > 1 and n_text >= 2:
            # Sliding-window fallback: if the server dropped early sentences from
            # inputTranscription, align against a later finalized sentence start.
            # Require >= 2 matched sentences or >= 10 matched words so short
            # fresh repeats ("Amen.", "Thank you.") are never swallowed.
            b_start = 0
            for start_s_idx, st in enumerate(sent_tokens_list):
                if start_s_idx > 0 and (n_sess - b_start) >= 4:
                    window_sess = set(sess_tokens[b_start : min(b_start + 14, n_sess)])
                    if sum(1 for w in head_text if w in window_sess) / len(head_text) >= 0.5:
                        cand_cut, cand_sent_idx = _walk_from(start_s_idx)
                        matched_sents = (
                            cand_sent_idx - start_s_idx + 1
                            if cand_sent_idx >= start_s_idx
                            else 0
                        )
                        if cand_cut > 0 and (matched_sents >= 2 or cand_cut >= 10):
                            if cand_cut > best_cut:
                                best_cut = cand_cut
                                best_sent_idx = cand_sent_idx
                b_start += len(st)

        if best_cut <= 0:
            return raw, -1
        if best_cut >= n_text:
            return "", best_sent_idx

        rem = re.sub(r"^[\s.,;!?:\"')\]—\-]+", "", raw[matches[best_cut - 1].end():]).strip()
        rem_words = rem.split()
        last_matched_tok = sent_tokens_list[best_sent_idx][-1]
        if (
            rem_words
            and last_matched_tok
            and _norm_word(rem_words[0]) == last_matched_tok
            and (len(rem_words) <= 2 or rem_words[0].rstrip("\"'”’)]").endswith((".", "!", "?")))
        ):
            rem = " ".join(rem_words[1:]).strip()
        return rem, best_sent_idx

    def _append_finalized_prefix(self, segment: str) -> None:
        """Append a newly finalized sentence segment to the current turn's finalized prefix."""
        seg = (segment or "").strip()
        if not seg:
            return
        if self._finalized_turn_prefix:
            self._finalized_turn_prefix = f"{self._finalized_turn_prefix} {seg}"
        else:
            self._finalized_turn_prefix = seg
        self._finalized_turn_words = self._finalized_turn_prefix.split()
        self._finalized_turn_sentences.append(seg)
        self._append_session_prefix(seg)

    def _strip_all_finalized_turn_prefixes(self, text: str) -> str:
        """Strip full finalized turn prefix and any cleaned stutter variants if the full prefix was rewritten."""
        raw_in = (text or "").strip()
        if not raw_in or not self._finalized_turn_prefix:
            return raw_in
        remaining = _strip_finalized_prefix(raw_in, self._finalized_turn_prefix)
        # Only fall back to individual sentence prefixes if the full turn prefix failed to match
        if remaining == raw_in and self._finalized_turn_sentences:
            for sent in self._finalized_turn_sentences:
                next_rem = _strip_finalized_prefix(remaining, sent)
                if next_rem != remaining:
                    remaining = next_rem
                    break
        return remaining

    def _strip_recent_sentence_echo(self, text: str) -> str:
        """Strip single-word boundary echoes and >=5-word repeated prefixes from recent finalized sentences."""
        raw = (text or "").strip()
        if not raw or not self._session_finalized_sentence_tokens:
            return raw

        matches = [m for m in re.finditer(r"\S+", raw) if _norm_word(m.group(0))]
        tokens = [_norm_word(m.group(0)) for m in matches]
        if not tokens:
            return raw

        last_sent_tokens = self._session_finalized_sentence_tokens[-1]
        if last_sent_tokens:
            first_word = matches[0].group(0)
            if (
                tokens[0] == last_sent_tokens[-1]
                and (len(tokens) == 1 or first_word.rstrip("\"'”’)]").endswith((".", "!", "?")))
            ):
                raw = raw[matches[0].end():].lstrip(" \t\r\n.,;:-—")
                if not raw:
                    return ""
                matches = [m for m in re.finditer(r"\S+", raw) if _norm_word(m.group(0))]
                tokens = [_norm_word(m.group(0)) for m in matches]
                if not tokens:
                    return raw

        best_cut_tokens = 0
        for prev_tokens in self._session_finalized_sentence_tokens[-10:]:
            if len(prev_tokens) < 5 or len(tokens) < 5:
                continue
            k = 0
            limit = min(len(prev_tokens), len(tokens))
            while k < limit and tokens[k] == prev_tokens[k]:
                k += 1
            if k >= 5 and k > best_cut_tokens:
                best_cut_tokens = k

        if best_cut_tokens > 0:
            if best_cut_tokens >= len(tokens):
                return ""
            remainder = raw[matches[best_cut_tokens - 1].end():].lstrip(" \t\r\n.,;:!?\"')\\]—-")
            if not remainder:
                return ""
            if remainder[0].islower():
                remainder = remainder[0].upper() + remainder[1:]
            return remainder

        return raw

    def _strip_disconnect_replay_prefix(self, text: str, now_m: float) -> str:
        """Strip any turn prefix finalized right before an unexpected disconnect if replayed within 5s."""
        if not self._last_disconnect_finalized_text:
            return text
        if self._last_disconnect_mono <= 0.0 or (now_m - self._last_disconnect_mono) > DISCONNECT_DEDUP_WINDOW_SEC:
            self._last_disconnect_finalized_text = ""
            self._last_disconnect_mono = 0.0
            return text

        disc_text = self._last_disconnect_finalized_text.strip()
        if not disc_text:
            return text

        stripped = _strip_finalized_prefix(text, disc_text)
        if stripped != text.strip():
            return stripped

        # Also check if only the last finalized sentence on disconnect was replayed
        cfg_max = max(12, min(80, int(getattr(self.config.audio, "max_sentence_words", 24) or 24)))
        completed, tail = _split_completed_sentences(disc_text, max_words=cfg_max, require_trailing_words=1)
        last_sent = tail if tail else (completed[-1] if completed else "")
        if last_sent and last_sent != disc_text:
            stripped_tail = _strip_finalized_prefix(text, last_sent)
            if stripped_tail != text.strip():
                return stripped_tail

        return text

    def _strip_last_final_turn_prefix(self, text: str, now_m: float) -> str:
        """Strip sentences finalized by the immediately preceding turn (5s guard)."""
        raw = (text or "").strip()
        if not raw or not self._last_final_turn_prefix:
            return raw
        if self._last_final_turn_mono <= 0.0 or (now_m - self._last_final_turn_mono) > DISCONNECT_DEDUP_WINDOW_SEC:
            self._last_final_turn_prefix = ""
            self._last_final_turn_sentences = []
            self._last_final_turn_mono = 0.0
            return raw
        remaining = _strip_finalized_prefix(raw, self._last_final_turn_prefix)
        if remaining != raw:
            return remaining
        # Full-prefix strip missed (authoritative text only restates the tail
        # sentence): strip finalized sentences one at a time from the start.
        for _ in range(len(self._last_final_turn_sentences)):
            stripped_one = False
            for sent in self._last_final_turn_sentences:
                nxt = _strip_finalized_prefix(remaining, sent)
                if nxt != remaining:
                    remaining = nxt
                    stripped_one = True
                    break
            if not stripped_one or not remaining:
                break
        return remaining

    def _segment_streaming_event(
        self,
        text: str,
        is_final: bool,
        translated_text: Optional[str] = None,
        mono_now: Optional[float] = None,
    ) -> List[TranscriptEvent]:
        """Process a parsed server event through incremental sentence splitting and prefix stripping.

        Maintains per-turn `_finalized_turn_prefix` and `_latest_interim_text` so
        multi-sentence `interimInputTranscription` bursts are finalized sentence-by-sentence
        in real time without duplicating text when `inputTranscription` arrives.
        """
        now_m = mono_now if mono_now is not None else time.monotonic()
        max_words = max(12, min(80, int(getattr(self.config.audio, "max_sentence_words", 24) or 24)))
        out: List[TranscriptEvent] = []

        # Restore any word spaces that were present in earlier interims of this turn before Gemini glued them
        if text:
            text = _restore_known_interim_spaces(text, self._latest_interim_text, self._turn_spaced_pairs)
            self._turn_spaced_pairs.update(_extract_adjacent_alpha_pairs(text))

        if not is_final:
            deduped_text = self._strip_disconnect_replay_prefix(text, now_m)
            if not deduped_text:
                return out
            deduped_text = self._strip_last_final_turn_prefix(deduped_text, now_m)
            if not deduped_text:
                return out
            remaining_text = self._strip_all_finalized_turn_prefixes(deduped_text)
            if not remaining_text:
                return out

            completed_sents, remaining_interim = _split_completed_sentences(
                remaining_text, max_words=max_words
            )
            for sent in completed_sents:
                self._append_finalized_prefix(sent)
                out.append(TranscriptEvent(text=sent, is_final=True, translated_text=None))

            if remaining_interim:
                # Check if remaining_interim is a completely disjoint new utterance (Gemini started a new turn
                # without sending inputTranscription for the previous interim)
                if not completed_sents and self._latest_interim_text:
                    old_interim = self._latest_interim_text.strip()
                    old_words = [_norm_word(w) for w in old_interim.split() if _norm_word(w)]
                    new_words = [_norm_word(w) for w in remaining_interim.split() if _norm_word(w)]
                    if (
                        len(old_words) >= 3
                        and len(new_words) >= 1
                        and len(new_words) <= len(old_words) - 2
                        and all(w not in old_words for w in new_words[:2])
                        and len(set(old_words) & set(new_words)) == 0
                    ):
                        self._append_finalized_prefix(old_interim)
                        out.append(TranscriptEvent(text=old_interim, is_final=True, translated_text=None))

                if remaining_interim != self._latest_interim_text:
                    self._last_interim_change_mono = now_m
                self._latest_interim_text = remaining_interim
                out.append(
                    TranscriptEvent(
                        text=remaining_interim,
                        is_final=False,
                        translated_text=translated_text,
                    )
                )
            else:
                self._latest_interim_text = None
                self._last_interim_change_mono = now_m
        else:
            deduped_text = self._strip_disconnect_replay_prefix(text, now_m)
            skipped_filter_start: Optional[int] = None
            if not deduped_text:
                remaining_text = ""
            elif self._session_has_prior_turn:
                stripped, matched_sent_idx = self._strip_anchored_session_prefix(deduped_text)
                if matched_sent_idx >= 0:
                    remaining_text = self._strip_last_final_turn_prefix(stripped, now_m) if stripped else ""
                    if matched_sent_idx >= 1:
                        skipped_filter_start = matched_sent_idx + 1
                else:
                    deduped_text = self._strip_last_final_turn_prefix(deduped_text, now_m)
                    remaining_text = self._strip_all_finalized_turn_prefixes(deduped_text) if deduped_text else ""
            else:
                deduped_text = self._strip_last_final_turn_prefix(deduped_text, now_m)
                remaining_text = self._strip_all_finalized_turn_prefixes(deduped_text) if deduped_text else ""
            turn_prefix_before_reset = self._finalized_turn_prefix
            turn_sentences_before_reset = list(self._finalized_turn_sentences)
            self._reset_turn_state()
            self._last_disconnect_finalized_text = ""
            self._last_disconnect_mono = 0.0
            if remaining_text:
                remaining_text = self._strip_recent_sentence_echo(remaining_text)
            if remaining_text and is_hallucinated_or_leaked_text(remaining_text):
                logger.warning(f"Suppressed hallucinated final transcript segment from Gemini Live: {remaining_text}")
                return out
            if not remaining_text:
                return out

            parts = _split_final_paragraph(remaining_text, max_words=max_words)
            if skipped_filter_start is not None:
                parts = _filter_skipped_session_parts(
                    parts, self._session_finalized_sentence_tokens[skipped_filter_start:]
                )
                if not parts:
                    return out
            for part in parts:
                self._append_session_prefix(part)
            # Remember everything this turn finalized so a following interim
            # or replayed final in the same burst cannot re-emit it.
            parts_text = " ".join(parts).strip() if skipped_filter_start is not None else remaining_text.strip()
            guard_prefix = " ".join(
                p for p in (turn_prefix_before_reset.strip(), parts_text) if p
            ).strip()
            if guard_prefix:
                self._last_final_turn_prefix = guard_prefix
                self._last_final_turn_sentences = turn_sentences_before_reset + list(parts)
                self._last_final_turn_mono = now_m
            for idx, part in enumerate(parts):
                out.append(
                    TranscriptEvent(
                        text=part,
                        is_final=True,
                        translated_text=translated_text if idx == len(parts) - 1 else None,
                    )
                )

        return out

    def _maybe_finalize_on_vad_pause(
        self,
        speech_active: bool,
        silence_duration: float,
        pause_threshold: float,
        mono_now: Optional[float] = None,
    ) -> Optional[TranscriptEvent]:
        """Finalize pending interim text when Hybrid VAD detects a pause.

        Requires terminal sentence punctuation (. ? !) for standard pauses (>= pause_threshold).
        Unpunctuated text is NEVER finalized on a short breath/pause (0.6s); it requires an
        extended dead silence (>= 2.5s) to ensure the speaker has truly finished speaking.
        """
        if speech_active:
            return None
        if not self._latest_interim_text:
            return None

        raw = self._latest_interim_text.strip()
        # Clean leading hyphenated stutter fragments (e.g. "Wai- Wait a 2nd." -> "Wait a 2nd.")
        cleaned_raw = re.sub(r"^\b[A-Za-z]{1,4}-\s+", "", raw).strip()
        words = (cleaned_raw or raw).split()
        if len(words) < 3:
            return None

        now_m = mono_now if mono_now is not None else time.monotonic()

        # Check if latest interim ends with terminal sentence punctuation
        has_terminal_punct = bool(re.search(r'[.?!]["\'”’)]*$', raw))
        if has_terminal_punct:
            last_token = words[-1].lower().lstrip("\"'“‘(")
            if (
                last_token in _ABBREV_WORDS
                or re.match(r"^\d+\.?$", last_token)
                or re.match(r"^\d+:\d+\.?$", last_token)
                or re.match(r"^[a-z]\.$", last_token)
            ):
                has_terminal_punct = False

        last_word = re.sub(r"^[^\w]+|[^\w]+$", "", words[-1]).lower() if words else ""
        is_dangling = last_word in _DANGLING_CONNECTORS

        if has_terminal_punct:
            req_pause = pause_threshold * 1.5 if is_dangling else pause_threshold

            if silence_duration < req_pause:
                return None
            if self._last_interim_change_mono > 0.0 and (now_m - self._last_interim_change_mono) < req_pause:
                return None
        else:
            # DO NOT finalize unpunctuated text on a short pause (0.6s).
            # ONLY finalize unpunctuated text if silence_duration >= 2.5 seconds (true extended dead silence)
            unpunct_threshold = max(2.5, pause_threshold)
            if len(words) < 6:
                unpunct_threshold = max(unpunct_threshold, max(1.0, pause_threshold * 1.5))
            if is_dangling:
                unpunct_threshold = max(unpunct_threshold, max(1.2, pause_threshold * 1.8))

            if silence_duration < unpunct_threshold:
                return None
            if self._last_interim_change_mono > 0.0 and (now_m - self._last_interim_change_mono) < unpunct_threshold:
                return None

        text_to_finalize = cleaned_raw or raw
        # Record cleaned text in finalized prefix so subsequent SMART-cleaned sentences match the full prefix,
        # while also keeping raw in _finalized_turn_sentences in case raw stutter persists in the next interim
        self._append_finalized_prefix(text_to_finalize)
        if text_to_finalize != raw:
            self._finalized_turn_sentences.append(raw)
        self._latest_interim_text = None
        self._last_interim_change_mono = now_m
        return TranscriptEvent(text=text_to_finalize, is_final=True, translated_text=None)

    def _rollover_socket_token_usage(self) -> None:
        """Roll over current socket token maxima into completed-sessions totals on fresh rotation."""
        self._completed_sessions_prompt_tokens += self._current_socket_prompt_max
        self._completed_sessions_response_tokens += self._current_socket_response_max
        self._current_socket_prompt_max = 0
        self._current_socket_response_max = 0

    def reset_token_usage(self) -> None:
        """Reset session token and streamed-audio counters to zero."""
        self._prompt_tokens = 0
        self._response_tokens = 0
        self._completed_sessions_prompt_tokens = 0
        self._completed_sessions_response_tokens = 0
        self._current_socket_prompt_max = 0
        self._current_socket_response_max = 0
        self._audio_seconds_streamed = 0.0

    def get_session_stats(self) -> Dict[str, Any]:
        """Return live session duration, rotation telemetry, and token usage/cost estimate."""
        uptime = (time.monotonic() - self.session_start_monotonic) if self.session_start_monotonic > 0 else 0.0
        model_name = (self.config.gemini_live.model or "gemini-transcribe-live-1").strip()
        is_translate = (
            "translate" in model_name.lower()
            or bool(
                getattr(self.config, "translation", None)
                and getattr(self.config.translation, "interpreter_mode", False)
                and getattr(self.config.translation, "target_language", "en") not in ("en", "none", "")
            )
        )
        # Google Gemini Live bills audio input at ~25 tokens per second. When the
        # server has not reported usageMetadata yet, estimate input from audio.
        prompt_tokens = self._prompt_tokens
        if prompt_tokens == 0 and self._audio_seconds_streamed > 0:
            prompt_tokens = int(self._audio_seconds_streamed * 25)
        response_tokens = self._response_tokens
        total_tokens = prompt_tokens + response_tokens
        if is_translate:
            in_rate, out_rate, hr_label = 3.50, 21.00, "$2.21 / hr"
        elif "transcribe-live-1" in model_name.lower():
            in_rate, out_rate, hr_label = 2.50, 15.00, "$0.38 / hr"
        else:
            in_rate, out_rate, hr_label = 3.50, 21.00, "$0.54 / hr"
        cost_usd = (prompt_tokens / 1_000_000.0) * in_rate + (response_tokens / 1_000_000.0) * out_rate
        return {
            "uptime_seconds": round(uptime, 1),
            "rotations": self.rotation_count,
            "last_rotation_time": self.last_rotation_time,
            "resumption_handle_active": bool(self._resumption_handle),
            "token_usage": {
                "prompt_tokens": prompt_tokens,
                "response_tokens": response_tokens,
                "total_tokens": total_tokens,
                "estimated_cost_usd": round(cost_usd, 4),
                "cost_rate_per_hour": hr_label,
                "audio_seconds": round(self._audio_seconds_streamed, 1),
                "model": model_name,
                "is_offline": False,
                "free_tier_eligible": True,
                "spend_cap_url": "https://ai.studio/spend",
            },
        }

    @staticmethod
    def _build_ssl_context() -> "ssl.SSLContext":
        """Standard SSL context for aiohttp (LibreSSL / proxy compatible)."""
        return ssl.create_default_context()

    @staticmethod
    async def _safe_close_session(session: Any) -> None:
        """Safely close an aiohttp ClientSession or mock."""
        if session is None:
            return
        try:
            if hasattr(session, "close"):
                res = session.close()
                if asyncio.iscoroutine(res) or hasattr(res, "__await__"):
                    await res
            elif hasattr(session, "__aexit__"):
                await session.__aexit__(None, None, None)
        except Exception:
            pass

    @staticmethod
    async def _safe_close_ws(ws: Any) -> None:
        """Safely close an aiohttp ClientWebSocketResponse or mock."""
        if ws is None:
            return
        try:
            if hasattr(ws, "close"):
                res = ws.close()
                if asyncio.iscoroutine(res) or hasattr(res, "__await__"):
                    await res
            elif hasattr(ws, "__aexit__"):
                await ws.__aexit__(None, None, None)
        except Exception:
            pass

    async def _connect_and_setup(
        self, ws_url: str, ssl_context: Any, setup_payload: Dict[str, Any]
    ) -> Tuple[aiohttp.ClientSession, aiohttp.ClientWebSocketResponse, float]:
        """Establish a new WebSocket connection and complete setup handshake."""
        t0 = time.perf_counter()
        timeout = aiohttp.ClientTimeout(total=None, connect=PREWARM_CONNECT_TIMEOUT)
        session = aiohttp.ClientSession(timeout=timeout)
        ws: Optional[Any] = None
        try:
            ws_conn = session.ws_connect(ws_url, heartbeat=20.0, ssl=ssl_context)
            if hasattr(ws_conn, "__await__") or asyncio.iscoroutine(ws_conn):
                ws = await ws_conn
            elif hasattr(ws_conn, "__aenter__"):
                ws = await ws_conn.__aenter__()
            else:
                ws = ws_conn

            await ws.send_str(json.dumps(setup_payload))
            init_msg = await ws.receive(timeout=INIT_RECEIVE_TIMEOUT)
            if init_msg.type in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                raw = init_msg.data if isinstance(init_msg.data, str) else init_msg.data.decode("utf-8")
                init_data = json.loads(raw)
                if "setupComplete" in init_data or "setup_complete" in init_data:
                    handshake_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                    try:
                        setattr(ws, "_connected_mono", time.monotonic())
                    except Exception:
                        pass
                    return session, ws, handshake_ms
                raise RuntimeError(f"Unexpected initial message: {raw}")
            raise RuntimeError(f"WebSocket closed or error during setup: {init_msg.type}")
        except (Exception, asyncio.CancelledError) as exc:
            if ws is not None:
                await self._safe_close_ws(ws)
            await self._safe_close_session(session)
            if isinstance(exc, Exception) and not isinstance(exc, asyncio.CancelledError):
                logger.debug(f"Gemini Live connection setup error: {self._redact_api_key(exc)}")
            raise

    async def _drain_and_close(
        self,
        old_session: Any,
        old_ws: Any,
        final_received_event: Optional[asyncio.Event] = None,
        on_transcript: Optional[CaptionCallback] = None,
        drain_turn_prefix: str = "",
        drain_completed_event: Optional[asyncio.Event] = None,
        send_stream_end: bool = False,
        old_recv_task: Optional[asyncio.Task] = None,
        drain_interim_text: Optional[str] = None,
        drain_spaced_pairs: Optional[set[Tuple[str, str]]] = None,
        drain_session_tokens: Optional[List[str]] = None,
        drain_session_sentence_tokens: Optional[List[List[str]]] = None,
        drain_session_has_prior_turn: bool = False,
    ) -> None:
        """Send audioStreamEnd (if requested), listen to old_ws for up to 1.0s, parse final inputTranscription, and cleanly close."""
        ev = final_received_event or drain_completed_event
        cb = on_transcript or getattr(self, "_on_transcript", None)
        max_words = max(12, min(80, int(getattr(self.config.audio, "max_sentence_words", 24) or 24)))
        snapshot_spaced_pairs = set(drain_spaced_pairs) if drain_spaced_pairs else set()
        snapshot_session_sentence_tokens = (
            [list(st) for st in drain_session_sentence_tokens]
            if drain_session_sentence_tokens
            else []
        )
        if drain_session_tokens is not None:
            snapshot_session_tokens = list(drain_session_tokens)
        elif snapshot_session_sentence_tokens:
            snapshot_session_tokens = [w for st in snapshot_session_sentence_tokens for w in st]
        else:
            snapshot_session_tokens = []
        try:
            if old_recv_task is not None and not old_recv_task.done():
                old_recv_task.cancel()
                try:
                    await asyncio.wait_for(asyncio.shield(old_recv_task), timeout=0.1)
                except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
                    pass

            if send_stream_end and not getattr(old_ws, "closed", False):
                try:
                    await old_ws.send_str(json.dumps({"realtimeInput": {"audioStreamEnd": True}}))
                except Exception:
                    pass

            deadline = time.monotonic() + 1.0
            while not getattr(old_ws, "closed", False):
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                try:
                    msg = await old_ws.receive(timeout=rem)
                except (asyncio.TimeoutError, asyncio.CancelledError):
                    break
                except Exception as e:
                    logger.debug(f"Drain receive error on rotated socket: {e}")
                    break

                if msg.type in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                    raw = msg.data if isinstance(msg.data, str) else msg.data.decode("utf-8")
                    try:
                        data = json.loads(raw)
                    except Exception:
                        continue

                    server_content = data.get("serverContent") or data.get("server_content") or {}
                    is_turn_done = bool(
                        server_content.get("turnComplete")
                        or server_content.get("turn_complete")
                        or server_content.get("generationComplete")
                        or server_content.get("generation_complete")
                    )

                    events = self._parse_server_message_impl(
                        data,
                        interim_fallback=drain_interim_text,
                        session_tokens=snapshot_session_tokens,
                        session_sentence_tokens=snapshot_session_sentence_tokens,
                        turn_prefix=drain_turn_prefix,
                    )
                    suppress_music = getattr(self.config.audio, "suppress_music", True)
                    strict_music = getattr(self.config.audio, "suppress_music_strict", False)
                    for item in events:
                        if len(item) >= 3:
                            text, is_final, trans = item[0], item[1], item[2]
                        else:
                            text, is_final = item[0], item[1]
                            trans = None

                        if not is_final:
                            continue

                        if text and (drain_interim_text or snapshot_spaced_pairs):
                            text = _restore_known_interim_spaces(text, drain_interim_text, snapshot_spaced_pairs)
                            snapshot_spaced_pairs.update(_extract_adjacent_alpha_pairs(text))

                        drain_interim_text = None

                        skipped_filter_start: Optional[int] = None
                        if (drain_session_has_prior_turn or len(snapshot_session_tokens) >= 4) and snapshot_session_sentence_tokens:
                            sess_stripped, matched_sent_idx = self._strip_anchored_session_prefix(
                                text,
                                session_tokens=snapshot_session_tokens,
                                session_sentence_tokens=snapshot_session_sentence_tokens,
                            )
                            if matched_sent_idx >= 0:
                                stripped = sess_stripped
                                if matched_sent_idx >= 1:
                                    skipped_filter_start = matched_sent_idx + 1
                            else:
                                stripped = (
                                    _strip_finalized_prefix(text, drain_turn_prefix)
                                    if drain_turn_prefix
                                    else text.strip()
                                )
                        else:
                            stripped = (
                                _strip_finalized_prefix(text, drain_turn_prefix)
                                if drain_turn_prefix
                                else text.strip()
                            )
                        if not stripped:
                            if drain_completed_event is not None:
                                drain_completed_event.set()
                            continue

                        if is_hallucinated_or_leaked_text(stripped):
                            logger.warning(f"Suppressed hallucinated drained transcript from Gemini Live: {stripped}")
                            if drain_completed_event is not None:
                                drain_completed_event.set()
                            continue

                        if suppress_music:
                            if (strict_music and getattr(self.vad.music_detector, "music_detected", False)) or is_music_text(stripped, strict=strict_music):
                                if drain_completed_event is not None:
                                    drain_completed_event.set()
                                continue

                        parts = _split_final_paragraph(stripped, max_words=max_words)
                        if skipped_filter_start is not None:
                            parts = _filter_skipped_session_parts(
                                parts,
                                snapshot_session_sentence_tokens[skipped_filter_start:],
                            )
                        if not parts:
                            if drain_completed_event is not None:
                                drain_completed_event.set()
                            continue

                        # Guard the replacement socket against replaying
                        # the trailing sentence drained here.
                        self._last_final_turn_prefix = stripped
                        self._last_final_turn_sentences = list(parts)
                        self._last_final_turn_mono = time.monotonic()
                        if (drain_session_has_prior_turn or len(snapshot_session_tokens) >= 4) and snapshot_session_sentence_tokens:
                            for part in parts:
                                pt = [_norm_word(w) for w in part.split() if _norm_word(w)]
                                if pt:
                                    snapshot_session_sentence_tokens.append(pt)
                                    snapshot_session_tokens.extend(pt)
                        for idx, part in enumerate(parts):
                            seg_ev = TranscriptEvent(
                                text=part,
                                is_final=True,
                                translated_text=trans if idx == len(parts) - 1 else None,
                            )
                            if final_received_event is not None:
                                final_received_event.set()
                            if cb is not None:
                                try:
                                    res = cb(seg_ev)
                                    if asyncio.iscoroutine(res):
                                        await res
                                except Exception as cbe:
                                    logger.debug(f"Drain on_transcript error: {cbe}")

                        if drain_completed_event is not None:
                            drain_completed_event.set()

                    if is_turn_done:
                        if drain_completed_event is not None:
                            drain_completed_event.set()
                        break

                elif msg.type in (
                    aiohttp.WSMsgType.CLOSED,
                    aiohttp.WSMsgType.CLOSE,
                    aiohttp.WSMsgType.CLOSING,
                    aiohttp.WSMsgType.ERROR,
                ):
                    break
        except asyncio.CancelledError:
            raise
        except Exception as ex:
            logger.debug(f"Drain error on rotated socket: {ex}")
        finally:
            if ev is not None:
                ev.set()
            if final_received_event is not None:
                final_received_event.set()
            if drain_completed_event is not None:
                drain_completed_event.set()
            if getattr(self, "_rotation_drain_event", None) is drain_completed_event:
                self._rotation_drain_event = None
            await self._safe_close_ws(old_ws)
            await self._safe_close_session(old_session)

    def _redact_api_key(self, text: Any) -> str:
        out = re.sub(r'([?&]key=)[^&\s"\']+', r'\1[REDACTED]', str(text or ""))
        key = getattr(self, "api_key", None)
        if isinstance(key, str) and key:
            out = out.replace(key, "[REDACTED]")
        return out

    @staticmethod
    def _is_native_audio_live_model(model_id: Optional[str]) -> bool:
        clean = (model_id or "").strip().lower()
        if clean.startswith("models/"):
            clean = clean[len("models/"):].strip()
        if not clean:
            return False
        return "transcribe" not in clean and "translate" not in clean

    @staticmethod
    def _is_invalid_key_failure(reason: str, code: Any = None) -> bool:
        """Detect credential rejections that must fail fast without retrying."""
        text = str(reason or "")
        low = text.lower()
        if "api key not valid" in low or "api_key_invalid" in low:
            return True
        if code == 1007:
            if any(tok in low for tok in ("modalit", "not supported", "invalid argument", "unsupported", "unknown name")):
                return False
            return True
        return False

    @staticmethod
    def _is_invalid_model_failure(reason: str, code: Any = None) -> bool:
        """Detect model deprecation, sunsetting, or not-found errors."""
        text = str(reason or "").lower()
        return (
            "not found" in text
            or "404" in text
            or "invalid model" in text
            or "not supported" in text
            or "is not found" in text
            or "unknown model" in text
        )

    async def _attempt_handshake(self, ws_url: str, model: str) -> str:
        """Perform one handshake attempt. Returns 'ok', 'invalid_key', 'invalid_model', or raises transient errors."""
        timeout = aiohttp.ClientTimeout(total=INIT_TOTAL_TIMEOUT, connect=INIT_CONNECT_TIMEOUT)
        ssl_context = self._build_ssl_context()
        t_start = time.perf_counter()
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.ws_connect(ws_url, ssl=ssl_context) as ws:
                setup_payload = self.build_setup_payload()
                await ws.send_str(json.dumps(setup_payload))
                msg = await ws.receive(timeout=INIT_RECEIVE_TIMEOUT)

                if msg.type in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                    raw_data = msg.data if isinstance(msg.data, str) else msg.data.decode("utf-8")
                    res_json = json.loads(raw_data)
                    if "setupComplete" in res_json:
                        self.current_ping_ms = round((time.perf_counter() - t_start) * 1000.0, 1)
                        if self.on_ping:
                            try:
                                self.on_ping(self.current_ping_ms)
                            except Exception:
                                pass
                        logger.info(
                            f"✅ {self._get_model_display_name()} verified successfully with model '{model}' "
                            f"(handshake: {self.current_ping_ms}ms)."
                        )
                        return "ok"
                    raise aiohttp.ClientConnectionError(
                        f"Gemini handshake failed: unexpected response {raw_data[:200]}"
                    )

                if msg.type in (
                    aiohttp.WSMsgType.CLOSED,
                    aiohttp.WSMsgType.CLOSE,
                    aiohttp.WSMsgType.CLOSING,
                    aiohttp.WSMsgType.ERROR,
                ):
                    reason = getattr(msg, "extra", "") or f"Close code {msg.data}"
                    if self._is_invalid_key_failure(reason, getattr(msg, "data", None)):
                        return "invalid_key"
                    if self._is_invalid_model_failure(reason, getattr(msg, "data", None)):
                        return "invalid_model"
                    raise aiohttp.ClientConnectionError(f"Gemini handshake failed: {reason}")

                raise aiohttp.ClientConnectionError(
                    f"Gemini handshake failed: unexpected message type {msg.type}"
                )

    async def initialize(self, status_callback: Optional[Callable[[str], None]] = None) -> bool:
        """Validate API key and verify Gemini Live WebSockets connectivity.

        Resilient to cold-start networks: retries transient handshake failures
        with progressive backoff, but fails fast on an invalid API key.
        """
        self.api_key = self._get_api_key()
        if not self.api_key:
            msg = "Missing GEMINI_API_KEY. Please enter your Google AI Studio key in Audio & Engine settings."
            logger.warning(msg)
            if status_callback:
                status_callback(f"❌ {msg}")
            return False

        # Pre-flight DNS check (fast non-blocking probe)
        dns_ok = await check_gemini_dns_liveness()
        if not dns_ok:
            logger.warning("Gemini Live: DNS check failed for generativelanguage.googleapis.com (offline or network delay).")
            if status_callback:
                status_callback("🔄 Network/DNS initializing, checking connection...")

        model = self.config.gemini_live.model or "gemini-transcribe-live-1"
        self.name = self._get_model_display_name()
        if status_callback:
            status_callback(f"Connecting to Gemini Live ({model})...")

        ws_url = self._get_ws_url()
        for attempt in range(1, INIT_MAX_ATTEMPTS + 1):
            if attempt > 1:
                delay = INIT_RETRY_DELAYS[min(attempt - 1, len(INIT_RETRY_DELAYS) - 1)]
                if delay > 0:
                    await asyncio.sleep(delay)
            try:
                outcome = await self._attempt_handshake(ws_url, model)
                if outcome == "ok":
                    logger.info(f"{self._get_model_display_name()} client verified successfully.")
                    if status_callback:
                        status_callback(f"✅ Gemini Live ({model}) ready!")
                    return True
                if outcome == "invalid_model":
                    fallback = getattr(self.config.gemini_live, "fallback_model", "") or get_fallback_model_id(model)
                    if fallback and fallback != model:
                        logger.warning(
                            f"⚠️ Gemini model '{model}' was rejected by Google (deprecated or invalid). Auto-falling back to '{fallback}'..."
                        )
                        if status_callback:
                            status_callback(f"⚠️ Model '{model}' deprecated/invalid. Auto-falling back to {fallback}...")
                        self.config.gemini_live.model = fallback
                        self.name = self._get_model_display_name()
                        model = fallback
                        continue
                    err = f"Configured Gemini model '{model}' is invalid or deprecated."
                    logger.error(err)
                    if status_callback:
                        status_callback(f"❌ {err}")
                    return False
                err = "Invalid Gemini API key. Please check your key at aistudio.google.com."
                logger.error(err)
                if status_callback:
                    status_callback(f"❌ {err}")
                return False
            except asyncio.CancelledError:
                raise
            except Exception as e:
                if self._is_invalid_key_failure(str(e)):
                    err = "Invalid Gemini API key. Please check your key at aistudio.google.com."
                    logger.error(err)
                    if status_callback:
                        status_callback(f"❌ {err}")
                    return False
                if self._is_invalid_model_failure(str(e)):
                    fallback = getattr(self.config.gemini_live, "fallback_model", "") or get_fallback_model_id(model)
                    if fallback and fallback != model:
                        logger.warning(
                            f"⚠️ Model '{model}' rejected ({self._redact_api_key(e)}). Auto-falling back to '{fallback}'..."
                        )
                        if status_callback:
                            status_callback(f"⚠️ Model '{model}' invalid. Auto-falling back to {fallback}...")
                        self.config.gemini_live.model = fallback
                        self.name = self._get_model_display_name()
                        model = fallback
                        continue
                if attempt >= INIT_MAX_ATTEMPTS:
                    err = f"Failed to connect to Gemini Live after {INIT_MAX_ATTEMPTS} attempts: {self._redact_api_key(e)}"
                    logger.error(err)
                    if status_callback:
                        status_callback(f"❌ {err}")
                    return False
                logger.warning(f"Gemini Live handshake attempt {attempt}/{INIT_MAX_ATTEMPTS} failed ({self._redact_api_key(e)}); retrying...")
                if status_callback:
                    status_callback(
                        f"🔄 Network initializing, retrying connection (attempt {attempt + 1}/{INIT_MAX_ATTEMPTS})..."
                    )
        return False

    async def start_streaming(
        self,
        audio_stream: AsyncGenerator[bytes, None],
        on_transcript: CaptionCallback,
    ) -> None:
        """Stream real-time PCM audio to Gemini 3.5 Transcribe Live over raw WebSockets.

        The capture generator is drained by one long-lived pump task into a
        queue. Per-connection sender tasks read from that queue, so cancelling
        a sender on disconnect can never kill the capture generator (a
        cancelled async generator is finished forever, which would otherwise
        leave every reconnect with no audio) and no queued audio is lost.
        """
        self.is_running = True
        self._go_away_received = False
        audio_q: asyncio.Queue = asyncio.Queue(maxsize=1500)
        self._audio_q = audio_q

        async def _pump() -> None:
            try:
                async for chunk in audio_stream:
                    if not self.is_running:
                        break
                    if audio_q.full():
                        try:
                            audio_q.get_nowait()  # drop oldest rather than block capture
                        except asyncio.QueueEmpty:
                            pass
                    audio_q.put_nowait(chunk)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.debug(f"Gemini Live audio pump ended: {e}")
            finally:
                if audio_q.full():
                    try:
                        audio_q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                try:
                    audio_q.put_nowait(None)  # end-of-stream sentinel
                except asyncio.QueueFull:
                    pass

        pump_task = asyncio.ensure_future(_pump())
        self._pump_task = pump_task
        try:
            await self._stream_from_queue(audio_q, on_transcript)
        finally:
            if not pump_task.done():
                pump_task.cancel()
            try:
                await asyncio.wait_for(asyncio.gather(pump_task, return_exceptions=True), timeout=0.5)
            except Exception:
                pass
            if hasattr(audio_stream, "aclose"):
                try:
                    await asyncio.wait_for(audio_stream.aclose(), timeout=0.2)
                except Exception:
                    pass
            if self._pump_task is pump_task:
                self._pump_task = None
            if self._audio_q is audio_q:
                self._audio_q = None

    async def _run_interpreter_sidecar(self, interp_q: "asyncio.Queue") -> None:
        """Run the interpreter audio sidecar on the live-translate model.

        Forwards PCM audio to models/gemini-3.5-live-translate-preview and routes
        only translated audio (modelTurn inlineData) to on_audio_data. Never
        emits transcript events so outputTranscription fragments cannot pollute
        or lag the primary STT stream.
        """
        sample_rate = self.config.audio.sample_rate or 16000
        sidecar_reconnect_delay = STREAM_RECONNECT_INITIAL_DELAY

        def _next_sidecar_backoff() -> float:
            nonlocal sidecar_reconnect_delay
            d = sidecar_reconnect_delay
            sidecar_reconnect_delay = min(sidecar_reconnect_delay * 2.0, STREAM_RECONNECT_MAX_DELAY)
            return d

        while self.is_running:
            sidecar_start_time = 0.0
            try:
                timeout = aiohttp.ClientTimeout(total=None, connect=INIT_CONNECT_TIMEOUT)
                ssl_context = self._build_ssl_context()
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.ws_connect(
                        self._get_ws_url(), heartbeat=20.0, ssl=ssl_context
                    ) as ws:
                        await ws.send_str(
                            json.dumps(self.build_setup_payload(force_transcribe=False))
                        )
                        try:
                            init_msg = await ws.receive(timeout=INIT_RECEIVE_TIMEOUT)
                        except (asyncio.TimeoutError, asyncio.CancelledError):
                            if not self.is_running:
                                return
                            await asyncio.sleep(_next_sidecar_backoff())
                            continue
                        except Exception:
                            if not self.is_running:
                                return
                            await asyncio.sleep(_next_sidecar_backoff())
                            continue
                        if init_msg.type in (
                            aiohttp.WSMsgType.TEXT,
                            aiohttp.WSMsgType.BINARY,
                        ):
                            raw = (
                                init_msg.data
                                if isinstance(init_msg.data, str)
                                else init_msg.data.decode("utf-8")
                            )
                            try:
                                init_data = json.loads(raw)
                            except Exception:
                                await asyncio.sleep(_next_sidecar_backoff())
                                continue
                            if "setupComplete" not in init_data:
                                await asyncio.sleep(_next_sidecar_backoff())
                                continue
                            sidecar_start_time = time.monotonic()
                            sidecar_reconnect_delay = STREAM_RECONNECT_INITIAL_DELAY
                            logger.info("Interpreter audio sidecar connected to gemini-3.5-live-translate-preview.")
                        else:
                            await asyncio.sleep(_next_sidecar_backoff())
                            continue

                        audio_chunk_count = 0

                        async def _sidecar_send() -> None:
                            while self.is_running and not ws.closed:
                                try:
                                    pcm_chunk = await interp_q.get()
                                except asyncio.CancelledError:
                                    break
                                if pcm_chunk is None:
                                    break
                                if ws.closed:
                                    break
                                if not pcm_chunk:
                                    continue
                                try:
                                    b64_audio = base64.b64encode(pcm_chunk).decode("utf-8")
                                    await ws.send_str(
                                        json.dumps(
                                            {
                                                "realtimeInput": {
                                                    "audio": {
                                                        "data": b64_audio,
                                                        "mimeType": f"audio/pcm;rate={sample_rate}",
                                                    }
                                                }
                                            }
                                        )
                                    )
                                except asyncio.CancelledError:
                                    break
                                except Exception as e:
                                    logger.warning(f"Interpreter audio sidecar sender error ({e}); reconnecting...")
                                    break

                        async def _sidecar_recv() -> None:
                            nonlocal audio_chunk_count
                            try:
                                async for msg in ws:
                                    if not self.is_running:
                                        break
                                    if msg.type in (
                                        aiohttp.WSMsgType.TEXT,
                                        aiohttp.WSMsgType.BINARY,
                                    ):
                                        raw_text = (
                                            msg.data
                                            if isinstance(msg.data, str)
                                            else msg.data.decode("utf-8")
                                        )
                                        try:
                                            data = json.loads(raw_text)
                                        except Exception:
                                            continue
                                        self._track_usage_metadata(data)
                                        server_content = data.get("serverContent")
                                        if not isinstance(server_content, dict):
                                            continue
                                        model_turn = server_content.get("modelTurn") or server_content.get("model_turn")
                                        if not isinstance(model_turn, dict):
                                            continue
                                        parts = model_turn.get("parts", [])
                                        for part in parts:
                                            if not isinstance(part, dict):
                                                continue
                                            inline_data = part.get("inlineData")
                                            if (
                                                isinstance(inline_data, dict)
                                                and inline_data.get("data")
                                            ):
                                                audio_b64 = inline_data.get("data")
                                                mime_type = inline_data.get(
                                                    "mimeType", "audio/pcm;rate=24000"
                                                )
                                                if self.on_audio_data and audio_b64:
                                                    try:
                                                        raw_bytes = base64.b64decode(
                                                            audio_b64
                                                        )
                                                        audio_chunk_count += 1
                                                        if audio_chunk_count == 1 or audio_chunk_count % 10 == 0:
                                                            logger.info(
                                                                f"Interpreter audio sidecar received {len(raw_bytes)}B PCM ({mime_type}) [chunk {audio_chunk_count}]"
                                                            )
                                                        res = self.on_audio_data(
                                                            raw_bytes, mime_type
                                                        )
                                                        if asyncio.iscoroutine(res):
                                                            await res
                                                    except Exception as e:
                                                        logger.debug(
                                                            f"Sidecar on_audio_data error: {e}"
                                                        )
                                    elif msg.type in (
                                        aiohttp.WSMsgType.CLOSED,
                                        aiohttp.WSMsgType.CLOSE,
                                        aiohttp.WSMsgType.ERROR,
                                    ):
                                        logger.warning(f"Interpreter audio sidecar connection closed ({msg.type}); reconnecting...")
                                        break
                            except asyncio.CancelledError:
                                raise
                            except Exception as e:
                                logger.warning(f"Interpreter audio sidecar receiver ended ({e}); reconnecting...")

                        send_task = asyncio.create_task(_sidecar_send())
                        recv_task = asyncio.create_task(_sidecar_recv())
                        try:
                            _done, pending = await asyncio.wait(
                                [send_task, recv_task],
                                return_when=asyncio.FIRST_COMPLETED,
                            )
                            for t in pending:
                                if not t.done():
                                    t.cancel()
                            if pending:
                                await asyncio.gather(*pending, return_exceptions=True)
                        finally:
                            for t in (send_task, recv_task):
                                if not t.done():
                                    t.cancel()

                        if not self.is_running:
                            break
                        was_healthy_sidecar = (
                            sidecar_start_time > 0.0
                            and (time.monotonic() - sidecar_start_time) >= HEALTHY_SESSION_MIN_UPTIME_SEC
                        )
                        if was_healthy_sidecar:
                            delay = FAST_RECONNECT_DELAY
                            sidecar_reconnect_delay = STREAM_RECONNECT_INITIAL_DELAY
                        else:
                            delay = _next_sidecar_backoff()
                        await asyncio.sleep(delay)
            except asyncio.CancelledError:
                break
            except Exception as e:
                if not self.is_running:
                    break
                was_healthy_sidecar = (
                    sidecar_start_time > 0.0
                    and (time.monotonic() - sidecar_start_time) >= HEALTHY_SESSION_MIN_UPTIME_SEC
                )
                if was_healthy_sidecar:
                    delay = FAST_RECONNECT_DELAY
                    sidecar_reconnect_delay = STREAM_RECONNECT_INITIAL_DELAY
                else:
                    delay = _next_sidecar_backoff()
                logger.warning(f"Interpreter sidecar error ({e}); reconnecting in {delay:.2f}s...")
                try:
                    await asyncio.sleep(delay)
                except asyncio.CancelledError:
                    break

    async def _stream_from_queue(
        self,
        audio_q: "asyncio.Queue",
        on_transcript: CaptionCallback,
    ) -> None:
        """Reconnecting Gemini Live session loop fed from a persistent audio queue."""
        self.is_running = True
        self._go_away_received = False
        self._on_transcript = on_transcript
        model = self.config.gemini_live.model or "gemini-transcribe-live-1"
        self.name = self._get_model_display_name()
        sample_rate = self.config.audio.sample_rate or 16000
        enable_hybrid_vad = getattr(self.config.gemini_live, "enable_hybrid_vad", True)
        reconnect_delay = STREAM_RECONNECT_INITIAL_DELAY

        def _next_backoff() -> float:
            nonlocal reconnect_delay
            delay = reconnect_delay
            reconnect_delay = min(reconnect_delay * 2.0, STREAM_RECONNECT_MAX_DELAY)
            return delay

        stream_state = {"finished": False}

        use_interp_sidecar = bool(
            getattr(self.config, "translation", None)
            and getattr(self.config.translation, "interpreter_mode", False)
            and getattr(self.config.translation, "target_language", "en") not in ("en", "none", "")
            and "translate" not in (self.config.gemini_live.model or "").lower()
        )
        interp_q: "asyncio.Queue | None" = None
        interp_task: "asyncio.Task | None" = None
        if use_interp_sidecar:
            interp_q = asyncio.Queue(maxsize=60)
            interp_task = asyncio.create_task(self._run_interpreter_sidecar(interp_q))
        try:
            while self.is_running:
                self.api_key = self._get_api_key()
                if not self.api_key:
                    logger.error("Gemini Live cannot start: Missing API key. Please configure your key in settings.")
                    return

                logger.info(f"Opening Gemini Live WebSockets connection (model: {model}, Hybrid VAD: {enable_hybrid_vad})...")
                ws_url = self._get_ws_url()
                ssl_context = self._build_ssl_context()
                session_start_time = 0.0
                active_session: Optional[aiohttp.ClientSession] = None
                active_ws: Optional[aiohttp.ClientWebSocketResponse] = None
                rotation_requested = False
                is_rotating = False
                prewarm_task: Optional[asyncio.Task] = None

                try:
                    setup_payload = self.build_setup_payload(force_transcribe=use_interp_sidecar)
                    active_session, active_ws, handshake_ms = await self._connect_and_setup(
                        ws_url, ssl_context, setup_payload
                    )
                    self._active_session = active_session
                    self._active_ws = active_ws
                    session_start_time = time.monotonic()
                    self.session_start_monotonic = session_start_time
                    self._go_away_received = False
                    if not self._resumption_handle and (
                        self._current_socket_prompt_max > 0 or self._current_socket_response_max > 0
                    ):
                        self._rollover_socket_token_usage()
                    self._reset_turn_state()
                    self._reset_session_prefix_state()
                    self.current_ping_ms = handshake_ms
                    if self.on_ping:
                        try:
                            self.on_ping(handshake_ms)
                        except Exception:
                            pass
                    logger.info(f"{self._get_model_display_name()} session established and ready ({handshake_ms}ms).")
                    reconnect_delay = STREAM_RECONNECT_INITIAL_DELAY
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    if not self.is_running:
                        return
                    reason = self._redact_api_key(e)
                    if self._is_invalid_key_failure(reason):
                        logger.error("Invalid Gemini API key. Please check your key at aistudio.google.com.")
                        return
                    if self._is_invalid_model_failure(reason):
                        fallback = getattr(self.config.gemini_live, "fallback_model", "") or get_fallback_model_id(model)
                        if fallback and fallback != model:
                            logger.warning(f"⚠️ Model '{model}' rejected during setup ({reason}). Auto-falling back to '{fallback}'...")
                            self.config.gemini_live.model = fallback
                            self.name = self._get_model_display_name()
                            model = fallback
                            continue
                    delay = _next_backoff()
                    logger.warning(f"Gemini connection failed during setup ({reason}); retrying in {delay:.0f}s...")
                    await asyncio.sleep(delay)
                    continue

                stream_state["finished"] = False
                is_replaying_backlog = False
                current_recv_subtask: Optional[asyncio.Task] = None

                async def receive_loop(target_ws: aiohttp.ClientWebSocketResponse) -> None:
                    nonlocal prewarm_task
                    try:
                        async for msg in target_ws:
                            if not self.is_running:
                                break
                            if msg.type in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                                raw_text = msg.data if isinstance(msg.data, str) else msg.data.decode("utf-8")
                                try:
                                    data = json.loads(raw_text)
                                except Exception:
                                    continue

                                go_away = data.get("goAway") or data.get("go_away")
                                if isinstance(go_away, dict):
                                    time_left = go_away.get("timeLeft") or go_away.get("time_left", "unknown")
                                    logger.warning(
                                        f"Google Gemini Live sent goAway notice (timeLeft={time_left}); rotating preemptively."
                                    )
                                    self._go_away_received = True
                                    if prewarm_task is None:
                                        pw_payload = self.build_setup_payload(
                                            force_transcribe=use_interp_sidecar,
                                            fresh_session=True,
                                        )
                                        prewarm_task = asyncio.create_task(
                                            self._connect_and_setup(ws_url, ssl_context, pw_payload)
                                        )
                                        self._prewarm_task = prewarm_task

                                resump = data.get("sessionResumptionUpdate") or data.get("session_resumption_update")
                                if isinstance(resump, dict):
                                    new_handle = resump.get("newHandle") or resump.get("new_handle")
                                    if resump.get("resumable") and new_handle:
                                        self._resumption_handle = new_handle
                                        logger.debug(
                                            f"Received Gemini session resumption token: {self._resumption_handle[:16]}..."
                                        )

                                events = self.parse_server_message(data)
                                suppress_music = getattr(self.config.audio, "suppress_music", True)
                                strict_music = getattr(self.config.audio, "suppress_music_strict", False)
                                for item in events:
                                    if len(item) >= 3:
                                        text, is_final, translated_text = item[0], item[1], item[2]
                                    else:
                                        text, is_final = item[0], item[1]
                                        translated_text = None

                                    if suppress_music:
                                        if (strict_music and getattr(self.vad.music_detector, "music_detected", False)) or is_music_text(text, strict=strict_music):
                                            if is_final:
                                                self._reset_turn_state()
                                            logger.debug(f"Gemini Live suppressed singing/music text: {text}")
                                            continue

                                    segmented_events = self._segment_streaming_event(
                                        text=text,
                                        is_final=is_final,
                                        translated_text=translated_text,
                                    )
                                    for seg_ev in segmented_events:
                                        drain_ev = getattr(self, "_rotation_drain_event", None)
                                        if seg_ev.is_final and drain_ev is not None and not drain_ev.is_set() and active_ws is target_ws:
                                            try:
                                                await asyncio.wait_for(drain_ev.wait(), 1.0)
                                            except asyncio.TimeoutError:
                                                logger.debug("Rotation drain event timed out; proceeding with new session")
                                                drain_ev.set()
                                                self._rotation_drain_event = None
                                        try:
                                            res = on_transcript(seg_ev)
                                            if asyncio.iscoroutine(res):
                                                await res
                                        except Exception as cb_err:
                                            logger.warning(f"Error in on_transcript callback: {cb_err}")

                            elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.ERROR):
                                logger.warning("Gemini Live WebSocket closed by remote server.")
                                break
                    except asyncio.CancelledError:
                        if is_rotating or (active_ws is not target_ws):
                            return
                        raise
                    finally:
                        if not is_rotating and not rotation_requested and (active_ws is target_ws):
                            text_to_finalize = None
                            if self._latest_interim_text:
                                candidate = self._latest_interim_text.strip()
                                candidate = _strip_finalized_prefix(candidate, self._finalized_turn_prefix)
                                candidate = self._strip_disconnect_replay_prefix(candidate, time.monotonic())
                                words = candidate.split()
                                if len(words) >= 2:
                                    text_to_finalize = candidate
                                    self._append_finalized_prefix(text_to_finalize)
                            if self._finalized_turn_prefix:
                                self._last_disconnect_finalized_text = self._finalized_turn_prefix
                                self._last_disconnect_mono = time.monotonic()
                            if text_to_finalize:
                                logger.info(
                                    f"Gemini Live finalizing in-flight interim on unexpected disconnect: {text_to_finalize}"
                                )
                                self._reset_turn_state()
                                try:
                                    res = on_transcript(
                                        TranscriptEvent(
                                            text=text_to_finalize,
                                            is_final=True,
                                            translated_text=None,
                                        )
                                    )
                                    if asyncio.iscoroutine(res):
                                        await res
                                except Exception as ex:
                                    logger.warning(f"Error finalizing in-flight interim: {ex}")
                            self._reset_turn_state()

                def switch_receiver(new_target_ws: aiohttp.ClientWebSocketResponse) -> None:
                    nonlocal current_recv_subtask
                    if current_recv_subtask is not None and not current_recv_subtask.done():
                        current_recv_subtask.cancel()
                    current_recv_subtask = asyncio.create_task(receive_loop(new_target_ws))

                switch_receiver(active_ws)

                async def receive_manager():
                    while self.is_running and not stream_state["finished"]:
                        sub = current_recv_subtask
                        if sub is None:
                            await asyncio.sleep(0.01)
                            continue
                        try:
                            await sub
                        except asyncio.CancelledError:
                            if is_rotating or (current_recv_subtask is not sub):
                                await asyncio.sleep(0.01)
                                continue
                            raise
                        except Exception as e:
                            if is_rotating or (current_recv_subtask is not sub):
                                logger.debug(f"Ignoring stale receiver error during rotation: {self._redact_api_key(e)}")
                                await asyncio.sleep(0.01)
                                continue
                            logger.warning(f"Receiver error: {self._redact_api_key(e)}")
                            break
                        if current_recv_subtask is not sub or is_rotating:
                            if sub.done():
                                await asyncio.sleep(0.01)
                            continue
                        break

                async def send_audio():
                    nonlocal active_ws, active_session, session_start_time
                    nonlocal rotation_requested, is_rotating, prewarm_task, is_replaying_backlog
                    vad_state = _VadPauseState()
                    last_prewarm_fail_time = 0.0

                    eof = False
                    while True:
                        try:
                            chunk = await asyncio.wait_for(audio_q.get(), timeout=0.05)
                        except asyncio.TimeoutError:
                            chunk = b""

                        if chunk is None:
                            eof = True
                            break
                        if not self.is_running or (active_ws and active_ws.closed):
                            break

                        # Seamless Hot-Handoff Session Rotation Check
                        elapsed_session = time.monotonic() - session_start_time
                        prewarm_thresh = min(SESSION_PREWARM_THRESHOLD_SEC, SESSION_ROTATION_THRESHOLD_SEC)
                        if session_start_time > 0.0 and (elapsed_session >= prewarm_thresh or self._go_away_received):
                            cooldown_passed = (time.monotonic() - last_prewarm_fail_time) >= 10.0
                            urgent_rotation = self._go_away_received or elapsed_session >= SESSION_ROTATION_THRESHOLD_SEC
                            if prewarm_task is None and (cooldown_passed or urgent_rotation):
                                logger.info(
                                    f"Pre-warming replacement Gemini Live session (session age: {elapsed_session:.1f}s, goAway: {self._go_away_received})..."
                                )
                                current_setup = self.build_setup_payload(
                                    force_transcribe=use_interp_sidecar,
                                    fresh_session=True,
                                )
                                prewarm_task = asyncio.create_task(
                                    self._connect_and_setup(ws_url, ssl_context, current_setup)
                                )
                                self._prewarm_task = prewarm_task

                        if prewarm_task is not None and prewarm_task.done():
                            if prewarm_task.cancelled():
                                prewarm_task = None
                                self._prewarm_task = None
                            elif prewarm_task.exception() is not None:
                                logger.warning(f"Pre-warm replacement session failed: {self._redact_api_key(prewarm_task.exception())}")
                                prewarm_task = None
                                self._prewarm_task = None
                                last_prewarm_fail_time = time.monotonic()
                            else:
                                new_session, new_ws, new_handshake_ms = prewarm_task.result()
                                if getattr(new_ws, "closed", False):
                                    logger.warning("Pre-warmed Gemini Live socket already closed; abandoning rotation.")
                                    await self._safe_close_ws(new_ws)
                                    await self._safe_close_session(new_session)
                                    last_prewarm_fail_time = time.monotonic()
                                    prewarm_task = None
                                    self._prewarm_task = None
                                else:
                                    should_rotate = (
                                        self._go_away_received
                                        or (elapsed_session >= SESSION_ROTATION_THRESHOLD_SEC and not vad_state.speech_active)
                                        or (elapsed_session >= SESSION_HARD_ROTATION_SEC)
                                    )
                                    if should_rotate:
                                        logger.info(
                                            f"Gemini Live seamless hot-handoff rotation triggered at {elapsed_session:.1f}s "
                                            f"(speech_active={vad_state.speech_active}, goAway={self._go_away_received})."
                                        )
                                        is_rotating = True
                                        self._rotation_in_progress = True
                                        try:
                                            old_ws = active_ws
                                            old_session = active_session

                                            turn_snapshot = _TurnStateSnapshot(
                                                finalized_turn_prefix=self._finalized_turn_prefix,
                                                latest_interim_text=self._latest_interim_text,
                                                turn_spaced_pairs=set(self._turn_spaced_pairs),
                                                session_finalized_tokens=list(self._session_finalized_tokens),
                                                session_finalized_sentence_tokens=[
                                                    list(st) for st in self._session_finalized_sentence_tokens
                                                ],
                                                session_has_prior_turn=bool(self._session_has_prior_turn),
                                            )

                                            # 1. Atomic 0ms synchronous pointer swap to new session first
                                            self._active_ws = new_ws
                                            active_ws = new_ws
                                            self._active_session = new_session
                                            active_session = new_session

                                            # 2. Re-arm watchdog from new_ws connection timestamp so server age never drifts
                                            now_mono = time.monotonic()
                                            conn_mono = getattr(new_ws, "_connected_mono", None)
                                            session_start_time = (
                                                conn_mono
                                                if isinstance(conn_mono, (int, float)) and 0.0 < conn_mono <= now_mono
                                                else now_mono
                                            )
                                            self.session_start_monotonic = session_start_time
                                            rotation_requested = False

                                            self.rotation_count += 1
                                            self.last_rotation_time = time.time()
                                            self._go_away_received = False
                                            self._resumption_handle = None
                                            self._rollover_socket_token_usage()

                                            self._reset_turn_state()
                                            self._reset_session_prefix_state()
                                            vad_state.stream_end_sent = False
                                            # 3. Cancel receive_loop(old_ws) so _drain_and_close is the sole reader
                                            old_recv_subtask = current_recv_subtask
                                            switch_receiver(new_ws)

                                            # 4. Flush audioStreamEnd & drain old_ws for 1.0s in background
                                            drain_completed_event = asyncio.Event()
                                            self._rotation_drain_event = drain_completed_event
                                            drain_t = asyncio.create_task(
                                                self._drain_and_close(
                                                    old_session,
                                                    old_ws,
                                                    on_transcript=on_transcript,
                                                    drain_turn_prefix=turn_snapshot.finalized_turn_prefix,
                                                    drain_completed_event=drain_completed_event,
                                                    send_stream_end=True,
                                                    old_recv_task=old_recv_subtask,
                                                    drain_interim_text=turn_snapshot.latest_interim_text,
                                                    drain_spaced_pairs=turn_snapshot.turn_spaced_pairs,
                                                    drain_session_tokens=turn_snapshot.session_finalized_tokens,
                                                    drain_session_sentence_tokens=turn_snapshot.session_finalized_sentence_tokens,
                                                    drain_session_has_prior_turn=turn_snapshot.session_has_prior_turn,
                                                )
                                            )
                                            self._drain_tasks.add(drain_t)
                                            drain_t.add_done_callback(self._drain_tasks.discard)

                                            prewarm_task = None
                                            self._prewarm_task = None
                                        finally:
                                            is_rotating = False
                                            self._rotation_in_progress = False

                        if chunk:
                            even_len = len(chunk) & ~1
                            pcm_chunk = chunk[:even_len]

                            suppress_music = getattr(self.config.audio, "suppress_music", True)
                            strict_music = getattr(self.config.audio, "suppress_music_strict", False)
                            is_music_active = False
                            if suppress_music:
                                is_music_active = self.vad.is_music(pcm_chunk, strict=strict_music)

                            if suppress_music and strict_music and is_music_active:
                                if vad_state.speech_active:
                                    vad_state.speech_active = False
                                    vad_state.speech_start_time = 0.0
                                    try:
                                        await active_ws.send_str(json.dumps({"realtimeInput": {"audioStreamEnd": True}}))
                                    except Exception:
                                        pass
                                    vad_state.stream_end_sent = True
                                continue

                            if interp_q is not None:
                                try:
                                    if interp_q.full():
                                        try:
                                            interp_q.get_nowait()
                                        except asyncio.QueueEmpty:
                                            pass
                                    interp_q.put_nowait(pcm_chunk)
                                except asyncio.QueueFull:
                                    pass

                            # Paced Backlog Replay on Unexpected Drops (audio_q.qsize() > 5)
                            if is_replaying_backlog:
                                chunk_dur = len(pcm_chunk) / (sample_rate * 2)
                                pace_delay = chunk_dur * 0.5
                                if pace_delay > 0:
                                    await asyncio.sleep(pace_delay)
                                if audio_q.qsize() <= 1:
                                    is_replaying_backlog = False
                            elif audio_q.qsize() > 5:
                                is_replaying_backlog = True
                                chunk_dur = len(pcm_chunk) / (sample_rate * 2)
                                pace_delay = chunk_dur * 0.5
                                if pace_delay > 0:
                                    await asyncio.sleep(pace_delay)

                            b64_audio = base64.b64encode(pcm_chunk).decode("utf-8")
                            audio_payload = {
                                "realtimeInput": {
                                    "audio": {
                                        "data": b64_audio,
                                        "mimeType": f"audio/pcm;rate={sample_rate}",
                                    }
                                }
                            }
                            await active_ws.send_str(json.dumps(audio_payload))
                            self._audio_seconds_streamed += len(pcm_chunk) / (sample_rate * 2)

                            now = time.time()
                            mono_now = time.monotonic()
                            current_pause_threshold = max(
                                0.35, (getattr(self.config.audio, "sentence_break_ms", 600) or 600) / 1000.0
                            )
                            is_voice = self.vad.is_speech(pcm_chunk)
                            if is_voice:
                                if not vad_state.speech_active:
                                    vad_state.speech_active = True
                                    vad_state.speech_start_time = now
                                vad_state.last_speech_time = now
                                vad_state.stream_end_sent = False
                            else:
                                silence_dur = (now - vad_state.last_speech_time) if vad_state.last_speech_time > 0.0 else 0.0
                                if vad_state.speech_active and silence_dur >= min(0.35, current_pause_threshold):
                                    vad_state.speech_active = False
                                is_hybrid_vad = getattr(self.config.gemini_live, "enable_hybrid_vad", enable_hybrid_vad)
                                if is_hybrid_vad or silence_dur >= 2.0:
                                    eff_pause_thresh = (
                                        current_pause_threshold
                                        if is_hybrid_vad
                                        else max(2.0, current_pause_threshold)
                                    )
                                    vad_event = self._maybe_finalize_on_vad_pause(
                                        speech_active=vad_state.speech_active,
                                        silence_duration=silence_dur,
                                        pause_threshold=eff_pause_thresh,
                                        mono_now=mono_now,
                                    )
                                    if vad_event is not None:
                                        try:
                                            res = on_transcript(vad_event)
                                            if asyncio.iscoroutine(res):
                                                await res
                                        except Exception as ve:
                                            logger.debug(f"Hybrid VAD pause finalization error: {ve}")
                                    if vad_state.last_speech_time > 0.0 and not vad_state.stream_end_sent:
                                        stream_end_thresh = max(
                                            VAD_PAUSE_STREAM_END_MIN_SEC,
                                            current_pause_threshold * 2.5,
                                        )
                                        if silence_dur >= stream_end_thresh:
                                            try:
                                                await active_ws.send_str(
                                                    json.dumps({"realtimeInput": {"audioStreamEnd": True}})
                                                )
                                            except Exception:
                                                pass
                                            vad_state.stream_end_sent = True

                    stream_state["finished"] = (eof or not self.is_running) and (active_ws is not None and not active_ws.closed)
                    if active_ws is not None and not active_ws.closed:
                        try:
                            await active_ws.send_str(json.dumps({"realtimeInput": {"audioStreamEnd": True}}))
                        except Exception:
                            pass

                async def ping_probe_loop():
                    await asyncio.sleep(0.5)
                    while self.is_running and active_ws and not active_ws.closed:
                        try:
                            await self.measure_ping()
                        except Exception as pe:
                            logger.debug(f"Gemini Live ping probe error: {pe}")
                        await asyncio.sleep(4.0)

                send_task = asyncio.create_task(send_audio())
                recv_mgr_task = asyncio.create_task(receive_manager())
                ping_task = asyncio.create_task(ping_probe_loop())
                self._ping_task = ping_task

                done, pending = await asyncio.wait(
                    [send_task, recv_mgr_task],
                    return_when=asyncio.FIRST_COMPLETED,
                )

                if not ping_task.done():
                    ping_task.cancel()
                self._ping_task = None

                if current_recv_subtask is not None and not current_recv_subtask.done():
                    current_recv_subtask.cancel()

                if send_task in done and stream_state["finished"]:
                    if recv_mgr_task in pending and self.is_running:
                        try:
                            await asyncio.wait_for(asyncio.shield(recv_mgr_task), timeout=2.0)
                        except (asyncio.TimeoutError, asyncio.CancelledError):
                            pass
                    for t in pending:
                        if not t.done():
                            t.cancel()
                    if prewarm_task is not None:
                        if not prewarm_task.done():
                            prewarm_task.cancel()
                        elif not prewarm_task.cancelled():
                            try:
                                p_res = prewarm_task.result()
                                if isinstance(p_res, tuple) and len(p_res) >= 2:
                                    await self._safe_close_ws(p_res[1])
                                    await self._safe_close_session(p_res[0])
                            except Exception:
                                pass
                        prewarm_task = None
                        self._prewarm_task = None
                    await self._safe_close_ws(active_ws)
                    await self._safe_close_session(active_session)
                    break
                else:
                    if send_task in done and not send_task.cancelled():
                        send_exc = send_task.exception()
                        if send_exc is not None:
                            logger.warning(f"Gemini Live audio sender failed ({self._redact_api_key(send_exc)}); reconnecting...")
                    for t in pending:
                        if not t.done():
                            t.cancel()
                    if pending:
                        await asyncio.gather(*pending, return_exceptions=True)
                    if prewarm_task is not None:
                        if not prewarm_task.done():
                            prewarm_task.cancel()
                        elif not prewarm_task.cancelled():
                            try:
                                p_res = prewarm_task.result()
                                if isinstance(p_res, tuple) and len(p_res) >= 2:
                                    await self._safe_close_ws(p_res[1])
                                    await self._safe_close_session(p_res[0])
                            except Exception:
                                pass
                        prewarm_task = None
                        self._prewarm_task = None
                    if not self.is_running:
                        await self._safe_close_ws(active_ws)
                        await self._safe_close_session(active_session)
                        break

                    close_code = getattr(active_ws, "close_code", None)
                    is_clean = rotation_requested or (close_code in (1000, 1001, aiohttp.WSCloseCode.OK, aiohttp.WSCloseCode.GOING_AWAY))
                    was_healthy_session = (
                        session_start_time > 0.0
                        and (time.monotonic() - session_start_time) >= HEALTHY_SESSION_MIN_UPTIME_SEC
                    )
                    if is_clean:
                        delay = 0.0
                        reconnect_delay = STREAM_RECONNECT_INITIAL_DELAY
                        logger.info(
                            f"Gemini Live session finished cleanly (code={close_code}); reconnecting immediately (0s delay)..."
                        )
                    elif was_healthy_session:
                        delay = FAST_RECONNECT_DELAY
                        reconnect_delay = STREAM_RECONNECT_INITIAL_DELAY
                        logger.warning(
                            f"Gemini Live healthy session dropped (code={close_code}); fast-reconnecting in {delay:.2f}s..."
                        )
                    else:
                        delay = _next_backoff()
                        logger.warning(f"Gemini Live connection dropped (code={close_code}); reconnecting in {delay:.0f}s...")

                    await self._safe_close_ws(active_ws)
                    await self._safe_close_session(active_session)

                    if delay > 0:
                        await asyncio.sleep(delay)
        finally:
            if interp_task is not None and not interp_task.done():
                interp_task.cancel()
                try:
                    await interp_task
                except (asyncio.CancelledError, Exception):
                    pass

    async def stop(self) -> None:
        """Stop Gemini Live streaming session cleanly."""
        self.is_running = False
        self._go_away_received = False
        if self._pump_task is not None and not self._pump_task.done():
            self._pump_task.cancel()
        self._pump_task = None
        if self._audio_q is not None:
            if self._audio_q.full():
                try:
                    self._audio_q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                self._audio_q.put_nowait(None)
            except asyncio.QueueFull:
                pass
        if self._ping_task and not self._ping_task.done():
            self._ping_task.cancel()
        self._ping_task = None
        self.current_ping_ms = None
        if getattr(self, "_prewarm_task", None):
            if not self._prewarm_task.done():
                self._prewarm_task.cancel()
            elif not self._prewarm_task.cancelled():
                try:
                    p_res = self._prewarm_task.result()
                    if isinstance(p_res, tuple) and len(p_res) >= 2:
                        p_session, p_ws = p_res[0], p_res[1]
                        if p_ws and not p_ws.closed:
                            try:
                                await p_ws.close()
                            except Exception:
                                pass
                        if p_session and not p_session.closed:
                            try:
                                await p_session.close()
                            except Exception:
                                pass
                except Exception:
                    pass
            self._prewarm_task = None
        pending_drains = [dt for dt in self._drain_tasks if not dt.done()]
        for dt in pending_drains:
            dt.cancel()
        if pending_drains:
            try:
                await asyncio.wait_for(asyncio.gather(*pending_drains, return_exceptions=True), timeout=0.5)
            except Exception:
                pass
        self._drain_tasks.clear()
        if self._active_ws and not self._active_ws.closed:
            try:
                await self._active_ws.close()
            except Exception:
                pass
        self._active_ws = None
        if self._active_session and not self._active_session.closed:
            try:
                await self._active_session.close()
            except Exception:
                pass
        self._active_session = None
        self._reset_session_prefix_state()
        logger.info(f"{self._get_model_display_name()} engine stopped.")

    def trim_memory(self) -> None:
        """No heavy local GPU/RAM model weights held for cloud STT."""
        pass
