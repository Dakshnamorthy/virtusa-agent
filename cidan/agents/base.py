import logging
import threading
from typing import Any, TypeVar

import groq
from langchain_groq import ChatGroq
from pydantic import BaseModel

from cidan.config import get_settings, require_llm_settings

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

_key_lock = threading.Lock()
_active_key_index = 0


def _ordered_keys(keys: tuple[str, ...]) -> list[tuple[int, str]]:
    if not keys:
        return []
    with _key_lock:
        start = _active_key_index % len(keys)
    return [
        ((start + offset) % len(keys), keys[(start + offset) % len(keys)])
        for offset in range(len(keys))
    ]


def _advance_key_index(failed_index: int, total_keys: int) -> None:
    if total_keys <= 1:
        return
    with _key_lock:
        global _active_key_index
        if _active_key_index % total_keys == failed_index:
            _active_key_index = (failed_index + 1) % total_keys


def _is_rotatable_error(exc: Exception) -> bool:
    if isinstance(
        exc,
        (groq.RateLimitError, groq.AuthenticationError, groq.PermissionDeniedError),
    ):
        return True
    status_code = getattr(exc, "status_code", None)
    if status_code in (401, 402, 403, 429):
        return True
    msg = str(exc).lower()
    return any(
        token in msg
        for token in (
            "429",
            "rate limit",
            "rate_limit_exceeded",
            "tokens per day",
            "tokens per minute",
            "quota",
            "invalid_api_key",
            "expired",
            "401",
        )
    )


def structured_llm(
    schema: type[T],
    api_key: str | None = None,
    max_retries: int | None = None,
    max_tokens: int | None = None,
) -> Any:
    settings = require_llm_settings(get_settings())
    chosen_key = api_key or settings.groq_api_key
    retries = (
        max_retries
        if max_retries is not None
        else (1 if len(settings.groq_api_keys) > 1 else 5)
    )
    model = ChatGroq(
        model=settings.llm_model,
        groq_api_key=chosen_key,
        timeout=settings.llm_timeout_seconds,
        max_tokens=max_tokens or settings.llm_max_output_tokens,
        max_retries=retries,
        temperature=0,
    )
    return model.with_structured_output(schema, method="json_schema")


def invoke_structured(
    schema: type[T],
    system_prompt: str,
    user_prompt: str,
    max_tokens: int | None = None,
) -> T:
    settings = require_llm_settings(get_settings())
    keys = settings.groq_api_keys or (
        (settings.groq_api_key,) if settings.groq_api_key else ()
    )
    ordered = _ordered_keys(keys)
    last_exc: Exception | None = None

    for attempt_num, (key_idx, key) in enumerate(ordered, start=1):
        retries = 5 if (len(ordered) == 1 or attempt_num == len(ordered)) else 0
        runnable = structured_llm(
            schema,
            api_key=key,
            max_retries=retries,
            max_tokens=max_tokens,
        )
        try:
            return runnable.invoke([("system", system_prompt), ("human", user_prompt)])
        except Exception as exc:
            last_exc = exc
            if len(ordered) > 1 and attempt_num < len(ordered) and _is_rotatable_error(exc):
                _advance_key_index(key_idx, len(ordered))
                next_idx = (key_idx + 1) % len(ordered)
                logger.warning(
                    "[GROQ ROTATION] Key #%d failed (%s). Rotating to Key #%d for %s.",
                    key_idx + 1,
                    type(exc).__name__,
                    next_idx + 1,
                    schema.__name__,
                )
                print(
                    f"[GROQ ROTATION] 🔄 Key #{key_idx + 1} hit limit/auth error; switching to Key #{next_idx + 1}...",
                    flush=True,
                )
                continue
            logger.exception("LLM agent invocation failed for schema %s", schema.__name__)
            raise

    if last_exc is not None:
        raise last_exc
    raise RuntimeError("No Groq API keys available.")
