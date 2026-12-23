from typing import Protocol

from services.llm.services.guardrails import Deadline
from services.llm.services.tools import ToolRunner


class LLMProvider(Protocol):
    """Interface for LLM providers.

    Both the Anthropic (Claude) and Ollama providers implement this.
    Uses structural subtyping -- any class with a matching write_narrative()
    method satisfies the protocol, no inheritance needed.

    Providers fetch their data through `tools`, which keeps the validated
    results, and return only the text. They raise LLMCallError when the model
    can't be used and ScoringUnavailableError when there is no risk score.
    """

    async def write_narrative(
        self,
        entity_summary: dict[str, list[str]],
        full_text: str,
        tools: ToolRunner,
        deadline: Deadline,
    ) -> str: ...
