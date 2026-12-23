"""Reads insured value, deductible and claim history from a submission's text.

NER finds dollar amounts but not what each one is for, and the risk model needs
to know a deductible from a building limit. A fact the text doesn't state is
left out rather than guessed.
"""

import re

from services.shared.submission import (
    CLAIM_HISTORY,
    DEDUCTIBLE,
    INSURED_VALUE,
    write_claim_history,
)

_MONEY = r"\$\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:million|billion|[mk])\b)?"
_SCALE = {"k": 1e3, "m": 1e6, "million": 1e6, "billion": 1e9}
_LINE_START = r"^[^\w\n]*"
_TO_AMOUNT = rf"\s*(?:\([^)\n]*\))?\s*[:\-]?\s*({_MONEY})"

_TOTAL_VALUE = re.compile(
    rf"\btotal insured value(?: of| is)?{_TO_AMOUNT}", re.IGNORECASE | re.MULTILINE
)
_VALUE_LINE = re.compile(
    rf"{_LINE_START}(?:commercial )?"
    r"(?:property|buildings?|contents|structures?|business personal property)"
    r"(?: (?:and|&) contents)?(?: (?:coverage|limit|value|insurance))?"
    rf"{_TO_AMOUNT}",
    re.IGNORECASE | re.MULTILINE,
)
_VALUE_PROSE = re.compile(
    rf"\b(?:insured for|insured value of|replacement (?:cost|value) of)\s+({_MONEY})",
    re.IGNORECASE,
)
_DEDUCTIBLE = re.compile(
    rf"\bdeductible(?: of| is)?{_TO_AMOUNT}|({_MONEY})\s+deductible\b", re.IGNORECASE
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
    r"\b(?:no|zero) (?:\w+ )?(?:claims|losses)\b|\b(?:claims|losses):?\s+none\b", re.IGNORECASE
)
_NUMBER_WORDS = {
    word: number
    for number, word in enumerate(
        ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"], start=1
    )
}
_PERIOD = re.compile(
    rf"\b(?:last|past|previous|in|over)\s+(?:the (?:last|past)\s+)?(\d{{1,2}}|{'|'.join(_NUMBER_WORDS)})"
    r"[\s-]+years?\b",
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
    return _VALUE_LINE.findall(text) or _VALUE_PROSE.findall(text)[:1]


def _deductibles(text: str) -> list[str]:
    match = _DEDUCTIBLE.search(text)
    return [match[1] or match[2]] if match else []


def _claim_history(text: str) -> list[str]:
    heading = _HISTORY_HEADING.search(text)
    if heading:
        first_line_end = text.find("\n", heading.end())
        first_line_end = len(text) if first_line_end == -1 else first_line_end
        rest = text[first_line_end:]
        end = _NEXT_HEADING.search(_hide_claim_lines(rest))
        section = text[heading.start() : first_line_end] + rest[: end.start() if end else None]
        entries = _CLAIM_ENTRY.split(section)[1:]
        if entries:
            cost = sum(_dollars(m[0]) for e in entries if (m := re.search(_MONEY, e, re.I)))
            return [write_claim_history(len(entries), _years(section), cost)]
        if _NO_CLAIMS.search(section) or re.search(r":\s*none\b", section, re.I):
            return [write_claim_history(0, _years(section), 0)]
        return []

    if none := _NO_CLAIMS.search(text):
        sentence = re.split(r"[.\n]", text[none.start() :], maxsplit=1)[0]
        return [write_claim_history(0, _years(sentence), 0)]
    return []


def _hide_claim_lines(text: str) -> str:
    """Blank out lines that start with a year, so "2022: Fire" isn't taken for a heading."""
    return re.sub(
        r"^[^\w\n]*(?:19|20)\d{2}\b.*$", lambda m: " " * len(m[0]), text, flags=re.MULTILINE
    )


def _years(text: str) -> int:
    match = _PERIOD.search(text)
    if match is None:
        return _DEFAULT_YEARS
    word = match[1].lower()
    return _NUMBER_WORDS.get(word) or max(int(word), 1)


def _dollars(amount: str) -> float:
    match = re.match(r"\$\s?([\d,]+(?:\.\d+)?)\s?(\w+)?", amount)
    if match is None:
        return 0.0
    return float(match[1].replace(",", "")) * _SCALE.get((match[2] or "").lower(), 1)
