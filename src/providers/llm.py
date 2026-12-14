"""Chat completion transports. Offline responses belong to the calling feature."""

from dataclasses import dataclass, field
from typing import Protocol

import httpx

from src.errors import AppError


class LLMProvider(Protocol):
    model_name: str
    offline: bool

    def complete(self, messages: list[dict], **options) -> dict: ...


@dataclass
class GeminiLLM:
    api_key: str = field(repr=False)
    model_name: str
    offline = False

    def complete(self, messages: list[dict], **options) -> dict:
        try:
            response = httpx.post(
                "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model_name, "messages": messages, **options},
                timeout=30,
            )
            response.raise_for_status()
            message = response.json()["choices"][0]["message"]
            if not isinstance(message, dict):
                raise ValueError
            return message
        except httpx.TimeoutException as exc:
            raise AppError(
                "TOOL_TIMEOUT", "AI 응답 시간이 초과되었습니다.", 504
            ) from exc
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise AppError(
                "LLM_ERROR",
                "AI 응답을 받지 못했습니다. 모델과 API 설정을 확인하세요.",
                502,
            ) from exc


class OfflineLLM:
    model_name = "offline"
    offline = True

    def complete(self, messages: list[dict], **options) -> dict:
        raise AppError(
            "LLM_ERROR", "오프라인 모드에서는 AI 모델을 호출할 수 없습니다.", 503
        )
