"""Offline Persian/English rule parser producing probabilistic signals.

The parser converts keyword, negation, temporal-resolution, edge, and vehicle
evidence into a probability distribution over disruption types. Ambiguous
messages spread mass across types (and lower confidence), and that
distribution is consumed by scenario generation.
"""

import re
import unicodedata
from typing import Protocol, runtime_checkable

from disruption_lab.models import DisruptionEvent, DisruptionType, ProbabilisticSignal

# --------------------------------------------------------------------------
# Normalization
# --------------------------------------------------------------------------

_DIGIT_TRANSLATION = {}
for _i in range(10):
    _DIGIT_TRANSLATION[0x06F0 + _i] = str(_i)  # Persian digits
    _DIGIT_TRANSLATION[0x0660 + _i] = str(_i)  # Arabic-Indic digits

_CHAR_TRANSLATION = {
    ord("\u064a"): "\u06cc",  # ي -> ی
    ord("\u0643"): "\u06a9",  # ك -> ک
    ord("\u0629"): "\u0647",  # ة -> ه
    ord("\u0623"): "\u0627",  # أ -> ا
    ord("\u0625"): "\u0627",  # إ -> ا
    ord("\u0622"): "\u0627",  # آ -> ا
    ord("\u0624"): "\u0648",  # ؤ -> و
    ord("\u0626"): "\u06cc",  # ئ -> ی
    ord("\u0649"): "\u06cc",  # ى -> ی
    ord("\u0621"): "",  # ء -> remove isolated hamza
    ord("\u0640"): "",  # tatweel
    ord("\u200c"): " ",  # ZWNJ -> space
    ord("\u200f"): "",
    ord("\u200e"): "",
}


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.translate(_DIGIT_TRANSLATION).translate(_CHAR_TRANSLATION)
    text = re.sub(r"\s+", " ", text)
    return text.lower().strip()


def _find_term_spans(text: str, phrase: str) -> list[tuple[int, int]]:
    """Return Unicode word-boundary-safe match spans for ``phrase`` in ``text``."""
    pattern = rf"(?<!\w){re.escape(phrase)}(?!\w)"
    return [m.span() for m in re.finditer(pattern, text, flags=re.UNICODE)]


def _contains_term(text: str, phrase: str) -> bool:
    return bool(_find_term_spans(text, phrase))


def _spans_overlap(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


# --------------------------------------------------------------------------
# Word numbers (common values, Persian and English)
# --------------------------------------------------------------------------

_FA_ONES = {
    "صفر": 0,
    "یک": 1,
    "دو": 2,
    "سه": 3,
    "چهار": 4,
    "پنج": 5,
    "شش": 6,
    "هفت": 7,
    "هشت": 8,
    "نه": 9,
    "ده": 10,
    "یازده": 11,
    "دوازده": 12,
    "سیزده": 13,
    "چهارده": 14,
    "پانزده": 15,
    "شانزده": 16,
    "هفده": 17,
    "هجده": 18,
    "نوزده": 19,
}
_FA_TENS = {
    "بیست": 20,
    "سی": 30,
    "چهل": 40,
    "پنجاه": 50,
    "شصت": 60,
    "هفتاد": 70,
    "هشتاد": 80,
    "نود": 90,
}
_EN_SMALL = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "a": 1,
    "an": 1,
}
_EN_TENS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}

_FA_NUMBER_WORDS = set(_FA_ONES) | set(_FA_TENS) | {"صد", "دویست", "هزار", "نیم"}
_EN_NUMBER_WORDS = set(_EN_SMALL) | set(_EN_TENS) | {"hundred", "thousand", "half"}


def _parse_fa_number(tokens: list[str], start: int) -> tuple[float, int] | None:
    """Parse a Persian number starting at tokens[start]; return (value, end)."""
    if tokens[start] == "نیم":
        return 0.5, start + 1
    total = 0.0
    current = 0.0
    seen = False
    i = start
    while i < len(tokens):
        tok = tokens[i]
        if tok in _FA_ONES:
            current += _FA_ONES[tok]
            seen = True
        elif tok in _FA_TENS:
            current += _FA_TENS[tok]
            seen = True
        elif tok == "صد":
            current = (current or 1) * 100
            seen = True
        elif tok == "دویست":
            current += 200
            seen = True
        elif tok == "هزار":
            total += (current or 1) * 1000
            current = 0.0
            seen = True
        elif tok == "و" and seen and i + 1 < len(tokens) and tokens[i + 1] in _FA_NUMBER_WORDS:
            i += 1
            continue
        else:
            break
        i += 1
    if not seen:
        return None
    return total + current, i


def _parse_en_number(tokens: list[str], start: int) -> tuple[float, int] | None:
    if tokens[start] == "half":
        end = start + 1
        if end < len(tokens) and tokens[end] in {"a", "an"}:
            end += 1
        return 0.5, end
    total = 0.0
    current = 0.0
    seen = False
    i = start
    while i < len(tokens):
        tok = tokens[i]
        if tok in _EN_SMALL:
            current += _EN_SMALL[tok]
            seen = True
        elif tok in _EN_TENS:
            current += _EN_TENS[tok]
            seen = True
        elif tok == "hundred":
            current = (current or 1) * 100
            seen = True
        elif tok == "thousand":
            total += (current or 1) * 1000
            current = 0.0
            seen = True
        elif tok == "and" and seen and i + 1 < len(tokens) and tokens[i + 1] in _EN_NUMBER_WORDS:
            i += 1
            continue
        else:
            break
        i += 1
    if not seen:
        return None
    return total + current, i


_UNIT_HOURS = {
    "دقیقه": 1 / 60,
    "ساعت": 1.0,
    "روز": 24.0,
    "minute": 1 / 60,
    "minutes": 1 / 60,
    "min": 1 / 60,
    "mins": 1 / 60,
    "hour": 1.0,
    "hours": 1.0,
    "hr": 1.0,
    "hrs": 1.0,
    "day": 24.0,
    "days": 24.0,
}


def _extract_duration_hours(text: str) -> float | None:
    tokens = re.findall(r"\w+(?:\.\w+)?", text, flags=re.UNICODE)
    for idx, tok in enumerate(tokens):
        if idx + 1 < len(tokens) and tokens[idx + 1] in _UNIT_HOURS:
            try:
                value = float(tok)
            except ValueError:
                continue
            return value * _UNIT_HOURS[tokens[idx + 1]]
    for idx, tok in enumerate(tokens):
        parsed = None
        if tok in _FA_NUMBER_WORDS:
            parsed = _parse_fa_number(tokens, idx)
        elif tok in _EN_NUMBER_WORDS:
            parsed = _parse_en_number(tokens, idx)
        if parsed is None:
            continue
        value, end = parsed
        if end < len(tokens) and tokens[end] in _UNIT_HOURS:
            return value * _UNIT_HOURS[tokens[end]]
    return None


# --------------------------------------------------------------------------
# Node, Edge, and Vehicle extraction
# --------------------------------------------------------------------------

_FA_NODE_LETTERS = {
    "الف": "A",
    "ب": "B",
    "ج": "C",
    "د": "D",
    "ه": "H",
    "هاب": "H",
    "انبار": "D",
    "دیپو": "D",
}


def _extract_edge(norm_text: str, raw_text: str) -> str | None:
    """Extract an explicit edge identifier like 'D-B', 'H-B', or 'from H to B'."""
    m = re.search(r"\b([A-Za-z]\d*)\s*[-–>→]\s*([A-Za-z]\d*)\b", raw_text)
    if m:
        src, tgt = m.group(1).upper(), m.group(2).upper()
        if src != tgt and len(src) <= 3 and len(tgt) <= 3:
            return f"{src}-{tgt}"
    m = re.search(r"\bfrom\s+([a-dh])\s+to\s+(?:store\s+)?([a-dh])\b", norm_text)
    if m:
        return f"{m.group(1).upper()}-{m.group(2).upper()}"
    m = re.search(
        r"از\s+(?:فروشگاه|انبار|هاب)?\s*(الف|ب|ج|د|ه|هاب|انبار)\s+به\s+"
        r"(?:فروشگاه|انبار|هاب)?\s*(الف|ب|ج|د|ه|هاب|انبار)(?!\w)",
        norm_text,
    )
    if m:
        src = _FA_NODE_LETTERS.get(m.group(1), m.group(1))
        tgt = _FA_NODE_LETTERS.get(m.group(2), m.group(2))
        if src != tgt:
            return f"{src}-{tgt}"
    return None


_VEHICLE_WORD_NUMBERS = {
    "اول": 1,
    "یک": 1,
    "یکم": 1,
    "دوم": 2,
    "دو": 2,
    "سوم": 3,
    "سه": 3,
    "چهارم": 4,
    "چهار": 4,
    "پنجم": 5,
    "پنج": 5,
    "first": 1,
    "one": 1,
    "second": 2,
    "two": 2,
    "third": 3,
    "three": 3,
    "fourth": 4,
    "four": 4,
    "fifth": 5,
    "five": 5,
}


def _extract_vehicle(norm_text: str, raw_text: str) -> str | None:
    """Extract an explicit vehicle ID like 'V1', 'truck 2', 'خودرو ۲', or 'خودروی اول'."""
    m = re.search(r"\b(V\d+)\b", raw_text, flags=re.IGNORECASE)
    if m:
        return m.group(1).upper()
    m = re.search(r"\b(?:vehicle|truck|van)\s+(\d+)\b", norm_text)
    if m:
        return f"V{m.group(1)}"
    m = re.search(r"(?:خودرو|خودروی|ماشین|کامیون|وانت)\s+(?:شماره\s*)?(\d+)\b", norm_text)
    if m:
        return f"V{m.group(1)}"
    m = re.search(
        r"\b(?:vehicle|truck|van)\s+(first|one|second|two|third|three|fourth|four|fifth|five)\b",
        norm_text,
    )
    if m:
        return f"V{_VEHICLE_WORD_NUMBERS[m.group(1)]}"
    m = re.search(
        r"\b(first|second|third|fourth|fifth)\s+(?:vehicle|truck|van)\b",
        norm_text,
    )
    if m:
        return f"V{_VEHICLE_WORD_NUMBERS[m.group(1)]}"
    m = re.search(
        r"(?:خودرو|خودروی|ماشین|کامیون|وانت)\s+(?:شماره\s*)?"
        r"(اول|یک|یکم|دوم|دو|سوم|سه|چهارم|چهار|پنجم|پنج)(?!\w)",
        norm_text,
    )
    if m:
        return f"V{_VEHICLE_WORD_NUMBERS[m.group(1)]}"
    return None


def _extract_node(
    norm_text: str,
    raw_text: str | None = None,
    edge_id: str | None = None,
) -> str | None:
    m = re.search(r"\bstore\s+([a-j])\b", norm_text)
    if m:
        return m.group(1).upper()
    m = re.search(r"(?:فروشگاه|انبار|مخزن)\s+(الف|ب|ج|د|ه)(?!\w)", norm_text)
    if m:
        return _FA_NODE_LETTERS[m.group(1)]
    m = re.search(r"\bnode\s+([a-j])\b", norm_text)
    if m:
        return m.group(1).upper()
    # If an edge like H-B was found, use its target node as affected_node_id.
    if edge_id and "-" in edge_id:
        return edge_id.split("-", 1)[1]
    # Bare uppercase single-letter fallback ("... near B ..."), but never
    # the English articles/pronoun "A"/"I": "A truck broke down" must not
    # be extracted as store A (that false extraction auto-approved a plan
    # in v2; regression-tested).
    source = raw_text if raw_text is not None else norm_text
    for tok in re.findall(r"[A-Za-z]+", source):
        if len(tok) == 1 and tok in "ABCDEFGHIJ" and tok not in {"A", "I"}:
            return tok
    return None


# --------------------------------------------------------------------------
# Severity
# --------------------------------------------------------------------------

_SEVERITY_WORDS: list[tuple[list[str], float]] = [
    (["بحرانی", "فاجعه", "critical", "catastrophic", "disaster"], 0.95),
    (["شدید", "بسیار شدید", "severe", "major", "serious"], 0.85),
    (["سنگین", "زیاد", "بالا", "heavy", "high", "significant"], 0.70),
    (["متوسط", "moderate", "medium"], 0.50),
    (["کم", "جزئی", "خفیف", "minor", "light", "low", "slight", "small"], 0.25),
]
_NORMALIZED_SEVERITY_WORDS = [
    ([normalize_text(w) for w in words], value) for words, value in _SEVERITY_WORDS
]


def _extract_severity(text: str) -> tuple[float, float]:
    best: float | None = None
    for words, value in _NORMALIZED_SEVERITY_WORDS:
        if any(_contains_term(text, w) for w in words):
            best = value if best is None else max(best, value)
    if best is None:
        return 0.45, 0.20
    return best, 0.08


# --------------------------------------------------------------------------
# Type evidence, expanded bilingual lexicon, negation & resolution cues
# --------------------------------------------------------------------------

_TYPE_KEYWORDS_RAW: dict[DisruptionType, list[tuple[str, float]]] = {
    DisruptionType.ROUTE_BLOCKAGE: [
        ("مسدود شده", 1.6),
        ("مسدود", 1.5),
        ("بسته شده", 1.6),
        ("بسته است", 1.5),
        ("بسته", 1.2),
        ("ترافیک سنگین", 1.5),
        ("ترافیک", 1.0),
        ("راهبندان", 1.5),
        ("انسداد", 1.5),
        ("راه بسته", 1.5),
        ("سیل", 1.6),
        ("آبگرفتگی", 1.5),
        ("ریزش", 1.4),
        ("تعمیرات جاده", 1.4),
        ("مسیر قطع", 1.5),
        ("blocked", 1.5),
        ("blockage", 1.5),
        ("road closed", 1.6),
        ("closed", 1.2),
        ("closure", 1.4),
        ("traffic", 1.0),
        ("congestion", 1.0),
        ("gridlock", 1.4),
        ("flooding", 1.6),
        ("flood", 1.5),
        ("landslide", 1.5),
        ("washed out", 1.5),
        ("impassable", 1.5),
        ("detour", 1.1),
    ],
    DisruptionType.VEHICLE_BREAKDOWN: [
        ("خراب شده", 1.5),
        ("خرابی خودرو", 1.5),
        ("خرابی ماشین", 1.5),
        ("از کار افتاده", 1.5),
        ("خراب", 1.0),
        ("پنچر شده", 1.6),
        ("پنچر", 1.6),
        ("پنچری", 1.5),
        ("موتور سوخته", 1.6),
        ("خاموش شده", 1.4),
        ("باتری خوابیده", 1.5),
        ("نیاز به یدک کش", 1.5),
        ("یدک کش", 1.3),
        ("تصادف خودرو", 1.5),
        ("breakdown", 1.5),
        ("broke down", 1.5),
        ("broken down", 1.5),
        ("vehicle failure", 1.5),
        ("truck broke", 1.5),
        ("flat tire", 1.6),
        ("puncture", 1.5),
        ("engine failure", 1.6),
        ("mechanical issue", 1.4),
        ("stalled", 1.2),
        ("overheated", 1.4),
        ("towed", 1.4),
    ],
    DisruptionType.DEMAND_SURGE: [
        ("افزایش تقاضا", 2.0),
        ("تقاضا زیاد", 1.5),
        ("تقاضای بالا رفته", 1.8),
        ("تقاضا بالا رفته", 1.8),
        ("تقاضای بالا", 1.5),
        ("تقاضا بالا", 1.5),
        ("بالا رفتن تقاضا", 1.8),
        ("هجوم مشتری", 1.5),
        ("سفارش ها زیاد", 1.5),
        ("افزایش سفارش", 1.5),
        ("پیک فروش", 1.5),
        ("فروش فوق العاده", 1.5),
        ("صف طولانی", 1.3),
        ("demand surge", 2.0),
        ("demand spike", 1.6),
        ("demand increased", 1.5),
        ("demand went up", 1.5),
        ("demand is up", 1.4),
        ("demand rose", 1.5),
        ("orders surged", 1.6),
        ("spike in orders", 1.6),
        ("peak demand", 1.5),
        ("panic buying", 1.6),
        ("unexpected demand", 1.5),
        ("surge", 1.1),
        ("surged", 1.6),
        ("تقاضا", 1.0),
        ("تقاضای", 1.0),
    ],
    DisruptionType.SUPPLIER_DELAY: [
        ("تاخیر تامین کننده", 2.0),
        ("با تاخیر", 1.2),
        ("تامین کننده تاخیر", 1.5),
        ("دیر رسیدن محموله", 1.5),
        ("محموله تامین کننده دیر", 1.5),
        ("تاخیر کارخانه", 1.6),
        ("تولید عقب افتاده", 1.5),
        ("گمرک", 1.3),
        ("عدم ارسال تامین کننده", 1.6),
        ("بار نرسیده", 1.3),
        ("supplier delay", 2.0),
        ("supplier shipment", 1.3),
        ("supplier is late", 1.5),
        ("late shipment from supplier", 1.5),
        ("vendor delay", 1.6),
        ("late vendor", 1.5),
        ("factory delay", 1.5),
        ("customs delay", 1.5),
        ("backorder", 1.4),
        ("upstream delay", 1.5),
        ("missed delivery", 1.4),
    ],
}

_TYPE_KEYWORDS: dict[DisruptionType, list[tuple[str, float]]] = {}
for _dtype, _pairs in _TYPE_KEYWORDS_RAW.items():
    _dedup: dict[str, float] = {}
    for _phrase, _weight in _pairs:
        _norm_phrase = normalize_text(_phrase)
        _dedup[_norm_phrase] = max(_dedup.get(_norm_phrase, 0.0), _weight)
    _TYPE_KEYWORDS[_dtype] = sorted(_dedup.items(), key=lambda kv: (-len(kv[0]), -kv[1]))

_NONE_PHRASES_RAW = [
    "مشکلی نیست",
    "مشکل نیست",
    "اختلالی نیست",
    "بدون اختلال",
    "همه چیز عادی",
    "وضعیت عادی",
    "مسدود نیست",
    "بسته نیست",
    "خراب نیست",
    "پنچر نیست",
    "سیل نیست",
    "تاخیری نیست",
    "افزایش تقاضا نیست",
    "باز است",
    "باز شده",
    "رفع شده",
    "رفع شد",
    "برطرف شده",
    "تعمیر شده",
    "حل شده",
    "به حالت عادی برگشت",
    "no disruption",
    "no problem",
    "operating normally",
    "all clear",
    "is fine",
    "no longer blocked",
    "not blocked",
    "is not blocked",
    "route is clear",
    "no delay",
    "not broken",
    "no breakdown",
    "no flooding",
    "reopened",
    "has reopened",
    "now open",
    "is open",
    "cleared",
    "resolved",
    "fixed",
    "repaired",
    "back to normal",
    "resumed",
    "no longer closed",
]
_NONE_PHRASES = list(dict.fromkeys(normalize_text(p) for p in _NONE_PHRASES_RAW))

_RESOLUTION_CUES_RAW = [
    "باز شده",
    "باز است",
    "دوباره باز",
    "رفع شده",
    "رفع شد",
    "برطرف شده",
    "تعمیر شده",
    "حل شده",
    "به حالت عادی",
    "reopened",
    "has reopened",
    "now open",
    "is open",
    "cleared",
    "resolved",
    "fixed",
    "repaired",
    "back to normal",
    "resumed",
    "no longer blocked",
    "no longer closed",
]
_RESOLUTION_CUES = list(dict.fromkeys(normalize_text(p) for p in _RESOLUTION_CUES_RAW))

_CONTRAST_SPLIT_RE = re.compile(r"\b(?:ولی|اما|لیکن|however|but|although|yet)\b", flags=re.UNICODE)
_CLAUSE_SPLIT_RE = re.compile(r"\s*[،,;؛]\s*|\s+و\s+|\s+and\s+", flags=re.UNICODE)

_NEGATION_PATTERNS_RAW: list[tuple[str, DisruptionType]] = [
    ("مسدود نیست", DisruptionType.ROUTE_BLOCKAGE),
    ("بسته نیست", DisruptionType.ROUTE_BLOCKAGE),
    ("ترافیک نیست", DisruptionType.ROUTE_BLOCKAGE),
    ("انسداد نیست", DisruptionType.ROUTE_BLOCKAGE),
    ("سیل نیست", DisruptionType.ROUTE_BLOCKAGE),
    ("خراب نیست", DisruptionType.VEHICLE_BREAKDOWN),
    ("پنچر نیست", DisruptionType.VEHICLE_BREAKDOWN),
    ("از کار نیفتاده", DisruptionType.VEHICLE_BREAKDOWN),
    ("تاخیری نیست", DisruptionType.SUPPLIER_DELAY),
    ("افزایش تقاضا نیست", DisruptionType.DEMAND_SURGE),
    ("not blocked", DisruptionType.ROUTE_BLOCKAGE),
    ("is not blocked", DisruptionType.ROUTE_BLOCKAGE),
    ("no longer blocked", DisruptionType.ROUTE_BLOCKAGE),
    ("no blockage", DisruptionType.ROUTE_BLOCKAGE),
    ("not closed", DisruptionType.ROUTE_BLOCKAGE),
    ("no longer closed", DisruptionType.ROUTE_BLOCKAGE),
    ("no traffic", DisruptionType.ROUTE_BLOCKAGE),
    ("no flooding", DisruptionType.ROUTE_BLOCKAGE),
    ("not broken", DisruptionType.VEHICLE_BREAKDOWN),
    ("no breakdown", DisruptionType.VEHICLE_BREAKDOWN),
    ("no supplier delay", DisruptionType.SUPPLIER_DELAY),
    ("no delay", DisruptionType.SUPPLIER_DELAY),
    ("no demand surge", DisruptionType.DEMAND_SURGE),
]
_NEGATION_PATTERNS = [(normalize_text(p), dtype) for p, dtype in _NEGATION_PATTERNS_RAW]

_DEFAULT_DURATION = {
    DisruptionType.ROUTE_BLOCKAGE: 3.0,
    DisruptionType.VEHICLE_BREAKDOWN: 4.0,
    DisruptionType.DEMAND_SURGE: 2.0,
    DisruptionType.SUPPLIER_DELAY: 8.0,
    DisruptionType.UNKNOWN: 3.0,
    DisruptionType.NONE: 0.0,
}


def _active_scoring_text(norm: str) -> tuple[str, bool]:
    """Strip resolved historical clauses before a contrast connector.

    Example: 'قبلا بسته بود ولی باز شده' -> ('باز شده', True)
    Example: 'It was blocked earlier, but has reopened now.' -> ('has reopened now.', True)
    """
    parts = _CONTRAST_SPLIT_RE.split(norm)
    if len(parts) >= 2:
        tail = " ".join(parts[1:]).strip()
        if any(_contains_term(tail, cue) for cue in _RESOLUTION_CUES):
            return tail, True
    if any(_contains_term(norm, cue) for cue in _RESOLUTION_CUES):
        return norm, True
    return norm, False


def _score_text(
    text: str,
    negated_types: set[DisruptionType],
    negated_spans: list[tuple[int, int]],
) -> dict[DisruptionType, float]:
    scores: dict[DisruptionType, float] = {t: 0.0 for t in DisruptionType}
    for dtype, keywords in _TYPE_KEYWORDS.items():
        # Negation suppresses only the negated span (handled below via
        # negated_spans), not every keyword of that type in the message.
        matched_spans: list[tuple[int, int]] = []
        for phrase, weight in keywords:
            spans = _find_term_spans(text, phrase)
            for sp in spans:
                if any(_spans_overlap(sp, prev) for prev in matched_spans):
                    continue
                if any(_spans_overlap(sp, neg) for neg in negated_spans):
                    continue
                matched_spans.append(sp)
                scores[dtype] += weight
                break
    return scores


def _split_clauses(raw_text: str) -> list[tuple[str, str]]:
    """Split a message into candidate clauses while keeping (raw, norm) aligned."""
    raw_parts = [p.strip() for p in _CLAUSE_SPLIT_RE.split(raw_text) if p.strip()]
    out: list[tuple[str, str]] = []
    for part in raw_parts:
        norm_part = normalize_text(part)
        if len(norm_part.split()) >= 2:
            out.append((part, norm_part))
    return out


def _extract_clause_events(raw_text: str) -> list[DisruptionEvent]:
    """Extract active disruption events clause-by-clause to prevent entity bleed."""
    events: list[DisruptionEvent] = []
    for raw_clause, norm_clause in _split_clauses(raw_text):
        negated_types: set[DisruptionType] = set()
        negated_spans: list[tuple[int, int]] = []
        for phrase, dtype in _NEGATION_PATTERNS:
            spans = _find_term_spans(norm_clause, phrase)
            if spans:
                negated_types.add(dtype)
                negated_spans.extend(spans)
        scores = _score_text(norm_clause, negated_types, negated_spans)
        active = {t: s for t, s in scores.items() if t in _TYPE_KEYWORDS and s > 0.0}
        if not active:
            continue
        clause_type = max(active.items(), key=lambda kv: kv[1])[0]
        edge_id = _extract_edge(norm_clause, raw_text=raw_clause)
        vehicle_id = _extract_vehicle(norm_clause, raw_text=raw_clause)
        node_id = _extract_node(norm_clause, raw_text=raw_clause, edge_id=edge_id)
        sev, _ = _extract_severity(norm_clause)
        dur = _extract_duration_hours(norm_clause)
        events.append(
            DisruptionEvent(
                disruption_type=clause_type,
                affected_node_id=node_id,
                affected_edge_id=edge_id,
                affected_vehicle_id=vehicle_id,
                severity_mean=sev,
                duration_mean_hours=dur if dur is not None else _DEFAULT_DURATION[clause_type],
                clause_text=raw_clause,
            )
        )
    return events


def _is_compound_event_list(events: list[DisruptionEvent]) -> bool:
    """Return True if two or more clauses describe distinct disruptions/targets."""
    if len(events) < 2:
        return False
    types = {e.disruption_type for e in events}
    nodes = {e.affected_node_id for e in events if e.affected_node_id is not None}
    edges = {e.affected_edge_id for e in events if e.affected_edge_id is not None}
    vehicles = {e.affected_vehicle_id for e in events if e.affected_vehicle_id is not None}
    return len(types) >= 2 or len(nodes) >= 2 or len(edges) >= 2 or len(vehicles) >= 2


@runtime_checkable
class MessageParser(Protocol):
    """Pluggable parser protocol for swapping rule-based or LLM adapters."""

    def parse(self, text: str) -> ProbabilisticSignal: ...


class RuleBasedParser:
    """Default offline bilingual rule-based implementation of MessageParser."""

    def __init__(self, source: str = "rules") -> None:
        self.source = source

    def parse(self, text: str) -> ProbabilisticSignal:
        return parse_message(text, source=self.source)


def parse_message(text: str, source: str = "rules") -> ProbabilisticSignal:
    """Parse a Persian/English disruption message into a ProbabilisticSignal."""
    raw = text
    norm = normalize_text(text)

    scoring_text, resolved_cue = _active_scoring_text(norm)

    # Detect multi-disruption compound messages before flat whole-message scoring.
    clause_events = _extract_clause_events(raw) if not resolved_cue else []
    is_compound = _is_compound_event_list(clause_events)
    primary_event = clause_events[0] if is_compound else None
    secondary_events = clause_events[1:] if is_compound else []

    negated_types: set[DisruptionType] = set()
    negated_spans: list[tuple[int, int]] = []
    for phrase, dtype in _NEGATION_PATTERNS:
        spans = _find_term_spans(scoring_text, phrase)
        if spans:
            negated_types.add(dtype)
            negated_spans.extend(spans)

    scores = _score_text(scoring_text, negated_types, negated_spans)

    # If a resolution cue appeared WITHOUT contrast (e.g. "road is reopened, no blockage")
    # and no active non-resolved disruption remains, treat as NONE.
    disruption_total = sum(scores[t] for t in _TYPE_KEYWORDS)
    if resolved_cue and scoring_text == norm:
        # Check if the only hit is a past-tense blockage/breakdown alongside a resolution cue.
        if any(
            _contains_term(norm, p)
            for p in ["قبلا", "previously", "earlier", "was blocked", "was closed"]
        ):
            scores = {t: 0.0 for t in DisruptionType}
            disruption_total = 0.0

    none_hit = (
        any(_contains_term(scoring_text, p) for p in _NONE_PHRASES)
        or bool(negated_types)
        or (resolved_cue and disruption_total == 0.0)
    )
    if none_hit and disruption_total == 0:
        scores[DisruptionType.NONE] = 3.0
    elif none_hit:
        scores[DisruptionType.NONE] = 1.0

    if primary_event is not None:
        # Keep primary event's (type, node, edge, vehicle) strictly paired to its clause.
        edge_id = primary_event.affected_edge_id
        vehicle_id = primary_event.affected_vehicle_id
        node = primary_event.affected_node_id
        severity_mean = primary_event.severity_mean
        severity_sd = 0.15
        duration = _extract_duration_hours(normalize_text(primary_event.clause_text))
        # Ensure primary clause type leads probabilities while retaining secondary mass.
        primary_scores = _score_text(normalize_text(primary_event.clause_text), set(), [])
        for dtype, sc in primary_scores.items():
            if dtype in _TYPE_KEYWORDS and sc > scores[dtype]:
                scores[dtype] = sc
        if scores[primary_event.disruption_type] < max(scores.values()):
            scores[primary_event.disruption_type] = max(scores.values()) + 0.5
    else:
        edge_id = _extract_edge(norm, raw_text=raw)
        vehicle_id = _extract_vehicle(norm, raw_text=raw)
        node = _extract_node(norm, raw_text=raw, edge_id=edge_id)
        severity_mean, severity_sd = _extract_severity(scoring_text)
        duration = _extract_duration_hours(scoring_text)

    weights: dict[DisruptionType, float] = {}
    for dtype in DisruptionType:
        if dtype is DisruptionType.UNKNOWN:
            continue
        weights[dtype] = 0.35 + 2.0 * scores[dtype]
    top_score = max(scores.values()) if scores else 0.0
    second_score = sorted(scores.values(), reverse=True)[1] if len(scores) > 1 else 0.0
    if disruption_total == 0 and not none_hit:
        weights[DisruptionType.UNKNOWN] = 3.0
    elif is_compound or (top_score - second_score <= 1.0 and disruption_total > 0):
        weights[DisruptionType.UNKNOWN] = 1.6
    else:
        weights[DisruptionType.UNKNOWN] = 0.45

    total_w = sum(weights.values())
    probs = {dtype: w / total_w for dtype, w in weights.items()}
    top_type = max(probs.items(), key=lambda kv: kv[1])[0]
    top_prob = probs[top_type]
    second_prob = sorted(probs.values(), reverse=True)[1]

    ambiguity_penalty = 0.72 if (top_prob - second_prob) < 0.12 else 1.0
    clarity = ambiguity_penalty
    if is_compound:
        clarity *= 0.65
    if node is None and top_type is not DisruptionType.NONE:
        clarity *= 0.88
    if duration is None and top_type is not DisruptionType.NONE:
        clarity *= 0.88
    confidence = min(0.97, top_prob * clarity)
    if is_compound:
        confidence = min(confidence, 0.49)
    if top_type is DisruptionType.UNKNOWN:
        confidence = min(confidence, 0.5)
    if top_type is DisruptionType.NONE:
        severity_mean = 0.0 if not none_hit else min(severity_mean, 0.1)

    if duration is None:
        duration_mean = _DEFAULT_DURATION[top_type]
        duration_sd = max(0.6, 0.45 * duration_mean) if duration_mean > 0 else 0.0
    else:
        duration_mean = duration
        duration_sd = max(0.25, 0.25 * duration_mean)

    return ProbabilisticSignal(
        type_probabilities=probs,
        affected_node_id=node,
        affected_edge_id=edge_id,
        affected_vehicle_id=vehicle_id,
        severity_mean=severity_mean,
        severity_sd=severity_sd,
        duration_mean_hours=duration_mean,
        duration_sd_hours=duration_sd,
        confidence=float(confidence),
        source=source,
        raw_text=raw,
        resolved_cue_detected=resolved_cue,
        is_compound=is_compound,
        secondary_disruptions=secondary_events,
    )
