import asyncio
import json

import httpx

from services.llm.config import LLMSettings
from services.llm.services.guardrails import Deadline
from services.llm.services.llm_gateway import LLMCallError, LLMGateway, LLMReply
from services.llm.services.tools import (
    SYSTEM_PROMPT,
    ToolRunner,
    format_tool_results_prompt,
    quote_submission,
)


class OllamaProvider:
    """Local LLM provider using Ollama's HTTP API.

    Unlike the Anthropic provider, this doesn't use tool-use (local models
    handle it poorly). Instead, it calls prediction and RAG directly via
    HTTP, formats the results into a prompt, and asks the model to write
    the narrative.
    """

    def __init__(self, settings: LLMSettings) -> None:
        self.base_url = settings.ollama_base_url.rstrip("/")
        self.model = settings.ollama_model
        self.temperature = settings.ollama_temperature
        self.max_output_tokens = settings.max_output_tokens
        self.gateway = LLMGateway("ollama", self.model, settings)

    async def write_narrative(
        self,
        entity_summary: dict[str, list[str]],
        full_text: str,
        tools: ToolRunner,
        deadline: Deadline,
    ) -> str:
        prediction, search = await asyncio.gather(
            tools.predict(entity_summary), tools.find_similar(entity_summary)
        )
        tools.require_prediction()

        context = format_tool_results_prompt(prediction, search)
        entities_text = json.dumps(entity_summary, indent=2)
        prompt = f"Submission entities:\n{entities_text}\n\n{context}"
        if full_text:
            prompt = f"{quote_submission(full_text)}\n\n{prompt}"

        async def send(timeout: float) -> LLMReply:
            return await self._generate(tools.http_client, prompt, timeout)

        reply = await self.gateway.call(send, deadline)
        return reply.text

    async def _generate(
        self, http_client: httpx.AsyncClient, prompt: str, timeout: float
    ) -> LLMReply:
        payload = {
            "model": self.model,
            "prompt": prompt,
            "system": SYSTEM_PROMPT,
            "stream": False,
            "options": {
                "num_predict": self.max_output_tokens,
                "temperature": self.temperature,
            },
        }
        try:
            resp = await http_client.post(
                f"{self.base_url}/api/generate", json=payload, timeout=timeout
            )
            resp.raise_for_status()
            data = resp.json()
            return LLMReply(
                text=data["response"],
                input_tokens=int(data.get("prompt_eval_count", 0)),
                output_tokens=int(data.get("eval_count", 0)),
            )
        except httpx.TimeoutException as exc:
            raise LLMCallError("timeout") from exc
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            raise LLMCallError("http_error", transient=code >= 500 or code == 429) from exc
        except httpx.HTTPError as exc:
            raise LLMCallError("unreachable", transient=True) from exc
        except (ValueError, KeyError, TypeError) as exc:
            raise LLMCallError("bad_response") from exc
