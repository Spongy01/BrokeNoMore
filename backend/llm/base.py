from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolCall:
    name: str
    args: dict
    thought_signature: bytes | None = None


@dataclass
class LLMResponse:
    text: str | None
    tool_call: ToolCall | None
    usage: dict = field(default_factory=dict)


class BaseLLMProvider:

    async def chat(
        self,
        history: list[dict],
        tools: list[dict],
        system_prompt: str,
        allow_tool_calls: bool = True,
        response_schema: Any = None,
    ) -> LLMResponse:
        raise NotImplementedError

    def normalize_history(self, history: list[dict]) -> list:
        raise NotImplementedError

    def normalize_tools(self, tools: list[dict]) -> list:
        raise NotImplementedError
