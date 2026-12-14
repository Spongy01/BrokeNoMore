import json
import os

import google.genai as genai
import google.genai.types as t

from llm.base import BaseLLMProvider, LLMResponse, ToolCall


# Gemini requires a thought_signature on every replayed function call. Threads
# saved before signatures were captured fall back to Google's documented bypass.
_SKIP_SIGNATURE = b"skip_thought_signature_validator"


class GeminiProvider(BaseLLMProvider):

    def __init__(self) -> None:
        self._client = genai.Client(api_key=os.getenv("GOOGLE_API_KEY"))
        self._model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

    def normalize_history(self, history: list[dict]) -> list[t.Content]:
        normalized = []
        for message in history:
            role = message["role"]
            content = message.get("content")

            if role == "user":
                normalized.append(t.Content(role="user", parts=[t.Part(text=content)]))

            elif role == "assistant" and "tool_call" in message:
                normalized.append(t.Content(
                    role="model",
                    parts=[
                        t.Part(
                            function_call=t.FunctionCall(
                                name=message["tool_call"]["name"],
                                args=message["tool_call"]["args"],
                            ),
                            thought_signature=(
                                message["tool_call"].get("thought_signature")
                                or _SKIP_SIGNATURE
                            ),
                        )
                    ],
                ))

            elif role == "assistant":
                normalized.append(t.Content(role="model", parts=[t.Part(text=content)]))

            elif role == "tool":
                normalized.append(t.Content(
                    role="user",
                    parts=[
                        t.Part(
                            function_response=t.FunctionResponse(
                                name=message["name"],
                                response={"result": json.loads(content)},
                            )
                        )
                    ],
                ))

        return normalized

    def normalize_tools(self, tools: list[dict]) -> list[t.Tool]:
        declarations = [
            t.FunctionDeclaration(
                name=tool["name"],
                description=tool["description"],
                parameters=tool["parameters"],
            )
            for tool in tools
        ]
        return [t.Tool(function_declarations=declarations)]

    @staticmethod
    def _usage(response) -> dict:
        meta = response.usage_metadata
        if not meta:
            return {}
        return {
            "prompt_tokens": meta.prompt_token_count or 0,
            "completion_tokens": meta.candidates_token_count or 0,
            "total_tokens": meta.total_token_count or 0,
        }

    async def warm_up(self) -> None:
        """One tiny request, so the connection to Gemini is open before the first real one."""
        await self._client.aio.models.generate_content(
            model=self._model,
            contents="Reply with the word ok.",
            config=t.GenerateContentConfig(
                max_output_tokens=8,
                thinking_config=t.ThinkingConfig(thinking_budget=0),
            ),
        )

    async def chat(
        self,
        history: list[dict],
        tools: list[dict],
        system_prompt: str,
        allow_tool_calls: bool = True,
        response_schema=None,
    ) -> LLMResponse:
        normalized_history = self.normalize_history(history)

        if response_schema is not None:
            # Structured output: JSON matching the schema, no tools, no thinking (small, fast call)
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=normalized_history,
                config=t.GenerateContentConfig(
                    system_instruction=system_prompt,
                    response_mime_type="application/json",
                    response_schema=response_schema,
                    temperature=0,
                    thinking_config=t.ThinkingConfig(thinking_budget=0),
                ),
            )
            return LLMResponse(text=response.text, tool_call=None, usage=self._usage(response))

        normalized_tools = self.normalize_tools(tools)

        config = t.GenerateContentConfig(
            system_instruction=system_prompt,
            tools=normalized_tools,
            # mode NONE keeps the tool declarations (history still contains function calls)
            # but the model may only answer in text
            tool_config=None if allow_tool_calls else t.ToolConfig(
                function_calling_config=t.FunctionCallingConfig(
                    mode=t.FunctionCallingConfigMode.NONE
                )
            ),
        )

        response = await self._client.aio.models.generate_content(
            model=self._model,
            contents=normalized_history,
            config=config,
        )

        usage = self._usage(response)

        if response.function_calls:
            fc = response.function_calls[0]
            signature = next(
                (
                    p.thought_signature
                    for p in response.candidates[0].content.parts
                    if p.function_call and p.thought_signature
                ),
                None,
            )
            return LLMResponse(
                text=None,
                tool_call=ToolCall(
                    name=fc.name, args=dict(fc.args), thought_signature=signature
                ),
                usage=usage,
            )

        return LLMResponse(text=response.text, tool_call=None, usage=usage)
