"""Transcript history tracker and subtitle exporter (SRT, VTT, TXT)."""

import collections
import datetime
import json
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Deque, List, Optional

_UNSET = object()


@dataclass(slots=True)
class HistoryEntry:
    id: int
    start_time: float
    end_time: float
    text: str
    is_censored: bool = False
    translated_text: Optional[str] = None

    def duration_seconds(self) -> float:
        return max(0.5, self.end_time - self.start_time)


class TranscriptHistory:
    """Manages session transcript history with instant subtitle format exports."""

    def __init__(
        self,
        max_entries: int = 5000,
        persist_path: Optional[str | Path] = None,
        rewrite_debounce_sec: float = 0.5,
    ):
        self.max_entries = max_entries
        self.entries: collections.deque[HistoryEntry] = collections.deque(maxlen=self.max_entries)
        self._counter = 1
        self.session_start_time = time.time()
        self.persist_path = Path(persist_path) if persist_path else None
        self._disk_lock = threading.RLock()
        self._rewrite_timer: Optional[threading.Timer] = None
        self._rewrite_dirty: bool = False
        self._rewrite_debounce_sec: float = max(0.0, float(rewrite_debounce_sec))
        if self.persist_path is not None and self.persist_path.exists():
            self._load_from_disk()

    @staticmethod
    def _serialize_entry(entry: HistoryEntry) -> dict:
        payload = {
            "id": entry.id,
            "start_time": entry.start_time,
            "end_time": entry.end_time,
            "text": entry.text,
            "is_censored": entry.is_censored,
        }
        if entry.translated_text is not None:
            payload["translated_text"] = entry.translated_text
        return payload

    def _load_from_disk(self) -> None:
        """Restore previous entries from the JSONL persistence file."""
        try:
            max_id = 0
            with open(self.persist_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except Exception:
                        continue
                    try:
                        raw_tt = data.get("translated_text")
                        entry = HistoryEntry(
                            id=int(data["id"]),
                            start_time=float(data["start_time"]),
                            end_time=float(data["end_time"]),
                            text=str(data["text"]),
                            is_censored=bool(data.get("is_censored", False)),
                            translated_text=str(raw_tt) if raw_tt is not None else None,
                        )
                    except (KeyError, TypeError, ValueError):
                        continue
                    self.entries.append(entry)
                    max_id = max(max_id, entry.id)
            if self.entries:
                self._counter = max_id + 1
                self.session_start_time = self.entries[0].start_time
        except Exception:
            pass

    def _append_to_disk(self, entry: HistoryEntry) -> None:
        """Append one entry as a JSON line; disk errors never crash captioning."""
        if self.persist_path is None:
            return
        try:
            with self._disk_lock:
                if self.persist_path.parent and str(self.persist_path.parent) not in ("", "."):
                    self.persist_path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.persist_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(self._serialize_entry(entry)) + "\n")
        except Exception:
            pass

    def rewrite_disk(self) -> None:
        """Atomically rewrite the persistence file from current entries (after in-place edits)."""
        with self._disk_lock:
            if self.persist_path is None:
                self._rewrite_dirty = False
                return
            tmp_path: Optional[Path] = None
            try:
                if self.persist_path.parent and str(self.persist_path.parent) not in ("", "."):
                    self.persist_path.parent.mkdir(parents=True, exist_ok=True)
                entries_snapshot = [self._serialize_entry(entry) for entry in self.entries]
                tmp_path = self.persist_path.with_name(f"{self.persist_path.name}.tmp")
                with open(tmp_path, "w", encoding="utf-8") as f:
                    for item in entries_snapshot:
                        f.write(json.dumps(item) + "\n")
                    f.flush()
                tmp_path.replace(self.persist_path)
                self._rewrite_dirty = False
            except Exception:
                if tmp_path is not None and tmp_path.exists():
                    try:
                        tmp_path.unlink()
                    except Exception:
                        pass

    def _debounced_rewrite_worker(self) -> None:
        with self._disk_lock:
            self._rewrite_timer = None
            if self._rewrite_dirty:
                self.rewrite_disk()

    def schedule_rewrite_disk(self, delay: Optional[float] = None) -> None:
        """Schedule a debounced off-thread atomic disk rewrite after in-place entry edits."""
        if self.persist_path is None:
            return
        with self._disk_lock:
            if self._rewrite_timer is not None:
                self._rewrite_timer.cancel()
            self._rewrite_dirty = True
            wait_s = self._rewrite_debounce_sec if delay is None else max(0.0, float(delay))
            timer = threading.Timer(wait_s, self._debounced_rewrite_worker)
            timer.daemon = True
            self._rewrite_timer = timer
            timer.start()

    def flush_disk(self) -> None:
        """Cancel any pending rewrite timer and synchronously flush dirty in-place edits."""
        with self._disk_lock:
            if self._rewrite_timer is not None:
                self._rewrite_timer.cancel()
                self._rewrite_timer = None
            if self._rewrite_dirty:
                self.rewrite_disk()

    def close(self) -> None:
        """Flush any pending debounced disk rewrites on shutdown."""
        self.flush_disk()

    def update_entry(
        self,
        entry: HistoryEntry,
        *,
        text: Optional[str] = None,
        translated_text: Any = _UNSET,
        end_time: Optional[float] = None,
        is_censored: Optional[bool] = None,
        schedule_rewrite: bool = False,
    ) -> None:
        """Atomically update multiple HistoryEntry fields under _disk_lock."""
        with self._disk_lock:
            if text is not None:
                entry.text = text
            if translated_text is not _UNSET:
                entry.translated_text = translated_text
            if end_time is not None:
                entry.end_time = end_time
            if is_censored is not None:
                entry.is_censored = is_censored
            if schedule_rewrite:
                self.schedule_rewrite_disk()

    def add_entry(
        self,
        text: str,
        start_time: float,
        end_time: Optional[float] = None,
        is_censored: bool = False,
        translated_text: Optional[str] = None,
    ) -> Optional[HistoryEntry]:
        """Add a finalized transcript line to history and return the created entry."""
        text = text.strip()
        if not text:
            return None

        if end_time is None or end_time <= start_time:
            end_time = time.time()

        with self._disk_lock:
            entry = HistoryEntry(
                id=self._counter,
                start_time=start_time,
                end_time=end_time,
                text=text,
                is_censored=is_censored,
                translated_text=translated_text,
            )
            self._counter += 1
            self.entries.append(entry)
            self._append_to_disk(entry)
            return entry

    def get_history(self, limit: int = 100, search: str = "") -> List[dict]:
        """Query recent history items with optional search filter."""
        results = []
        search_lower = search.lower().strip()

        with self._disk_lock:
            entries_snapshot = list(self.entries)

        for e in reversed(entries_snapshot):
            if search_lower:
                in_text = search_lower in e.text.lower()
                in_trans = bool(e.translated_text and search_lower in e.translated_text.lower())
                if not in_text and not in_trans:
                    continue

            # Format relative time since session start
            rel_sec = int(e.start_time - self.session_start_time)
            rel_time = str(datetime.timedelta(seconds=max(0, rel_sec)))

            results.append({
                "id": e.id,
                "timestamp": e.start_time,
                "relative_time": rel_time,
                "text": e.text,
                "translated_text": e.translated_text,
                "is_censored": e.is_censored,
            })
            if len(results) >= limit:
                break

        return results

    def clear(self):
        """Clear history and reset session time."""
        with self._disk_lock:
            if self._rewrite_timer is not None:
                self._rewrite_timer.cancel()
                self._rewrite_timer = None
            self._rewrite_dirty = False
            self.entries.clear()
            self._counter = 1
            self.session_start_time = time.time()
            if self.persist_path is not None and self.persist_path.exists():
                try:
                    self.persist_path.unlink()
                except Exception:
                    pass

    def get_stats(self) -> dict:
        """Calculate live Words Per Minute (WPM), session WPM, total words, and active speaking time."""
        now = time.time()
        with self._disk_lock:
            entries = list(self.entries)
        total_words = sum(len(e.text.split()) for e in entries)
        active_speaking_seconds = sum(e.duration_seconds() for e in entries)

        # 1. Session Average WPM (Total words / total speaking minutes)
        if active_speaking_seconds >= 2.0 and total_words > 0:
            session_wpm = round(total_words / (active_speaking_seconds / 60.0), 1)
        else:
            session_wpm = 0.0

        # 2. Live / Current Speaking Pace (Last 45-second window)
        recent_window_seconds = 45.0
        recent_entries = [e for e in entries if e.end_time >= (now - recent_window_seconds)]
        
        current_wpm = 0.0
        if recent_entries:
            # Check if user spoke within the last 12 seconds (otherwise speaker is currently silent/idle)
            time_since_last_speech = now - recent_entries[-1].end_time
            if time_since_last_speech <= 12.0:
                recent_words = sum(len(e.text.split()) for e in recent_entries)
                recent_speech_duration = sum(e.duration_seconds() for e in recent_entries)
                if recent_speech_duration >= 0.8:
                    current_wpm = round(recent_words / (recent_speech_duration / 60.0), 1)

        # 3. Speaking Pace Rating
        if current_wpm <= 0:
            pace_rating = "Idle"
            pace_color = "#94A3B8"
        elif current_wpm < 100:
            pace_rating = "Slow & Clear"
            pace_color = "#38BDF8"
        elif current_wpm <= 150:
            pace_rating = "Optimal (110–150 WPM)"
            pace_color = "#10B981"
        elif current_wpm <= 180:
            pace_rating = "Brisk (Fast)"
            pace_color = "#F59E0B"
        else:
            pace_rating = "Very Rapid (>180 WPM)"
            pace_color = "#EF4444"

        return {
            "current_wpm": current_wpm,
            "session_wpm": session_wpm,
            "total_words": total_words,
            "active_speaking_seconds": round(active_speaking_seconds, 1),
            "total_lines": len(entries),
            "pace_rating": pace_rating,
            "pace_color": pace_color,
        }

    def _format_time_srt(self, seconds: float) -> str:
        """Format seconds to SRT timecode: HH:MM:SS,mmm"""
        seconds = max(0.0, seconds)
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        millis = int(round((seconds - int(seconds)) * 1000))
        if millis >= 1000:
            millis = 999
        return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"

    def _format_time_vtt(self, seconds: float) -> str:
        """Format seconds to WebVTT timecode: HH:MM:SS.mmm"""
        seconds = max(0.0, seconds)
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        millis = int(round((seconds - int(seconds)) * 1000))
        if millis >= 1000:
            millis = 999
        return f"{hours:02d}:{minutes:02d}:{secs:02d}.{millis:03d}"

    def _format_time_hhmmss(self, seconds: float) -> str:
        """Format seconds into HH:MM:SS for YouTube chapter markers (backwards compatible)."""
        return self._format_timecode(seconds, format_style="hhmmss")

    def _format_timecode(self, seconds: float, format_style: str = "hhmmss", max_seconds: float = 0.0) -> str:
        """Format seconds into HH:MM:SS or MM:SS for YouTube chapter markers.
        
        YouTube supports both MM:SS (e.g. 00:00, 05:22) and HH:MM:SS (e.g. 00:00:00, 01:15:30).
        """
        seconds = max(0.0, seconds)
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)

        if format_style == "mmss" or (format_style == "auto" and hours == 0 and max_seconds < 3600.0):
            total_minutes = int(seconds // 60)
            return f"{total_minutes:02d}:{secs:02d}"
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"

    def _synthesize_chapter_title(self, text: str) -> str:
        """Extract clean, meaningful chapter titles from spoken text without filler words or trailing ellipsis."""
        leading_fillers = {
            "and", "so", "because", "then", "well", "now", "you", "know", "i", "think",
            "like", "but", "or", "that", "this", "these", "those", "is", "was", "are", "were",
            "why", "we", "see", "in", "order", "to", "as", "if", "when", "today", "just",
            "really", "there", "here", "what", "about", "all", "our", "my", "your", "their",
            "his", "her", "can", "could", "have", "had", "has", "with", "from", "be", "been",
            "being", "of", "for", "the", "a", "an", "at", "by", "it", "its"
        }
        words = re.findall(r"\b[A-Za-z0-9'-]+\b", text)
        while words and words[0].lower() in leading_fillers:
            words.pop(0)

        chunk = words[:4]
        while chunk and chunk[-1].lower() in {"and", "or", "to", "in", "of", "with", "the", "a", "for", "on", "at"}:
            chunk.pop()

        if len(chunk) >= 2:
            title_core = " ".join(chunk).title()
            return f"Message: {title_core}"
        elif len(chunk) == 1:
            return f"Message: {chunk[0].title()}"
        return "Sermon Discussion"

    def generate_chapters(
        self,
        min_interval_seconds: float = 45.0,
        time_offset_seconds: float = 0.0,
        anchor: str = "first_speech",
        format_style: str = "hhmmss",
    ) -> List[dict]:
        """
        Generate YouTube-compliant timestamped chapter markers based on transcript
        cues (scripture citations, worship, prayers, topic shifts, and time blocks).

        Args:
            min_interval_seconds: Minimum seconds between consecutive chapter markers.
            time_offset_seconds: Preshow countdown offset in seconds (e.g. +300s for a 5min countdown).
            anchor: Timebase anchor: 'first_speech' (anchors relative to first spoken word) or 'session'.
            format_style: 'hhmmss' (00:00:00), 'mmss' (00:00), or 'auto'.
        """
        chapters = []
        with self._disk_lock:
            entries = list(self.entries)

        if not entries:
            chapters.append({
                "seconds": 0.0,
                "timecode": self._format_timecode(0.0, format_style=format_style),
                "title": "Introduction & Welcome"
            })
            return chapters

        # Determine timebase anchor
        if anchor == "first_speech" and entries:
            base_time = entries[0].start_time
        else:
            base_time = self.session_start_time

        # Total session duration for YouTube minimum checks
        last_entry_end = max(e.end_time for e in entries)
        total_duration = max(0.0, last_entry_end - base_time + time_offset_seconds)

        # YouTube strictly requires the first chapter at 00:00:00 / 00:00
        if time_offset_seconds > 10.0:
            chapters.append({
                "seconds": 0.0,
                "timecode": self._format_timecode(0.0, format_style=format_style, max_seconds=total_duration),
                "title": "Preshow / Welcome"
            })
            # First actual speech entry at offset
            intro_sec = max(0.0, time_offset_seconds)
            chapters.append({
                "seconds": intro_sec,
                "timecode": self._format_timecode(intro_sec, format_style=format_style, max_seconds=total_duration),
                "title": "Introduction & Welcome"
            })
            last_chapter_time = intro_sec
        else:
            chapters.append({
                "seconds": 0.0,
                "timecode": self._format_timecode(0.0, format_style=format_style, max_seconds=total_duration),
                "title": "Introduction & Welcome"
            })
            last_chapter_time = 0.0

        canonical_books = [
            "Song of Solomon", "Song of Songs", "1 Thessalonians", "2 Thessalonians",
            "1 Corinthians", "2 Corinthians", "1 Chronicles", "2 Chronicles",
            "Ecclesiastes", "Lamentations", "Deuteronomy", "1 Timothy", "2 Timothy",
            "Philippians", "Colossians", "Zephaniah", "Zechariah", "Leviticus",
            "Nehemiah", "Habakkuk", "Ephesians", "Galatians", "Revelation",
            "Jeremiah", "Proverbs", "Numbers", "Genesis", "Exodus", "Joshua",
            "Judges", "1 Samuel", "2 Samuel", "1 Kings", "2 Kings", "Matthew",
            "Ezekiel", "Philemon", "Hebrews", "Obadiah", "Malachi", "Psalms",
            "Psalm", "Esther", "Daniel", "Romans", "1 Peter", "2 Peter",
            "Isaiah", "Haggai", "Nahum", "Hosea", "Micah", "Jonah", "James",
            "1 John", "2 John", "3 John", "Titus", "Amos", "Joel", "Ruth",
            "Ezra", "Mark", "Luke", "John", "Acts", "Jude", "Job"
        ]
        books_pattern = "|".join(re.escape(b) for b in canonical_books)
        
        # Pattern 1: Book + Chapter:Verse (e.g. John 3:16, Romans 8:28-30)
        scripture_verse_pattern = re.compile(
            rf"\b(?:{books_pattern})\s+\d+[:\s]\d+(?:\s*(?:-|through|thru|to)\s*\d+)?\b",
            re.IGNORECASE
        )
        # Pattern 2: Psalms (e.g. Psalm 23, Psalms 91)
        psalm_pattern = re.compile(r"\bPsalms?\s+\d+\b", re.IGNORECASE)
        # Pattern 3: Unambiguous book with whole chapter (e.g. Romans 8, Romans chapter 8, 1 Corinthians 13, Hebrews 11)
        unambiguous_books = [b for b in canonical_books if b.lower() not in {"job", "mark", "acts", "numbers", "judges", "kings"}]
        unambiguous_books_pat = "|".join(re.escape(b) for b in unambiguous_books)
        whole_chapter_pattern = re.compile(
            rf"\b(?:{unambiguous_books_pat})\s+(?:chapter\s+)?\d+\b",
            re.IGNORECASE
        )

        scripture_seen = set()

        for e in entries:
            rel_sec = max(0.0, e.start_time - base_time + time_offset_seconds)
            if rel_sec - last_chapter_time < min_interval_seconds:
                continue

            # 1. Check Scripture Citations (Verse, Psalm, or Whole Chapter)
            match_verse = scripture_verse_pattern.search(e.text)
            match_psalm = psalm_pattern.search(e.text)
            match_whole = whole_chapter_pattern.search(e.text)
            scripture_match = match_verse or match_psalm or match_whole

            if scripture_match:
                citation = scripture_match.group(0).strip()
                # Clean multiple spaces
                citation = re.sub(r"\s+", " ", citation)
                if citation.lower() not in scripture_seen:
                    scripture_seen.add(citation.lower())
                    chapters.append({
                        "seconds": rel_sec,
                        "timecode": self._format_timecode(rel_sec, format_style=format_style, max_seconds=total_duration),
                        "title": f"Scripture Reading ({citation})"
                    })
                    last_chapter_time = rel_sec
                    continue

            text_lower = e.text.lower()

            # 2. Sermon Outline Points
            if re.search(r"\b(?:point\s+(?:number\s+)?(?:one|1)|first\s+point)\b", text_lower):
                chapters.append({
                    "seconds": rel_sec,
                    "timecode": self._format_timecode(rel_sec, format_style=format_style, max_seconds=total_duration),
                    "title": "Sermon: Point 1"
                })
                last_chapter_time = rel_sec
                continue
            elif re.search(r"\b(?:point\s+(?:number\s+)?(?:two|2)|second\s+point|secondly)\b", text_lower):
                chapters.append({
                    "seconds": rel_sec,
                    "timecode": self._format_timecode(rel_sec, format_style=format_style, max_seconds=total_duration),
                    "title": "Sermon: Point 2"
                })
                last_chapter_time = rel_sec
                continue
            elif re.search(r"\b(?:point\s+(?:number\s+)?(?:three|3)|third\s+point|thirdly)\b", text_lower):
                chapters.append({
                    "seconds": rel_sec,
                    "timecode": self._format_timecode(rel_sec, format_style=format_style, max_seconds=total_duration),
                    "title": "Sermon: Point 3"
                })
                last_chapter_time = rel_sec
                continue
            elif re.search(r"\b(?:point\s+(?:number\s+)?(?:four|4)|fourth\s+point)\b", text_lower):
                chapters.append({
                    "seconds": rel_sec,
                    "timecode": self._format_timecode(rel_sec, format_style=format_style, max_seconds=total_duration),
                    "title": "Sermon: Point 4"
                })
                last_chapter_time = rel_sec
                continue
            elif re.search(r"\b(?:main\s+takeaway|key\s+takeaway|the\s+big\s+idea)\b", text_lower):
                chapters.append({
                    "seconds": rel_sec,
                    "timecode": self._format_timecode(rel_sec, format_style=format_style, max_seconds=total_duration),
                    "title": "Sermon: Key Takeaway"
                })
                last_chapter_time = rel_sec
                continue

            # 3. Liturgical Service Cues
            if any(k in text_lower for k in [
                "tithes and offerings", "tithe and offering", "morning offering", "time of giving",
                "worship through giving", "ushers please come", "ways to give", "receive the offering"
            ]):
                chapters.append({
                    "seconds": rel_sec,
                    "timecode": self._format_timecode(rel_sec, format_style=format_style, max_seconds=total_duration),
                    "title": "Tithes & Offering"
                })
                last_chapter_time = rel_sec
            elif any(k in text_lower for k in [
                "communion", "lord's supper", "the lord's table", "take the bread",
                "cup of the new covenant", "in remembrance of me"
            ]):
                chapters.append({
                    "seconds": rel_sec,
                    "timecode": self._format_timecode(rel_sec, format_style=format_style, max_seconds=total_duration),
                    "title": "Holy Communion"
                })
                last_chapter_time = rel_sec
            elif any(k in text_lower for k in [
                "altar call", "every head bowed", "surrender your life", "surrender your heart",
                "accept jesus", "come to the altar", "prayer ministry", "decision time"
            ]):
                chapters.append({
                    "seconds": rel_sec,
                    "timecode": self._format_timecode(rel_sec, format_style=format_style, max_seconds=total_duration),
                    "title": "Altar Call & Ministry"
                })
                last_chapter_time = rel_sec
            elif any(k in text_lower for k in [
                "praise and worship", "worship the lord", "worship team", "let us worship",
                "let's worship", "sing praises", "sing together", "lift our voices", "stand and sing", "stand and worship"
            ]):
                chapters.append({
                    "seconds": rel_sec,
                    "timecode": self._format_timecode(rel_sec, format_style=format_style, max_seconds=total_duration),
                    "title": "Praise & Worship"
                })
                last_chapter_time = rel_sec
            elif any(k in text_lower for k in [
                "let us pray", "let's pray", "opening prayer", "bow our heads", "join me in prayer",
                "pray with me", "father we come before you", "heavenly father we pray", "lift our prayers"
            ]):
                chapters.append({
                    "seconds": rel_sec,
                    "timecode": self._format_timecode(rel_sec, format_style=format_style, max_seconds=total_duration),
                    "title": "Prayer & Invocation"
                })
                last_chapter_time = rel_sec
            elif any(k in text_lower for k in [
                "turn with me to", "today's message", "sermon title", "our topic today",
                "the message today", "open your bibles", "god's word today"
            ]):
                chapters.append({
                    "seconds": rel_sec,
                    "timecode": self._format_timecode(rel_sec, format_style=format_style, max_seconds=total_duration),
                    "title": "Sermon Message"
                })
                last_chapter_time = rel_sec
            elif any(k in text_lower for k in [
                "a few announcements", "church announcements", "upcoming events", "next sunday"
            ]):
                chapters.append({
                    "seconds": rel_sec,
                    "timecode": self._format_timecode(rel_sec, format_style=format_style, max_seconds=total_duration),
                    "title": "Welcome & Announcements"
                })
                last_chapter_time = rel_sec
            elif any(k in text_lower for k in [
                "in conclusion", "closing prayer", "benediction", "go in peace",
                "have a blessed week", "may the lord bless you", "you are dismissed"
            ]):
                chapters.append({
                    "seconds": rel_sec,
                    "timecode": self._format_timecode(rel_sec, format_style=format_style, max_seconds=total_duration),
                    "title": "Benediction & Closing"
                })
                last_chapter_time = rel_sec
            elif rel_sec - last_chapter_time >= max(300.0, min_interval_seconds * 3):
                # 4. Synthesize intelligent clean title without ellipsis or leading filler words
                summary_title = self._synthesize_chapter_title(e.text)
                chapters.append({
                    "seconds": rel_sec,
                    "timecode": self._format_timecode(rel_sec, format_style=format_style, max_seconds=total_duration),
                    "title": summary_title
                })
                last_chapter_time = rel_sec

        # 5. YouTube 3-Chapter Minimum Compliance Guarantee
        # YouTube requires at least 3 chapters in ascending order to activate video player chapters.
        if total_duration >= 60.0 and len(chapters) < 3:
            if len(chapters) == 1:
                mid_sec = max(30.0, total_duration * 0.45)
                end_sec = max(mid_sec + 20.0, total_duration * 0.90)
                chapters.append({
                    "seconds": mid_sec,
                    "timecode": self._format_timecode(mid_sec, format_style=format_style, max_seconds=total_duration),
                    "title": "Message & Teaching"
                })
                chapters.append({
                    "seconds": end_sec,
                    "timecode": self._format_timecode(end_sec, format_style=format_style, max_seconds=total_duration),
                    "title": "Closing Remarks"
                })
            elif len(chapters) == 2:
                sec2 = chapters[1]["seconds"]
                if total_duration - sec2 >= 30.0:
                    end_sec = max(sec2 + 20.0, total_duration * 0.90)
                    chapters.append({
                        "seconds": end_sec,
                        "timecode": self._format_timecode(end_sec, format_style=format_style, max_seconds=total_duration),
                        "title": "Closing Remarks"
                    })
                elif sec2 >= 60.0:
                    mid_sec = sec2 / 2.0
                    chapters.insert(1, {
                        "seconds": mid_sec,
                        "timecode": self._format_timecode(mid_sec, format_style=format_style, max_seconds=total_duration),
                        "title": "Message Discussion"
                    })

        return chapters

    def export_youtube_chapters(
        self,
        min_interval_seconds: float = 45.0,
        time_offset_seconds: float = 0.0,
        anchor: str = "first_speech",
        format_style: str = "hhmmss",
    ) -> str:
        """Export formatted YouTube chapter markers."""
        chapters = self.generate_chapters(
            min_interval_seconds=min_interval_seconds,
            time_offset_seconds=time_offset_seconds,
            anchor=anchor,
            format_style=format_style,
        )
        lines = [f"{c['timecode']} - {c['title']}" for c in chapters]
        return "\n".join(lines)

    def export_srt(self) -> str:
        """Export history to SubRip (.srt) subtitle format."""
        with self._disk_lock:
            entries = list(self.entries)
        if not entries:
            return ""

        lines = []
        for idx, e in enumerate(entries, start=1):
            rel_start = e.start_time - self.session_start_time
            rel_end = max(rel_start + 1.0, e.end_time - self.session_start_time)
            
            timecode = f"{self._format_time_srt(rel_start)} --> {self._format_time_srt(rel_end)}"
            lines.append(f"{idx}\n{timecode}\n{e.text}\n")

        return "\n".join(lines)

    def export_vtt(self) -> str:
        """Export history to WebVTT (.vtt) format."""
        with self._disk_lock:
            entries = list(self.entries)
        lines = ["WEBVTT\n"]
        for idx, e in enumerate(entries, start=1):
            rel_start = e.start_time - self.session_start_time
            rel_end = max(rel_start + 1.0, e.end_time - self.session_start_time)
            
            timecode = f"{self._format_time_vtt(rel_start)} --> {self._format_time_vtt(rel_end)}"
            lines.append(f"{idx}\n{timecode}\n{e.text}\n")

        return "\n".join(lines)

    def export_txt(self) -> str:
        """Export history to plain text with timestamps."""
        with self._disk_lock:
            entries = list(self.entries)
        lines = []
        for e in entries:
            rel_sec = int(e.start_time - self.session_start_time)
            time_str = str(datetime.timedelta(seconds=max(0, rel_sec)))
            lines.append(f"[{time_str}] {e.text}")
        return "\n".join(lines)
