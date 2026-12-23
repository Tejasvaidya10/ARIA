"""Run the failure tests against one stack and record what happened.

    python reliability/drill.py --label on
    python reliability/drill.py --label off --tag baseline --llm-timeout 30 --port-offset 1

Each fault runs under the same load: healthy, then broken, then repaired. The
LLM is a canned reply (see faults/proxy.py), so the numbers describe how ARIA
handles failure, not how fast a model writes.
"""

import argparse
import csv
import json
import os
import subprocess
import time
from pathlib import Path
from statistics import median
from typing import Any
from urllib.parse import parse_qsl

import httpx

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "reliability" / "results"
SERVICES = ["prediction", "rag", "llm", "faults", "prometheus"]

HEALTHY_S, FAULT_S, REPAIRED_S = 20, 90, 40

FAULTS: dict[str, tuple[str, dict[str, Any]]] = {
    "llm_down": ("llm", {"mode": "down"}),
    "llm_slow": ("llm", {"mode": "slow", "delay_s": 60}),
    "retriever_killed": ("rag", {}),
    "malformed_tool_output": ("rag", {"mode": "malformed"}),
    "token_spike": ("llm", {"mode": "token_spike", "multiplier": 20}),
    "scorer_errors": ("prediction", {"mode": "error"}),
}


class Stack:
    def __init__(self, label: str, tag: str, offset: int, llm_timeout: int) -> None:
        self.label = label
        self.faults_url = f"http://localhost:{9910 + offset}"
        self.prometheus_url = f"http://localhost:{9190 + offset}"
        self.env = os.environ | {
            "COMPOSE_PROJECT_NAME": f"aria-drill-{label}",
            "ARIA_NETWORK": f"aria-drill-{label}",
            "ARIA_TAG": tag,
            "ARIA_LLM_PORT": str(8103 + offset),
            "ARIA_FAULTS_PORT": str(9910 + offset),
            "ARIA_PROMETHEUS_PORT": str(9190 + offset),
            "ARIA_LLM_TIMEOUT": str(llm_timeout),
            "LLM_CANNED_SECONDS": "2",
            "LLM_PROVIDER": "ollama",
        }

    def compose(self, *args: str) -> None:
        cmd = [str(ROOT / "reliability" / "compose.sh"), *args]
        subprocess.run(cmd, env=self.env, check=True, capture_output=True)

    def load(self, name: str, seconds: int) -> subprocess.Popen[bytes]:
        cmd = [str(ROOT / "reliability" / "compose.sh"), "run", "--rm", "--no-deps", "-T"]
        cmd += ["-e", "RATE=1", "-e", f"DURATION={seconds}s", "k6", "run", "--quiet"]
        cmd += ["--out", f"csv=/results/{name}.csv", "/load/synthesize.js"]
        return subprocess.Popen(
            cmd, env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )

    def set_fault(self, target: str, fault: dict[str, Any]) -> None:
        httpx.put(f"{self.faults_url}/faults/{target}", json=fault, timeout=20).raise_for_status()

    def firing(self) -> set[str]:
        resp = httpx.get(f"{self.prometheus_url}/api/v1/alerts", timeout=5)
        alerts = resp.json()["data"]["alerts"]
        return {a["labels"]["alertname"] for a in alerts if a["state"] == "firing"}

    def peak(self, query: str, seconds: int) -> float | None:
        params = {"query": f"max(max_over_time({query}[{seconds}s]))"}
        resp = httpx.get(f"{self.prometheus_url}/api/v1/query", params=params, timeout=5)
        result = resp.json()["data"]["result"]
        return float(result[0]["value"][1]) if result else None


def read_requests(path: Path) -> list[dict[str, Any]]:
    """One entry per request, with its start and end time in epoch seconds."""
    rows = []
    with path.open() as f:
        for row in csv.DictReader(f):
            if row["metric_name"] != "aria_latency_ms":
                continue
            tags = dict(parse_qsl(row["extra_tags"])) | {"status": row["status"]}
            took = float(row["metric_value"]) / 1000
            end = float(row["timestamp"])
            rows.append({"start": end - took, "end": end, "took": took, **tags})
    return rows


def p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))], 2)


def share(rows: list[dict[str, Any]], tag: str) -> float | None:
    return round(sum(r[tag] == "true" for r in rows) / len(rows), 3) if rows else None


def run_fault(stack: Stack, name: str) -> dict[str, Any]:
    target, fault = FAULTS[name]
    csv_name = f"{stack.label}-{name}"
    load = stack.load(csv_name, HEALTHY_S + FAULT_S + REPAIRED_S)
    time.sleep(HEALTHY_S)

    if fault:
        stack.set_fault(target, fault)
    else:
        stack.compose("kill", target)
    broke_at = time.time()

    fired: dict[str, float] = {}
    while time.time() < broke_at + FAULT_S:
        for alert in stack.firing():
            fired.setdefault(alert, round(time.time() - broke_at, 1))
        time.sleep(1)

    if fault:
        stack.set_fault(target, {"mode": "none"})
    else:
        stack.compose("start", target)
    repaired_at = time.time()
    # requests still in flight can push an alert over the line after the repair
    while load.poll() is None:
        for alert in stack.firing():
            fired.setdefault(alert, round(time.time() - broke_at, 1))
        time.sleep(1)

    path = RESULTS / f"{csv_name}.csv"
    rows = read_requests(path)
    path.unlink()
    during = [r for r in rows if broke_at <= r["start"] < repaired_at]
    healthy_again = [
        r["end"]
        for r in rows
        if r["start"] >= repaired_at
        and (r["ok"], r["degraded"], r["unflagged"]) == ("true", "false", "false")
    ]
    window = int(time.time() - broke_at)
    return {
        "requests": len(during),
        "valid": share(during, "ok"),
        "degraded": share(during, "degraded"),
        "unflagged_incomplete": share(during, "unflagged"),
        "p50_s": round(median(r["took"] for r in during), 2) if during else None,
        "p95_s": p95([r["took"] for r in during]),
        "alerts_fired_after_s": fired,
        "recovered_after_s": round(min(healthy_again) - repaired_at, 1) if healthy_again else None,
        "breaker_opened": stack.peak("aria_llm_breaker_state", window) == 2,
        "peak_est_cost_usd": stack.peak("aria:estimated_cost_usd_per_request:rate2m", window),
    }


def wait_until_quiet(stack: Stack, limit: int = 180) -> None:
    ends = time.time() + limit
    while stack.firing() and time.time() < ends:
        time.sleep(3)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--label", required=True, help="name for this stack, e.g. on or off")
    parser.add_argument("--tag", default="latest", help="image tag to test")
    parser.add_argument("--llm-timeout", type=int, default=45, help="LLM_REQUEST_TIMEOUT")
    parser.add_argument("--port-offset", type=int, default=0, help="to run two stacks at once")
    parser.add_argument("--only", nargs="*", choices=FAULTS, default=list(FAULTS))
    args = parser.parse_args()

    stack = Stack(args.label, args.tag, args.port_offset, args.llm_timeout)
    out = RESULTS / f"drill-{args.label}.json"
    results = json.loads(out.read_text()) if out.exists() else {}
    try:
        stack.compose("up", "-d", "--no-build", "--wait", *SERVICES)
        for name in args.only:
            print(f"{args.label}: {name}", flush=True)
            results[name] = run_fault(stack, name)
            print(json.dumps(results[name]), flush=True)
            out.write_text(json.dumps(results, indent=2) + "\n")
            wait_until_quiet(stack)
    finally:
        stack.compose("down", "-v")


if __name__ == "__main__":
    main()
