"""Native, loopback-only Ollama transport for bounded TEL99 code missions.

This is not a general-purpose agent tool runner. It returns one untrusted
completion; the separate Docker verifier decides whether to accept it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import time
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

from scripts.agents.automation import ide_coordination, local_deterministic_tools
from scripts.agents.intelligence import catalog
from scripts.agents.native.provider import ProviderError


class ResourceUnavailableError(ProviderError):
    """Infrastructure/RAM/lease contention error (distinct from model logic errors)."""

    error_category = "ENVIRONMENT_ERROR"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


ALLOWED_KEEP_ALIVE = frozenset({"0s", "60s", "90s", "120s"})
ALLOWED_THINK_LEVELS = frozenset({"low", "medium", "high", "xhigh", "max"})
TASK_PROFILE_LIMITS: dict[str, tuple[int, int]] = {
    "patch": (1024, 90),
    "module": (2048, 240),
    "large_module": (4096, 360),
    "agent_text": (4096, 3600),
}

if os.environ.get("TEL99_STATION_RTX") == "1":
    TASK_PROFILE_LIMITS["academy_test_repair"] = (12288, 420)

MAX_RESPONSE_BYTES_CAP = 512 * 1024

_RTX_DEFAULT_TOK_PER_SEC: dict[str, float] = {
    "qwen4": 55.0,
    "gemma4:26b": 80.0,
    "qwen3.6": 82.0,
    "inkling": 60.0,
    "bonsai": 42.0,
    "nemotron": 42.0,
}


def _effective_task_profile_limits() -> dict[str, tuple[int, int]]:
    """Return active task profile limits, checking TEL99_STATION_RTX dynamically at runtime."""
    limits = dict(TASK_PROFILE_LIMITS)
    if os.environ.get("TEL99_STATION_RTX") == "1":
        limits["academy_test_repair"] = (12288, 420)
    return limits


def _throughput_store_path(state_root: Path | str | None = None) -> Path:
    root = Path(state_root) if state_root is not None else ide_coordination.default_coordination_state_root()
    return root / "learning" / "model_throughput.json"


def record_model_throughput(model: str, tok_per_sec: float, *, state_root: Path | str | None = None) -> None:
    """Persist EMA-smoothed observed decode throughput (tok/s) so compute_adaptive_budget uses real speeds."""
    if not model or not isinstance(tok_per_sec, (int, float)) or not (0.2 <= float(tok_per_sec) <= 500.0):
        return
    try:
        path = _throughput_store_path(state_root)
        data: dict = {}
        if path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    data = raw
            except (OSError, ValueError):
                data = {}
        models = data.get("models") if isinstance(data.get("models"), dict) else {}
        prev = models.get(model) if isinstance(models.get(model), dict) else {}
        old_ema = prev.get("ema_tok_per_sec")
        n = int(prev.get("samples") or 0) + 1
        new_ema = round(0.35 * float(tok_per_sec) + 0.65 * float(old_ema), 2) if isinstance(old_ema, (int, float)) else round(float(tok_per_sec), 2)
        models[model] = {
            "ema_tok_per_sec": new_ema,
            "last_tok_per_sec": round(float(tok_per_sec), 2),
            "samples": n,
            "station_rtx": os.environ.get("TEL99_STATION_RTX") == "1",
        }
        data["schema_version"] = 1
        data["models"] = models
        local_deterministic_tools.write_json_atomic_locked(path, data)
    except Exception:
        pass


def get_measured_tok_per_sec(model: str, *, state_root: Path | str | None = None) -> float | None:
    """Read EMA-smoothed measured decode speed for ``model`` matching the active RTX/non-RTX mode."""
    if not model:
        return None
    try:
        path = _throughput_store_path(state_root)
        if not path.is_file():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
        row = ((raw.get("models") or {}).get(model)) if isinstance(raw, dict) else None
        if isinstance(row, dict) and bool(row.get("station_rtx")) == (os.environ.get("TEL99_STATION_RTX") == "1"):
            val = row.get("ema_tok_per_sec")
            if isinstance(val, (int, float)) and 0.2 <= float(val) <= 500.0:
                return float(val)
    except Exception:
        pass
    return None


def optimal_cpu_threads() -> int:
    """Use physical CPU cores (e.g., 8 on 16-thread Ryzen 7 5700U) to avoid SMT thrashing."""
    logical = os.cpu_count() or 8
    physical_est = logical // 2 if logical >= 8 else logical
    return max(2, min(12, physical_est))


def parse_and_validate_thinking(text: str) -> tuple[str, dict[str, Any]]:
    """Extract clean final answer after closed </think> tags and flag incomplete unclosed <think> blocks."""
    raw = str(text or "")
    has_open = "<think>" in raw
    has_close = "</think>" in raw
    if has_open and not has_close:
        return "", {"thinking_present": True, "thinking_incomplete": True, "thinking_chars": len(raw)}
    if has_close:
        parts = raw.rsplit("</think>", 1)
        cleaned = parts[1].strip()
        return cleaned, {
            "thinking_present": True,
            "thinking_incomplete": False,
            "thinking_chars": len(parts[0]),
        }
    return raw, {"thinking_present": False, "thinking_incomplete": False, "thinking_chars": 0}


def extract_code_block(reply: str) -> str:
    """Extract code cleanly from fenced markdown blocks, including truncated unclosed fences."""
    text = (reply or "").strip()
    if not text:
        return ""
    closed = re.findall(r"```[a-zA-Z0-9_-]*[ \t]*\r?\n(.*?)\r?\n```", text, re.DOTALL)
    if closed:
        return max(closed, key=len).strip() + "\n"
    unclosed = re.search(r"```[a-zA-Z0-9_-]*[ \t]*\r?\n(.*)$", text, re.DOTALL)
    if unclosed:
        return unclosed.group(1).strip() + "\n"
    return text + "\n"


def compute_adaptive_budget(
    model: str,
    *,
    task_profile: str = "patch",
    estimated_lines: int = 40,
    available_memory_mib: float | None = None,
    measured_tok_per_sec: float | None = None,
    model_is_resident: bool | None = None,
    state_root: Path | str | None = None,
) -> dict:
    """Compute bounded adaptive max_tokens, num_ctx, threads & timeout.

    Explicitly distinguishes pre-load free RAM (model_is_resident=False) from
    already-resident model headroom (model_is_resident=True), uses persisted
    measured tok/s when available, and honors TEL99_STATION_RTX=1 (32K ctx, 12288 test_repair).
    """
    limits = _effective_task_profile_limits()
    if task_profile not in limits:
        raise ValueError(f"unknown task_profile: {task_profile!r}")
    station = os.environ.get("TEL99_STATION_RTX") == "1"
    max_cap, timeout_cap = limits[task_profile]
    ram_clamped = False
    effective_profile = task_profile

    if model_is_resident is False:
        large_thresh, mod_thresh, min_safe = 2800.0, 2200.0, 1800.0
    elif model_is_resident is True:
        large_thresh, mod_thresh, min_safe = 1800.0, 700.0, 550.0
    else:
        # Backward-compatible default when caller does not specify residency
        large_thresh, mod_thresh, min_safe = 2200.0, 700.0, 550.0

    insufficient_ram = available_memory_mib is not None and available_memory_mib < min_safe
    if effective_profile == "large_module" and available_memory_mib is not None and available_memory_mib < large_thresh:
        effective_profile = "module"
        max_cap, timeout_cap = limits[effective_profile]
        ram_clamped = True
    if effective_profile == "module" and available_memory_mib is not None and available_memory_mib < mod_thresh:
        effective_profile = "patch"
        max_cap, timeout_cap = limits[effective_profile]
        ram_clamped = True

    est_tokens = max(256, int(max(10, estimated_lines) * 22))
    if effective_profile == "patch":
        chosen_tokens = min(max_cap, max(512, est_tokens))
    elif effective_profile == "module":
        chosen_tokens = min(max_cap, max(1024, 2048 if estimated_lines >= 75 else est_tokens))
    elif effective_profile == "academy_test_repair":
        chosen_tokens = max_cap
    else:
        chosen_tokens = min(max_cap, max(2048, 4096 if estimated_lines >= 120 else est_tokens))

    persisted_tok_s = get_measured_tok_per_sec(model, state_root=state_root) if measured_tok_per_sec is None else None
    eff_measured = measured_tok_per_sec if (measured_tok_per_sec and measured_tok_per_sec > 0.5) else persisted_tok_s
    if eff_measured and eff_measured > 0.5:
        tok_s = float(eff_measured)
        tok_source = "measured"
    elif station:
        low_m = model.lower()
        tok_s = next((spd for key, spd in _RTX_DEFAULT_TOK_PER_SEC.items() if key in low_m), 50.0)
        tok_source = "rtx_station_prior"
    else:
        tok_s = 5.5 if "9b" in model.lower() else 9.5
        tok_source = "cpu_prior"

    cold_load_pad = (12 if station else 40) if model_is_resident is False else 0
    computed_timeout = int(round((chosen_tokens / tok_s) * 1.35 + 35 + cold_load_pad))
    chosen_timeout = max(30, min(timeout_cap, computed_timeout))
    if station:
        num_ctx = 32768
    else:
        num_ctx = 4096 if (effective_profile == "patch" and available_memory_mib is not None and available_memory_mib < 1400) else 8192

    ram_state = (
        "insufficient_ram" if insufficient_ram
        else ("clamped" if ram_clamped else ("resident_ok" if model_is_resident else "preload_ok"))
    )
    return {
        "model": model,
        "requested_profile": task_profile,
        "effective_profile": effective_profile,
        "max_tokens": chosen_tokens,
        "timeout": chosen_timeout,
        "num_ctx": num_ctx,
        "num_thread": optimal_cpu_threads(),
        "tok_per_sec_used": round(tok_s, 2),
        "tok_per_sec_source": tok_source,
        "model_is_resident": model_is_resident,
        "ram_state": ram_state,
        "ram_clamped": ram_clamped,
        "insufficient_ram": insufficient_ram,
    }


def _wait_for_thermal_headroom(*, max_wait_s: float = 90.0, temp_fn=None) -> None:
    """Pause cleanly before Ollama inference if host CPU/GPU sensors are hot; fail closed if unconfirmed."""
    if os.environ.get("TEL99_DISABLE_THERMAL_PACING") == "1":
        return
    if temp_fn is None:
        if not Path("/sys/class/hwmon").is_dir():
            return
        from scripts.agents.automation import night_service_runner as nsr
        temp_fn = nsr.read_temps
    try:
        cpu, gpu = temp_fn()
    except Exception as exc:
        raise ProviderError(f"thermal_sensor_unavailable: {type(exc).__name__}") from exc
    if cpu < 74.0 and gpu < 68.0:
        return
    limit = float(local_deterministic_tools.bounded_timeout(max_wait_s))
    deadline = time.monotonic() + max(0.0, limit)
    while time.monotonic() < deadline:
        time.sleep(min(4.0, max(0.2, deadline - time.monotonic())))
        try:
            cpu, gpu = temp_fn()
        except Exception as exc:
            raise ProviderError(f"thermal_sensor_unavailable: {type(exc).__name__}") from exc
        if cpu < 70.0 and gpu < 64.0:
            return
    raise ProviderError(f"thermal_headroom_unconfirmed: CPU={cpu} GPU={gpu}")


class OllamaNativeProvider:
    name = "ollama-native-code"

    def __init__(
        self,
        *,
        model: str,
        timeout: int = 80,
        max_tokens: int = 768,
        keep_alive: str = "0s",
        task_profile: str = "patch",
        num_ctx: int = 8192,
        num_thread: int | None = None,
        coordination_state_root: Path | str | None = None,
        use_coordination_lease: bool = True,
        lease_wait_timeout: float = 120.0,
        priority: str = "background",
        think: bool | str | None = None,
    ):
        approved = [
            spec for spec in catalog.MODEL_CATALOG
            if spec.provider == "ollama" and spec.is_local and spec.is_free
            and model in spec.served_ids
        ]
        limits = _effective_task_profile_limits()
        if task_profile not in limits:
            raise ProviderError("unapproved Ollama task profile")
        max_tok_limit, max_timeout_limit = limits[task_profile]
        if (
            len(approved) != 1
            or not (1 <= max_tokens <= max_tok_limit)
            or not (1 <= timeout <= max_timeout_limit)
            or keep_alive not in ALLOWED_KEEP_ALIVE
        ):
            raise ProviderError("unapproved Ollama model or generation limit")
        if isinstance(think, str):
            norm_think: bool | str | None = think.strip().lower()
            if norm_think not in ALLOWED_THINK_LEVELS:
                raise ProviderError(f"unapproved Ollama think level: {think!r}")
        elif think is None:
            norm_think = None
        else:
            norm_think = bool(think)
        self.model = model
        self.timeout = timeout
        self.max_tokens = max_tokens
        self.keep_alive = keep_alive
        self.task_profile = task_profile
        context_cap = 32768 if os.environ.get("TEL99_STATION_RTX") == "1" else 8192
        self.num_ctx = max(2048, min(context_cap, int(num_ctx)))
        self.num_thread = optimal_cpu_threads() if num_thread is None else max(2, min(12, int(num_thread)))
        self.coordination_state_root = coordination_state_root
        self.use_coordination_lease = bool(use_coordination_lease) and os.environ.get("TEL99_DISABLE_INFERENCE_LEASE", "") != "1"
        self.lease_wait_timeout = float(lease_wait_timeout)
        self.priority = str(priority or "background")
        self.think: bool | str | None = norm_think
        self.max_response_bytes = min(MAX_RESPONSE_BYTES_CAP, max(65_536, max_tokens * 32))
        self.last_metadata = {}

    def complete(self, *, system: str, prompt: str, response_format: str | dict | None = None) -> str:
        from contextlib import nullcontext

        self.last_metadata = {}
        if self.priority == "background":
            _wait_for_thermal_headroom(max_wait_s=120.0)
        payload = {
            "model": self.model,
            "system": system,
            "prompt": prompt,
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {
                "num_ctx": self.num_ctx,
                "num_predict": self.max_tokens,
                "num_thread": self.num_thread,
                "temperature": 0,
            },
        }
        raw_num_gpu = os.environ.get("TEL99_OLLAMA_NUM_GPU", "").strip()
        if raw_num_gpu.isdigit():
            payload["options"]["num_gpu"] = int(raw_num_gpu)
        if response_format is not None:
            if response_format != "json" and not isinstance(response_format, dict):
                raise ProviderError("invalid Ollama response_format; expected 'json' or JSON schema dict")
            payload["format"] = response_format
        # Request final output immediately for supported thinking models only.
        # Older code-only models need no thinking override.
        if self.think is not None:
            payload["think"] = self.think
        elif self.model in (
            "gemma4:e4b-tel99-8k",
            "qwen3.5:9b-q4_K_M",
            "gemma4:12b-it-qat",
            "mimo-v2.6:9b-q4_K_M",
            "nemotron-3.5-bolt:e4b",
        ) or (
            self.model == "deepseek-r1:14b"
            and (response_format is not None or self.task_profile in ("patch", "module", "large_module"))
        ):
            payload["think"] = False
        body = json.dumps(payload).encode("utf-8")
        request = Request(
            "http://127.0.0.1:11434/api/generate",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        # Prevent proxy settings or HTTP redirects from changing the destination.
        client = build_opener(ProxyHandler({}), _NoRedirect())
        lease_cm = (
            ide_coordination.local_inference_lease(
                "ollama",
                state_root=self.coordination_state_root,
                model=self.model,
                wait_timeout=local_deterministic_tools.bounded_timeout(self.lease_wait_timeout),
                ttl_seconds=max(120, self.timeout + 120),
                priority=self.priority,
            )
            if self.use_coordination_lease
            else nullcontext(None)
        )
        lease_started = time.monotonic()
        request_started: float | None = None
        acquired = False
        err_base_meta = {
            "model": self.model,
            "task_profile": self.task_profile,
            "num_ctx": self.num_ctx,
            "max_tokens": self.max_tokens,
            "think": self.think,
        }
        try:
            with lease_cm:
                acquired = True
                lease_wait_s = round(time.monotonic() - lease_started, 3)
                err_base_meta["lease_wait_seconds"] = lease_wait_s
                if self.use_coordination_lease:
                    local_deterministic_tools.observe_session_phase("ollama_lease_wait", lease_started)
                timeout = local_deterministic_tools.bounded_timeout(self.timeout)
                request_started = time.monotonic()
                request_ok = False
                try:
                    with client.open(request, timeout=timeout) as response:
                        if response.status != 200:
                            self.last_metadata = {
                                **err_base_meta,
                                "error_stage": "http_status",
                                "http_status": response.status,
                                "request_seconds": round(time.monotonic() - request_started, 3),
                            }
                            err = ProviderError("Ollama returned a non-success HTTP status")
                            err.metadata = dict(self.last_metadata)
                            raise err
                        raw = response.read(self.max_response_bytes + 1)
                    request_ok = True
                finally:
                    local_deterministic_tools.observe_session_phase(
                        "ollama_request", request_started, model=self.model, completed=request_ok,
                    )
        except ide_coordination.LeaseConflict as exc:
            self.last_metadata = {**err_base_meta, "error_stage": "lease_wait", "lease_wait_seconds": round(time.monotonic() - lease_started, 3)}
            err = ResourceUnavailableError(f"Local inference resource busy: {exc}")
            err.metadata = dict(self.last_metadata)
            raise err from exc
        except TimeoutError as exc:
            self.last_metadata = {
                **err_base_meta,
                "error_stage": "request_timeout",
                "request_seconds": round(time.monotonic() - (request_started or lease_started), 3),
            }
            err = ResourceUnavailableError("Ollama request timed out")
            err.metadata = dict(self.last_metadata)
            raise err from exc
        except OSError as exc:
            self.last_metadata = {
                **err_base_meta,
                "error_stage": "transport_error",
                "request_seconds": round(time.monotonic() - (request_started or lease_started), 3),
            }
            if isinstance(getattr(exc, "reason", None), TimeoutError) or "timed out" in str(exc).lower():
                err = ResourceUnavailableError("Ollama request timed out")
                err.metadata = dict(self.last_metadata)
                raise err from exc
            err = ProviderError(f"Ollama native API unavailable ({type(exc).__name__}: {str(exc)[:100]})")
            err.metadata = dict(self.last_metadata)
            raise err from exc
        finally:
            if self.use_coordination_lease and not acquired:
                local_deterministic_tools.observe_session_phase("ollama_lease_wait", lease_started)
        if len(raw) > self.max_response_bytes:
            raise ProviderError("Ollama response exceeds limit")
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeDecodeError) as exc:
            raise ProviderError("Ollama response is not valid JSON") from exc
        if not isinstance(result, dict) or result.get("model") != self.model:
            raise ProviderError("Ollama reported an unapproved model")
        answer = result.get("response")
        if not isinstance(answer, str):
            raise ProviderError("Ollama response contains no text completion")
        cleaned_answer, think_info = parse_and_validate_thinking(answer)
        # Store only bounded technical metadata. Never treat model thinking as code
        # and never write the raw thinking trace into a receipt or checkpoint.
        done_reason = result.get("done_reason")
        if done_reason not in ("stop", "length", "unload"):
            done_reason = "unknown"
        if think_info.get("thinking_incomplete") or (not cleaned_answer.strip() and answer.strip()):
            done_reason = "incomplete_think"
        answer = cleaned_answer or answer
        count = result.get("eval_count")
        if type(count) is not int or not 0 <= count <= 1_000_000:
            count = None
        eval_dur_ns = result.get("eval_duration")
        self.last_tokens_per_second = (
            round(count / (eval_dur_ns / 1e9), 2)
            if type(count) is int and type(eval_dur_ns) is int and eval_dur_ns > 0
            else None
        )
        self.last_metadata = {
            "done_reason": done_reason,
            "eval_count": count,
            "thinking_present": bool(result.get("thinking") or think_info.get("thinking_present")),
        }
        for field in ("load_duration", "prompt_eval_duration", "eval_duration"):
            duration = result.get(field)
            if type(duration) is int and 0 <= duration <= 86_400_000_000_000:
                self.last_metadata[f"{field}_seconds"] = round(duration / 1e9, 3)
                local_deterministic_tools.observe_session_phase(
                    f"ollama_{field}", request_started, seconds=duration / 1e9,
                    completed=done_reason == "stop",
                )
        if think_info.get("thinking_incomplete"):
            self.last_metadata["thinking_incomplete"] = True
        if self.task_profile != "patch":
            self.last_metadata["task_profile"] = self.task_profile
            if self.last_tokens_per_second is not None:
                self.last_metadata["tokens_per_second"] = self.last_tokens_per_second
        if self.last_tokens_per_second is not None and self.coordination_state_root is not None:
            record_model_throughput(self.model, self.last_tokens_per_second, state_root=self.coordination_state_root)
        return answer

    def complete_with_continuation(
        self,
        *,
        system: str,
        prompt: str,
        max_continuations: int = 1,
    ) -> str:
        """Complete a prompt and perform at most `max_continuations` bounded continuations on length truncation."""
        if not 0 <= max_continuations <= 2:
            raise ValueError("max_continuations must be 0..2")
        answer = self.complete(system=system, prompt=prompt)
        continuations = 0
        while continuations < max_continuations and self.last_metadata.get("done_reason") == "length":
            tail = answer[-1000:]
            cont = self.complete(
                system=system,
                prompt=(
                    "Your previous output hit the token limit. Continue seamlessly from the exact last line "
                    "without repeating earlier lines or prose:\n" + tail
                ),
            )
            if not cont or not cont.strip():
                break
            cleaned = re.sub(r"^```[a-zA-Z0-9_-]*[ \t]*\r?\n?", "", cont)
            cleaned = re.sub(r"\r?\n?```\s*$", "", cleaned)
            sep = " " if (not answer.endswith("\n") and answer.rstrip().endswith((",", "(", "=", "+", ".", "\\"))) else "\n"
            answer = answer.rstrip("\r\n") + sep + cleaned.lstrip("\r\n")
            continuations += 1
        self.last_metadata["continuations"] = continuations
        return answer
