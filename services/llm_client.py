"""Lazy Raon chat client, independent of Flask and safe to import offline."""
from functools import lru_cache

import config


class MissingApiKeyError(RuntimeError):
    def __init__(self):
        super().__init__("RAON_API_KEY가 설정되지 않았습니다.")


class LLMServiceError(RuntimeError):
    """Sanitized upstream error; never propagate credentials or response bodies."""


def require_api_key():
    if not config.RAON_API_KEY:
        raise MissingApiKeyError()


@lru_cache(maxsize=1)
def get_client():
    require_api_key()
    from openai import OpenAI

    return OpenAI(api_key=config.RAON_API_KEY, base_url=config.RAON_BASE_URL,
                  timeout=60.0, max_retries=1)


def chat_completion(messages, *, tools=None, **options):
    """Return an SDK completion; optional tool definitions pass through unchanged."""
    require_api_key()
    if tools is not None:
        options["tools"] = tools
    try:
        return get_client().chat.completions.create(
            model=config.RAON_MODEL, messages=messages, **options,
        )
    except MissingApiKeyError:
        raise
    except Exception:
        raise LLMServiceError("AI 응답을 가져오지 못했습니다. 잠시 후 다시 시도해 주세요.") from None
