from collections import Counter
from pathlib import Path
import re
from typing import Any, Dict, Optional, Set, Tuple
from .church_lexicon import ChurchLexiconFormatter


# Precompiled hallucination and prompt-leak detection patterns
_LEAK_BULLET_PREFIX_PATTERN = re.compile(r"^[\u25a0-\u25ff\ufffd\u2022\[\]\s]*['\"]")
_LEAK_REPR_LIST_PATTERN = re.compile(r"['\"][^'\"]{1,50}['\"]\s*,\s*['\"][^'\"]{1,50}['\"]")
_LEAK_TOKEN_REPETITION_PATTERN = re.compile(r"\b(\w+)\b(?:\s*[, '\"]+\s*\1\b){3,}", re.IGNORECASE)
_LEAK_CODE_FENCE_PATTERN = re.compile(r"```")
_LEAK_MARKDOWN_STEP_PATTERN = re.compile(
    r"(?:\*\s*\*|\*\*)\s*Step\s+\d+(?:\s*:|\s*\*)|\b\d+\.\s+\*\*[^*\n]{2,80}\*\*",
    re.IGNORECASE,
)
_LEAK_LATEX_MATH_PATTERN = re.compile(
    r"\$\$[^$\n]+\$\$|\$(?:\\[a-zA-Z]+|[a-zA-Z](?:[_^=<>+\-*/\\]|[^$\n]{0,30}\$))|\$[a-zA-Z0-9_]+\^[a-zA-Z0-9_{]+"
)
_LEAK_CODE_SNIPPET_PATTERN = re.compile(
    r"ios_base::|cin\.tie\b|\bdef\s+solve\s*\(|\bdef\s+[a-zA-Z_]\w*\s*\([^)\n]*\)\s*:|\bimport\s+(?:sys|os|math|json|re|collections|itertools|functools|typing|numpy|pandas|bisect|heapq)\b|#include\s*<|\busing\s+namespace\s+std\b"
)
_LEAK_COT_OPENER_PATTERN = re.compile(
    r"let['’]?s\s+break\s+down\s+the\s+thought\s+process\b|\bthe\s+problem\s+asks\s+(?:us\s+)?for\s+the\s+number\s+of\s+ways\b|(?:^|\n)\s*\*\s+the\s+user\s+(?:wants|is\s+asking|asked|needs|prefers)\b|\bthe\s+user\s+(?:wants\s+to\s+know|is\s+asking\s+for)\b|\bbased\s+on\s+the\s+provided\s+text,\s+the\s+following\b|\bcreate\s+a\s+new\s+file\s+called\b|\bthe\s+correct\s+answer\s+is\b|^\s*reasoning\s*:|\bhere\s+is\s+the\s+text\s+from\s+the\s+image\s*:",
    re.IGNORECASE,
)
_LEAK_MARKDOWN_BULLET_OR_BACKTICK_PATTERN = re.compile(
    r"(?:^|\n)\s*\*\s+|`[^`\n]{1,80}`|\*\*[^*\n]{1,120}\*\*"
)

# Precompiled ASR disfluency and phonetic spelling artifact replacements
def _join_ship_compound(m: re.Match) -> str:
    return f"{m.group(1)}{m.group(2).lower()}"


def _join_two_part_compound(m: re.Match) -> str:
    return f"{m.group(1)}{m.group(2).lower()}"


def _a_to_an_before_vowel(m: re.Match) -> str:
    return f"{'An' if m.group(1) == 'A' else 'an'} {m.group(2)}"


_DISFLUENCY_REPLACEMENTS: Tuple[Tuple[re.Pattern, Any], ...] = (
    (re.compile(r"\bI't\b"), "I don't"),
    (re.compile(r"\byou'real\s+ready\b", re.IGNORECASE), "you're already"),
    (
        re.compile(
            r"\b(relation|partner|fellow|disciple|leader|steward|wor|hard|friend|member|citizen|intern|scholar|owner|champion|sponsor|craftsman|statesman|sportsman|workman|horseman|airman|kinsman)\s+(ships?)\b",
            re.IGNORECASE,
        ),
        _join_ship_compound,
    ),
    (re.compile(r"\b(down)\s+(town)\b", re.IGNORECASE), _join_two_part_compound),
    (re.compile(r"\b(book)\s+(stores?)\b", re.IGNORECASE), _join_two_part_compound),
    (re.compile(r"\bbed\s+time\b", re.IGNORECASE), "bedtime"),
    (re.compile(r"\bfriends\s+givings\b", re.IGNORECASE), "Friendsgivings"),
    (re.compile(r"\b(toi)\s+(lets?)\b", re.IGNORECASE), _join_two_part_compound),
    (re.compile(r"\b(in)\s+(vest(?:ments?|ing|ed|ors?)?)\b", re.IGNORECASE), _join_two_part_compound),
    (re.compile(r"\b(under)\s+(estimat(?:e|es|ed|ing))\b", re.IGNORECASE), _join_two_part_compound),
    (re.compile(r"\b(over)\s+(estimat(?:e|es|ed|ing))\b", re.IGNORECASE), _join_two_part_compound),
    (re.compile(r"\b(web)\s+(sites?)\b", re.IGNORECASE), _join_two_part_compound),
    (re.compile(r"\b(hope)\s+(fully)\b", re.IGNORECASE), _join_two_part_compound),
    (re.compile(r"\bSun\s+days\b"), "Sundays"),
    (
        re.compile(
            r"\b(few|every|on|first|1st|most|many|some|all|two|three)\s+sun\s+days\b",
            re.IGNORECASE,
        ),
        r"\1 Sundays",
    ),
    (re.compile(r"\b(hall)\s+(marks?)\b", re.IGNORECASE), _join_two_part_compound),
    (re.compile(r"\b(hall)\s+(ways?)\b", re.IGNORECASE), _join_two_part_compound),
    (re.compile(r"\b(back)\s+(packs?)\b", re.IGNORECASE), _join_two_part_compound),
    (re.compile(r"\b(week)\s+(ends?)\b", re.IGNORECASE), _join_two_part_compound),
    (re.compile(r"\bCreek\s+side\b", re.IGNORECASE), "Creekside"),
    (re.compile(r"\b(food)\s+in\s+security\b", re.IGNORECASE), r"\1 insecurity"),
    (re.compile(r"\b(be)\s+apart\s+of\b", re.IGNORECASE), r"\1 a part of"),
    (re.compile(r"\b(hand)\s+sand\s+(feet)\b", re.IGNORECASE), lambda m: f"{m.group(1)}s and {m.group(2).lower()}"),
    (
        re.compile(r"\b(do|doing|local|community|church|our|for)\s+out\s+reach\b", re.IGNORECASE),
        r"\1 outreach",
    ),
    (
        re.compile(r"\b(to|gonna|going\s+to|want\s+to)\s+high\s+light\b", re.IGNORECASE),
        r"\1 highlight",
    ),
    (
        re.compile(
            r"\b(how\s+much|pounds?\s+of|cups?\s+of|measures?\s+of|into\s+the|in\s+the|with)\s+flower\b",
            re.IGNORECASE,
        ),
        r"\1 flour",
    ),
    (re.compile(r"\blike\s+east\b", re.IGNORECASE), "like yeast"),
    (
        re.compile(
            r"\beast\s+(penetrates|rises|rising|works|working|in\s+the\s+dough|do\s+its\s+work)\b",
            re.IGNORECASE,
        ),
        r"yeast \1",
    ),
    (re.compile(r"\b(thinking|talking)\s+about\s+east\b", re.IGNORECASE), r"\1 about yeast"),
    (re.compile(r"\bby by\b", re.IGNORECASE), "bye-bye"),
    (re.compile(r"\bby-by\b", re.IGNORECASE), "bye-bye"),
    (re.compile(r"\bspll\b", re.IGNORECASE), "spell"),
    (re.compile(r"\bslipp\b", re.IGNORECASE), "slip"),
    (re.compile(r"\bgonners\b", re.IGNORECASE), "goners"),
    (re.compile(r"\bcovenn\b", re.IGNORECASE), "coven"),
    (re.compile(r"\bdopple gangers\b", re.IGNORECASE), "doppelgängers"),
    (re.compile(r"\bdoppel ganger\b", re.IGNORECASE), "doppelgänger"),
    (re.compile(r"\bdopple ganger\b", re.IGNORECASE), "doppelgänger"),
    (re.compile(r"\bgum my\b", re.IGNORECASE), "gummy"),
    (re.compile(r"\bbasic ally\b", re.IGNORECASE), "basically"),
    (re.compile(r"\bsun glasses\b", re.IGNORECASE), "sunglasses"),
    (re.compile(r"\b9ies\b", re.IGNORECASE), "90s"),
    (re.compile(r"\bWe ship of\b"), "We-ship of"),
    (re.compile(r"\bwe ship of\b"), "we-ship of"),
    (
        re.compile(
            r"\b(basic|exception|occasion|person|origin|especi|specific|gener|liter|actu|usu|eventu|natur|fin|tot|re|ide|practic|technic|emotion|physic|spiritu|intention|tradition|uncondition|radic)\s+(ally)\b",
            re.IGNORECASE,
        ),
        _join_two_part_compound,
    ),
    (re.compile(r"\b(show)\s+(cases?|casing|cased)\b", re.IGNORECASE), _join_two_part_compound),
    (re.compile(r"\b(fund)\s+(rais(?:e|es|ed|ing|ers?))\b", re.IGNORECASE), _join_two_part_compound),
    (
        re.compile(
            r"\b(leaves|things|years|days|weeks|months|people|we|they|you|I|would|could|should|might|must|may)\s+of\s+been\b",
            re.IGNORECASE,
        ),
        r"\1 have been",
    ),
    (
        re.compile(
            r"\b(a)\s+(inhibitor|optional|incredible|example|invitation|opportunity|amazing|awesome|important|interesting|open|eternal|obstacle|offering)\b",
            re.IGNORECASE,
        ),
        _a_to_an_before_vowel,
    ),
    (re.compile(r"\b(my name is [A-Z][a-z]+)\s+(I'm|I am)\b", re.IGNORECASE), r"\1, \2"),
)

# Precompiled deduplication patterns
_SENTENCE_SPLIT_PATTERN = re.compile(r"(?<=[.!?])\s+")
_PUNCT_STRIP_PATTERN = re.compile(r"[^\w\s]")
_STUTTER_PATTERN = re.compile(r"\b(\w+(?:[^\w\n]+(?:\w+)){1,5})\s*[,;]?\s+\1\b", re.IGNORECASE)
_SINGLE_WORD_STUTTER_PATTERN = re.compile(
    r"\b(to|a|an|the|I|and|but|or|so|in|on|of|for|with|is|are|was|were|we|you|he|she|it|they|this|that|these|those|which|who|why|how|what|where|when|if|not|just|really|very|like|can|will|do|have|had|has|get|got|be|been|my|our|your|his|her|their|its)\b(?:\s+\1\b)+",
    re.IGNORECASE,
)
_QUOTE_ECHO_PATTERN = re.compile(
    r'\b(\w{3,})([.?!]+["\'”’)\]]+)\s+\1[.?!]?\s*(?=[A-Z]|$)',
    re.IGNORECASE,
)

# Standalone finalized filler (vocalized pause) removal patterns (applied only when is_final=True)
_FILLER_LEADING_PATTERN = re.compile(r"(?<=^)\s*\b(?:um+|uh+)\b\s*,?\s*", re.IGNORECASE)
_FILLER_AFTER_PUNCT_PATTERN = re.compile(r"(?<=[.?!])\s+\b(?:um+|uh+)\b\s*,?\s*", re.IGNORECASE)
_FILLER_MID_COMMA_PATTERN = re.compile(r"\s*,\s*\b(?:um+|uh+)\b\s*,\s*", re.IGNORECASE)
_FILLER_MID_BARE_PATTERN = re.compile(r"\s+\b(?:um+|uh+)\b,?(?=\s+\w)", re.IGNORECASE)

# Precompiled camelCase missing spaces pattern (also handles standalone capital 'I' glued to a TitleCase word like 'ITo' -> 'I To')
_CAMELCASE_PATTERN = re.compile(r"([a-z])([A-Z])|(\bI)([A-Z][a-z])")

# Precompiled apostrophe-glued contraction pattern (e.g. We'reregardless, doesn'tstop, God'skingdom)
_APOSTROPHE_GLUED_PATTERN = re.compile(
    r"\b([A-Za-z]+)([\'’])(re|ve|ll|d|m|t|s)([A-Za-z]{2,})\b",
    re.IGNORECASE,
)

# Surname particles that precede post-apostrophe surname stems (e.g. D'Orsay, M'Carthy, O'Malley)
_APOSTROPHE_SURNAME_PREFIXES: frozenset[str] = frozenset({
    "o", "d", "m", "l", "mc", "mac", "de", "le", "la", "da", "di", "du", "st",
})


def _split_apostrophe_glued(m: re.Match) -> str:
    """Split glued contractions/possessives while preserving apostrophe surnames (O'Malley, D'Souza, etc.)."""
    prefix, apo, suffix, rem = m.group(1), m.group(2), m.group(3), m.group(4)
    p_low = prefix.lower()
    s_low = suffix.lower()

    # Title-cased post-apostrophe stem (e.g. O'Malley, O'Sullivan, D'Souza, De'Souza):
    # contractions/possessives never capitalize only the suffix letter before lowercase letters.
    if suffix[0].isupper() and rem[0].islower():
        return m.group(0)
    # Bound apostrophe surname particles (de'souza, DE'SOUZA, LE'VEON, mc'donald, st'denis, la'shaun, etc.).
    if p_low in _APOSTROPHE_SURNAME_PREFIXES:
        return m.group(0)
    # Single-letter prefix: only "I" is a valid contraction stem (I'm, I'll, I've, I'd).
    if len(p_low) == 1:
        if p_low != "i" or s_low not in ("m", "ll", "ve", "d"):
            return m.group(0)
    # "'t" contractions always end with "n" (don't, doesn't, can't, won't, etc.).
    elif s_low == "t" and not p_low.endswith("n"):
        return m.group(0)

    return f"{prefix}{apo}{suffix} {rem}"

# Prefixes for concatenated word repair
_CONCAT_PREFIXES: Tuple[str, ...] = (
    # 5 chars
    "hired", "takes", "there", "whole",
    # 4 chars
    "dead", "feed", "from", "give", "said", "send", "that", "they", "this", "took", "with", "were",
    # 3 chars
    "all", "and", "for", "her", "his", "not", "our", "she", "the", "you", "are", "was",
    # 2 chars
    "as", "at", "by", "he", "if", "in", "is", "it", "my", "no", "of", "on", "or", "so", "to", "we",
)

_CONCAT_SUFFIXES: Tuple[str, ...] = ("there", "here", "again", "also", "now", "away", "us")

_VALID_2LETTER_WORDS: Set[str] = {
    "go", "to", "in", "up", "on", "at", "do", "so", "me", "us", "no",
    "he", "we", "by", "if", "or", "as", "is", "it", "my", "am", "an", "be", "of",
}

_REPEATED_WORD_WHITELIST: Set[str] = {
    "murmur", "bonbon", "chacha", "cancan", "froufrou", "couscous", "beriberi",
    "tartar", "pawpaw", "pompon", "dumdum",
}

# Legitimate single words starting with these prefixes that must NEVER be split
_CONCAT_WHITELIST: Set[str] = {
    # Prompt explicitly specified words
    "today", "together", "towards", "forward", "island", "into", "onto", "inside",
    "often", "history", "formal", "format", "forbid", "forget", "forgive", "forest",
    "forever", "theme", "theory", "theater", "there", "their", "these", "those",
    "they", "then", "them", "other", "another", "otherwise",
    "downtown", "bookstore", "bookstores",
    # Additional common single words and inflections
    "one", "ones", "only", "once", "onto", "too", "inn", "inns",
    "toward", "tonight", "tomorrow", "total", "totally", "touch", "touched", "touching",
    "tough", "tour", "tourist", "tournament", "towel", "tower", "town", "toxic", "toy",
    "toast", "toad", "topic", "topics", "tone", "tones", "tongue", "torch",
    "forbear", "forbade", "force", "forces", "forced", "forcing", "foreign", "foreigner",
    "forevermore", "forgetful", "forgets", "forgetting", "forgot", "forgotten", "forgives",
    "forgiving", "forgiven", "forgave", "forge", "forged", "forgery", "fork", "form",
    "forms", "formed", "forming", "formation", "former", "formerly", "formula", "forth",
    "fortress", "fortresses", "fortune", "forty", "forwards",
    "within", "without", "withdraw", "withdrawal", "withdrawn", "withdrew", "withhold",
    "withheld", "withstand", "withstood", "wither", "withered",
    "myself", "ourselves", "ourself", "herself", "himself",
    "indeed", "income", "insight", "instead", "inward", "inwards", "involve", "involved",
    "involvement", "involving", "intend", "intended", "intent", "intents", "intention",
    "intact", "invent", "invention", "inform", "information", "informed", "interest",
    "interested", "interesting", "interests", "injury", "injuries", "injured", "incident",
    "incidents", "include", "included", "including", "includes", "inclusive", "increase",
    "increased", "increases", "increasing", "indicate", "indicated", "indicates",
    "indication", "individual", "individuals", "industry", "industrial", "influence",
    "influenced", "influences", "initial", "initially", "initiative", "innocent", "innocence",
    "input", "inputs", "inquiry", "inquiries", "inquire", "inside", "insides", "insist",
    "insisted", "insists", "inspect", "inspection", "inspector", "inspire", "inspired",
    "inspiration", "install", "installed", "installation", "instance", "instances", "instant",
    "instantly", "institute", "institution", "instruct", "instruction", "instructions",
    "instructor", "instrument", "instruments", "insurance", "integrate", "integrated",
    "integration", "integrity", "intellect", "intelligence", "intelligent", "intense",
    "intensity", "interact", "interaction", "interactive", "interior", "internal", "interpret",
    "interpretation", "interval", "intervals", "interview", "interviews", "intimate",
    "introduce", "introduced", "introduction", "invade", "invalid", "invest", "invested",
    "investing", "investment", "investments", "investor", "investors", "investigate", "investigation",
    "insecurity", "insecurities", "invitation", "invitations",
    "invite", "invited", "inviting", "invites", "invoke", "invoked", "invoking",
    "attempt", "attempted", "attempts", "attend", "attended", "attending", "attends",
    "attention", "attitude", "attorney", "attract", "attracted", "attraction", "attribute",
    "atmosphere", "atom", "atomic", "attach", "attached", "attack", "attacked", "attacks",
    "onset", "ongoing", "online", "oneself", "only", "onion", "onward", "onwards",
    "bypass", "bypassed", "byway", "byways", "byword", "bywords", "bystander", "bystanders",
    "byline", "byproduct",
    "given", "gives", "giver", "givers", "giving",
    "sends", "sender", "senders", "sending",
    "hero", "heroes", "heroic", "herb", "herbs", "herd", "herds", "heritage", "here", "hers",
    "historic", "historical", "historian", "hiss", "hissed", "hissing",
    "islands", "isle", "isles", "isolate", "isolated", "isolation", "issue", "issues", "issued",
    # Guard words for expanded prefixes:
    # For 'not' / 'no':
    "notice", "nothing", "notify", "notion", "noble", "normal", "north", "novel", "nostril",
    "notable", "notch", "note", "noted", "notes", "notorious", "notwithstanding", "now",
    "nowhere", "nobody", "nod", "none", "noon",
    # For 'as':
    "asleep", "aside", "ask", "asked", "asking", "ashes", "aspect", "aspire", "assert",
    "assist", "assume", "assure", "astonish", "astray",
    # For 'so':
    "solar", "solid", "solve", "sought", "soul", "sound", "sour", "source", "south",
    "sovereign", "sorry", "sorrow", "soap", "sober", "some", "someone", "something",
    "somewhere", "sometimes", "somewhat", "somebody", "soon", "sole",
    # For 'all':
    "always", "allay", "allege", "allow", "alloy", "allude", "allure", "ally", "almost",
    "alone", "along", "already", "also", "altar", "alter", "although", "altogether", "alley",
    # For 'it':
    "item", "items", "itself", "iterate", "itinerary", "its",
    # For 'he':
    "help", "held", "hello", "heavy", "heart", "heat", "head", "health", "healthy",
    "heaven", "hearing", "height", "heal", "heals", "healing", "heel", "heels", "heavens",
    # For 'she':
    "sheep", "sheet", "shelter", "shepherd", "shed", "shell", "shelf", "shelves",
    # For 'we' / 'were' / 'was' / 'are':
    "wear", "went", "wedding", "week", "weekend", "weekends", "website", "websites",
    "welcome", "weight", "west", "western", "wealth",
    "area", "areas", "arena", "arenas", "wash", "washed", "washing", "washes", "wasp", "wasps", "waste", "wasted", "wasting",
    # For 'they':
    "they're", "they've",
    # For 'this':
    "thistle",
    # For 'there':
    "thereby", "therefore", "therein", "thereof", "thereon", "thereto", "thereupon", "therewith",
    # For 'you':
    "young", "youth", "your", "yours", "yourself", "yourselves",
    # For 'away' / suffixes:
    "runaway", "castaway", "giveaway", "straightaway",
    # For 'or':
    "order", "ordered", "ordering", "orders", "ordinance", "ordinary", "organ", "origin", "original", "orphan", "orphans",
    # Calendar & broadcasting compound words:
    "broadcast", "broadcasting", "broadcasts", "broadcaster", "broadcasters", "broadcasted",
    "sunday", "sundays", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    "yesterday", "tomorrow", "tonight", "weekend", "weekends", "weekdays", "weekday",
    "background", "foreground", "underground", "anyway", "anyhow", "anymore",
    # Guard words for 'us' suffix:
    "jesus", "bonus", "status", "focus", "minus", "virus", "chorus", "campus",
    "census", "fungus", "circus", "walrus", "plus", "thus", "versus", "genus",
    "sinus", "nexus", "lotus", "bogus", "hubris", "apparatus", "consensus",
    "impetus", "stimulus", "syllabus", "surplus", "fetus",
    # Compound / BPE-repaired words that must not be split:
    "gummy", "gummies", "basically", "sunglasses",
    "exceptionally", "occasionally", "personally", "originally", "especially",
    "specifically", "generally", "literally", "actually", "usually", "eventually",
    "naturally", "finally", "really", "ideally", "practically", "technically",
    "emotionally", "physically", "spiritually", "intentionally", "traditionally",
    "unconditionally", "radically",
    "showcase", "showcases", "showcasing", "showcased",
    "fundraise", "fundraises", "fundraised", "fundraising", "fundraiser", "fundraisers",
    "toilet", "toilets", "underestimate", "underestimates", "underestimated", "underestimating",
    "overestimate", "overestimates", "overestimated", "overestimating", "hopefully",
    "hallmark", "hallmarks", "hallway", "hallways", "backpack", "backpacks", "creekside",
    "outreach", "highlight", "highlights", "highlighted", "highlighting",
    "relationship", "relationships", "partnership", "partnerships", "fellowship", "fellowships",
    "discipleship", "leadership", "stewardship", "worship", "hardship", "hardships",
    "friendship", "friendships", "membership", "citizenship", "internship", "scholarship",
    "ownership", "championship", "sponsorship", "bedtime", "lifetime", "somethings",
    "everything", "anything", "nothing", "understand", "understanding", "understands",
    "understood", "whatever", "whenever", "wherever", "however", "whoever", "themselves",
    "ourselves", "yourself", "yourselves", "himself", "herself", "itself", "myself",
    "nevertheless", "nonetheless", "furthermore", "meanwhile", "otherwise", "therefore",
    "throughout", "without", "within", "cannot", "into", "onto", "upon", "headphone",
    "headphones", "friendsgiving", "friendsgivings", "thanksgiving", "international",
    "internationals", "transformation", "transformations", "imperceptibly", "imperceptible",
    "extraordinary", "supernatural", "unanswered", "overlook", "overlooked", "underneath",
    "downtown", "bookstore", "bookstores",
    # Apostrophe-free contraction keys (restored later by TextFormatter.CONTRACTIONS)
    "werent", "youre", "theyre", "youve", "theyve", "weve", "youll", "theyll",
    "dont", "cant", "wont", "didnt", "doesnt", "isnt", "arent", "wasnt",
    "havent", "hasnt", "hadnt", "couldnt", "shouldnt", "wouldnt",
    "thats", "whats", "hows", "wheres", "whos", "theres", "heres",
    # Modern English, streaming, software, and media compound words
    "feedback", "feedbacks", "software", "softwares",
    "livestream", "livestreams", "livestreamed", "livestreaming", "livestreamer", "livestreamers",
    "offline", "download", "downloads", "downloaded", "downloading",
    "upload", "uploads", "uploaded", "uploading",
    "setup", "login", "backup", "backups", "checkout", "hardware", "firmware",
    "password", "passwords", "username", "usernames", "frontend", "backend",
    "workflow", "workflows", "workaround", "workarounds", "outage", "outages",
    "timeline", "timelines", "roadmap", "roadmaps", "checklist", "checklists",
    "milestone", "milestones", "spreadsheet", "spreadsheets", "screenshot", "screenshots",
    "whiteboard", "whiteboards", "dashboard", "dashboards", "keyboard", "keyboards",
    "headset", "headsets", "bandwidth", "broadband", "throughput",
    "timeout", "timeouts", "callback", "callbacks", "fallback", "fallbacks",
    "rollout", "rollouts", "rollback", "rollbacks", "downgrade", "downgrades",
    "troubleshoot", "troubleshooting", "podcast", "podcasts", "podcasting",
    "webcam", "webcams", "webpage", "webpages", "webserver", "webinar", "webinars",
    "voicemail", "mailbox", "email", "emails", "emailed", "emailing",
    "smartphone", "smartphones", "laptop", "laptops", "desktop", "desktops",
    "autoplay", "fullscreen", "dropdown", "popup", "popups", "sidebar", "toolbar", "scrollbar",
    "bookmark", "bookmarks", "hyperlink", "hyperlinks", "playlist", "playlists", "playback",
    "restart", "restarts", "restarted", "restarting", "shutdown", "shutdowns",
    "startup", "startups", "standby", "network", "networks", "networking",
    "firewall", "firewalls", "server", "servers", "client", "clients",
    "browser", "browsers", "plugin", "plugins", "addon", "addons",
    "update", "updates", "updated", "updating", "upgrade", "upgrades", "upgraded", "upgrading",
    "homepage", "homepages", "newsletter", "newsletters", "signup", "signout", "signin",
    "checkup", "followup", "breakout", "breakthrough", "comeback", "drawback",
    "setback", "cutback", "flashback", "payback", "pushback", "throwback",
    "playground", "workout", "workouts", "handout", "handouts", "hangout", "hangouts",
    "layout", "layouts", "blackout", "burnout", "dropout", "lockout", "lookout", "turnout",
    # Additional modern/church words & inflections (R2.1)
    "asset", "assets", "platform", "platforms", "framework", "frameworks",
    "overview", "overviews", "outline", "outlines", "headline", "headlines",
    "guideline", "guidelines", "deadline", "deadlines", "baseline", "baselines",
    "lifeline", "sideline", "underline", "notebook", "notebooks",
    "noteworthy", "noticeable", "allowable",
    "hotspot", "hotspots", "touchscreen", "earbuds", "streamline", "waterproof",
    "airdrop", "facetime", "powerpoint", "passcode", "passcodes",
    "comebacks", "drawbacks", "setbacks", "standbys", "signups", "checkups",
    "followups", "breakouts", "breakthroughs", "cutbacks", "flashbacks",
    "paybacks", "pushbacks", "throwbacks",
    "inlet", "inmate", "inquest", "insect", "inset", "insure", "intake",
    "asphalt", "assort", "forage", "formidable", "fortnight",
    "feedlot", "feedstock", "headcount", "headfirst", "headlight", "headquarters",
    "headroom", "headway", "heartache", "heartbeat", "heartbreak", "heartfelt",
    "heartland", "heartwarming", "heavenward", "thereunder", "wasabi",
    "watchdog", "waterfall", "waterfront", "watermark", "watershed",
    "webcast", "wellbeing", "westbound", "wholesale",
}

_MODERN_CHURCH_TECH_WORDS: frozenset[str] = frozenset({
    "adoration", "benediction", "doxology", "shea",
    "chrome", "firefox", "header", "headers", "footer", "footers",
    "output", "outputs", "outlook", "outlooks", "outgoing", "indoor", "indoors",
    "outfit", "outfits", "outgrow", "outright", "outset", "outsmart",
    "workshop", "workshops", "moonlight", "spotlight", "overtime", "overseas",
    "underwrite", "headache", "headaches", "earthward", "formatter", "formatters",
    "logout", "tooltip", "tooltips", "checkbox", "checkboxes", "passphrase",
    "clipboard", "motherboard", "seashell", "actor", "actors", "incorrect",
    "inbox", "inbound", "inline", "insecure", "teamwork", "homework",
    "healthcare", "classroom", "bathroom", "eyewitness", "landlord",
    "backstage", "offshore", "deadlock", "islet", "abhorrent", "accountant",
    "actionable", "hello",
    # Common in- / on- / out- / over- / under- words for cross-platform coverage
    "inborn", "incense", "include", "income", "index", "indict", "induce",
    "indulge", "infant", "infect", "infer", "inflate", "inflict", "inform",
    "infuse", "ingest", "inhale", "inherit", "inhibit", "initial", "inject",
    "injure", "injustice", "inland", "inlay", "innate", "inner", "innocent",
    "innovate", "inquire", "inquiry", "insane", "inscribe", "insert",
    "insist", "inspect", "inspire", "install", "instance", "instant",
    "instinct", "institute", "instruct", "instrument", "insult", "intact",
    "integrate", "integrity", "intellect", "intend", "intense", "intent",
    "interact", "interest", "interfere", "interior", "internal", "interpret",
    "interrupt", "interval", "intervene", "interview", "intimate", "into",
    "intricate", "intrigue", "introduce", "intrude", "intuition", "invade",
    "invalid", "invaluable", "invariable", "invent", "inventory", "invert",
    "invest", "investigate", "invisible", "invite", "invoice", "invoke",
    "involve", "inward", "inwards",
    # Common everyday, compound, and negative in- words for cross-platform coverage
    "heater", "tornado", "alternative", "forthcoming", "deadbeat", "deadpan",
    "handbook", "textbook", "workbook", "cookbook", "fireworks", "firework",
    "scrapbook", "storybook", "yearbook", "sketchbook", "playbook",
    "butterfly", "campfire", "countdown", "doorbell", "eyeball", "eyebrow",
    "fingernail", "fireplace", "flashlight", "football", "grapefruit", "handshake",
    "honeybee", "honeymoon", "lipstick", "milkshake", "newspaper", "nightmare",
    "pineapple", "railroad", "raincoat", "raindrop", "roommate", "sandbox",
    "seafood", "sidewalk", "snowball", "softball", "someday", "starlight",
    "streetlight", "suitcase", "sunburn", "sweetheart", "tablecloth", "teardrop",
    "timetable", "toothbrush", "touchdown", "trademark", "treadmill", "typewriter",
    "wallpaper", "wavelength", "wheelchair", "wildfire", "wildlife", "windmill",
    "windshield", "wristband", "wristwatch",
    "inaccurate", "inaccurately", "inaction", "inactive", "inactivity", "inadequate",
    "inadmissible", "inadvisable", "inapplicable", "inappropriate", "inapt",
    "inattention", "inattentive", "inaudible", "incapable", "incapacity",
    "incautious", "incoherent", "incomplete", "incompetent", "inconclusive",
    "inconsistent", "inconvenient", "inconvenience", "incredible",
    "indecent", "indefinite", "indefinitely", "independent", "indifferent",
    "indirect", "indirectly", "indiscreet", "indispensable", "indistinct",
    "inedible", "ineffective", "inefficient", "ineligible", "inequality",
    "inequity", "inescapable", "inessential", "inexact", "inexcusable",
    "inexpensive", "inexperienced", "infallible", "infamous", "infinite",
    "inflexible", "informal", "infrequent", "ingratitude", "inhospitable",
    "inhuman", "inoffensive", "inopportune", "inordinate", "inorganic",
    "inpatient", "insanity", "insensitive", "inseparable", "insignificant",
    "insincere", "insincerity", "insoluble", "instability", "insufficient",
    "intangible", "intentional", "intolerable", "intolerant", "intractable",
    "involuntary", "invulnerable",
    # Everyday, modern, and back-/dead-/some- compounds missing from bible.db / 1934 Webster's
    "touchpad", "mousepad", "trackpad", "ethernet", "anytime", "parttime",
    "fulltime", "nighttime", "airplane", "airplanes", "airport", "airports",
    "seaport", "passport", "carport", "dishwasher", "dishwashers",
    "infraction", "infractions", "infringe", "infringed", "infringes", "infringing",
    "ingrain", "ingrained", "intonation", "inverse", "inobedience",
    "turnstile", "beehive", "keynote", "drugstore", "forgather", "forestall",
    "hereto", "arrowstone", "drumskin",
    "overall", "overalls", "outside", "outdoors", "outcome", "outcomes",
    "aftermath", "afternoon", "afterward", "afterwards",
    "deadeye", "deadfall", "deadhead", "deadlight", "deadwood",
    "someplace", "someway", "someways", "somehow",
    "backache", "backboard", "backdoor", "backdrop", "backfield", "backfire",
    "backhand", "backlash", "backlog", "backside", "backstroke", "backtrack",
    "backyard", "backward", "backwards",
})
_CONCAT_WHITELIST.update(_MODERN_CHURCH_TECH_WORDS)

_A_GLUED_TARGETS = frozenset({"name", "one", "two", "three", "few", "lot", "bit", "little", "great", "good", "new", "big", "small", "church", "student", "person", "child", "kid", "friend", "family", "member", "pastor", "leader", "teacher", "group", "class", "course", "place", "time", "year", "month", "week", "day", "moment", "minute", "second", "story", "question", "conversation", "relationship", "gift", "blessing", "prayer", "song", "sermon", "message"})

_CONCAT_WORD_PATTERN = re.compile(r"\b([A-Za-z]+)\b")
_BIBLE_TAG_STRIP_PATTERN = re.compile(
    r"<sup\b[^>]*>.*?</sup>|<S\b[^>]*>.*?</S>|<[^>]+>",
    re.IGNORECASE | re.DOTALL,
)

# Archaic / rare / heraldry dictionary entries that collide with genuine glued
# two-word phrases (e.g. "formy" vs "for my", "tobe" vs "to be") and must NOT
# block concatenated-word splitting.
_GLUED_DICT_COLLISIONS: frozenset[str] = frozenset({
    "formy", "forme", "tobe", "toher", "toit", "toman", "toup", "thishow",
    "forhow", "forby", "forlet", "nother", "notour", "sheat", "theat",
    "ascan", "asor", "asway", "atis", "atour", "bygo", "byon", "inbe",
    "inby", "inone", "insee", "ismy", "ither", "myall", "nohow", "noup",
    "noway", "orby", "orlet", "soam", "soget", "soso", "toat", "toby", "weam",
})

# Truly bound derivational suffixes (never standalone free words) — universal in Step 3.
_TRULY_BOUND_SUFFIXES: frozenset[str] = frozenset({
    "less", "able", "ible", "ish", "age", "wise", "let", "ward", "wards",
    "fully", "fulness", "ability", "ibility", "ality", "arity", "osity",
    "icity", "ivity", "ment", "ness", "tion", "sion", "ation", "ition",
    "ution", "ance", "ence", "ancy", "ency", "ant", "ent", "ary", "ory",
    "ery", "ous", "ious", "eous", "ive", "ative", "itive", "ize", "ise",
    "ify", "ate", "dom", "hood", "ship", "some", "ling", "fold", "most",
    "proof", "maker", "making", "ally", "kin", "keeper", "worker", "holder",
    "headed", "hearted", "writer", "ado",
})

# Truly bound classical / Latinate prefixes — universal in Step 3.
_BOUND_CLASSICAL_PREFIXES: frozenset[str] = frozenset({
    "non", "pre", "pro", "sub", "anti", "semi", "inter", "intra", "trans",
    "poly", "mono", "multi", "post", "super", "hyper", "ultra", "mega",
    "micro", "macro", "mini", "auto", "tele", "bio", "geo", "eco", "neo",
    "pseudo", "quasi", "counter", "afore", "alter", "extra", "mid",
})

# Windows (use_dict=False) Step 3 compound-tail & prepositional-prefix fallback guards.
_WIN_COMPOUND_TAILS: frozenset[str] = frozenset({
    "like", "man", "men", "woman", "women", "hip", "weed", "work", "works",
    "wood", "head", "fish", "stone", "berry", "way", "house", "bird", "board",
    "flower", "land", "tail", "back", "craft", "worm", "root", "book", "books",
    "ware", "master", "smith", "room", "skin", "leaf", "boat", "piece", "hole",
    "bush", "beat", "pan", "table", "paper", "mill", "cloth", "stick", "bell",
    "ball", "mark", "walk", "mate", "case", "box", "light", "coat", "drop",
    "band", "fly", "fruit", "chair", "burn", "side", "time", "line", "port",
    "door", "yard", "field", "fire", "hand", "lash", "log", "stroke", "track",
    "store", "hive", "note", "pad", "net",
})
_WIN_PHRASE_MODIFIERS_W1: frozenset[str] = frozenset({
    "good", "great", "hard", "holy", "wrong", "right", "true", "rich", "poor",
    "wise", "blind", "god", "look", "turn", "step", "hold", "come", "walk",
    "live", "stay", "rest", "stand", "trust", "hope", "every", "many", "much",
    "more", "most", "some", "real", "same", "other", "different", "new", "old",
    "big", "small", "long", "high", "deep", "open", "free", "pure", "clean",
    "evil", "wicked", "dark", "own", "first", "last", "next", "each", "both",
    "such", "only", "very", "just",
})
_WIN_PREP_PREFIXES: frozenset[str] = frozenset({
    "over", "under", "out", "after", "down", "above", "forth", "cross", "fore",
})
_WIN_PREP_PHRASE_W2: frozenset[str] = frozenset({
    "my", "his", "her", "our", "your", "their", "the", "this", "that",
    "these", "those", "them", "him", "us", "me", "you", "it", "all",
    "god", "lord", "jesus", "christ", "into", "from", "to", "of", "in",
    "on", "at", "by", "for", "with", "home", "here", "there", "now",
    "again", "away",
})

# Standard English doublable final consonants and non-verb stems excluded from inflection matching
_DOUBLABLE_CONSONANTS: frozenset[str] = frozenset("bdfglmnprstz")
_NON_VERB_STEMS: frozenset[str] = frozenset({
    "there", "these", "here", "were", "where", "whose", "those", "thebe", "tocome",
    "your", "hers", "ours", "theirs", "only", "very", "also", "into", "onto",
    "upon", "about", "after", "under", "over", "with", "from", "every", "some",
    "many", "such",
})
_NON_VERB_3LETTER_STEMS: frozenset[str] = frozenset({
    "for", "and", "the", "but", "not", "our", "his", "her", "who", "all",
    "any", "few", "too", "are", "was", "she", "you", "say", "may", "way",
    "day", "one", "two", "six", "ten", "now", "how", "why",
})
_FUNCTION_3LETTER_WORDS: frozenset[str] = frozenset({
    "for", "and", "the", "all", "but", "not", "our", "his", "her", "who",
    "any", "few", "are", "was", "she", "you", "can", "had", "has", "did",
    "may", "now", "one", "two", "out",
})

# Narrowed adjectival/verbal in- suffixes for use_dict=False Step 1 guard only
_IN_ADJ_SUFFIXES: Tuple[str, ...] = (
    "able", "ible", "ably", "ibly", "ability", "ibility",
    "ate", "ated", "ates", "ating", "ately",
    "ive", "ively", "ant", "ent", "antly", "ently",
    "ous", "ously", "ical", "ically", "ual", "ually",
)
_STEP3_2LETTER_W2: frozenset[str] = frozenset({"go", "to", "up", "in", "by", "do", "so", "of", "my"})

_KNOWN_WORDS: Set[str] = set()
_DICT_WORDS: Optional[Set[str]] = None


def _get_known_words() -> Set[str]:
    """Lazy-load master English word list from common vocabulary and bible.db."""
    global _KNOWN_WORDS
    if _KNOWN_WORDS:
        return _KNOWN_WORDS

    words: Set[str] = {
        "raise", "angels", "laborers", "rejoicing", "my", "him", "that", "the", "a", "i",
        "to", "of", "in", "and", "is", "for", "with", "his", "her", "our", "give", "send",
        "from", "at", "on", "by", "you", "we", "they", "me", "us", "he", "she", "it", "them",
        "good", "all", "god", "lord", "church", "father", "son", "jesus", "christ", "spirit",
        "holy", "faith", "love", "grace", "peace", "hope", "glory", "kingdom", "word", "heart",
        "life", "light", "truth", "cross", "blood", "body", "soul", "name", "way", "world",
        "house", "heaven", "earth", "day", "time", "man", "men", "woman", "women", "child",
        "children", "people", "sheep", "lamb", "shepherd", "pastor", "servant", "disciple",
        "disciples", "apostle", "apostles", "brother", "brothers", "sister", "sisters",
        "friend", "friends", "enemy", "enemies", "king", "kings", "priest", "priests",
        "prophet", "prophets", "gospel", "bible", "scripture", "scriptures", "verse",
        "verses", "chapter", "chapters", "book", "books", "prayer", "prayers", "pray",
        "praying", "worship", "worshiping", "praise", "praises", "sing", "singing",
        "song", "songs", "bread", "wine", "cup", "table", "resurrection", "eternal",
        "forever", "salvation", "saved", "save", "mercy", "covenant", "blessing",
        "blessed", "bless", "righteousness", "righteous", "sin", "sins", "sinner",
        "sinners", "forgive", "forgiveness", "repent", "repentance", "power", "honor",
        "majesty", "throne", "crown", "reign", "reigns", "come", "comes", "came",
        "coming", "go", "goes", "went", "going", "gone", "see", "sees", "saw", "seeing",
        "seen", "hear", "hears", "heard", "hearing", "know", "knows", "knew", "knowing",
        "known", "think", "thinks", "thought", "say", "says", "said", "saying", "speak",
        "speaks", "spoke", "spoken", "speaking", "tell", "tells", "told", "telling",
        "ask", "asks", "asked", "asking", "take", "takes", "took", "taken", "taking",
        "make", "makes", "made", "making", "do", "does", "did", "done", "doing",
        "get", "gets", "got", "gotten", "getting", "put", "puts", "putting", "bring",
        "brings", "brought", "bringing", "lead", "leads", "led", "leading", "find",
        "finds", "found", "finding", "seek", "seeks", "sought", "seeking", "stand",
        "stands", "stood", "standing", "walk", "walks", "walked", "walking", "run",
        "runs", "ran", "running", "follow", "follows", "followed", "following", "hold",
        "holds", "held", "holding", "keep", "keeps", "kept", "keeping", "live", "lives",
        "lived", "living", "die", "dies", "died", "dying", "rise", "rises", "rose",
        "risen", "rising", "call", "calls", "called", "calling", "answer", "answers",
        "answered", "answering", "open", "opens", "opened", "opening", "close", "closes",
        "closed", "closing", "great", "small", "high", "low", "first", "last", "new",
        "old", "true", "false", "just", "evil", "wicked", "pure", "clean", "free",
        "many", "few", "much", "little", "more", "most", "less", "least", "every",
        "each", "any", "some", "no", "none", "one", "two", "three", "four", "five",
        "six", "seven", "eight", "nine", "ten", "now", "here", "where", "when", "how",
        "why", "what", "who", "whom", "whose", "which",
        # Broadcasting / live church / sermon domain vocabulary
        "country", "feed", "pigs", "dead", "said", "there", "whole", "even", "care",
        "hired", "himself", "wild", "self", "bread", "pods", "estate", "prodigal",
        "famine", "servants", "parable", "parables", "pastor", "pastors", "balcony",
        "window", "earthquake", "courtyard", "babysitter", "dowry", "communion",
        "doxology", "benediction", "can", "have", "has", "had", "will", "would",
        "could", "should", "are", "were", "been",
        "sermon", "sermons", "fidget", "fidgets",
        "gummy", "gummies", "basically", "sunglasses",
        "toilet", "toilets", "invest", "invests", "invested", "investing", "investment", "investments",
        "investor", "investors", "underestimate", "underestimates", "underestimated", "underestimating",
        "overestimate", "overestimates", "overestimated", "overestimating", "website", "websites",
        "hopefully", "sundays", "hallmark", "hallmarks", "hallway", "hallways", "backpack", "backpacks",
        "creekside", "insecurity", "insecurities", "outreach", "highlight", "highlights", "highlighted",
        # Broadcasting & calendar vocabulary
        "broadcast", "broadcasting", "broadcasts", "broadcaster", "broadcasters",
        "sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
        "yesterday", "tomorrow", "tonight", "weekend", "weekends", "weekdays", "weekday",
        # Common -less suffix words
        "effortless", "endless", "fearless", "flawless", "helpless", "hopeless",
        "restless", "relentless", "sleepless", "speechless", "tireless", "worthless",
        "careless", "harmless", "heartless", "nameless", "painless", "powerless",
        "priceless", "sinless", "timeless", "useless", "weightless",
        # Live sermon vocabulary & inflections
        "start", "starts", "started", "starting", "spectacular", "simplistic",
        "statement", "statements", "without", "necessary", "necessarily",
        "experience", "experiences", "experienced", "experiencing", "sensory",
        "option", "options", "cancel", "canceling", "cancelling", "headphone",
        "headphones", "regardless", "january", "february", "march", "april",
        "may", "june", "july", "august", "september", "october", "november",
        "december", "announce", "announces", "announced", "announcing",
        "announcement", "announcements", "interact", "interacts", "interacting",
        "interaction", "complicate", "complicated", "relationship", "relationships",
        "proverbial", "smallness", "happen", "happens", "happened", "happening",
        "christian", "christians", "scripture", "scriptures", "transformation",
        "transformations", "imperceptibly", "imperceptible", "dramatic",
        "miraculous", "extraordinary", "ordinary", "conversation", "conversations",
        "significance", "consistently", "immediately", "resentment", "criticize",
        "criticized", "penetrates", "penetrate", "phenomenal", "illustration",
        "illustrations", "ingredients", "temperature", "expectation", "expectations",
        "followers", "productive", "measurement", "measurable", "inherently",
        "understandably", "disappointed", "accomplish", "comparing", "ministries",
        "ministry", "substantial", "magnificent", "intentional", "generosity",
        "compassion", "disconnected", "belonging", "identical", "surprising",
        "surprisingly", "challenging", "frustrations", "frustrated", "generational",
        "represented", "international", "internationals", "volunteering", "volunteer",
        "intimidating", "professional", "professionals", "opportunity", "opportunities",
        "decoration", "decorations", "appreciate", "apocalypse", "something",
        "downtown", "bookstore", "bookstores",
        # Modern English, streaming, software, and media vocabulary
        "feedback", "feedbacks", "software", "softwares",
        "livestream", "livestreams", "livestreamed", "livestreaming", "livestreamer", "livestreamers",
        "offline", "download", "downloads", "downloaded", "downloading",
        "upload", "uploads", "uploaded", "uploading",
        "setup", "login", "backup", "backups", "checkout", "hardware", "firmware",
        "password", "passwords", "username", "usernames", "frontend", "backend",
        "workflow", "workflows", "workaround", "workarounds", "outage", "outages",
        "timeline", "timelines", "roadmap", "roadmaps", "checklist", "checklists",
        "milestone", "milestones", "spreadsheet", "spreadsheets", "screenshot", "screenshots",
        "whiteboard", "whiteboards", "dashboard", "dashboards", "keyboard", "keyboards",
        "headset", "headsets", "bandwidth", "broadband", "throughput",
        "timeout", "timeouts", "callback", "callbacks", "fallback", "fallbacks",
        "rollout", "rollouts", "rollback", "rollbacks", "downgrade", "downgrades",
        "troubleshoot", "troubleshooting", "podcast", "podcasts", "podcasting",
        "webcam", "webcams", "webpage", "webpages", "webserver", "webinar", "webinars",
        "voicemail", "mailbox", "email", "emails", "emailed", "emailing",
        "smartphone", "smartphones", "laptop", "laptops", "desktop", "desktops",
        "autoplay", "fullscreen", "dropdown", "popup", "popups", "sidebar", "toolbar", "scrollbar",
        "bookmark", "bookmarks", "hyperlink", "hyperlinks", "playlist", "playlists", "playback",
        "restart", "restarts", "restarted", "restarting", "shutdown", "shutdowns",
        "startup", "startups", "standby", "network", "networks", "networking",
        "firewall", "firewalls", "server", "servers", "client", "clients",
        "browser", "browsers", "plugin", "plugins", "addon", "addons",
        "update", "updates", "updated", "updating", "upgrade", "upgrades", "upgraded", "upgrading",
        "homepage", "homepages", "newsletter", "newsletters", "signup", "signout", "signin",
        "checkup", "followup", "breakout", "breakthrough", "comeback", "drawback",
        "setback", "cutback", "flashback", "payback", "pushback", "throwback",
        "playground", "workout", "workouts", "handout", "handouts", "hangout", "hangouts",
        "layout", "layouts", "blackout", "burnout", "dropout", "lockout", "lookout", "turnout",
        # Additional modern/church words & inflections (R2.1)
        "asset", "assets", "platform", "platforms", "framework", "frameworks",
        "overview", "overviews", "outline", "outlines", "headline", "headlines",
        "guideline", "guidelines", "deadline", "deadlines", "baseline", "baselines",
        "lifeline", "sideline", "underline", "notebook", "notebooks",
        "noteworthy", "noticeable", "allowable",
        "hotspot", "hotspots", "touchscreen", "earbuds", "streamline", "waterproof",
        "airdrop", "facetime", "powerpoint", "passcode", "passcodes",
        "comebacks", "drawbacks", "setbacks", "standbys", "signups", "checkups",
        "followups", "breakouts", "breakthroughs", "cutbacks", "flashbacks",
        "paybacks", "pushbacks", "throwbacks",
        "inlet", "inmate", "inquest", "insect", "inset", "insure", "intake",
        "asphalt", "assort", "forage", "formidable", "fortnight",
        "feedlot", "feedstock", "headcount", "headfirst", "headlight", "headquarters",
        "headroom", "headway", "heartache", "heartbeat", "heartbreak", "heartfelt",
        "heartland", "heartwarming", "heavenward", "thereunder", "wasabi",
        "watchdog", "waterfall", "waterfront", "watermark", "watershed",
        "webcast", "wellbeing", "westbound", "wholesale",
    }
    words.update(_VALID_2LETTER_WORDS)
    words.update(_MODERN_CHURCH_TECH_WORDS)
    words.update(_domain_single_alpha_words())

    db_path = Path(__file__).parent / "data" / "bible.db"
    if db_path.exists():
        try:
            import sqlite3
            conn = sqlite3.connect(str(db_path))
            cur = conn.cursor()
            cur.execute("SELECT text FROM verses")
            lower_tokens: Set[str] = set()
            upper_counts: Counter[str] = Counter()
            for row in cur:
                clean_verse = _BIBLE_TAG_STRIP_PATTERN.sub(" ", row[0])
                for tok in re.findall(r"[a-zA-Z]+(?:['’\-][a-zA-Z]+)*", clean_verse):
                    if "'" not in tok and "’" not in tok and "-" not in tok and len(tok) >= 3:
                        low_tok = tok.lower()
                        if tok[0].islower():
                            lower_tokens.add(low_tok)
                        else:
                            upper_counts[low_tok] += 1
            words.update(lower_tokens)
            # Only include capitalized-only biblical proper nouns if they are >= 5 chars
            # and frequent (>= 5 occurrences), avoiding short obscure OT names (e.g. Ater, Ner, Abi).
            for up_tok, count in upper_counts.items():
                if up_tok not in lower_tokens and len(up_tok) >= 5 and count >= 5:
                    words.add(up_tok)
            conn.close()
        except Exception:
            pass

    _KNOWN_WORDS = words
    return _KNOWN_WORDS


def _get_dict_words() -> Set[str]:
    """Lazy-load system English dictionary words (if present) for false-split prevention only."""
    global _DICT_WORDS
    if _DICT_WORDS is not None:
        return _DICT_WORDS

    loaded: Set[str] = set()
    for dict_path in (Path("/usr/share/dict/words"), Path("/usr/dict/words")):
        if dict_path.is_file():
            try:
                with open(dict_path, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        w = line.strip()
                        if w.isalpha() and w.islower() and len(w) >= 4 and w not in _GLUED_DICT_COLLISIONS:
                            loaded.add(w)
                break
            except Exception:
                pass
    _DICT_WORDS = loaded
    return _DICT_WORDS


def _is_step1_glued(low: str) -> bool:
    """Return True if low cleanly splits via Step 1 (_CONCAT_PREFIXES + known)."""
    known = _get_known_words()
    for p in _CONCAT_PREFIXES:
        if low.startswith(p):
            rem = low[len(p):]
            if not rem:
                continue
            if len(rem) == 1 and rem not in ("a", "i"):
                continue
            if len(rem) == 2 and rem not in _VALID_2LETTER_WORDS:
                continue
            if rem in known or rem in ("a", "i"):
                return True
    return False


def _has_regular_inflection(
    low: str,
    lexicon: Set[str],
    include_derivational: bool = False,
    *,
    allow_4char_ed: bool = True,
    allow_4char_ing_s1: bool = True,
) -> bool:
    """Return True if low (or a standard regular inflection of a stem in lexicon) is valid."""
    if not lexicon or low in _GLUED_DICT_COLLISIONS:
        return False
    if low in lexicon:
        return True
    if len(low) >= 5 and low.endswith("s") and not low.endswith("ss") and len(low[:-1]) >= 4 and low[:-1] in lexicon:
        return True
    if len(low) >= 6 and low.endswith("es"):
        stem = low[:-2]
        if (
            len(stem) >= 4
            and not stem.endswith("e")
            and stem not in _NON_VERB_STEMS
            and stem.endswith(("s", "x", "z", "ch", "sh", "o"))
            and stem in lexicon
        ):
            return True
    if len(low) >= 6 and low.endswith("ies"):
        stem = low[:-3]
        if len(stem) >= 3 and stem[-1] not in "aeiou" and (stem + "y") in lexicon:
            return True
    if len(low) >= 6 and low.endswith("ed"):
        stem = low[:-2]
        if (
            (len(stem) >= 5 or (len(stem) == 4 and (allow_4char_ed or not _is_step1_glued(low))))
            and not stem.endswith("e")
            and stem not in _NON_VERB_STEMS
            and (stem[-1] != "y" or stem[-2] in "aeiou")
            and stem in lexicon
        ):
            return True
        e_stem = low[:-1]
        if len(e_stem) >= 5 and e_stem not in _NON_VERB_STEMS and e_stem in lexicon:
            return True
        if low[-3] == low[-4] and low[-3] in _DOUBLABLE_CONSONANTS:
            d_stem = low[:-3]
            if len(d_stem) >= 4 and d_stem not in _NON_VERB_STEMS and d_stem in lexicon:
                return True
            if include_derivational and len(d_stem) == 3 and d_stem not in _NON_VERB_3LETTER_STEMS and d_stem in lexicon:
                return True
    if len(low) >= 6 and low.endswith("ied"):
        stem = low[:-3]
        if len(stem) >= 3 and stem[-1] not in "aeiou" and (stem + "y") in lexicon:
            return True
    if len(low) >= 7 and low.endswith("ing"):
        stem = low[:-3]
        if (
            (len(stem) >= 5 or (len(stem) == 4 and (allow_4char_ing_s1 or not _is_step1_glued(low))))
            and stem not in _NON_VERB_STEMS
            and (not stem.endswith("e") or stem.endswith(("ee", "oe", "ye")))
            and stem in lexicon
        ):
            return True
        e_stem = low[:-3] + "e"
        if len(e_stem) >= 5 and e_stem not in _NON_VERB_STEMS and e_stem in lexicon:
            return True
        if low[-4] == low[-5] and low[-4] in _DOUBLABLE_CONSONANTS:
            d_stem = low[:-4]
            if len(d_stem) >= 4 and d_stem not in _NON_VERB_STEMS and d_stem in lexicon:
                return True
            if include_derivational and len(d_stem) == 3 and d_stem not in _NON_VERB_3LETTER_STEMS and d_stem in lexicon:
                return True
    if include_derivational:
        if len(low) >= 6 and low.endswith("er"):
            stem = low[:-2]
            if (
                len(stem) >= 4
                and not stem.endswith("e")
                and stem not in _NON_VERB_STEMS
                and (stem[-1] != "y" or stem[-2] in "aeiou")
                and stem in lexicon
            ):
                return True
            e_stem = low[:-1]
            if len(e_stem) >= 5 and e_stem not in _NON_VERB_STEMS and e_stem in lexicon:
                return True
            if (
                len(low) >= 7
                and low[-3] == low[-4]
                and low[-3] in _DOUBLABLE_CONSONANTS
                and low[:-3] not in _NON_VERB_STEMS
                and low[:-3] in lexicon
            ):
                return True
        if len(low) >= 6 and low.endswith("ier"):
            stem = low[:-3]
            if len(stem) >= 3 and stem[-1] not in "aeiou" and (stem + "y") in lexicon:
                return True
        if len(low) >= 7 and low.endswith("ers"):
            stem = low[:-3]
            if (
                len(stem) >= 4
                and not stem.endswith("e")
                and stem not in _NON_VERB_STEMS
                and (stem[-1] != "y" or stem[-2] in "aeiou")
                and stem in lexicon
            ):
                return True
            e_stem = low[:-2]
            if len(e_stem) >= 5 and e_stem not in _NON_VERB_STEMS and e_stem in lexicon:
                return True
            if (
                len(low) >= 8
                and low[-4] == low[-5]
                and low[-4] in _DOUBLABLE_CONSONANTS
                and low[:-4] not in _NON_VERB_STEMS
                and low[:-4] in lexicon
            ):
                return True
        if len(low) >= 7 and low.endswith("iers"):
            stem = low[:-4]
            if len(stem) >= 3 and stem[-1] not in "aeiou" and (stem + "y") in lexicon:
                return True
        if len(low) >= 6 and low.endswith("ly"):
            stem = low[:-2]
            if len(stem) >= 4 and stem not in _NON_VERB_STEMS and stem in lexicon:
                return True
        if len(low) >= 7 and low.endswith("est"):
            stem = low[:-3]
            if (
                len(stem) >= 4
                and not stem.endswith("e")
                and stem not in _NON_VERB_STEMS
                and (stem[-1] != "y" or stem[-2] in "aeiou")
                and stem in lexicon
            ):
                return True
            e_stem = low[:-2]
            if len(e_stem) >= 5 and e_stem not in _NON_VERB_STEMS and e_stem in lexicon:
                return True
        if len(low) >= 7 and low.endswith("iest"):
            stem = low[:-4]
            if len(stem) >= 3 and stem[-1] not in "aeiou" and (stem + "y") in lexicon:
                return True
        if len(low) >= 8 and low.endswith(("ness", "less", "ment")):
            stem = low[:-4]
            if len(stem) >= 4 and stem not in _NON_VERB_STEMS and stem in lexicon:
                return True
        if len(low) >= 7 and low.endswith("ful"):
            stem = low[:-3]
            if len(stem) >= 4 and stem not in _NON_VERB_STEMS and stem in lexicon:
                return True
    return False


def _is_dict_word(low: str) -> bool:
    """Return True if low (or a standard regular inflection of a stem >= 4) is a known English word."""
    return _has_regular_inflection(
        low,
        _get_dict_words(),
        include_derivational=False,
        allow_4char_ed=False,
        allow_4char_ing_s1=False,
    )


def _format_split(w: str, idx: int) -> str:
    """Format a 2-part word split preserving original casing according to grammar rules."""
    low = w.lower()
    part1 = low[:idx]
    part2 = low[idx:]
    if w.isupper():
        return f"{part1.upper()} {part2.upper()}"
    elif w[0].isupper():
        return f"{part1.capitalize()} {part2}"
    else:
        return f"{part1} {part2}"


def _format_split3(w: str, idx1: int, idx2: int) -> str:
    """Format a 3-part word split preserving original casing according to grammar rules."""
    low = w.lower()
    p1 = low[:idx1]
    p2 = low[idx1:idx2]
    p3 = low[idx2:]
    if w.isupper():
        return f"{p1.upper()} {p2.upper()} {p3.upper()}"
    elif w[0].isupper():
        return f"{p1.capitalize()} {p2} {p3}"
    else:
        return f"{p1} {p2} {p3}"


def _split_concat_token(m: re.Match) -> str:
    w = m.group(1)
    # Protect post-apostrophe surname stems (e.g. D'Orsay, M'Carthy, O'Malley, De'Souza, d'Artagnan)
    start = m.start(1)
    if start >= 2 and m.string[start - 1] in ("'", "’"):
        idx = start - 2
        while idx >= 0 and m.string[idx].isalpha():
            idx -= 1
        apo_prefix = m.string[idx + 1 : start - 1]
        if apo_prefix.lower() in _APOSTROPHE_SURNAME_PREFIXES:
            return w

    low = w.lower()
    if low in _CONCAT_WHITELIST or len(low) < 3:
        return w
    known = _get_known_words()
    dict_words = _get_dict_words()
    has_dict = bool(dict_words)

    # Identical repeated-word check (stutter / glued identical word)
    if len(low) >= 6 and len(low) % 2 == 0:
        half = len(low) // 2
        if low[:half] == low[half:] and low[:half] in known and low not in _REPEATED_WORD_WHITELIST:
            if w[:half].istitle() and w[half:].istitle():
                return f"{w[:half]} {w[half:]}"
            return _format_split(w, half)

    if _has_regular_inflection(low, known, include_derivational=True) or _is_dict_word(low):
        return w

    # Glued indefinite article "a" split (e.g. "aname" -> "a name", "aone" -> "a one")
    if low not in _CONCAT_WHITELIST and low not in known and low.startswith("a") and low[1:] in _A_GLUED_TARGETS:
        return _format_split(w, 1)

    # 1. Prefix-based split
    for p in _CONCAT_PREFIXES:
        if low.startswith(p):
            rem = low[len(p):]
            if not rem:
                continue
            if len(rem) == 1 and rem not in ("a", "i"):
                continue
            if len(rem) == 2 and rem not in _VALID_2LETTER_WORDS:
                continue
            if not has_dict and p == "in" and len(rem) >= 6 and rem.endswith(_IN_ADJ_SUFFIXES):
                continue
            if rem in known or rem in ("a", "i"):
                return _format_split(w, len(p))

    # 2. Suffix-based split (adverbial / locative trailing words)
    for s in _CONCAT_SUFFIXES:
        if low.endswith(s):
            pref = low[:-len(s)]
            if len(pref) >= 3 and pref in known and low not in _CONCAT_WHITELIST:
                return _format_split(w, len(pref))

    # 3. General 2-word and 3-word compound fallback for unknown tokens
    if low not in known:
        for i in range(3, len(low) - 1):
            w1, w2 = low[:i], low[i:]
            is_out_of = (w1 == "out" and w2 == "of")
            if len(w1) < 4 and len(w2) < 4 and not is_out_of:
                continue
            if len(w2) == 2 and (w2 not in _STEP3_2LETTER_W2 or (len(w1) < 4 and not is_out_of)):
                continue
            if w1 in _BOUND_CLASSICAL_PREFIXES or w2 in _TRULY_BOUND_SUFFIXES:
                continue
            if not has_dict:
                if w1 in _WIN_PREP_PREFIXES and w2 not in _WIN_PREP_PHRASE_W2:
                    continue
                if w2 in _WIN_COMPOUND_TAILS and w1 not in _WIN_PHRASE_MODIFIERS_W1:
                    continue
            if w1 in known and w2 in known:
                return _format_split(w, i)
        # 3-word chain fallback (e.g. withoutnecessarilyexperiencing -> without necessarily experiencing)
        if len(low) >= 10:
            for i in range(3, len(low) - 5):
                w1, rem = low[:i], low[i:]
                if w1 not in known or w1 in _BOUND_CLASSICAL_PREFIXES or rem in _CONCAT_WHITELIST:
                    continue
                if _has_regular_inflection(rem, known, include_derivational=True) or (not has_dict and w1 in _WIN_PREP_PREFIXES):
                    continue
                for j in range(3, len(rem) - 2):
                    w2a, w2b = rem[:j], rem[j:]
                    if w2a in _BOUND_CLASSICAL_PREFIXES or w2b in _TRULY_BOUND_SUFFIXES:
                        continue
                    if not has_dict and (w2a in _WIN_PREP_PREFIXES or w2b in _WIN_COMPOUND_TAILS):
                        continue
                    if not (
                        sum(1 for seg in (w1, w2a, w2b) if len(seg) >= 4) >= 2
                        or (w1 in _FUNCTION_3LETTER_WORDS and w2a in _FUNCTION_3LETTER_WORDS and len(w2b) >= 4)
                    ):
                        continue
                    if w2a in known and w2b in known and (w2a + w2b) not in _CONCAT_WHITELIST:
                        return _format_split3(w, i, i + j)

    return w

# Precompiled punctuation spacing normalization patterns
_KNOWN_TLDS_STR = r"(?:com|org|net|edu|gov|io|co|tv|app|dev|church|ai|info|xyz|us|uk|ca)"
_PUNCT_LEADING_SPACE_PATTERN = re.compile(r"\s+([,.:;?!])")
_PUNCT_FOLLOWING_LETTER_PATTERN = re.compile(r"([,;?!])([a-zA-Z])")
_COLON_FOLLOWING_LETTER_PATTERN = re.compile(r"(:)([a-zA-Z])")
_PERIOD_CAP_PATTERN = re.compile(r"([a-zA-Z0-9]+)(\.)([A-Z])")
_PERIOD_LOWER_PATTERN = re.compile(r"\b([a-zA-Z]+)\.([a-z]+)\b")
_PERIOD_ORDINAL_PATTERN = re.compile(r"([a-zA-Z]{2,})(\.)(\d+(?:st|nd|rd|th)\b)", re.IGNORECASE)
_KNOWN_TLD_PATTERN = re.compile(rf"^{_KNOWN_TLDS_STR}\b", re.IGNORECASE)
_PUNCT_DOUBLE_QUOTE_PAREN_PATTERN = re.compile(r"((?<=\S)[.?!,;:]?[\"”\)\]\}])([a-zA-Z])")
_PUNCT_SINGLE_QUOTE_PATTERN = re.compile(r"([.?!,;:][\'’])([a-zA-Z])")
_PUNCT_QUOTE_PAREN_PATTERN = _PUNCT_DOUBLE_QUOTE_PAREN_PATTERN
_MULTI_SPACE_PATTERN = re.compile(r"[ \t]+")

# Precompiled ASR glitch patterns
_NINETY_NINE_GLITCH_PATTERN = re.compile(r"\b90:09\b")

# Precompiled spoken numbers normalization patterns & tables
_ORDINAL_SUFFIXES = {1: "st", 2: "nd", 3: "rd"}


def _ordinal_suffix(n: int) -> str:
    if 11 <= (n % 100) <= 13:
        return "th"
    return _ORDINAL_SUFFIXES.get(n % 10, "th")


_ORDINAL_WORDS = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
    "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10,
    "eleventh": 11, "twelfth": 12, "thirteenth": 13, "fourteenth": 14,
    "fifteenth": 15, "sixteenth": 16, "seventeenth": 17, "eighteenth": 18,
    "nineteenth": 19, "twentieth": 20, "twenty-first": 21, "twenty-second": 22,
    "twenty-third": 23, "twenty-fourth": 24, "twenty-fifth": 25,
    "twenty-sixth": 26, "twenty-seventh": 27, "twenty-eighth": 28,
    "twenty-ninth": 29, "thirtieth": 30, "thirty-first": 31,
}

_ORDINAL_UNITS = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
    "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9,
}

_TENS_PAT = "|".join(ChurchLexiconFormatter.TENS.keys())
_UNITS_PAT = "|".join(ChurchLexiconFormatter.UNITS.keys())
_ORD_UNITS_PAT = "|".join(_ORDINAL_UNITS.keys())
_MINUTE_WORDS = "|".join(list(ChurchLexiconFormatter.TENS.keys()) + list(ChurchLexiconFormatter.UNITS.keys()))
_HOUR_WORDS = {**ChurchLexiconFormatter.UNITS, **ChurchLexiconFormatter.TENS}

_COMPOUND_ORDINAL_PATTERN = re.compile(
    rf"\b({_TENS_PAT})[- ]+({_ORD_UNITS_PAT})\b(?!\s*:)",
    re.IGNORECASE,
)

_STANDALONE_ORDINAL_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in sorted(_ORDINAL_WORDS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)

_SPOKEN_TIME_PATTERN = re.compile(
    rf"\b({_UNITS_PAT})[- ]+({_MINUTE_WORDS}|o'clock)\b(?=\s+(?:in the (?:morning|afternoon|evening)|am|pm|a\.m|p\.m)\b)",
    re.IGNORECASE,
)


def _replace_compound_ordinal(m):
    tens_word = m.group(1).lower()
    ord_word = m.group(2).lower()
    n = ChurchLexiconFormatter.TENS.get(tens_word, 0) + _ORDINAL_UNITS.get(ord_word, 0)
    if n <= 0:
        return m.group(0)
    return f"{n}{_ordinal_suffix(n)}"


def _replace_ordinal_word(m):
    word = m.group(0).lower().replace("-", "")
    n = _ORDINAL_WORDS.get(word) or _ORDINAL_WORDS.get(m.group(0).lower())
    if n is None:
        return m.group(0)
    return f"{n}{_ordinal_suffix(n)}"


def _replace_time(m):
    hour_word = m.group(1).lower()
    minute_word = m.group(2).lower() if m.group(2) else None
    hour = _HOUR_WORDS.get(hour_word, 0)
    if minute_word and minute_word != "o'clock":
        minute = _HOUR_WORDS.get(minute_word, 0)
    else:
        minute = 0
    if hour == 0 or hour > 12 or minute >= 60:
        return m.group(0)
    return f"{hour}:{minute:02d}"


def _replace_period_cap(m):
    prefix = m.group(1)
    dot = m.group(2)
    next_char = m.group(3)
    if len(prefix) == 1 and prefix.isupper():
        return m.group(0)
    return f"{prefix}{dot} {next_char}"


def _replace_period_lower(m):
    prefix = m.group(1)
    next_word = m.group(2)
    if _KNOWN_TLD_PATTERN.match(next_word):
        return m.group(0)
    if prefix.lower() in ("e", "i") and next_word.lower() in ("g", "e"):
        return m.group(0)
    if len(prefix) == 1 and prefix.isupper():
        return m.group(0)
    return f"{prefix}. {next_word}"


class TextFormatter:
    """Restores capitalization, contractions, proper nouns, acronyms, and sentence-ending punctuation."""


    # Words to always capitalize (Proper nouns, days, months, acronyms, tech brands)
    PROPER_NOUNS: Dict[str, str] = {
        # Days
        "monday": "Monday",
        "tuesday": "Tuesday",
        "wednesday": "Wednesday",
        "thursday": "Thursday",
        "friday": "Friday",
        "saturday": "Saturday",
        "sunday": "Sunday",
        # Months ("may" and "march" are omitted: they are far more often the
        # modal verb / the verb "to march" in live speech than the month)
        "january": "January",
        "february": "February",
        "april": "April",
        "june": "June",
        "july": "July",
        "august": "August",
        "september": "September",
        "october": "October",
        "november": "November",
        "december": "December",
        # Tech & Platforms
        "obs": "OBS",
        "youtube": "YouTube",
        "twitch": "Twitch",
        "discord": "Discord",
        "google": "Google",
        "apple": "Apple",
        "microsoft": "Microsoft",
        "mac": "Mac",
        "macbook": "MacBook",
        "macos": "macOS",
        "windows": "Windows",
        "linux": "Linux",
        "ios": "iOS",
        "android": "Android",
        "chatgpt": "ChatGPT",
        "gemini": "Gemini",
        "openai": "OpenAI",
        "whisper": "Whisper",
        "vosk": "Vosk",
        "moonshine": "Moonshine",
        "kaldi": "Kaldi",
        "opendyslexic": "OpenDyslexic",
        "silero": "Silero",
        "intel": "Intel",
        "nvidia": "NVIDIA",
        "amd": "AMD",
        "rtx": "RTX",
        "gtx": "GTX",
        "cpu": "CPU",
        "gpu": "GPU",
        "ram": "RAM",
        "ssd": "SSD",
        "usb": "USB",
        "hdmi": "HDMI",
        "bluetooth": "Bluetooth",
        "wifi": "Wi-Fi",
        "api": "API",
        "apis": "APIs",
        "sdk": "SDK",
        "html": "HTML",
        "css": "CSS",
        "javascript": "JavaScript",
        "python": "Python",
        "github": "GitHub",
        "reddit": "Reddit",
        "twitter": "Twitter",
        "tiktok": "TikTok",
        "instagram": "Instagram",
        "facebook": "Facebook",
        "stt": "STT",
        "vad": "VAD",
        "fps": "FPS",
        "db": "dB",
        "url": "URL",
        "http": "HTTP",
        "https": "HTTPS",
        "ws": "WS",
        "wss": "WSS",
        # Nationalities / Places / Common Names
        "america": "America",
        "american": "American",
        "usa": "USA",
        "uk": "UK",
        "canada": "Canada",
        "canadian": "Canadian",
        "english": "English",
        "spanish": "Spanish",
        "french": "French",
        "german": "German",
        "japanese": "Japanese",
        "chinese": "Chinese",
        "god": "God",
        "jesus": "Jesus",
        "christ": "Christ",
        "lord": "Lord",
    }

    # Standard spoken contractions dictionary
    CONTRACTIONS: Dict[str, str] = {
        "i": "I",
        "i'm": "I'm",
        "im": "I'm",
        "i'll": "I'll",
        "i'd": "I'd",
        "i've": "I've",
        "ive": "I've",
        "dont": "don't",
        "don't": "don't",
        "cant": "can't",
        "can't": "can't",
        "wont": "won't",
        "won't": "won't",
        "didnt": "didn't",
        "didn't": "didn't",
        "doesnt": "doesn't",
        "doesn't": "doesn't",
        "isnt": "isn't",
        "isn't": "isn't",
        "arent": "aren't",
        "aren't": "aren't",
        "wasnt": "wasn't",
        "wasn't": "wasn't",
        "werent": "weren't",
        "weren't": "weren't",
        "havent": "haven't",
        "haven't": "haven't",
        "hasnt": "hasn't",
        "hasn't": "hasn't",
        "hadnt": "hadn't",
        "hadn't": "hadn't",
        "couldnt": "couldn't",
        "couldn't": "couldn't",
        "shouldnt": "shouldn't",
        "shouldn't": "shouldn't",
        "wouldnt": "wouldn't",
        "wouldn't": "wouldn't",
        "thats": "that's",
        "that's": "that's",
        "whats": "what's",
        "what's": "what's",
        "hows": "how's",
        "how's": "how's",
        "wheres": "where's",
        "where's": "where's",
        "whos": "who's",
        "who's": "who's",
        "theres": "there's",
        "there's": "there's",
        "heres": "here's",
        "here's": "here's",
        # no "lets" -> "let's": "she lets him go" is valid English
        "let's": "let's",
        "youre": "you're",
        "you're": "you're",
        "theyre": "they're",
        "youve": "you've",
        "you've": "you've",
        "theyve": "they've",
        "they've": "they've",
        "weve": "we've",
        "we've": "we've",
        "youll": "you'll",
        "you'll": "you'll",
        "theyll": "they'll",
        "they'll": "they'll",
        "it's": "it's",
    }

    # Question starters. Wh-words alone are a strong signal; auxiliary verbs
    # only signal a question when followed by a subject pronoun (subject-aux
    # inversion: "will you pray"), otherwise they are usually imperatives or
    # statements ("do not be afraid", "have faith in God").
    QUESTION_STARTERS = re.compile(
        r"^(?:(?:what|why|how|when|where|who|whom|whose|which)\b"
        r"|(?:is|are|am|was|were|do|does|did|can|could|would|should|will|shall|"
        r"has|have|had|won't|aren't|isn't|wasn't|weren't|don't|doesn't|didn't|"
        r"can't|couldn't|wouldn't|shouldn't|hasn't|haven't|hadn't)"
        r"\s+(?:i|you|we|they|he|she|it|there|this|that|anyone|anybody|someone|somebody)\b)",
        re.IGNORECASE,
    )

    # Question ending tags. Deliberately narrow: filler endings like
    # "you know" / "right" are common in declarative sermon speech.
    QUESTION_ENDINGS = re.compile(
        r"\b(isn't it|aren't they|don't you think|huh)\s*$",
        re.IGNORECASE,
    )

    # Exclamation starters
    EXCLAMATION_STARTERS = re.compile(
        r"^(wow|omg|oh my god|holy cow|no way|awesome|incredible|congratulations|yay|hooray|look out|watch out|stop|help|hurray|bravo)\b",
        re.IGNORECASE,
    )

    def __init__(
        self,
        auto_capitalization: bool = True,
        auto_punctuation: bool = True,
        church_mode: bool = True,
        church_name: str = "Waypoint Church",
    ):
        self.auto_capitalization = auto_capitalization
        self.auto_punctuation = auto_punctuation
        self.church_mode = church_mode
        self.church_name = church_name
        self.church_formatter = ChurchLexiconFormatter(enabled=church_mode, church_name=church_name)

        # Compile unified master dictionary for single-pass replacement
        master_dict = {}
        if self.auto_capitalization:
            master_dict.update(self.PROPER_NOUNS)
            master_dict.update(self.CONTRACTIONS)
        if self.church_mode:
            # Ambiguous book words (job, mark, acts, ...) are excluded from the
            # blind pass; the citation regexes still capitalize them in context.
            master_dict.update({
                k: v for k, v in ChurchLexiconFormatter.BOOKS_OF_BIBLE.items()
                if k not in ChurchLexiconFormatter.AMBIGUOUS_BOOK_WORDS
            })
            master_dict.update(self.church_formatter.get_all_church_terms())

        self._lookup = {k.lower(): v for k, v in master_dict.items()}
        sorted_keys = sorted(self._lookup.keys(), key=len, reverse=True)
        if sorted_keys:
            # (?!\w) and (?<!\w) so keys ending/starting with punctuation (e.g. "jesus'", "dog. solid g") match cleanly
            self._master_pattern = re.compile(rf"(?<!\w)({'|'.join(map(re.escape, sorted_keys))})(?!\w)", re.IGNORECASE)
        else:
            self._master_pattern = None

        # Pre-warm concatenated word vocabulary so first live utterance incurs zero DB latency
        _get_known_words()
        _get_dict_words()

    @staticmethod
    def de_duplicate_phrases(text: str) -> str:
        """Collapse immediate identical sentence repetitions and stuttered phrase loops.

        Examples:
          'I help our church to continue to be apart. I help our church to continue to be apart.'
          -> 'I help our church to continue to be apart.'
          'we want to, we want to make sure'
          -> 'we want to make sure'
        """
        if not text or len(text) < 6:
            return text

        # 1. Whole-sentence repetition (e.g. "Sentence A. Sentence A.")
        sentences = [s.strip() for s in _SENTENCE_SPLIT_PATTERN.split(text) if s.strip()]
        if len(sentences) >= 2:
            deduped = [sentences[0]]
            for s in sentences[1:]:
                clean_curr = _PUNCT_STRIP_PATTERN.sub("", s).lower().strip()
                clean_prev = _PUNCT_STRIP_PATTERN.sub("", deduped[-1]).lower().strip()
                if clean_curr != clean_prev:
                    deduped.append(s)
            text = " ".join(deduped)

        # 2. Phrase-level stutters (2+ words repeated consecutively, e.g. "we want to we want to")
        for _ in range(2):
            prev = text
            text = _STUTTER_PATTERN.sub(r"\1", text)
            if text == prev:
                break

        # 3. Single-word stutters (e.g. "to to to", "a a", "I I", "and and")
        text = _SINGLE_WORD_STUTTER_PATTERN.sub(r"\1", text)

        # 4. Quote-boundary immediate word echoes (e.g. 'branches.\'" Branches. To understand' -> 'branches.\'" To understand')
        text = _QUOTE_ECHO_PATTERN.sub(r"\1\2 ", text).strip()

        return text

    @staticmethod
    def cleanup_asr_disfluencies(text: str) -> str:
        """Clean common acoustic ASR spelling artifacts, broken contractions, and syllable dropouts."""
        if not text or len(text) < 3:
            return text

        for pattern, replacement in _DISFLUENCY_REPLACEMENTS:
            text = pattern.sub(replacement, text)

        return text

    def format_text(self, text: str, is_final: bool = True) -> str:
        """Apply church terms, capitalization, and punctuation in an ultra-fast single-pass pipeline."""
        if not text:
            return ""

        text = text.strip()
        if not text:
            return ""

        # 0. De-duplicate stutters and clean common acoustic artifacts
        text = self.de_duplicate_phrases(text)
        text = self.cleanup_asr_disfluencies(text)
        text = _NINETY_NINE_GLITCH_PATTERN.sub("99", text)

        # 0b. Normalize all-caps transcription output (e.g. Sherpa-ONNX Zipformer CTC tokens)
        if text.isupper() and len(text) > 4:
            text = text.lower()

        # 1. Fast scripture reference parsing (if digits, book names, or citation markers present)
        if self.church_mode and self.church_formatter:
            if any(c.isdigit() for c in text) or getattr(self.church_formatter, "_citation_trigger_pattern", None) and self.church_formatter._citation_trigger_pattern.search(text):
                text = self.church_formatter._format_scripture_citations(text)

        # 1b. Normalize spoken ordinals/times AFTER scripture citations are resolved
        # (so verse numbers like "three sixteen" → "3:16" are protected from ordinal rewriting)
        if is_final:
            text = self._normalize_spoken_numbers(text)

        # 1c. Normalize punctuation spacing (fixes ASR concatenation artifacts like "like.Guys" -> "like. Guys")
        text = self.normalize_punctuation_spacing(text)

        # 1d. Fix camelCase missing spaces (e.g. "areOther" -> "are Other", "peopleTo" -> "people To")
        text = self.fix_camelcase_missing_spaces(text)

        # 1e. Fix concatenated common words (e.g. "toraise" -> "to raise", "theangels" -> "the angels")
        text = self.fix_concatenated_words(text)

        # 2. Single-pass unified dictionary substitution
        if self._master_pattern:
            text = self._master_pattern.sub(lambda m: self._lookup.get(m.group(0).lower(), m.group(0)), text)

        # 2b. Progressive verb "offering" casing guard (e.g. "we're Offering" -> "we're offering")
        text = re.sub(r"\b(I'm|we're|you're|they're|he's|she's|it's|who's|that's|am|is|are|was|were|be|been)\s+(?:(not|also|still|currently|now|just|always)\s+)?Offering\b", lambda m: f"{m.group(1)} {m.group(2) + ' ' if m.group(2) else ''}offering", text, flags=re.IGNORECASE)

        # 2c. Standalone finalized filler removal (only on finals, before capitalization/punctuation)
        if is_final and len(re.findall(r"\b\w+\b", text)) > 1:
            for _ in range(3):
                new_text = _FILLER_LEADING_PATTERN.sub("", text)
                new_text = _FILLER_AFTER_PUNCT_PATTERN.sub(" ", new_text)
                new_text = _FILLER_MID_COMMA_PATTERN.sub(", ", new_text)
                new_text = _FILLER_MID_BARE_PATTERN.sub("", new_text)
                if new_text == text:
                    break
                text = new_text
            text = text.strip()

        # 3. Capitalize start of sentence and standalone 'I'
        if self.auto_capitalization:
            text = self._capitalize_sentences(text)

        # 4. Final punctuation (only on finalized utterances)
        if is_final and self.auto_punctuation:
            text = self._apply_punctuation(text)

        return text

    def format_caption(self, text: str, is_final: bool = True) -> str:
        """Format caption text, repairing glitches and applying standard normalization."""
        text = _NINETY_NINE_GLITCH_PATTERN.sub("99", text)
        return self.format_text(text, is_final=is_final)

    def _normalize_spoken_numbers(self, text: str) -> str:
        """Convert spoken ordinals and times to compact numeric form.

        Examples:
          'November twenty fourth'  → 'November 24th'
          'ten thirty in the morning' → '10:30 in the morning'
          'thirty second Sunday'    → '32nd Sunday'
        Skips tokens already formatted as scripture references (contain ':').
        """
        text = _NINETY_NINE_GLITCH_PATTERN.sub("99", text)
        text = _COMPOUND_ORDINAL_PATTERN.sub(_replace_compound_ordinal, text)
        text = _STANDALONE_ORDINAL_PATTERN.sub(_replace_ordinal_word, text)
        text = _SPOKEN_TIME_PATTERN.sub(_replace_time, text)
        return text

    KNOWN_TLDS: str = _KNOWN_TLDS_STR

    @classmethod
    def fix_camelcase_missing_spaces(cls, text: str) -> str:
        """Fix missing spaces between concatenated words (e.g. 'areOther' -> 'are Other')."""
        if not text:
            return ""
        return _CAMELCASE_PATTERN.sub(lambda m: f"{m.group(1)} {m.group(2)}" if m.group(1) else f"{m.group(3)} {m.group(4)}", text)

    @classmethod
    def fix_concatenated_words(cls, text: str) -> str:
        """Detect and split concatenated common words (e.g. 'toraise' -> 'to raise')."""
        if not text:
            return ""
        text = _APOSTROPHE_GLUED_PATTERN.sub(_split_apostrophe_glued, text)
        return _CONCAT_WORD_PATTERN.sub(_split_concat_token, text)

    @classmethod
    def normalize_punctuation_spacing(cls, text: str) -> str:
        """Ensure standard whitespace after punctuation marks.

        Fixes ASR token concatenation artifacts like 'looks like.Guys' -> 'looks like. Guys',
        'faith,hope' -> 'faith, hope', and 'amen!Let' -> 'amen! Let', while strictly preserving:
          - Scripture citations and times (e.g. 'John 3:16', '10:30 AM')
          - Numeric decimals and currency (e.g. '$4.50', '3.14', '1,000')
          - Web domains and URLs (e.g. 'waypoint.church', 'google.com', 'https://github.com')
          - Common initialisms and abbreviations (e.g. 'U.S.A.', 'U.S.', 'e.g.', 'i.e.')
        """
        if not text:
            return ""

        # 1. Strip accidental whitespace before punctuation (e.g. "word ." -> "word.")
        text = _PUNCT_LEADING_SPACE_PATTERN.sub(r"\1", text)

        # 1b. Redundant trailing punctuation after quotes
        text = re.sub(r'([.?!]["\'”’\)\]\}]+)[.,;:…]+', r'\1', text)

        # 1c. Comma-period collision
        text = re.sub(r'\.,', r',', text)

        # 1d. Colliding question/exclamation with period
        text = re.sub(r'([!?]["\'”’]?)\.+', r'\1', text)

        # 2. Add space after commas, semicolons, exclamation marks, and question marks
        # when immediately followed by a letter (e.g. "said,yes" -> "said, yes", "amen!Let" -> "amen! Let")
        text = _PUNCT_FOLLOWING_LETTER_PATTERN.sub(r"\1 \2", text)

        # 3. Add space after colons when immediately followed by a letter (protecting 3:16 and https://)
        text = _COLON_FOLLOWING_LETTER_PATTERN.sub(r"\1 \2", text)

        # 4. Add space after periods when followed by a letter:
        # Case 4a: Period followed by a capital letter (e.g. "looks like.Guys" -> "looks like. Guys")
        text = _PERIOD_CAP_PATTERN.sub(_replace_period_cap, text)

        # Case 4b: Period followed by a lowercase letter, excluding known web domains and initialisms
        text = _PERIOD_LOWER_PATTERN.sub(_replace_period_lower, text)

        # Case 4c: Period glued before an ordinal (e.g. "this fall.1st" -> "this fall. 1st")
        text = _PERIOD_ORDINAL_PATTERN.sub(r"\1\2 \3", text)

        # 5. Double quotes and closing parens/brackets followed by letter
        # e.g. 'repents.”the angels' -> 'repents.” the angels', 'end."Next' -> 'end." Next'
        text = _PUNCT_DOUBLE_QUOTE_PAREN_PATTERN.sub(r"\1 \2", text)

        # 5b. Single quotes when preceded by punctuation (avoiding contractions like don’t, father’s)
        text = _PUNCT_SINGLE_QUOTE_PATTERN.sub(r"\1 \2", text)

        # 6. Normalize multiple consecutive spaces
        text = _MULTI_SPACE_PATTERN.sub(" ", text).strip()

        return text

    def _capitalize_sentences(self, text: str) -> str:
        """Capitalizes the first character of text and characters following sentence terminators."""
        if not text:
            return ""

        # Capitalize first character (stop at first alphanumeric so "1st" doesn't become "1St")
        chars = list(text)
        for i, c in enumerate(chars):
            if c.isalnum():
                if c.isalpha():
                    chars[i] = c.upper()
                break
        text = "".join(chars)

        # Normalize any ordinal suffixes like 1St, 2Nd, 3Rd, 4Th to lowercase
        text = re.sub(
            r"\b(\d+)(st|nd|rd|th)\b",
            lambda m: m.group(1) + m.group(2).lower(),
            text,
            flags=re.IGNORECASE,
        )

        # Capitalize after sentence terminators: . ? ! followed by whitespace
        def cap_match(m):
            return m.group(1) + m.group(2).upper()

        text = re.sub(r"([.?!]\s+)([a-z])", cap_match, text)

        # Ensure standalone 'i' is always capitalized
        text = re.sub(r"\b(i)\b", "I", text)

        return text

    # Dangling connectors (conjunctions, prepositions, relative pronouns)
    # When an utterance boundary occurs on these words, suppress terminal punctuation
    # to avoid slicing unfinished clauses into fractured standalone sentences.
    DANGLING_CONNECTORS: Set[str] = {
        "and", "but", "or", "nor", "so", "because", "that", "which", "who", "whom",
        "where", "when", "if", "while", "though", "although", "to", "of", "in",
        "into", "unto", "with", "for", "as", "than", "then", "since", "until",
        "unless", "whether",
    }

    def _apply_punctuation(self, text: str) -> str:
        """Restores sentence-ending punctuation based on grammatical intent."""
        if not text:
            return ""

        words = text.split()
        if not words:
            return text

        # Check for conjunction clauses in long sentences (12+ words) without existing punctuation
        if len(words) >= 12:
            # Insert natural commas before major conjunctions if no commas present
            if "," not in text:
                text = re.sub(
                    r"(\s+)(but|however|although|whereas|yet|because)(\s+)",
                    r", \2\3",
                    text,
                    count=1,
                    flags=re.IGNORECASE,
                )

        # Determine terminal punctuation (? or ! or .)
        if self.QUESTION_STARTERS.search(text) or self.QUESTION_ENDINGS.search(text):
            terminal_punct = "?"
        elif self.EXCLAMATION_STARTERS.search(text):
            terminal_punct = "!"
        else:
            terminal_punct = "."

        # Check if text ends on a dangling connector word (conjunction/preposition)
        last_word_clean = words[-1].lower().rstrip(".,?!;:…\"'”’)]}")
        prev_word_clean = words[-2].lower().rstrip(".,?!;:…\"'”’)]}") if len(words) >= 2 else ""
        is_complete_idiom = (
            (last_word_clean == "that" and prev_word_clean in ("of", "with", "about", "like", "than", "just", "all", "for", "to", "in", "on", "at", "from", "by", "into", "unto", "upon", "through", "after", "before", "beyond", "do", "did", "done", "doing"))
            or (last_word_clean == "so" and prev_word_clean in ("do", "did", "done", "doing", "does", "think", "thought", "hope", "say", "said", "believe", "suppose", "guess", "if", "or", "even", "not", "just", "ever"))
            or (last_word_clean in ("in", "out", "on", "off", "up", "down", "over", "through", "by", "around", "along", "ahead", "back", "away") and len(words) >= 4 and words[-1].endswith("."))
        )
        if last_word_clean in self.DANGLING_CONNECTORS and terminal_punct == "." and not is_complete_idiom:
            # Strip false terminal punctuation if model appended it to a dangling connector
            return text.rstrip(".,?!;:…")

        # If terminal punctuation already exists inside closing quotation marks or parens/brackets
        if re.search(r'[.?!]["\'”’\)\]\}]+$', text):
            return text

        # If text ends with closing quotation marks or parens/brackets without terminal punctuation inside
        closing_quote_match = re.search(r'(["\'”’\)\]\}]+)$', text)
        if closing_quote_match:
            quotes = closing_quote_match.group(1)
            prefix = text[:-len(quotes)].rstrip(".,?!;:… \t")
            return f"{prefix}{terminal_punct}{quotes}"

        # Standard terminal punctuation
        if terminal_punct in ("?", "!"):
            return text.rstrip(".,?!;:…") + terminal_punct
        elif text[-1] in ".?!,:;…":
            return text
        else:
            return text + "."


def _domain_single_alpha_words() -> Set[str]:
    """Return single-word alpha lowercase keys from Proper Nouns & Church Lexicon."""
    keys: Set[str] = set()
    mappings = [
        TextFormatter.PROPER_NOUNS,
        ChurchLexiconFormatter.CHURCH_TERMS,
        ChurchLexiconFormatter.BOOKS_OF_BIBLE,
    ]
    try:
        from .profiles import WAYPOINT_PROFILE_DATA
        terms = WAYPOINT_PROFILE_DATA.get("terms")
        if isinstance(terms, dict):
            mappings.append(terms)
    except Exception:
        pass
    for mapping in mappings:
        for k in mapping:
            if isinstance(k, str) and len(k) >= 3 and k.isalpha():
                keys.add(k.lower())
    return keys


_CONCAT_WHITELIST.update(_domain_single_alpha_words())


def is_hallucinated_or_leaked_text(text: str) -> bool:
    """Detect raw prompt leaks, bracketed token arrays, or LLM degenerative repetition loops.

    Prevents raw Python/JSON list representations (e.g., "['1 Corinthians', 'Gospel']"),
    checkbox/markdown bullet artifacts ("□'Jesus'"), comma-separated quotes,
    or stutter loops ("'G', 'G', 'G', 'G'") from leaking into live display overlays.
    """
    if not text:
        return False
    s = text.strip()
    # 1. Box / checkbox / unprintable bullet prefix with quotes or brackets: e.g. □'...' or \u25a1'...' or [ ] '...'
    if _LEAK_BULLET_PREFIX_PATTERN.match(s):
        return True
    # 2. Raw Python / JSON list syntax: e.g. ["a", "b"] or ['a', 'b'].
    # Plain sound tags ("[Applause]", "[Music]") are legitimate SDH-style
    # captions, so brackets alone don't qualify — list leaks carry commas
    # and/or quote characters.
    if s.startswith("[") and "]" in s and ("," in s or "'" in s or '"' in s):
        return True
    # 3. Comma-separated quoted strings (repr list leakage): e.g. '1 Corinthians', 'Gospel'
    if _LEAK_REPR_LIST_PATTERN.search(s):
        return True
    # 4. Token repetition loop (degenerative decoding artifact: e.g. 'G', 'G', 'G' or G, G, G, G)
    if _LEAK_TOKEN_REPETITION_PATTERN.search(s):
        return True
    # 5. Markdown code fences (e.g. ```Python, ```Cpp, ```json)
    if _LEAK_CODE_FENCE_PATTERN.search(s):
        return True
    # 6. Markdown step-by-step proofs / structured CoT headers (e.g. * *Step 1:, 1. **Understand the Goal:**)
    if _LEAK_MARKDOWN_STEP_PATTERN.search(s):
        return True
    # 7. LaTeX inline/display math expressions (e.g. $n=1$, $n^2), avoiding currency like $500
    if _LEAK_LATEX_MATH_PATTERN.search(s):
        return True
    # 8. Programming language / competitive-coding tokens (e.g. ios_base::, cin.tie, def solve(), import sys)
    if _LEAK_CODE_SNIPPET_PATTERN.search(s):
        return True
    # 9. LLM chain-of-thought reasoning openers
    if _LEAK_COT_OPENER_PATTERN.search(s):
        return True
    # 10. Markdown bullet lists ("* **...", "* *Key Concept:*") or inline code backticks (`src/utils/logger.ts`)
    if _LEAK_MARKDOWN_BULLET_OR_BACKTICK_PATTERN.search(s):
        return True
    return False


fix_concatenated_words = TextFormatter.fix_concatenated_words


def format_caption(text: str, is_final: bool = True) -> str:
    """Format caption string with default TextFormatter."""
    return TextFormatter().format_caption(text, is_final=is_final)

