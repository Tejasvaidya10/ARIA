import json
from typing import Any

import anthropic
import structlog
from anthropic import AsyncAnthropic
from anthropic.types import TextBlock, ToolUseBlock

from services.llm.config import LLMSettings
from services.llm.services.guardrails import Deadline
from services.llm.services.llm_gateway import LLMCallError, LLMGateway, LLMReply
from services.llm.services.tools import (
    SYSTEM_PROMPT,
    TOOL_DEFINITIONS,
    ToolRunner,
    entities_for_model,
)

logger = structlog.get_logger()


class AnthropicProvider:
    """Claude-based LLM provider using the Anthropic Messages API with tool-use.

    Claude receives entity data and tool definitions, decides which tools to
    call (prediction, RAG), gets results back, then writes the underwriter
    narrative. The tool-use loop continues until Claude stops calling tools
    or we hit max_tool_rounds.
    """

    def __init__(self, settings: LLMSettings) -> None:
        # the gateway does the retrying, so the SDK's own retries are off
        self.client = AsyncAnthropic(api_key=settings.anthropic_api_key, max_retries=0)
        self.model = settings.anthropic_model
        self.max_output_tokens = settings.max_output_tokens
        self.max_tool_rounds = settings.max_tool_rounds
        self.gateway = LLMGateway("anthropic", self.model, settings)

    async def write_narrative(
        self,
        entity_summary: dict[str, list[str]],
        full_text: str,
        tools: ToolRunner,
        deadline: Deadline,
    ) -> str:
        user_message = (
            f"Analyze this insurance submission.\n\n"
            f"Extracted entities:\n{entities_for_model(entity_summary)}"
        )
        if full_text:
            user_message += f"\n\nRaw submission text (first 2000 chars):\n{full_text[:2000]}"

        messages: list[dict[str, Any]] = [{"role": "user", "content": user_message}]

        async def send(timeout: float) -> LLMReply:
            return await self._create(messages, timeout)

        for round_num in range(self.max_tool_rounds):
            reply = await self.gateway.call(send, deadline)
            response = reply.raw

            if response.stop_reason != "tool_use":
                if response.stop_reason != "end_turn":
                    await logger.awarning(
                        "unexpected_stop_reason",
                        stop_reason=response.stop_reason,
                        round=round_num,
                    )
                return reply.text

            messages.append({"role": "assistant", "content": response.content})
            results: list[dict[str, Any]] = []
            for block in response.content:
                if not isinstance(block, ToolUseBlock):
                    continue
                await logger.ainfo("executing_tool", tool=block.name, round=round_num)
                arguments: dict[str, Any] = dict(block.input)  # type: ignore[call-overload]
                result = await tools.run(block.name, arguments, entity_summary)
                if block.name == "get_risk_prediction":
                    tools.require_prediction()
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(result),
                    }
                )
            messages.append({"role": "user", "content": results})

        raise LLMCallError("too_many_tool_rounds")

    async def _create(self, messages: list[dict[str, Any]], timeout: float) -> LLMReply:
        try:
            response = await self.client.messages.create(
                model=self.model,
                max_tokens=self.max_output_tokens,
                system=SYSTEM_PROMPT,
                tools=TOOL_DEFINITIONS,  # type: ignore[arg-type]
                messages=messages,  # type: ignore[arg-type]
                timeout=timeout,
            )
        except anthropic.APITimeoutError as exc:
            raise LLMCallError("timeout") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMCallError("unreachable", transient=True) from exc
        except anthropic.APIStatusError as exc:
            code = exc.status_code
            raise LLMCallError("http_error", transient=code >= 500 or code == 429) from exc
        except anthropic.APIError as exc:
            raise LLMCallError("bad_response") from exc

        text = next((b.text for b in response.content if isinstance(b, TextBlock)), "")
        return LLMReply(
            text=text,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            raw=response,
        )
