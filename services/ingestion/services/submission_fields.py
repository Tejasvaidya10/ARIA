"""Reads insured value, deductible and claim history from a submission's text.

NER finds dollar amounts but not what each one is for, and the risk model needs
to know a deductible from a building limit. A fact the text doesn't state, or
states in a way that could mean something else, is left out rather than guessed.
"""

import re

from services.shared.submission import (
    CLAIM_HISTORY,
    DEDUCTIBLE,
    INSURED_VALUE,
    write_claim_history,
)

# A line break inside a wrapped sentence. A capital on the next line starts a new
# label or name, which the amount above it doesn't belong to.
_WRAP = r"[ \t]*\n[ \t]*(?-i:(?=[a-z]))"
_MONEY = (
    r"\$\s?\d[\d,]*(?:\.\d+)?"
    rf"(?:(?:[ \t]?(?:million|billion|[mk])|{_WRAP}(?:million|billion))\b)?"
)
_SCALE = {"k": 1e3, "m": 1e6, "million": 1e6, "billion": 1e9}
_LINE_START = r"^[^\w\n]*"
_TO_AMOUNT = rf"\s*(?:\([^)\n]*\))?\s*[:\-]?\s*({_MONEY})"

_TOTAL_VALUE = re.compile(
    rf"\b(?:total (?:insured value|sum insured)|TIV)(?: of| is)?{_TO_AMOUNT}", re.IGNORECASE
)
_STATED_VALUE = re.compile(
    rf"(?:\b([\w']+)[ -]+)?\b(?:insured value|sum insured)(?: of| is)?{_TO_AMOUNT}", re.IGNORECASE
)
# Words before "insured value" that leave it meaning the whole property. Anything
# else, such as "fleet" or "expiring", could be a different amount.
_PLAIN = {"", "a", "an", "and", "combined", "current", "has", "its", "overall", "the", "with"}
_PROPERTY = {"building", "buildings", "contents", "property", "structure", "structures"}
_OTHER_COVER = re.compile(
    r"\b(?:liability|umbrella|cyber|auto|vehicles?|vans?|trucks?|cars?|fleet|marine|cargo|equipment|life)\b",
    re.IGNORECASE,
)
_VALUE_LINE = re.compile(
    rf"{_LINE_START}(?:commercial )?"
    r"(?:property|buildings?|contents|structures?|business personal property)"
    r"(?: (?:and|&) contents)?(?: (?:coverage|limit|value|insurance|insured value|sum insured))?"
    rf"{_TO_AMOUNT}",
    re.IGNORECASE | re.MULTILINE,
)
_VALUE_PROSE = re.compile(
    rf"\b(?:insured for\s+|replacement (?:cost|value)(?: of| is)?\s*:?\s*)({_MONEY})",
    re.IGNORECASE,
)
_DEDUCTIBLE = re.compile(
    rf"\bdeductible(?: of| is)?{_TO_AMOUNT}"
    # not "$96,000,000  Deductible: $2,500", where the label has its own amount
    rf"|({_MONEY})(?:[ \t]+|{_WRAP})deductible\b"
    r"(?!(?: of| is)?[ \t]*(?:\([^)\n]*\))?[ \t]*(?::|-?[ \t]*\$))",
    re.IGNORECASE,
)

_HISTORY_HEADING = re.compile(
    rf"{_LINE_START}(?:prior |past |previous )?"
    r"(?:(?:claims?|loss(?:es)?) (?:history|record|experience)|(?:prior|past|previous) "
    r"(?:claims|losses))\b",
    re.IGNORECASE | re.MULTILINE,
)
_NEXT_HEADING = re.compile(r"^[^\w\n]*[A-Za-z][\w /&-]*:", re.MULTILINE)
_CLAIM_ENTRY = re.compile(rf"{_LINE_START}(?=(?:19|20)\d{{2}}\b)", re.MULTILINE)
_NO_CLAIMS = re.compile(
    r"\b(?:no|zero) (?!(?:open|pending|outstanding|unresolved|other|further) )(?:\w+ )?(?:claims|losses)\b|\b(?:claims|losses):?\s+none\b",
    re.IGNORECASE,
)
_NUMBER_WORDS = {
    word: number
    for number, word in enumerate(
        ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"], start=1
    )
}
_NUMBER = rf"(\d{{1,2}}|{'|'.join(_NUMBER_WORDS)})"
_YEARS = (
    r"(?:in|over|during|within|for)\s+(?:the\s+)?(?:(?:last|past|previous|prior)\s+)?"
    rf"{_NUMBER}[\s-]+years?\b"
)
_PERIOD = re.compile(
    rf"\b(?:last|past|previous|in|over)\s+(?:the (?:last|past)\s+)?{_NUMBER}[\s-]+years?\b"
    rf"|\(\s*{_NUMBER}[\s-]+years?\s*\)",
    re.IGNORECASE,
)
_COUNT = (
    rf"(?<![\w$,.#/-]){_NUMBER}\s+(?:(?:prior|past|previous|paid|reported|property)\s+)?"
    r"(?:claims?|loss(?:es)?)\b(?!\s+(?:control|prevention|ratio|payee|runs?)\b)"
)
_CLAIM_COUNT = re.compile(_COUNT, re.IGNORECASE)
_COUNT_THEN_YEARS = re.compile(rf"{_COUNT}(?:\s+[a-z]+){{0,2}}?\s+{_YEARS}", re.IGNORECASE)
_YEARS_THEN_COUNT = re.compile(rf"\b{_YEARS}[^.;:$\d]{{0,60}}?{_COUNT}", re.IGNORECASE)
_LOSSES_TOTAL = re.compile(
    rf"({_MONEY})(?:[ \t]+|{_WRAP})(?:in )?total\b"
    r"(?![ \t]*(?:incurred|paid|cost)?(?: of)?:?[ \t]*\$)"
    rf"|\btotal(?:l?ing|l?ed)?(?: (?:incurred|paid|cost))?(?: of)?:?\s+({_MONEY})",
    re.IGNORECASE,
)
# A period we can't turn into years, so assuming five would be a guess
_OTHER_PERIOD = re.compile(r"\b(?:since|between|months?)\b", re.IGNORECASE)
_SOMEONE_ELSES = re.compile(
    r"\b(?:handled|processed|settled|adjusted|managed)(?:\s+(?:about|over|some))?\s*$",
    re.IGNORECASE,
)
# Insurers normally ask for five years of losses.
_DEFAULT_YEARS = 5


def read_submission_fields(text: str) -> dict[str, list[str]]:
    fields = {
        INSURED_VALUE: _insured_values(text),
        DEDUCTIBLE: _deductibles(text),
        CLAIM_HISTORY: _claim_history(text),
    }
    return {label: values for label, values in fields.items() if values}


def _insured_values(text: str) -> list[str]:
    if total := _TOTAL_VALUE.search(text):
        return [total[1]]

    stated = [
        m
        for m in _STATED_VALUE.finditer(text)
        if _amount_belongs_to_label(text, m, m.start(2)) and not _about_other_cover(text, m)
    ]
    plain = {_dollars(m[2]): m[2] for m in stated if (m[1] or "").lower() in _PLAIN}
    if plain:
        # two different figures: no way to tell which one is current
        return list(plain.values()) if len(plain) == 1 else []
    if lines := _VALUE_LINE.findall(text):
        return lines
    by_part = {m[1].lower(): m[2] for m in reversed(stated) if (m[1] or "").lower() in _PROPERTY}
    if by_part:
        return list(by_part.values())[::-1]
    return [m[1] for m in _VALUE_PROSE.finditer(text) if not _about_other_cover(text, m)][:1]


def _deductibles(text: str) -> list[str]:
    for match in _DEDUCTIBLE.finditer(text):
        if match[2]:
            return [match[2]]
        if _amount_belongs_to_label(text, match, match.start(1)):
            return [match[1]]
    return []


def _amount_belongs_to_label(text: str, match: re.Match[str], amount_start: int) -> bool:
    """False for a table header, where the next line's first amount may be another column's."""
    label = text[match.start() : amount_start]
    if "\n" not in label.strip(" ") or ":" in label:
        return True
    line_start = text.rfind("\n", 0, match.start()) + 1
    return not text[line_start : match.start()].strip(" -*\u2022")


def _about_other_cover(text: str, match: re.Match[str]) -> bool:
    """True if this line or the one before says the amount is for liability, vehicles and so on."""
    line_start = text.rfind("\n", 0, match.start()) + 1
    context_start = text.rfind("\n", 0, max(line_start - 1, 0)) + 1
    before = re.split(_MONEY, text[context_start : match.start()], flags=re.IGNORECASE)[-1]
    context = before + match[0]
    return bool(_OTHER_COVER.search(context)) and not re.search(
        r"\b(?:property|buildings?|contents)\b", context, re.IGNORECASE
    )


def _claim_history(text: str) -> list[str]:
    section = _history_section(text)
    entries = _CLAIM_ENTRY.split(section)[1:]
    entries_cost = sum(_dollars(m[0]) for e in entries if (m := re.search(_MONEY, e, re.I)))

    if stated := (_stated_history(section) or _stated_history(text)):
        claims, years, cost = stated
        if cost is None and len(entries) == claims:
            cost = entries_cost
        return [write_claim_history(claims, years, cost)]

    if section:
        if entries:
            return [write_claim_history(len(entries), _years(section), entries_cost)]
        if _NO_CLAIMS.search(section) or re.search(r":\s*none\b", section, re.I):
            return [write_claim_history(0, _years(section), 0)]
        counts = {_number(m[1]) for m in _CLAIM_COUNT.finditer(section)}
        if len(counts) == 1 and not _OTHER_PERIOD.search(section):
            return [write_claim_history(counts.pop(), _years(section), _losses_total(section))]
        return []

    if none := _NO_CLAIMS.search(text):
        sentence = re.split(r"[.\n]", text[none.start() :], maxsplit=1)[0]
        return [write_claim_history(0, _years(sentence), 0)]
    return []


def _history_section(text: str) -> str:
    heading = _HISTORY_HEADING.search(text)
    if heading is None:
        return ""
    first_line_end = text.find("\n", heading.end())
    first_line_end = len(text) if first_line_end == -1 else first_line_end
    rest = text[first_line_end:]
    end = _NEXT_HEADING.search(_hide_claim_lines(rest))
    return text[heading.start() : first_line_end] + rest[: end.start() if end else None]


def _stated_history(text: str) -> tuple[int, int, float | None] | None:
    """Reads "2 claims in 5 years, $61,500 total" and the like."""
    found: dict[tuple[int, int], float | None] = {}
    matches = [(m, m[1], m[2]) for m in _COUNT_THEN_YEARS.finditer(text)]
    matches += [(m, m[2], m[1]) for m in _YEARS_THEN_COUNT.finditer(text)]
    for match, claims, years in matches:
        if _about_other_cover(text, match) or _SOMEONE_ELSES.search(text[: match.start()]):
            continue
        sentence_end = re.compile(r"\.\s|\n\s*\n|$").search(text, match.end())
        rest = text[match.end() : sentence_end.start() if sentence_end else None]
        found.setdefault((_number(claims), max(_number(years), 1)), _losses_total(rest))
    if len(found) != 1:
        return None
    ((count, period), cost), *_ = found.items()
    return count, period, cost


def _losses_total(text: str) -> float | None:
    match = _LOSSES_TOTAL.search(text)
    return _dollars(match[1] or match[2]) if match else None


def _hide_claim_lines(text: str) -> str:
    """Blank out lines that start with a year, so "2022: Fire" isn't taken for a heading."""
    return re.sub(
        r"^[^\w\n]*(?:19|20)\d{2}\b.*$", lambda m: " " * len(m[0]), text, flags=re.MULTILINE
    )


def _years(text: str) -> int:
    match = _PERIOD.search(text)
    return max(_number(match[1] or match[2]), 1) if match else _DEFAULT_YEARS


def _number(text: str) -> int:
    return _NUMBER_WORDS.get(text.lower()) or int(text)


def _dollars(amount: str) -> float:
    match = re.match(r"\$\s?([\d,]+(?:\.\d+)?)\s?(\w+)?", amount)
    if match is None:
        return 0.0
    return float(match[1].replace(",", "")) * _SCALE.get((match[2] or "").lower(), 1)
