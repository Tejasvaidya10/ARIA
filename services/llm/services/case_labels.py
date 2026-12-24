"""Short labels for retrieved cases while the model writes.

Small models misspell long IDs such as EDGAR-TRAVELERS-0912. They see "Case 1"
instead, and the real ID goes back in afterwards.
"""

import re

_NUMBER = r"\d{1,2}(?![\d,.]*\d)"
_SEPARATOR = r"\s*(?:,\s*and|,\s*&|,|and|&)\s*"
# "Case 1", "case #2", "Cases 1, 2 and 4"
CITATION = re.compile(
    rf"\bcases?(?:\s+(?:id|no\.?|number))?[\s:#]+{_NUMBER}(?:{_SEPARATOR}(?:case\s+)?#?{_NUMBER})*",
    re.IGNORECASE,
)


class CaseLabels:
    def __init__(self) -> None:
        self._ids: list[str] = []

    def label(self, case_id: str) -> str:
        """The label for a case, the same one each time it is retrieved."""
        if case_id not in self._ids:
            self._ids.append(case_id)
        return f"Case {self._ids.index(case_id) + 1}"

    def restore(self, text: str) -> str:
        """Put real IDs back. A label that was never handed out stays as "Case 7"."""

        def real_id(number: re.Match[str]) -> str:
            position = int(number[0]) - 1
            if 0 <= position < len(self._ids):
                return self._ids[position]
            # next to a real ID, a bare number would no longer read as a label
            in_a_list = re.search(r"(?:,|and|&)\s*#?$", number.string[: number.start()])
            return f"Case {number[0]}" if in_a_list else number[0]

        return CITATION.sub(lambda cited: re.sub(r"\d+", real_id, cited[0]), text)
