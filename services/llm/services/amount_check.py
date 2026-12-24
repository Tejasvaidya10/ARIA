"""Finds dollar amounts in a narrative that its sources don't contain.

The sources are the submission, the risk score and the retrieved cases. A small
model can write a total or a figure of its own, and it reads like a real one.
"""

import re
from dataclasses import dataclass
from decimal import Decimal
from itertools import accumulate

from services.shared.schemas import SimilarCase
from services.shared.submission import DEDUCTIBLE, INSURED_VALUE

_SCALE = {
    **dict.fromkeys(("k", "thousand"), 10**3),
    **dict.fromkeys(("m", "mm", "mn", "million"), 10**6),
    **dict.fromkeys(("b", "bn", "billion"), 10**9),
}
_NUMBER = r"\d+(?:,\d+)*(?:\.\d+)?"
_AMOUNT = re.compile(
    rf"(?:\$|\bUSD)\s?(?P<a>{_NUMBER})(?:\s?-?(?P<a_unit>k|mm|mn|m|bn|b|thousand|million|billion)\b)?"
    rf"|(?<![\w$.,])(?P<b>{_NUMBER})\s?(?P<b_unit>thousand|million|billion)\b"
    rf"|(?<![\w$.,])(?P<c>{_NUMBER})\s(?:US )?dollars\b",
    re.IGNORECASE,
)
_NO_CLAIMS = re.compile(r"\b(?:no|0) (?:prior |past )?(?:claims|losses)\b", re.IGNORECASE)
# "$0 paid" is right for a case with no claims, but nothing is insured for $0
_FACT = r"(?:insured value|deductible|coverage amount|coverage limit)"
_ZERO = r"\$0(?:\.00)?(?![\d,.]*\d)"
_ZERO_FACT = re.compile(
    rf"\b{_FACT}[\s:*|]*(?:(?:is|was|of|(?:listed|stated|given) as)\s+)?{_ZERO}|{_ZERO} {_FACT}\b",
    re.IGNORECASE,
)
_TOTAL_INSURED = re.compile(
    rf"\btotal insured value[\s:*|]*(?:(?:is|was|of)\s+)?(?:\w+ )?({_AMOUNT.pattern})",
    re.IGNORECASE,
)
_MONEY_LABELS = ("MONEY", INSURED_VALUE, DEDUCTIBLE)


@dataclass(frozen=True)
class Amount:
    text: str
    value: Decimal
    unit: Decimal  # the smallest digit it was written to, 10,000 for $1.55M
    digits: int

    def could_be(self, source: Decimal) -> bool:
        """True if this is the source amount, or the source amount rounded."""
        off = abs(self.value - source)
        if off == 0:
            return True
        if off >= self.unit:
            return False
        rounded = self.digits >= 2 and off <= self.unit / 2
        return off <= source * Decimal("0.05" if rounded else "0.01")


def _read(text: str, number: str, unit: str | None) -> Amount:
    plain = number.replace(",", "")
    scale = _SCALE[unit.lower()] if unit else 1
    whole, _, cents = plain.partition(".")
    if cents.strip("0") or (cents and scale > 1):
        step = Decimal(1).scaleb(-len(cents))
        digits = len((whole + cents).lstrip("0"))
    else:
        significant = whole.strip("0")
        step = Decimal(10) ** (len(whole) - len(whole.rstrip("0")))
        digits = len(significant)
    return Amount(text, Decimal(plain) * scale, step * scale, digits)


def amounts(text: str) -> list[Amount]:
    return [
        _read(m[0], m["a"] or m["b"] or m["c"], m["a_unit"] or m["b_unit"])
        for m in _AMOUNT.finditer(text)
    ]


def insured_total(entity_summary: dict[str, list[str]]) -> Decimal:
    return sum(_values("\n".join(entity_summary.get(INSURED_VALUE, []))), Decimal(0))


def amount_problems(
    text: str,
    entity_summary: dict[str, list[str]],
    full_text: str,
    predicted_claim_amount: float,
    cases: list[SimilarCase],
) -> list[str]:
    """Amounts that are in none of the sources, empty when all of them are."""
    submission = [full_text]
    for label, entries in entity_summary.items():
        if label in _MONEY_LABELS:
            # entities often come without the dollar sign
            entries = [e if amounts(e) else f"${e}" for e in entries]
        submission.append("\n".join(entries))
    past = [f"{case.summary}\n{case.outcome or ''}" for case in cases]

    known = {Decimal(str(predicted_claim_amount))}
    for source in submission:
        known |= _with_totals(_values(source))
    for source in past:
        known.update(_values(source))
    if any(_NO_CLAIMS.search(source) for source in submission + past):
        known.add(Decimal(0))

    # a limit or premium added to the property's value is still a wrong total
    insured = {v for source in past for v in _values(source)}
    if total := insured_total(entity_summary):
        insured.add(total)
        for match in _TOTAL_INSURED.finditer(text):
            stated = amounts(match[1])[0]
            if not any(stated.could_be(value) for value in insured):
                return [f"{stated.text} is not the total insured value"]

    unknown = {
        a.text: None for a in amounts(text) if not any(a.could_be(source) for source in known)
    }
    problems = [f"{amount} is not in the sources" for amount in unknown]
    if _ZERO_FACT.search(text) and not any(_ZERO_FACT.search(s) for s in submission + past):
        problems.append("gives a missing amount as $0")
    return problems


def _values(text: str) -> list[Decimal]:
    return [a.value for a in amounts(text)]


def _with_totals(listed: list[Decimal]) -> set[Decimal]:
    """The amounts and the total of any that are listed one after another.

    Any other combination is left out: with enough amounts to pick from, some of
    them add up to almost anything.
    """
    return {total for i in range(len(listed)) for total in accumulate(listed[i:])}
