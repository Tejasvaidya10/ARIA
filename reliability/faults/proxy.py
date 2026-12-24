"""Fault-injecting proxy that sits between the LLM service and what it calls.

Each target gets its own port so the LLM service needs no code changes, only
different URLs. Faults are switched at runtime through the control port:

    curl -X PUT localhost:9900/faults/llm -d '{"mode": "slow", "delay_s": 60}'
    curl -X PUT localhost:9900/faults/llm -d '{"mode": "none"}'
"""

import asyncio
import json
import os
import re
from typing import Any, Literal

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

Mode = Literal["none", "down", "slow", "error", "malformed", "token_spike"]

TARGETS = {
    "prediction": (9001, os.environ.get("PREDICTION_UPSTREAM", "http://prediction:8001")),
    "rag": (9002, os.environ.get("RAG_UPSTREAM", "http://rag:8002")),
    "llm": (9003, os.environ.get("LLM_UPSTREAM", "http://host.docker.internal:11434")),
}


# With LLM_CANNED_SECONDS set, a healthy LLM is a fixed reply after that delay
# instead of Ollama. A laptop model manages about 3 requests a minute, too few
# to measure rates or alerts with.
CANNED_SECONDS = float(os.environ.get("LLM_CANNED_SECONDS", "0"))


def canned_reply(request_body: bytes) -> dict[str, Any]:
    """A fixed narrative with the prompt's risk tier, which the LLM service checks for."""
    prompt = json.loads(request_body or b"{}").get("prompt", "")
    tier = re.search(r'"risk_tier": "(\w+)"', prompt)
    stated = f"The risk tier is {tier[1]}. " if tier else ""
    return {
        "response": f"## Assessment\n\n{stated}" + "Canned narrative used for load tests. " * 10,
        "prompt_eval_count": 1100,
        "eval_count": 650,
    }


class Fault(BaseModel):
    mode: Mode = "none"
    delay_s: float = 60.0
    multiplier: int = 20


class Target:
    def __init__(self, name: str, port: int, upstream: str) -> None:
        self.name = name
        self.port = port
        self.upstream = upstream
        self.fault = Fault()
        self.server: uvicorn.Server | None = None
        self.task: asyncio.Task[None] | None = None
        self.client = httpx.AsyncClient(timeout=300)

    async def start(self) -> None:
        if self.server is not None:
            return
        app = FastAPI()
        app.add_api_route("/{path:path}", self.forward, methods=["GET", "POST"])
        config = uvicorn.Config(app, host="0.0.0.0", port=self.port, log_level="warning")
        self.server = uvicorn.Server(config)
        self.task = asyncio.create_task(self.server.serve())
        while not self.server.started:
            await asyncio.sleep(0.05)

    async def stop(self) -> None:
        """Close the listening socket so callers get a real connection refused."""
        if self.server is None or self.task is None:
            return
        self.server.should_exit = True
        self.server.force_exit = True
        await self.task
        self.server = self.task = None

    async def forward(self, path: str, request: Request) -> Response:
        fault = self.fault
        if fault.mode == "error":
            return Response('{"error": "injected"}', 500, media_type="application/json")
        if fault.mode == "malformed":
            body = {"risk_tier": "PURPLE", "risk_probability": "very", "results": "none"}
            return Response(json.dumps(body), 200, media_type="application/json")
        if fault.mode == "slow":
            await asyncio.sleep(fault.delay_s)

        if self.name == "llm" and CANNED_SECONDS:
            await asyncio.sleep(CANNED_SECONDS)
            reply = canned_reply(await request.body())
            if fault.mode == "token_spike":
                reply["prompt_eval_count"] = 1100 * fault.multiplier
                reply["eval_count"] = 650 * fault.multiplier
            return Response(json.dumps(reply), 200, media_type="application/json")

        # traceparent has to survive the hop or the trace breaks in two
        keep = ("content-type", "traceparent", "tracestate", "x-request-id")
        upstream = await self.client.request(
            request.method,
            f"{self.upstream}/{path}",
            content=await request.body(),
            headers={k: v for k, v in request.headers.items() if k in keep},
        )
        content = upstream.content
        if fault.mode == "token_spike" and upstream.status_code == 200:
            data: dict[str, Any] = upstream.json()
            for key in ("prompt_eval_count", "eval_count"):
                data[key] = data.get(key, 0) * fault.multiplier
            content = json.dumps(data).encode()
        return Response(
            content, upstream.status_code, media_type=upstream.headers.get("content-type")
        )


targets = {name: Target(name, port, url) for name, (port, url) in TARGETS.items()}
control = FastAPI(title="ARIA fault control")


@control.get("/faults")
async def list_faults() -> dict[str, Fault]:
    return {name: t.fault for name, t in targets.items()}


@control.put("/faults/{name}")
async def set_fault(name: str, request: Request) -> Fault:
    if name not in targets:
        raise HTTPException(404, f"unknown target, expected one of {sorted(targets)}")
    target = targets[name]
    target.fault = Fault.model_validate_json(await request.body())
    if target.fault.mode == "down":
        await target.stop()
    else:
        await target.start()
    return target.fault


async def main() -> None:
    for target in targets.values():
        await target.start()
    await uvicorn.Server(
        uvicorn.Config(control, host="0.0.0.0", port=9900, log_level="warning")
    ).serve()


if __name__ == "__main__":
    asyncio.run(main())
