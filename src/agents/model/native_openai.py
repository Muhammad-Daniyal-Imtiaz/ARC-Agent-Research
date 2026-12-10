"""Model requests using the native OpenAI SDK."""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import openai
from agents.model.retries import (
    log_model_event, model_idle_timeout_seconds, model_max_retries,
    model_timeout_seconds, model_total_timeout_seconds, retry_model_call,
    without_sdk_retries,
)

from agents.model.openai_api_adapter import (
    normalize_model_api_exception, resolve_openai_adapter_config,
)


class NativeOpenAIModel:
    def __init__(self, model_name: str, *, api_mode: str | None = None):
        self.config = resolve_openai_adapter_config(model_name=model_name, api_mode=api_mode)

    async def generate(self, messages: list[dict[str, Any]], *, stage: str = "MODEL",
                       workspace_root: str | Path | None = None) -> str:
        config = self.config
        timeout = model_timeout_seconds()
        retries = model_max_retries()
        attempt_count = {"n": 0}

        def client_kwargs() -> dict[str, Any]:
            # Retries and timeouts are owned by retry_model_call so every attempt
            # is logged and bounded; the SDK must not retry secretly underneath
            # it. Each attempt also gets a new client, and therefore a new
            # connection pool: a request cancelled by the watchdog can leave a
            # half-open keep-alive socket behind, and reusing that socket makes
            # the retry hang for its whole timeout instead of reaching a healthy
            # backend.
            attempt_count["n"] += 1
            log_model_event(
                f"attempt {attempt_count['n']}: opening a fresh connection",
                stage=stage, workspace_root=str(workspace_root) if workspace_root else None)
            kwargs: dict[str, Any] = {"max_retries": 0, "timeout": timeout}
            if config.api_key:
                kwargs["api_key"] = config.api_key
            if config.base_url:
                kwargs["base_url"] = config.base_url
            # Use the SDK transport directly, including its HTTPX2 implementation
            # when installed.
            transport = getattr(openai, "DefaultAsyncHttpx2Client", openai.DefaultAsyncHttpxClient)
            kwargs["http_client"] = transport()
            return kwargs

        started = time.monotonic()
        log_root = str(workspace_root) if workspace_root else None
        log_model_event(
            f"request start model={config.model_name} mode={config.api_mode} "
            f"attempts={retries + 1} per_attempt_timeout={timeout:g}s "
            f"idle_timeout={model_idle_timeout_seconds():g}s "
            f"total_timeout={model_total_timeout_seconds():g}s",
            stage=stage, workspace_root=log_root)
        try:
            effort = os.getenv("ARC_OPENAI_REASONING_EFFORT", "").strip()
            if config.api_mode == "chat_completions":
                options: dict[str, Any] = {}
                if effort:
                    options["reasoning_effort"] = effort
                if os.getenv("ARC_OPENAI_DISABLE_THINKING", "").lower() in {"1", "true", "yes"}:
                    options["extra_body"] = {"thinking": {"type": "disabled"}}
                request = dict(model=config.model_name, messages=messages, stream=True, **options)
                log_path = _log_input(stage, workspace_root, request, config.api_mode, config.base_url)

                async def chat_attempt() -> dict[str, Any]:
                    async with openai.AsyncOpenAI(**client_kwargs()) as client:
                        return await _stream_chat_completion(
                            client, request, stage=stage, workspace_root=log_root)

                response = await retry_model_call(
                    chat_attempt, stage=stage, workspace_root=log_root)
                _log_output(log_path, response, stage=stage)
                choices = response.get("choices") or []
                if not choices:
                    raise ValueError("Model returned no chat completion choices")
                message = choices[0].get("message") or {}
                if message.get("refusal"):
                    raise ValueError(f"Model refused the request: {message['refusal']}")
                if choices[0].get("finish_reason") == "length":
                    raise ValueError(f"Model output truncated (finish_reason=length); inspect {log_path}")
                if not message.get("content"):
                    raise ValueError(f"Model returned empty content; inspect {log_path}")
                log_model_event(
                    f"request complete in {time.monotonic() - started:.1f}s",
                    stage=stage, workspace_root=log_root)
                return message["content"]
            options = {"reasoning": {"effort": effort}} if effort else {}
            request = dict(model=config.model_name, input=messages, stream=False, **options)
            log_path = _log_input(stage, workspace_root, request, config.api_mode, config.base_url)

            async def responses_attempt() -> Any:
                async with openai.AsyncOpenAI(**client_kwargs()) as client:
                    return await client.responses.create(**request)

            response = await retry_model_call(
                responses_attempt, stage=stage, workspace_root=log_root)
            _log_output(log_path, response, stage=stage)
            if isinstance(response, str):
                log_model_event(
                    f"request complete in {time.monotonic() - started:.1f}s",
                    stage=stage, workspace_root=log_root)
                return _sse_text(response)
            if response.status == "incomplete":
                raise ValueError(f"Model output incomplete: {response.incomplete_details}; inspect {log_path}")
            if not response.output_text:
                raise ValueError(f"Model returned empty output; inspect {log_path}")
            log_model_event(
                f"request complete in {time.monotonic() - started:.1f}s",
                stage=stage, workspace_root=log_root)
            return response.output_text
        except Exception as exc:
            wrapped = normalize_model_api_exception(exc, api_mode=config.api_mode, model=config.model_name)
            if wrapped is exc:
                raise
            raise wrapped from exc


async def _stream_chat_completion(client: Any, request: dict[str, Any], *, stage: str,
                                  workspace_root: str | None) -> dict[str, Any]:
    """Consume a streamed chat completion and rebuild the equivalent completion payload.

    The gateway does not hold a silent non-streaming connection open until a long
    generation finishes: the request keeps generating (and billing) while the
    client receives nothing, then the body never arrives. Streaming keeps bytes
    flowing from the first token, so multi-minute write batches survive, and the
    first-token log line makes a genuinely stalled generation visible.

    The idle watchdog cancels an attempt that produces no bytes for
    ``ARC_MODEL_IDLE_TIMEOUT_SECONDS``. Only the idle window is short; a stream
    that is still producing tokens may run until the per-attempt timeout.
    """
    payload = dict(request)
    payload["stream"] = True
    payload["stream_options"] = {"include_usage": True}
    started = time.monotonic()
    idle = model_idle_timeout_seconds()
    pieces: list[str] = []
    first_token_at: float | None = None
    finish_reason: str | None = None
    model = payload.get("model")
    usage: dict[str, Any] = {}
    refusal: str | None = None
    chunks = 0
    reasoning_chars = 0
    last_progress = started

    async def open_stream(body: dict[str, Any]) -> Any:
        """Wait for the response headers, bounded by the idle deadline."""
        create = client.chat.completions.create(**body)
        if idle > 0:
            return await asyncio.wait_for(create, timeout=idle)
        return await create

    try:
        stream = await open_stream(payload)
    except openai.BadRequestError:
        # Some compatible gateways reject stream_options; keep streaming, skip usage.
        payload.pop("stream_options", None)
        log_model_event(
            "gateway rejected stream_options; streaming without usage reporting",
            stage=stage, workspace_root=workspace_root, status="warning")
        stream = await open_stream(payload)
    except (TimeoutError, asyncio.TimeoutError) as exc:
        raise TimeoutError(
            f"no response headers within {idle:g}s; the gateway never started "
            f"delivering this request") from exc
    iterator = stream.__aiter__()
    while True:
        try:
            if idle > 0:
                chunk = await asyncio.wait_for(iterator.__anext__(), timeout=idle)
            else:
                chunk = await iterator.__anext__()
        except StopAsyncIteration:
            break
        except (TimeoutError, asyncio.TimeoutError) as exc:
            received = len("".join(pieces))
            raise TimeoutError(
                f"stream stalled: no data for {idle:g}s after {received} char(s) "
                f"and {time.monotonic() - started:.1f}s") from exc
        data = chunk.model_dump(mode="json") if hasattr(chunk, "model_dump") else chunk
        if not isinstance(data, dict):
            continue
        model = data.get("model") or model
        if data.get("usage"):
            usage = data["usage"]
        for choice in data.get("choices") or []:
            delta = choice.get("delta") or {}
            if delta.get("refusal"):
                refusal = delta["refusal"]
            reasoning = delta.get("reasoning_content") or delta.get("reasoning")
            if isinstance(reasoning, str) and reasoning:
                reasoning_chars += len(reasoning)
            text = delta.get("content")
            if text:
                if first_token_at is None:
                    first_token_at = time.monotonic()
                    log_model_event(
                        f"first streamed token after {first_token_at - started:.1f}s "
                        f"(streaming keeps the connection alive during long generations)",
                        stage=stage, workspace_root=workspace_root)
                pieces.append(text)
            if choice.get("finish_reason"):
                finish_reason = choice["finish_reason"]
        chunks += 1
        now = time.monotonic()
        if now - last_progress >= 60.0:
            # Reasoning models stream thinking deltas long before the first answer
            # character, so silence in the content stream is not a stalled socket.
            last_progress = now
            log_model_event(
                f"stream progress: {len(''.join(pieces))} content char(s), "
                f"{reasoning_chars} reasoning char(s), {chunks} chunk(s), "
                f"{now - started:.0f}s elapsed",
                stage=stage, workspace_root=workspace_root)
    content = "".join(pieces)
    if finish_reason is None:
        # A dropped stream ends without finish_reason. Treat that as a transport
        # failure so the retry policy can try again instead of trusting half JSON.
        stripped = content.rstrip()
        if not stripped.endswith(("]", "}")):
            raise TimeoutError(
                f"streamed response ended without finish_reason after {time.monotonic() - started:.1f}s "
                f"({len(content)} chars received)")
    return {
        "object": "chat.completion",
        "model": model,
        "choices": [{"index": 0, "finish_reason": finish_reason,
                     "message": {"role": "assistant", "content": content, "refusal": refusal}}],
        "usage": usage,
    }


def _sse_text(payload: str) -> str:
    """Compatibility for gateways returning SSE despite stream=False."""
    completed: dict[int, str] = {}
    deltas: dict[int, str] = {}
    for line in payload.splitlines():
        if not line.startswith("data:"):
            continue
        try:
            event = json.loads(line[5:].strip())
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("type")
        index = event.get("output_index", 0)
        if kind == "response.output_text.done":
            completed[index] = event.get("text", "")
        elif kind == "response.output_text.delta":
            deltas[index] = deltas.get(index, "") + event.get("delta", "")
        elif kind in {"error", "response.failed"}:
            raise ValueError(f"Responses API failed: {event.get('error') or event.get('response', {}).get('error')}")
    return "".join(completed.get(index, deltas.get(index, "")) for index in sorted(completed.keys() | deltas.keys()))


def _log_input(stage: str, workspace_root: str | Path | None,
               request: dict[str, Any], api_mode: str, base_url: str = "") -> Path:
    """Persist the complete final input before dispatch, including failed requests."""
    root = Path(workspace_root or os.getenv("ARC_WORKSPACE_ROOT") or Path.cwd()).expanduser().resolve()
    directory = root / ".arc" / "model_inputs"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    label = re.sub(r"[^\w.-]+", "_", stage).strip("._")[:120] or "MODEL"
    # Exclusive creation also prevents overwrites on concurrent calls.
    suffix = 0
    while True:
        path = directory / f"{stamp}_{label}{'_' + str(suffix) if suffix else ''}.log"
        try:
            stream = path.open("x", encoding="utf-8")
            break
        except FileExistsError:
            suffix += 1
    with stream:
        metadata = {"stage": stage, "timestamp_utc": stamp, "api_mode": api_mode,
                    "base_url": base_url,
                    "parameters": {key: value for key, value in request.items() if key not in {"messages", "input"}}}
        stream.write(json.dumps(metadata, ensure_ascii=False, indent=2, default=str) + "\n")
        for index, message in enumerate(request.get("messages", request.get("input", [])), 1):
            stream.write(f"\n===== MESSAGE {index}: {message.get('role', 'unknown')} =====\n")
            content = message.get("content", "")
            stream.write(content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, indent=2))
            stream.write("\n")
    return path


def _log_output(path: Path, response: Any, *, stage: str) -> None:
    """Keep raw output, finish reason and usage next to its exact input."""
    from agents.model.usage import record_model_usage
    record_model_usage(response, stage=stage, workspace_root=path.parent.parent.parent)
    payload = response.model_dump(mode="json") if hasattr(response, "model_dump") else response
    with path.open("a", encoding="utf-8") as stream:
        stream.write("\n===== MODEL OUTPUT =====\n")
        stream.write(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n")


async def generate_text(model: Any, messages: list[dict[str, Any]], *, stage: str = "MODEL",
                        workspace_root: str | Path | None = None) -> str:
    if isinstance(model, NativeOpenAIModel):
        return await model.generate(messages, stage=stage, workspace_root=workspace_root)
    # Preserve explicitly injected model objects (e.g. application integrations).
    log_path = _log_input(stage, workspace_root, {"model": getattr(model, "model_name", type(model).__name__),
                                     "messages": messages}, "injected")
    model = without_sdk_retries(model)
    log_root = str(workspace_root) if workspace_root else None
    response = await retry_model_call(
        lambda: model.ainvoke(messages),
        stage=stage, workspace_root=log_root)
    _log_output(log_path, response, stage=stage)
    content = response.content
    if isinstance(content, str):
        return content
    return "\n".join(block if isinstance(block, str) else block.get("text", "")
                     for block in content if isinstance(block, (str, dict)))
