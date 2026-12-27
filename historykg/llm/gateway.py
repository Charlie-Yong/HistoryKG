"""DeepSeek JSON requests, isolated caches and bounded, fully recorded retries."""

from __future__ import annotations

import contextlib
import contextvars
import copy
import datetime as dt
import hashlib
import itertools
import json
import math
import os
import tempfile
import time
import tomllib
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from .budget import BudgetBlocked, BudgetLedger
from .pricing import quote_usage

TASKS = {"extract", "answer", "reference", "judge"}
RATES = {"deepseek-flash": (2, 8), "deepseek-v4-pro": (9, 27)}


BAILIAN_FLASH = "bailian/deepseek-v4.1-flash-1017"
BAILIAN_FLASH_1214 = "bailian/deepseek-v4.1-flash-1214"
BAILIAN_FLASH_ROUTES = frozenset({BAILIAN_FLASH, BAILIAN_FLASH_1214})
OPENAI_COMPATIBLE = "openai_compatible"
_RUNTIME_API_KEY: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "historykg_runtime_api_key", default=None
)


@contextlib.contextmanager
def runtime_api_key(api_key: str | None):
    """Bind a user-provided API key in memory only for the active request scope."""
    cleaned = (api_key or "").strip() or None
    token = _RUNTIME_API_KEY.set(cleaned)
    try:
        yield
    finally:
        _RUNTIME_API_KEY.reset(token)


def _normalize_openai_base_url(base_url: str) -> str:
    cleaned = (base_url or "").strip().rstrip("/")
    parsed = urlsplit(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("自定义模型接口地址必须以 http:// 或 https:// 开头。")
    if parsed.username or parsed.password:
        raise ValueError("接口地址中不能包含凭据，请使用 API Key 单独输入。")
    return cleaned


def transient_error(attempt: dict) -> str | None:
    """Classify new and legacy attempt records without inspecting provider text."""
    status, error = attempt.get("http_status"), attempt.get("error", "")
    if status == 408 or (status is None and error in {
        "TimeoutException", "ConnectTimeout", "ReadTimeout", "WriteTimeout", "PoolTimeout",
    }):
        return "timeout"
    if status == 429 or (isinstance(status, int) and 500 <= status < 600):
        return "http"
    if attempt.get("transient") or (status is None and error in {
        "ConnectError", "ReadError", "WriteError", "CloseError", "NetworkError",
        "RemoteProtocolError", "ProxyError", "TransportError",
    }):
        return "network"
    return None


def _retry_deadline(value: str) -> float:
    try:
        seconds = float(value)
        return time.time() + max(0, seconds) if math.isfinite(seconds) else 0
    except ValueError:
        try:
            return parsedate_to_datetime(value).timestamp()
        except (ValueError, TypeError, OverflowError):
            return 0


def bailian_connection():
    settings_path = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
    with settings_path.open("rb") as stream:
        settings = tomllib.load(stream)["model_providers"]["magpie"]
    base = settings["base_url"].rstrip("/")
    parsed = urlsplit(base)
    if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or not parsed.port:
        raise ValueError("百炼问答需要本机已配置的 Codex 中转。")
    headers = {**settings.get("http_headers", {}),
               "Authorization": "Bearer " + settings["experimental_bearer_token"]}
    return base + "/chat/completions", headers


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def _cache_path(path: Path) -> Path:
    """Leave room for per-attempt files and atomic temporary names on Windows."""
    if os.name != "nt":
        return path
    name = os.path.abspath(path)
    if name.startswith(("\\\\?\\", "\\\\.\\")) or len(name.encode("utf-16-le")) < 2 * 230:
        return path
    if name.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + name[2:])
    return Path("\\\\?\\" + name)


def save_json(path: Path, value: Any) -> None:
    path = _cache_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=path.name + ".", delete=False
    ) as stream:
        stream.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
        temporary = Path(stream.name)
    temporary.replace(path)


def now() -> str:
    return dt.datetime.now(dt.UTC).isoformat()


def _schema_check(value: Any, schema: dict, root: dict | None = None) -> None:
    """Check the JSON-schema subset used by task outputs (no silent repair)."""
    root = schema if root is None else root
    if "$ref" in schema:
        reference = schema["$ref"]
        if not reference.startswith("#/$defs/"):
            raise ValueError("Only local $defs output schema references are supported")
        return _schema_check(value, root["$defs"][reference.removeprefix("#/$defs/")], root)
    if "anyOf" in schema:
        for branch in schema["anyOf"]:
            try:
                _schema_check(value, branch, root)
                break
            except ValueError:
                continue
        else:
            raise ValueError("output_schema anyOf mismatch")
    kind = schema.get("type")
    types = {
        "object": dict,
        "array": list,
        "string": str,
        "null": type(None),
        "integer": int,
        "number": (int, float),
        "boolean": bool,
    }
    choices = kind if isinstance(kind, list) else [kind] if kind else []
    if choices and not any(
        isinstance(value, types[t])
        and (t not in {"integer", "number"} or not isinstance(value, bool))
        for t in choices
    ):
        raise ValueError("output_schema type mismatch")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError("output_schema enum mismatch")
    if isinstance(value, dict):
        if set(schema.get("required", [])) - value.keys():
            raise ValueError("output_schema missing required fields")
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False and value.keys() - props.keys():
            raise ValueError("output_schema unexpected fields")
        for key in value.keys() & props.keys():
            _schema_check(value[key], props[key], root)
    if isinstance(value, list) and "items" in schema:
        for item in value:
            _schema_check(item, schema["items"], root)
    if isinstance(value, list) and len(value) < schema.get("minItems", 0):
        raise ValueError("output_schema missing required array items")
    if isinstance(value, str) and len(value) < schema.get("minLength", 0):
        raise ValueError("output_schema empty string")


class InputTooLarge(ValueError):
    """The serialized request would exceed the configured input byte limit."""


def prepare_request(
    *,
    task: str,
    dataset_id: str,
    payload: dict,
    config: dict,
    prompt: str,
    prompt_version: str,
    output_schema: dict,
    output_root: str | Path,
    repeat_index: int = 0,
    persist: bool = True,
) -> dict:
    if task not in TASKS or not dataset_id or repeat_index < 0:
        raise ValueError("非法模型任务、dataset_id或repeat_index。")
    root = Path(output_root).resolve()
    private = task in {"reference", "judge"}
    if private and "private_test" not in root.parts:
        raise ValueError("reference/judge必须显式写入P6控制的private_test路径。")
    if not private and "private_test" in root.parts:
        raise ValueError("生产任务不能读写P6 private_test缓存。")
    provider = config.get("provider", "deepseek")
    model = str(config.get("model_id", "deepseek-flash")).strip()
    custom_openai = provider == OPENAI_COMPATIBLE
    if custom_openai:
        if task not in {"extract", "answer"}:
            raise ValueError("自定义兼容通道仅适用于抽取和问答任务。")
        if not model:
            raise ValueError("模型名称不能为空。")
        base_url = _normalize_openai_base_url(str(config.get("base_url") or ""))
    elif model not in RATES or provider != "deepseek":
        raise ValueError("本通道仅支持已核价的DeepSeek型号。")
    thinking = config.get("thinking", "disabled")
    if thinking not in {"disabled", "enabled"}:
        raise ValueError("thinking必须显式为disabled/enabled。")
    max_tokens = config.get("max_output_tokens", 4096)
    retries = config.get("max_retries", 2)
    if not isinstance(max_tokens, int) or not 1 <= max_tokens <= 393216:
        raise ValueError("max_output_tokens超出支持范围。")
    if retries not in {0, 1, 2}:
        raise ValueError("正式重试最多2次。")
    messages = [
        {
            "role": "system",
            "content": prompt
            + "\nReturn only one JSON object matching this schema:\n"
            + canonical(output_schema),
        },
        {"role": "user", "content": canonical(payload)},
    ]
    if custom_openai:
        body = {
            "model": model,
            "messages": messages,
            "stream": False,
            "response_format": {"type": "json_object"},
            "max_tokens": max_tokens,
            "temperature": config.get("temperature", 0),
        }
    else:
        body = {
            "model": model,
            "messages": messages,
            "stream": False,
            "response_format": {"type": "json_object"},
            "thinking": {"type": thinking},
            "max_tokens": max_tokens,
            "temperature": config.get("temperature", 0),
        }
        if thinking == "enabled":
            body["reasoning_effort"] = config.get("reasoning_effort", "low")
        elif config.get("route") in BAILIAN_FLASH_ROUTES:
            body["reasoning_effort"] = "none"
    input_bytes = len(canonical(messages).encode("utf-8"))
    if input_bytes > config.get("max_input_bytes", 200_000):
        raise InputTooLarge("模型输入超过已配置字节上限，禁止静默截断。")
    actual_config = {
        "provider": OPENAI_COMPATIBLE if custom_openai else "deepseek",
        "model_id": model,
        "visible_version": config.get("visible_version", "unknown"),
        "thinking": "disabled" if custom_openai else thinking,
        "max_output_tokens": max_tokens,
        "max_output_field": "max_tokens",
        "max_retries": retries,
        "retry_validation_feedback": True,
        "max_input_bytes": config.get("max_input_bytes", 200_000),
        "timeout_seconds": config.get("timeout_seconds", 90),
        "parameters": {k: v for k, v in body.items() if k != "messages"},
    }
    if custom_openai:
        actual_config["base_url"] = base_url
    elif config.get("route") is not None:
        if (
            task not in {"extract", "answer"}
            or model != "deepseek-flash"
            or config["route"] not in BAILIAN_FLASH_ROUTES
        ):
            raise ValueError("未识别的问答模型通道。")
        actual_config["route"] = config["route"]
    identity = {
        "task": task,
        "dataset_id": dataset_id,
        "input": payload,
        "config": actual_config,
        "prompt": prompt,
        "prompt_version": prompt_version,
        "output_schema": output_schema,
        "repeat_index": repeat_index,
    }
    run_id = digest(identity)
    # Never use a caller-supplied dataset identifier as a path segment.
    directory = _cache_path(root / digest(dataset_id) / task / run_id)
    request = {
        "run_id": run_id,
        "task": task,
        "dataset_id": dataset_id,
        "input_hash": digest(payload),
        "config": actual_config,
        "prompt_version": prompt_version,
        "output_schema": output_schema,
        "repeat_index": repeat_index,
        "body": body,
        "input_token_upper_bound": input_bytes + 4096,
        "output_directory": str(directory),
        "prepared_at": now(),
    }
    path = directory / "request.json"
    if persist and not path.exists():
        save_json(path, request)
    return request


@contextlib.contextmanager
def _run_lock(directory: Path):
    """OS releases this per-run lock when a worker exits, including an abrupt exit."""
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "run.lock").open("a+b") as stream:
        if stream.seek(0, 2) == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        acquired = False
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except OSError:
            pass
        try:
            yield acquired
        finally:
            if acquired:
                if os.name == "nt":
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def run_request(
    request: dict, *, budget: dict, transport: httpx.BaseTransport | None = None, validator=None
) -> dict:
    with _run_lock(Path(request["output_directory"])) as acquired:
        if not acquired:
            return {
                "status": "blocked",
                "run_id": request["run_id"],
                "new_requests": 0,
                "cache_hit": False,
                "error": "same_run_in_progress",
                "attempts": [],
            }
        return _run_locked(request, budget=budget, transport=transport, validator=validator)


def _run_locked(
    request: dict, *, budget: dict, transport: httpx.BaseTransport | None = None, validator=None
) -> dict:
    directory = Path(request["output_directory"])
    result_path = directory / "result.json"
    retry_from = 0
    if result_path.exists():
        cached = json.loads(result_path.read_text(encoding="utf-8"))
        previous_attempts = cached["attempts"]
        if cached["status"] == "failed" and previous_attempts and transient_error(
            previous_attempts[-1]
        ):
            retry_from = len(previous_attempts)
        else:
            return {
                **cached,
                "cache_hit": True,
                "new_requests": 0,
                "usage": {**cached.get("usage", {}), "new_charge_upper_cny": 0},
            }
    custom_openai = request["config"].get("provider") == OPENAI_COMPATIBLE
    bailian_route = request["config"].get("route")
    local_bailian = (not custom_openai) and bailian_route in BAILIAN_FLASH_ROUTES
    if custom_openai:
        base = _normalize_openai_base_url(str(request["config"].get("base_url") or ""))
        endpoint = base if base.endswith("/chat/completions") else base + "/chat/completions"
        runtime_key = _RUNTIME_API_KEY.get()
        if not runtime_key and "deepseek.com" in (urlsplit(endpoint).hostname or "").lower():
            runtime_key = os.environ.get("DEEPSEEK_API_KEY")
        if not runtime_key:
            return {
                "status": "blocked",
                "run_id": request["run_id"],
                "cache_hit": False,
                "new_requests": 0,
                "error": "missing_api_key",
                "attempts": [],
            }
        headers = {"Authorization": "Bearer " + runtime_key}
    elif local_bailian:
        try:
            endpoint, headers = bailian_connection()
        except (FileNotFoundError, KeyError, ValueError):
            return {
                "status": "blocked",
                "run_id": request["run_id"],
                "cache_hit": False,
                "new_requests": 0,
                "error": "missing_api_key",
                "attempts": [],
            }
    elif os.environ.get("DEEPSEEK_API_KEY"):
        endpoint = "https://api.deepseek.com/chat/completions"
        headers = {"Authorization": "Bearer " + os.environ["DEEPSEEK_API_KEY"]}
    else:
        return {
            "status": "blocked",
            "run_id": request["run_id"],
            "cache_hit": False,
            "new_requests": 0,
            "error": "missing_deepseek_api_key",
            "attempts": [],
        }
    provider_balance = budget.get("mode") == "provider_balance"
    if provider_balance and request["task"] not in {"extract", "answer"}:
        raise ValueError("余额模式仅适用于试跑抽取和问答")
    ledger = BudgetLedger(
        budget["ledger_path"], budget.get("approved_cny"), provider_balance=provider_balance,
    )
    in_rate, out_rate = RATES.get(request["body"]["model"], (2, 8))
    upper = request["input_token_upper_bound"] * in_rate + request["body"]["max_tokens"] * out_rate
    attempts = []
    current_charge = 0
    result = {
        "status": "failed",
        "run_id": request["run_id"],
        "cache_hit": False,
        "new_requests": 0,
        "attempts": attempts,
        "parsed": None,
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "known_usage_attempts": 0},
    }
    consumed = 0
    max_attempts = request["config"]["max_retries"] + 1
    for index in itertools.count():
        if consumed >= max_attempts:
            break
        attempt_id = request["run_id"] + f":{index}"
        attempt_dir = directory / "attempts" / str(index)
        previous = ledger.attempt(attempt_id)
        if previous is not None:
            record_path = attempt_dir / "record.json"
            if record_path.exists():
                record = json.loads(record_path.read_text(encoding="utf-8"))
            else:
                if previous["state"] == "reserved":
                    ledger.settle(attempt_id, None, previous["usage_json"] or "null")
                record = {
                    "attempt_id": attempt_id,
                    "status": "failed",
                    "error": "interrupted_before_attempt_record",
                    "usage": json.loads(previous["usage_json"] or "null"),
                    "charged_micro_cny": previous["charged"],
                    "finished_at": now(),
                }
                save_json(record_path, record)
            attempts.append(record)
            if record.get("http_status") == 402 or previous["state"] == "rejected":
                continue  # A provider refusal is not a completed model attempt.
            consumed += index >= retry_from
            usage = record.get("usage") or {}
            if all(
                isinstance(usage.get(k), int) and usage[k] >= 0
                for k in ("prompt_tokens", "completion_tokens")
            ):
                result["usage"]["known_usage_attempts"] += 1
                for key in ("prompt_tokens", "completion_tokens"):
                    result["usage"][key] += usage[key]
            if record["status"] == "ok":
                result.update(
                    status="ok",
                    parsed=json.loads((attempt_dir / "parsed.json").read_text(encoding="utf-8")),
                )
                break
            continue
        if attempts and (deadline := attempts[-1].get("retry_not_before")):
            wait = deadline - time.time()
            if wait > 10:
                result.update(status="blocked", error="retry_after_pending")
                break
            if wait > 0:
                time.sleep(wait)
        attempt_body = copy.deepcopy(request["body"])
        if local_bailian:
            attempt_body.update(model=bailian_route,
                                enable_thinking=attempt_body["thinking"]["type"] == "enabled")
        prior = attempts[-1] if attempts else {}
        prior_status = prior.get("http_status")
        if prior.get("error") and isinstance(prior_status, int) and 200 <= prior_status < 300:
            attempt_body["messages"].append(
                {
                    "role": "user",
                    "content": "The previous full JSON response failed validation: "
                    + prior["error"]
                    + ". Return corrected full JSON. Use exact visible quotes; "
                    "disambiguate duplicate quotes using start or neighboring context. "
                    "Do not omit any candidate or reason.",
                }
            )
        added_bytes = max(
            0,
            len(canonical(attempt_body["messages"]).encode("utf-8"))
            - len(canonical(request["body"]["messages"]).encode("utf-8")),
        )
        attempt_upper = upper + added_bytes * in_rate
        try:
            ledger.reserve(attempt_id, request["task"], request["dataset_id"], attempt_upper)
        except BudgetBlocked as exc:
            result.update(status="blocked", error=str(exc))
            break
        record = {
            "attempt_id": attempt_id,
            "started_at": now(),
            "reserved_micro_cny": attempt_upper,
            "status": "failed",
            "usage": None,
            "finish_reason": None,
            "actual_model_id": None,
            "reasoning_tokens": None,
        }
        save_json(
            attempt_dir / "request.json",
            {**request, "body": attempt_body, "attempt_id": attempt_id},
        )
        actual_cost = None
        settlement = None
        provider_rejected = False
        consumed += 1
        retryable = True
        result["new_requests"] += 1
        try:
            # The credential is used only as an in-memory header, never serialized.
            local_host = (urlsplit(endpoint).hostname or "").lower() in {"127.0.0.1", "localhost"}
            with httpx.Client(
                transport=transport, timeout=request["config"]["timeout_seconds"],
                trust_env=not (local_bailian or local_host),
            ) as http:
                response = http.post(
                    endpoint, json=attempt_body, headers=headers,
                )
            record["http_status"] = response.status_code
            record["provider_request_id"] = response.headers.get("x-request-id")
            # Do not retain request headers or exception messages containing credentials.
            save_json(
                attempt_dir / "response.json",
                {"status_code": response.status_code, "body": response.text},
            )
            if response.status_code == 402 or (
                (provider_balance or custom_openai) and response.status_code in {401, 403}
            ):
                provider_rejected = True
                retryable = False
                code = ("provider_balance_exhausted" if response.status_code == 402
                        else "provider_auth_failed")
                record["error"] = code
                result.update(status="blocked", error=code)
            elif (
                request["task"] == "answer"
                and (provider_balance or custom_openai)
                and response.status_code in {400, 404, 422}
            ):
                provider_rejected = True
                retryable = False
                code = f"http_{response.status_code}"
                record["error"] = code
                result.update(status="blocked", error=code)
            elif not response.is_success:
                retryable = transient_error(record) is not None
                record["error"] = f"http_{response.status_code}"
                if retryable and (retry_after := response.headers.get("retry-after")):
                    record["retry_not_before"] = _retry_deadline(retry_after)
            else:
                raw = response.json()
                if not isinstance(raw, dict):
                    raise ValueError("invalid_response_object")
                usage = raw.get("usage", {})
                if not isinstance(usage, dict):
                    raise ValueError("invalid_response_usage")
                record["usage"] = usage
                record["actual_model_id"] = raw.get("model", "unknown")
                details = usage.get("completion_tokens_details")
                if isinstance(details, dict):
                    record["reasoning_tokens"] = details.get("reasoning_tokens")
                if all(
                    isinstance(usage.get(k), int) and usage[k] >= 0
                    for k in ("prompt_tokens", "completion_tokens")
                ):
                    result["usage"]["known_usage_attempts"] += 1
                    for key in ("prompt_tokens", "completion_tokens"):
                        result["usage"][key] += usage[key]
                choices = raw.get("choices")
                if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                    raise ValueError("invalid_response_choices")
                choice = choices[0]
                message = choice.get("message")
                if not isinstance(message, dict):
                    raise ValueError("invalid_response_message")
                record["finish_reason"] = choice.get("finish_reason")
                if choice.get("finish_reason") != "stop":
                    raise ValueError("incomplete_finish_reason_" + str(choice.get("finish_reason")))
                content = message.get("content")
                if not isinstance(content, str) or not content.strip():
                    raise ValueError("empty_output")
                parsed = json.loads(content)
                _schema_check(parsed, request["output_schema"])
                if validator is not None:
                    validator(parsed)
                save_json(attempt_dir / "parsed.json", parsed)
                record["status"] = "ok"
                result.update(status="ok", parsed=parsed)
        except httpx.TransportError as exc:
            record.update(error=type(exc).__name__, transient=True)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            record["error"] = str(exc)[:500] if isinstance(exc, ValueError) else type(exc).__name__
        finally:
            record["finished_at"] = now()
            settlement = quote_usage(
                request["body"]["model"],
                record["usage"],
                started_at=record["started_at"],
                finished_at=record["finished_at"],
            )
            actual_cost = (
                0 if provider_rejected else settlement["charged_micro_cny"] if settlement else None
            )
            ledger.settle(
                attempt_id, actual_cost, canonical(record["usage"]), settlement=settlement,
                rejected=provider_rejected,
            )
            record["settlement"] = settlement
            record["charged_micro_cny"] = attempt_upper if actual_cost is None else actual_cost
            current_charge += record["charged_micro_cny"]
            save_json(attempt_dir / "record.json", record)
            attempts.append(record)
        if result["status"] == "ok" or not retryable:
            break
    result["budget"] = ledger.snapshot()
    result["usage"]["charged_upper_cny"] = sum(a["charged_micro_cny"] for a in attempts) / 1_000_000
    result["usage"]["actual_requests"] = len(attempts)
    result["usage"]["new_charge_upper_cny"] = current_charge / 1_000_000
    # A block can clear after another reservation settles or Retry-After elapses.
    # Transient failure records reopen a retry window on the next invocation.
    save_json(
        directory / ("blocked.json" if result["status"] == "blocked" else "result.json"), result
    )
    return result
