"""Offline Persian/English rule parser producing probabilistic signals.

The parser is intentionally transparent: keyword evidence is converted into a
probability distribution over disruption types. Ambiguous messages spread mass
across types (and lower confidence), and that distribution is consumed by
scenario generation — uncertainty is not decorative.
"""

import re
import unicodedata

from disruption_lab.models import DisruptionType, ProbabilisticSignal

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
    ord("\u0621"): "",        # ء -> remove isolated hamza
    ord("\u0640"): "",        # tatweel
    ord("\u200c"): " ",       # ZWNJ -> space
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
    "صفر": 0, "یک": 1, "دو": 2, "سه": 3, "چهار": 4, "پنج": 5, "شش": 6,
    "هفت": 7, "هشت": 8, "نه": 9, "ده": 10, "یازده": 11, "دوازده": 12,
    "سیزده": 13, "چهارده": 14, "پانزده": 15, "شانزده": 16, "هفده": 17,
    "هجده": 18, "نوزده": 19,
}
_FA_TENS = {
    "بیست": 20, "سی": 30, "چهل": 40, "پنجاه": 50,
    "شصت": 60, "هفتاد": 70, "هشتاد": 80, "نود": 90,
}
_EN_SMALL = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "a": 1, "an": 1,
}
_EN_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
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
        elif tok == "و" and seen and i + 1 < len(tokens) and (
            tokens[i + 1] in _FA_NUMBER_WORDS
        ):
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
        elif tok == "and" and seen and i + 1 < len(tokens) and (
            tokens[i + 1] in _EN_NUMBER_WORDS
        ):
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
    # Digit form: "6 ساعت" / "90 minutes"
    for idx, tok in enumerate(tokens):
        if idx + 1 < len(tokens) and tokens[idx + 1] in _UNIT_HOURS:
            try:
                value = float(tok)
            except ValueError:
                continue
            return value * _UNIT_HOURS[tokens[idx + 1]]
    # Word-number form.
    for idx, tok in enumerate(tokens):
        parsed = None
        if tok in _FA_NUMBER_WORDS:
            parsed = _parse_fa_number(tokens, idx)
        elif tok in _EN_NUMBER_WORDS:
            # Avoid treating the article "a/an" as duration unless a unit follows.
            parsed = _parse_en_number(tokens, idx)
        if parsed is None:
            continue
        value, end = parsed
        if end < len(tokens) and tokens[end] in _UNIT_HOURS:
            return value * _UNIT_HOURS[tokens[end]]
    return None


# --------------------------------------------------------------------------
# Node extraction
# --------------------------------------------------------------------------

_FA_NODE_LETTERS = {"الف": "A", "ب": "B", "ج": "C", "د": "D", "ه": "H"}
_FA_SINGLE_LETTER = {"ب": "B", "ج": "C", "د": "D", "ه": "H"}


def _extract_node(norm_text: str, raw_text: str | None = None) -> str | None:
    m = re.search(r"\bstore\s+([a-dh])\b", norm_text)
    if m:
        return m.group(1).upper()
    m = re.search(r"(?:فروشگاه|انبار|مخزن)\s+(الف|ب|ج|د|ه)(?!\w)", norm_text)
    if m:
        return _FA_NODE_LETTERS[m.group(1)]
    m = re.search(r"\bnode\s+([a-dh])\b", norm_text)
    if m:
        return m.group(1).upper()
    # Bare single-letter node ids such as " B " must be checked on the original
    # (un-lowercased) text so lowercase articles like "a" are not misread.
    source = raw_text if raw_text is not None else norm_text
    for tok in re.findall(r"[A-Za-z]+", source):
        if len(tok) == 1 and tok in "ABCDH":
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
# Type evidence & negation
# --------------------------------------------------------------------------

_TYPE_KEYWORDS_RAW: dict[DisruptionType, list[tuple[str, float]]] = {
    DisruptionType.ROUTE_BLOCKAGE: [
        ("مسدود", 1.5), ("بسته است", 1.5), ("ترافیک سنگین", 1.5), ("ترافیک", 1.0),
        ("انسداد", 1.5), ("راه بسته", 1.5), ("blocked", 1.5), ("blockage", 1.5),
        ("road closed", 1.5), ("traffic", 1.0), ("congestion", 1.0),
    ],
    DisruptionType.VEHICLE_BREAKDOWN: [
        ("خراب شده", 1.5), ("خرابی خودرو", 1.5), ("خرابی ماشین", 1.5),
        ("از کار افتاده", 1.5), ("خراب", 1.0), ("breakdown", 1.5),
        ("broke down", 1.5), ("vehicle failure", 1.5), ("truck broke", 1.5),
    ],
    DisruptionType.DEMAND_SURGE: [
        ("افزایش تقاضا", 2.0), ("تقاضا زیاد", 1.5), ("هجوم مشتری", 1.5),
        ("سفارش‌ها زیاد", 1.5), ("demand surge", 2.0), ("demand spike", 1.5),
        ("demand increased", 1.5), ("orders surged", 1.5),
        ("افزایش سفارش", 1.5),
    ],
    DisruptionType.SUPPLIER_DELAY: [
        ("تاخیر تامین کننده", 2.0), ("تأخیر تامین کننده", 2.0),
        ("تامین کننده تاخیر", 1.5), ("دیر رسیدن محموله", 1.5),
        ("محموله تامین کننده دیر", 1.5), ("supplier delay", 2.0),
        ("supplier is late", 1.5), ("late shipment from supplier", 1.5),
        ("vendor delay", 1.5),
    ],
}

# Normalize and deduplicate keyword phrases while keeping longest-first order
# so overlapping sub-phrases (e.g. "ترافیک" inside "ترافیک سنگین") are not
# double-counted.
_TYPE_KEYWORDS: dict[DisruptionType, list[tuple[str, float]]] = {}
for _dtype, _pairs in _TYPE_KEYWORDS_RAW.items():
    _dedup: dict[str, float] = {}
    for _phrase, _weight in _pairs:
        _norm_phrase = normalize_text(_phrase)
        _dedup[_norm_phrase] = max(_dedup.get(_norm_phrase, 0.0), _weight)
    _TYPE_KEYWORDS[_dtype] = sorted(
        _dedup.items(), key=lambda kv: (-len(kv[0]), -kv[1])
    )

_NONE_PHRASES_RAW = [
    "مشکلی نیست", "مشکل نیست", "اختلالی نیست", "بدون اختلال", "همه چیز عادی",
    "همه‌چیز عادی", "وضعیت عادی", "مسدود نیست", "بسته نیست", "خراب نیست",
    "تاخیری نیست", "تأخیری نیست", "افزایش تقاضا نیست", "باز است",
    "no disruption", "no problem", "operating normally", "all clear",
    "is fine", "no longer blocked", "not blocked", "is not blocked",
    "route is clear", "no delay", "not broken", "no breakdown",
]
_NONE_PHRASES = list(dict.fromkeys(normalize_text(p) for p in _NONE_PHRASES_RAW))

# Explicit negated disruption patterns -> disruption type to suppress.
_NEGATION_PATTERNS_RAW: list[tuple[str, DisruptionType]] = [
    ("مسدود نیست", DisruptionType.ROUTE_BLOCKAGE),
    ("بسته نیست", DisruptionType.ROUTE_BLOCKAGE),
    ("ترافیک نیست", DisruptionType.ROUTE_BLOCKAGE),
    ("انسداد نیست", DisruptionType.ROUTE_BLOCKAGE),
    ("خراب نیست", DisruptionType.VEHICLE_BREAKDOWN),
    ("از کار نیفتاده", DisruptionType.VEHICLE_BREAKDOWN),
    ("تاخیری نیست", DisruptionType.SUPPLIER_DELAY),
    ("تأخیری نیست", DisruptionType.SUPPLIER_DELAY),
    ("افزایش تقاضا نیست", DisruptionType.DEMAND_SURGE),
    ("not blocked", DisruptionType.ROUTE_BLOCKAGE),
    ("is not blocked", DisruptionType.ROUTE_BLOCKAGE),
    ("no longer blocked", DisruptionType.ROUTE_BLOCKAGE),
    ("no blockage", DisruptionType.ROUTE_BLOCKAGE),
    ("not closed", DisruptionType.ROUTE_BLOCKAGE),
    ("no traffic", DisruptionType.ROUTE_BLOCKAGE),
    ("not broken", DisruptionType.VEHICLE_BREAKDOWN),
    ("no breakdown", DisruptionType.VEHICLE_BREAKDOWN),
    ("no supplier delay", DisruptionType.SUPPLIER_DELAY),
    ("no delay", DisruptionType.SUPPLIER_DELAY),
    ("no demand surge", DisruptionType.DEMAND_SURGE),
]
_NEGATION_PATTERNS = [
    (normalize_text(p), dtype) for p, dtype in _NEGATION_PATTERNS_RAW
]

_DEFAULT_DURATION = {
    DisruptionType.ROUTE_BLOCKAGE: 3.0,
    DisruptionType.VEHICLE_BREAKDOWN: 4.0,
    DisruptionType.DEMAND_SURGE: 2.0,
    DisruptionType.SUPPLIER_DELAY: 8.0,
    DisruptionType.UNKNOWN: 3.0,
    DisruptionType.NONE: 0.0,
}


def parse_message(text: str, source: str = "rules") -> ProbabilisticSignal:
    """Parse a Persian/English disruption message into a ProbabilisticSignal."""
    raw = text
    norm = normalize_text(text)

    negated_types: set[DisruptionType] = set()
    negated_spans: list[tuple[int, int]] = []
    for phrase, dtype in _NEGATION_PATTERNS:
        spans = _find_term_spans(norm, phrase)
        if spans:
            negated_types.add(dtype)
            negated_spans.extend(spans)

    scores: dict[DisruptionType, float] = {t: 0.0 for t in DisruptionType}
    for dtype, keywords in _TYPE_KEYWORDS.items():
        if dtype in negated_types:
            continue
        matched_spans: list[tuple[int, int]] = []
        for phrase, weight in keywords:
            spans = _find_term_spans(norm, phrase)
            for sp in spans:
                if any(_spans_overlap(sp, prev) for prev in matched_spans):
                    continue
                if any(_spans_overlap(sp, neg) for neg in negated_spans):
                    continue
                matched_spans.append(sp)
                scores[dtype] += weight
                break

    none_hit = any(_contains_term(norm, p) for p in _NONE_PHRASES) or bool(negated_types)
    disruption_total = sum(scores[t] for t in _TYPE_KEYWORDS)
    if none_hit and disruption_total == 0:
        scores[DisruptionType.NONE] = 3.0
    elif none_hit:
        scores[DisruptionType.NONE] = 1.0

    node = _extract_node(norm, raw_text=raw)
    severity_mean, severity_sd = _extract_severity(norm)
    duration = _extract_duration_hours(norm)

    # Build raw weights: evidence types dominate, unseen types keep small mass,
    # unknown keeps mass when evidence is weak or conflicting.
    weights: dict[DisruptionType, float] = {}
    for dtype in DisruptionType:
        if dtype is DisruptionType.UNKNOWN:
            continue
        weights[dtype] = 0.35 + 2.0 * scores[dtype]
    top_score = max(scores.values()) if scores else 0.0
    second_score = sorted(scores.values(), reverse=True)[1] if len(scores) > 1 else 0.0
    if disruption_total == 0 and not none_hit:
        weights[DisruptionType.UNKNOWN] = 3.0
    elif top_score - second_score <= 1.0 and disruption_total > 0:
        weights[DisruptionType.UNKNOWN] = 1.6  # genuinely ambiguous evidence
    else:
        weights[DisruptionType.UNKNOWN] = 0.45

    total_w = sum(weights.values())
    probs = {dtype: w / total_w for dtype, w in weights.items()}
    top_type = max(probs.items(), key=lambda kv: kv[1])[0]
    top_prob = probs[top_type]
    second_prob = sorted(probs.values(), reverse=True)[1]

    ambiguity_penalty = 0.72 if (top_prob - second_prob) < 0.12 else 1.0
    clarity = ambiguity_penalty
    if node is None and top_type is not DisruptionType.NONE:
        clarity *= 0.88
    if duration is None and top_type is not DisruptionType.NONE:
        clarity *= 0.88
    confidence = min(0.97, top_prob * clarity)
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
        severity_mean=severity_mean,
        severity_sd=severity_sd,
        duration_mean_hours=duration_mean,
        duration_sd_hours=duration_sd,
        confidence=float(confidence),
        source=source,
        raw_text=raw,
    )
