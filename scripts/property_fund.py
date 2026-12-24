"""Wisconsin Local Government Property Insurance Fund data, 2006 to 2010.

Real policies of about 1,200 cities, counties, schools and other local bodies,
with their building and contents claims. Published with the open textbook Loss
Data Analytics (https://openacttexts.github.io/LDAVer2, CC BY 4.0).

The file is downloaded, never committed.

Usage:
    python -m scripts.property_fund
"""

import csv
import hashlib
import zlib
from dataclasses import dataclass
from pathlib import Path

import httpx

from services.shared.submission import (
    CLAIM_HISTORY,
    DEDUCTIBLE,
    INSURED_VALUE,
    write_claim_history,
)

URL = (
    "https://raw.githubusercontent.com/OpenActTextDev/LDA_Ed2/"
    "8410b067ed2548e0e09077bbb880a476a0a2cdf9/Data/WiscPropFund.csv"
)
SHA256 = "36b1e151728c25bd2467582f08e51d64fd5c83533e879c81edb2602b2c594b75"
DATA_PATH = Path("data/raw/wisconsin_property_fund.csv")


@dataclass
class PolicyYear:
    policy: str
    year: int
    insured_value: float
    deductible: float
    claims: int
    claim_cost: float
    # what the fund had already seen from this policyholder
    past_years: int
    past_claims: int
    past_cost: float

    @property
    def held_out(self) -> bool:
        """One policyholder in five is kept out of training, with all its years."""
        return zlib.crc32(self.policy.encode()) % 5 == 0

    def entity_summary(self) -> dict[str, list[str]]:
        """The record as ingestion would describe it, using only what was known beforehand."""
        summary = {
            INSURED_VALUE: [f"${self.insured_value:,.0f}"],
            DEDUCTIBLE: [f"${self.deductible:,.0f}"],
        }
        if self.past_years:
            summary[CLAIM_HISTORY] = [
                write_claim_history(self.past_claims, self.past_years, self.past_cost)
            ]
        return summary


def download() -> Path:
    if not DATA_PATH.exists():
        reply = httpx.get(URL, timeout=60, follow_redirects=True)
        reply.raise_for_status()
        if hashlib.sha256(reply.content).hexdigest() != SHA256:
            raise SystemExit(f"{URL} is not the expected file")
        DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
        DATA_PATH.write_bytes(reply.content)
    return DATA_PATH


def load() -> list[PolicyYear]:
    with download().open() as f:
        rows = sorted(csv.DictReader(f), key=lambda r: (r["PolicyNum"], int(r["Year"])))

    records: list[PolicyYear] = []
    for row in rows:
        last = records[-1] if records and records[-1].policy == row["PolicyNum"] else None
        records.append(
            PolicyYear(
                policy=row["PolicyNum"],
                year=int(row["Year"]),
                insured_value=float(row["BCcov"]),
                deductible=float(row["Deduct"]),
                claims=int(row["Freq"]),
                claim_cost=float(row["BCClaim"]),
                past_years=last.past_years + 1 if last else 0,
                past_claims=last.past_claims + last.claims if last else 0,
                past_cost=last.past_cost + last.claim_cost if last else 0.0,
            )
        )
    return records


if __name__ == "__main__":
    print(f"{len(load()):,} policy years in {DATA_PATH}")
