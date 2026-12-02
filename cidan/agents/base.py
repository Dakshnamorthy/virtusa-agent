import logging
import threading
from typing import Any, TypeVar

from pydantic import BaseModel

from cidan.config import get_settings, require_llm_settings

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

_key_lock = threading.Lock()
_active_key_index = 0
_nvidia_key_lock = threading.Lock()
_active_nvidia_key_index = 0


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


def _ordered_nvidia_keys(keys: tuple[str, ...]) -> list[tuple[int, str]]:
    if not keys:
        return []
    with _nvidia_key_lock:
        start = _active_nvidia_key_index % len(keys)
    return [
        ((start + offset) % len(keys), keys[(start + offset) % len(keys)])
        for offset in range(len(keys))
    ]


def _advance_nvidia_key_index(failed_index: int, total_keys: int) -> None:
    if total_keys <= 1:
        return
    with _nvidia_key_lock:
        global _active_nvidia_key_index
        if _active_nvidia_key_index % total_keys == failed_index:
            _active_nvidia_key_index = (failed_index + 1) % total_keys


def _is_rotatable_error(exc: Exception) -> bool:
    import httpx

    if isinstance(exc, (httpx.TimeoutException, httpx.TransportError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        if exc.response.status_code in (401, 402, 403, 429, 500, 502, 503, 504):
            return True
    try:
        import groq
        rotatable_groq: tuple[type[BaseException], ...] = (
            groq.RateLimitError,
            groq.AuthenticationError,
            groq.PermissionDeniedError,
        )
    except ImportError:
        rotatable_groq = ()
    if rotatable_groq and isinstance(exc, rotatable_groq):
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
    method: str | None = None,
    temperature: float = 0,
) -> Any:
    from langchain_groq import ChatGroq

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
        temperature=temperature,
    )
    return model.with_structured_output(schema, method=method or "json_schema")


def _invoke_openai_structured(
    schema: type[T],
    system_prompt: str,
    user_prompt: str,
    base_url: str,
    api_key: str | None,
    model_name: str,
    max_tokens: int,
    disable_thinking: bool = False,
    use_json_object: bool = False,
) -> T:
    import json
    import httpx

    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key or 'railway-cidan'}",
        "Content-Type": "application/json",
    }
    schema_json = schema.model_json_schema()
    effective_system = system_prompt
    if use_json_object:
        effective_system = (
            f"{system_prompt}\n\n"
            "Respond ONLY with a single valid JSON data object containing the actual populated fields "
            "(do NOT return '$defs', 'properties', 'title', or the JSON schema definition itself). "
            "Schema to satisfy:\n"
            f"{json.dumps(schema_json)}"
        )
        response_format: dict[str, Any] = {"type": "json_object"}
    else:
        response_format = {
            "type": "json_schema",
            "json_schema": {
                "name": schema.__name__,
                "schema": schema_json,
            },
        }
    payload: dict[str, Any] = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": effective_system},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0,
        "max_tokens": max_tokens,
        "response_format": response_format,
    }
    if disable_thinking:
        payload["chat_template_kwargs"] = {"enable_thinking": False}
    response = httpx.post(url, headers=headers, json=payload, timeout=120.0)
    response.raise_for_status()
    data = response.json()
    content = (data["choices"][0]["message"].get("content") or "").strip()
    if content.startswith("```"):
        lines = content.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        content = "\n".join(lines).strip()
    if not content:
        raise ValueError(f"Empty structured response from {model_name} for {schema.__name__}.")
    from pydantic import ValidationError

    try:
        return schema.model_validate_json(content)
    except ValidationError as exc:
        if not use_json_object:
            raise
        length_errors = [
            err for err in exc.errors()
            if err.get("type") in ("string_too_long", "too_long") and err.get("ctx", {}).get("max_length")
        ]
        if not length_errors:
            raise
        parsed = json.loads(content)
        for err in length_errors:
            loc = err.get("loc", ())
            max_len = int(err["ctx"]["max_length"])
            if not loc:
                continue
            target = parsed
            for part in loc[:-1]:
                if isinstance(target, (dict, list)):
                    target = target[part]
            last = loc[-1]
            val = target[last]
            if isinstance(val, str) and len(val) > max_len:
                target[last] = (val[: max_len - 3].rstrip() + "...") if max_len > 10 else val[:max_len]
            elif isinstance(val, list) and len(val) > max_len:
                target[last] = val[:max_len]
        return schema.model_validate(parsed)


_invoke_railway_structured = _invoke_openai_structured


def invoke_structured(
    schema: type[T],
    system_prompt: str,
    user_prompt: str,
    max_tokens: int | None = None,
    method: str | None = None,
    temperature: float = 0,
) -> T:
    settings = require_llm_settings(get_settings())
    nvidia_keys = settings.nvidia_api_keys or (
        (settings.nvidia_api_key,) if settings.nvidia_api_key else ()
    )
    if nvidia_keys:
        nvidia_tokens = max(max_tokens or settings.llm_max_output_tokens, 8192)
        ordered_nvidia = _ordered_nvidia_keys(nvidia_keys)
        last_nvidia_exc: Exception | None = None
        for attempt_num, (key_idx, key) in enumerate(ordered_nvidia, start=1):
            try:
                return _invoke_openai_structured(
                    schema,
                    system_prompt,
                    user_prompt,
                    base_url=settings.nvidia_base_url,
                    api_key=key,
                    model_name=settings.nvidia_model,
                    max_tokens=nvidia_tokens,
                    disable_thinking=True,
                    use_json_object=True,
                )
            except Exception as exc:
                last_nvidia_exc = exc
                if (
                    len(ordered_nvidia) > 1
                    and attempt_num < len(ordered_nvidia)
                    and _is_rotatable_error(exc)
                ):
                    _advance_nvidia_key_index(key_idx, len(ordered_nvidia))
                    next_idx = (key_idx + 1) % len(ordered_nvidia)
                    logger.warning(
                        "[NVIDIA ROTATION] Key #%d failed (%s). Rotating to Key #%d for %s.",
                        key_idx + 1,
                        type(exc).__name__,
                        next_idx + 1,
                        schema.__name__,
                    )
                    print(
                        f"[NVIDIA ROTATION] 🔄 Key #{key_idx + 1} hit limit/error; switching to Key #{next_idx + 1}...",
                        flush=True,
                    )
                    continue
                if settings.railway_llm_base_url and _is_rotatable_error(exc):
                    return _invoke_railway_structured(
                        schema,
                        system_prompt,
                        user_prompt,
                        base_url=settings.railway_llm_base_url,
                        api_key=settings.railway_llm_api_key,
                        model_name=settings.railway_llm_model,
                        max_tokens=max_tokens or settings.llm_max_output_tokens,
                    )
                logger.exception("NVIDIA LLM invocation failed for schema %s", schema.__name__)
                raise
        if last_nvidia_exc is not None:
            raise last_nvidia_exc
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
            method=method,
            temperature=temperature,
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
            if settings.railway_llm_base_url and _is_rotatable_error(exc):
                logger.warning(
                    "[RAILWAY FALLBACK] All Groq keys failed (%s). Falling back to Railway LLM for %s.",
                    type(exc).__name__,
                    schema.__name__,
                )
                print(
                    f"[RAILWAY FALLBACK] 🚂 Groq exhausted; falling back to Railway LLM ({settings.railway_llm_model})...",
                    flush=True,
                )
                return _invoke_railway_structured(
                    schema,
                    system_prompt,
                    user_prompt,
                    base_url=settings.railway_llm_base_url,
                    api_key=settings.railway_llm_api_key,
                    model_name=settings.railway_llm_model,
                    max_tokens=max_tokens or settings.llm_max_output_tokens,
                )
            logger.exception("LLM agent invocation failed for schema %s", schema.__name__)
            raise

    if settings.railway_llm_base_url:
        print(
            f"[RAILWAY FALLBACK] 🚂 Using Railway LLM ({settings.railway_llm_model})...",
            flush=True,
        )
        return _invoke_railway_structured(
            schema,
            system_prompt,
            user_prompt,
            base_url=settings.railway_llm_base_url,
            api_key=settings.railway_llm_api_key,
            model_name=settings.railway_llm_model,
            max_tokens=max_tokens or settings.llm_max_output_tokens,
        )

    if last_exc is not None:
        raise last_exc
    raise RuntimeError("No Groq API keys available.")
