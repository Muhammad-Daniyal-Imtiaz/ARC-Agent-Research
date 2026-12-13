"""One retry policy for model requests, independent of code/protocol repairs."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Awaitable, Callable, TypeVar

from openai import APIConnectionError, APIStatusError

# Reasoning models can spend several minutes producing one large write batch, so
# the per-attempt default must cover a slow-but-healthy answer, not just a dead
# socket. The slowest healthy call in the validated Keep run took 799s, so the
# ceiling sits at 1800s; a genuinely dead stream is still caught by the idle
# watchdog long before this value matters. The total budget is derived from this
# value and the retry count below.
DEFAULT_MODEL_TIMEOUT_SECONDS = 1800.0
# A streamed response either starts delivering promptly or never delivers at all:
# every successful attempt in this project finished within 236s, while every
# stalled attempt stayed completely silent until the watchdog killed it. A short
# idle deadline therefore turns a dead worker into a cheap retry instead of a
# full per-attempt wait, without truncating a slow-but-live stream.
DEFAULT_MODEL_IDLE_TIMEOUT_SECONDS = 300.0
DEFAULT_MODEL_MAX_RETRIES = 3
DEFAULT_MODEL_RETRY_BACKOFF_SECONDS = 2.0
DEFAULT_MODEL_RETRY_BACKOFF_MAX_SECONDS = 30.0
Result = TypeVar("Result")


def _env_number(name: str, default: float, *, minimum: float, maximum: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        logging.getLogger(__name__).warning(
            "%s=%r is not numeric; using default %s", name, raw, default)
        return default
    if not minimum <= value <= maximum:
        logging.getLogger(__name__).warning(
            "%s=%s is outside [%s, %s]; using default %s", name, value, minimum, maximum, default)
        return default
    return value


def model_timeout_seconds() -> float:
    """Per-attempt model request timeout; bounds every single transport attempt."""
    return _env_number(
        "ARC_MODEL_TIMEOUT_SECONDS", DEFAULT_MODEL_TIMEOUT_SECONDS, minimum=1.0, maximum=14400.0)


def model_idle_timeout_seconds() -> float:
    """Maximum silence tolerated inside one attempt (no headers, no stream data).

    ``0`` disables the idle watchdog and leaves only the per-attempt timeout.
    """
    return _env_number(
        "ARC_MODEL_IDLE_TIMEOUT_SECONDS", DEFAULT_MODEL_IDLE_TIMEOUT_SECONDS,
        minimum=0.0, maximum=3600.0)


def model_total_timeout_seconds() -> float:
    """Wall-clock budget for one logical model request, including all retries.

    When no explicit total is configured, derive it from the attempt policy so
    every allowed attempt gets a full per-attempt window. A fixed default that
    was smaller than ``attempts * per_attempt`` silently collapsed retries (for
    example 900s total with 300s attempts allowed only 3 of 4 attempts and cut
    the last one short).
    """
    configured = os.getenv("ARC_MODEL_TOTAL_TIMEOUT_SECONDS", "").strip()
    if configured:
        try:
            value = float(configured)
        except ValueError:
            value = -1.0
        if 1.0 <= value <= 43200.0:
            return value
        logging.getLogger(__name__).warning(
            "ARC_MODEL_TOTAL_TIMEOUT_SECONDS=%r is not a valid 1..43200 value; "
            "deriving the budget from the attempt policy", configured)
    attempts = model_max_retries() + 1
    backoff = sum(retry_backoff_seconds(index) for index in range(attempts - 1))
    return model_timeout_seconds() * attempts + backoff


def model_max_retries() -> int:
    """Retries after the first attempt for timeout/connection/429/5xx failures."""
    return int(_env_number(
        "ARC_MODEL_MAX_RETRIES", DEFAULT_MODEL_MAX_RETRIES, minimum=0, maximum=20))


def retry_backoff_seconds(attempt: int) -> float:
    base = _env_number(
        "ARC_MODEL_RETRY_BACKOFF_SECONDS", DEFAULT_MODEL_RETRY_BACKOFF_SECONDS,
        minimum=0.0, maximum=60.0)
    cap = _env_number(
        "ARC_MODEL_RETRY_BACKOFF_MAX_SECONDS", DEFAULT_MODEL_RETRY_BACKOFF_MAX_SECONDS,
        minimum=base, maximum=300.0)
    return min(base * (2 ** attempt), cap)


def retryable_model_error(exc: BaseException) -> bool:
    # asyncio.wait_for raises TimeoutError with the cancelled inner task attached
    # as __cause__; the timeout itself is the retryable signal.
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return True
    original = getattr(exc, "original", None) or exc.__cause__ or exc
    if isinstance(original, (TimeoutError, asyncio.TimeoutError, APIConnectionError)):
        return True
    return isinstance(original, APIStatusError) and (
        original.status_code in {408, 409, 429} or original.status_code >= 500)


def _retry_after_seconds(exc: BaseException) -> float | None:
    original = getattr(exc, "original", None) or exc.__cause__ or exc
    response = getattr(original, "response", None)
    headers = getattr(response, "headers", None)
    if not headers:
        return None
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        return None


def log_model_event(
    message: str,
    *,
    stage: str = "MODEL",
    workspace_root: str | None = None,
    status: str | None = None,
) -> None:
    """Write model lifecycle events to the workspace debug log and terminal."""
    try:
        from core.cli import cli_log
        cli_log("Model", f"{stage}: {message}", status, workspace_root=workspace_root)
    except Exception:  # never let diagnostics break a model request
        logging.getLogger(__name__).log(
            logging.ERROR if status == "error" else logging.INFO, "%s: %s", stage, message)


async def retry_model_call(
    call: Callable[[], Awaitable[Result]],
    *,
    stage: str = "MODEL",
    workspace_root: str | None = None,
    max_retries: int | None = None,
    attempt_timeout: float | None = None,
    total_timeout: float | None = None,
) -> Result:
    """Run a model transport call with an explicit per-attempt and total watchdog."""
    retries = model_max_retries() if max_retries is None else max(0, int(max_retries))
    per_attempt = model_timeout_seconds() if attempt_timeout is None else max(0.0, float(attempt_timeout))
    total = model_total_timeout_seconds() if total_timeout is None else max(0.0, float(total_timeout))
    loop = asyncio.get_running_loop()
    deadline = loop.time() + total
    for attempt in range(retries + 1):
        remaining = deadline - loop.time()
        if remaining <= 0:
            message = f"model request exceeded total timeout of {total:g}s before attempt {attempt + 1}"
            log_model_event(message, stage=stage, workspace_root=workspace_root, status="error")
            raise TimeoutError(message)
        budget = min(per_attempt, remaining) if per_attempt > 0 else remaining
        started = time.monotonic()
        try:
            if budget > 0:
                return await asyncio.wait_for(call(), timeout=budget)
            return await call()
        except Exception as exc:
            elapsed = time.monotonic() - started
            retryable = retryable_model_error(exc)
            detail = f"{type(exc).__name__}: {str(exc)}".replace("\n", " ")[:600]
            if not retryable:
                log_model_event(
                    f"request failed after {elapsed:.1f}s (non-retryable): {detail}",
                    stage=stage, workspace_root=workspace_root, status="error")
                raise
            if attempt == retries:
                log_model_event(
                    f"request failed after {attempt + 1} attempt(s) and {elapsed:.1f}s "
                    f"(retry budget exhausted): {detail}",
                    stage=stage, workspace_root=workspace_root, status="error")
                raise
            delay = _retry_after_seconds(exc)
            if delay is None:
                delay = retry_backoff_seconds(attempt)
            remaining = deadline - loop.time()
            if remaining <= 0:
                message = f"model request exceeded total timeout of {total:g}s after attempt {attempt + 1}"
                log_model_event(message, stage=stage, workspace_root=workspace_root, status="error")
                raise TimeoutError(message) from exc
            delay = min(delay, remaining)
            log_model_event(
                f"request attempt {attempt + 1}/{retries + 1} failed after {elapsed:.1f}s; "
                f"retrying in {delay:.1f}s: {detail}",
                stage=stage, workspace_root=workspace_root, status="warning")
            await asyncio.sleep(delay)
    raise AssertionError("Unreachable")


def without_sdk_retries(model: Any) -> Any:
    """Disable retries on injected clients to avoid multiplying retry attempts."""
    if not hasattr(model, "model_copy") or not hasattr(model, "max_retries"):
        return model
    updates: dict[str, Any] = {"max_retries": 0}
    for name in ("root_client", "root_async_client"):
        client = getattr(model, name, None)
        if client is not None and hasattr(client, "with_options"):
            client = client.with_options(max_retries=0)
            updates[name] = client
            updates["async_client" if name == "root_async_client" else "client"] = client.chat.completions
    return model.model_copy(update=updates)
