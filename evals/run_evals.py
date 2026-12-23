"""Check the narratives a local model writes, end to end, on fixed submissions.

    python -m evals.run_evals                  # all cases on Ollama
    python -m evals.run_evals --cases 8        # a spread of 8, for CI
    python -m evals.run_evals --prompt weak.txt  # try another system prompt

Scoring always runs live. Retrieval runs live when the FAISS index exists.
The index is built from data that isn't in the repo, so CI replays the search
results stored with each case instead. In those, the SEC filings are real and the
property policies are invented (IDs from 900001), because the data can't be shared here.
"""

import argparse
import asyncio
import json
import logging
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

from evals.checks import CHECKS
from services.llm.config import LLMSettings
from services.llm.core.schemas import SynthesisRequest
from services.llm.services import ollama_provider, tools
from services.llm.services.orchestrator import run_synthesis
from services.llm.services.provider import LLMProvider

CASES = Path(__file__).with_name("cases.jsonl")
INDEX = Path("data/faiss/case_index.faiss")


class Services(httpx.AsyncBaseTransport):
    """Answers /predict and /search in this process and sends the rest to Ollama."""

    def __init__(self, predict: TestClient, search: TestClient | None) -> None:
        self.predict = predict
        self.search = search
        self.recorded: dict[str, Any] = {}
        # XGBoost and torch crash on macOS when they run at the same moment
        self.one_at_a_time = asyncio.Lock()
        self.network = httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        client = {"/predict": self.predict, "/search": self.search}.get(path)
        if client is not None:
            async with self.one_at_a_time:
                reply = await asyncio.to_thread(client.post, path, content=request.content)
            return httpx.Response(reply.status_code, content=reply.content)
        if path == "/search":
            entities = json.loads(request.content)["entity_summary"]
            return httpx.Response(200, json=self.recorded[json.dumps(entities)])
        return await self.network.handle_async_request(request)


class DraftKeeper:
    """Remembers what the model wrote, because a rejected narrative is replaced by the template."""

    def __init__(self, provider: LLMProvider) -> None:
        self.provider = provider
        self.draft = ""

    async def write_narrative(self, *args: Any) -> str:
        self.draft = await self.provider.write_narrative(*args)
        return self.draft


@contextmanager
def services(cases: list[dict[str, Any]], replay: bool) -> Iterator[Services]:
    from services.prediction.api.routes import limiter as prediction_limiter
    from services.prediction.app import create_app as prediction_app

    prediction_limiter.enabled = False
    with TestClient(prediction_app()) as predict:
        if replay:
            transport = Services(predict, None)
            transport.recorded = {
                json.dumps(c["entity_summary"]): {"results": c["search_results"]} for c in cases
            }
            yield transport
            return

        from services.rag.api.routes import limiter as rag_limiter
        from services.rag.app import create_app as rag_app

        rag_limiter.enabled = False
        with TestClient(rag_app()) as search:
            yield Services(predict, search)


def spread(cases: list[dict[str, Any]], count: int | None) -> list[dict[str, Any]]:
    if not count or count >= len(cases):
        return cases
    return [cases[i * len(cases) // count] for i in range(count)]


async def evaluate(
    cases: list[dict[str, Any]], transport: Services, settings: LLMSettings, parallel: int
) -> list[dict[str, Any]]:
    provider = ollama_provider.OllamaProvider(settings)
    slots = asyncio.Semaphore(parallel)

    async def one(case: dict[str, Any], client: httpx.AsyncClient) -> dict[str, Any]:
        request = SynthesisRequest(
            submission_id=case["id"],
            entity_summary=case["entity_summary"],
            full_text=case["full_text"],
        )
        async with slots:
            start = time.perf_counter()
            keeper = DraftKeeper(provider)
            result = await run_synthesis(keeper, request, client, settings)
            took = time.perf_counter() - start
        analysis = result.model_dump(mode="json")
        analysis["degraded"] = bool(result.degraded_reasons)
        problems = {name: check(case, analysis) for name, check in CHECKS.items()}
        passed = not any(problems.values())
        print(f"{'pass' if passed else 'FAIL'}  {case['id']}  {took:.0f}s", flush=True)
        for name, found in problems.items():
            for problem in found:
                print(f"        {name}: {problem}", flush=True)
        report = {
            "id": case["id"],
            "passed": passed,
            "problems": {k: v for k, v in problems.items() if v},
            "risk_tier": analysis["risk_tier"],
            "narrative": analysis["underwriter_narrative"],
        }
        if analysis["degraded"]:
            report["rejected_draft"] = keeper.draft
        return report

    async with httpx.AsyncClient(transport=transport) as client:
        return await asyncio.gather(*(one(c, client) for c in cases))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--cases", type=int, help="run an even spread of this many cases")
    parser.add_argument("--prompt", type=Path, help="file with a prompt to try instead")
    parser.add_argument("--replay-search", action="store_true", help="use stored search results")
    parser.add_argument("--parallel", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=120, help="seconds allowed per case")
    parser.add_argument("--min-pass", type=float, default=0.0, help="fail below this pass rate")
    parser.add_argument("--out", type=Path, default=Path("evals/results/latest.json"))
    args = parser.parse_args()

    cases = [json.loads(line) for line in CASES.read_text().splitlines()]
    cases = spread(cases, args.cases)
    if args.prompt:
        # the shipped prompt gives its instructions twice, so replace both places
        ollama_provider.SYSTEM_PROMPT = args.prompt.read_text()
        tools.NARRATIVE_REQUEST = ""

    # Built from scratch so a local .env can't switch this to a paid provider.
    settings = LLMSettings(
        provider="ollama",
        anthropic_api_key="",
        request_budget=args.timeout,
        request_timeout=args.timeout,
        tool_timeout=30,
    )
    replay = args.replay_search or not INDEX.exists()
    with services(cases, replay) as transport:
        logging.getLogger().setLevel(logging.WARNING)
        results = asyncio.run(evaluate(cases, transport, settings, args.parallel))

    rate = sum(r["passed"] for r in results) / len(results)
    by_check = {
        name: sum(name not in r["problems"] for r in results) / len(results) for name in CHECKS
    }
    report = {
        "model": settings.ollama_model,
        "search": "stored results" if replay else "live",
        "cases": len(results),
        "pass_rate": round(rate, 3),
        "by_check": {k: round(v, 3) for k, v in by_check.items()},
        "results": results,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(f"\npass rate {rate:.0%} ({', '.join(f'{k} {v:.0%}' for k, v in by_check.items())})")
    return 0 if rate >= args.min_pass else 1


if __name__ == "__main__":
    sys.exit(main())
