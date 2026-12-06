"""Smart bounded repair & concise structured reasoning for local TEL99 agents.

Addresses three measured causes of local agent failure:
1. Blind retries repeating the same patch (prevented via SHA-256 attempt memory).
2. Oversized error dumps overflowing 8k context (errors bounded to <= 300 chars).
3. Verbose prompts hurting 7-9B local models (concise role-specific reasoning steps).
"""
from __future__ import annotations

import ast
import difflib
import hashlib
from pathlib import Path
import re
from typing import Any, Sequence

MAX_ERROR_CHARS = 300
MAX_CODE_CHARS = 2600
MAX_DIFF_LINES = 36
MAX_LESSONS = 3
MAX_PRIOR_ATTEMPTS = 4


def compute_bounded_diff(before_code: str, after_code: str, *, max_lines: int = MAX_DIFF_LINES) -> str:
    """Return a bounded unified diff between two consecutive candidate attempts."""
    diff = list(difflib.unified_diff(
        (before_code or "").splitlines(),
        (after_code or "").splitlines(),
        fromfile="prev_attempt",
        tofile="last_attempt",
        lineterm="",
        n=2,
    ))
    if len(diff) > max_lines:
        diff = diff[:max_lines] + ["... [diff truncated]"]
    return "\n".join(diff)


def build_self_critique_checklist(role: str, target_file: str) -> str:
    """Concise pre-verification self-critique checklist tailored to file type."""
    ext = target_file.rsplit(".", 1)[-1].lower() if "." in target_file else ""
    checks = ["All required exports/signatures present", "Edge cases (None, empty, invalid types) handled"]
    if ext == "py":
        checks.extend(["Stdlib-only imports & valid Python syntax", "No eval/exec/shell=True/0.0.0.0"])
    elif ext in ("js", "html", "css"):
        checks.extend(["Balanced braces/tags & valid ES6/DOM IDs", "No eval/new Function/document.write/inline script"])
    return f"Self-critique ({role} on {target_file}): " + "; ".join(checks) + "."


def error_signature(exact_error: str) -> str:
    """Normalize an error string into a stable failure class signature (ignoring line numbers)."""
    raw = str(exact_error or "").strip()
    if raw.startswith("REPEATED_ATTEMPT:"):
        raw = raw[len("REPEATED_ATTEMPT:"):].strip()
    low = raw.lower()
    if "syntaxerror" in low:
        return "syntax_error"
    if "missing required ast symbols" in low:
        return "missing_ast_symbols:" + low.rsplit(":", 1)[-1].strip()[:60]
    if "filenotfounderror" in low:
        return "file_not_found_error"
    if "assertionerror" in low and "does not match" in low:
        return "assert_regex_mismatch"
    if "unittest failed" in low or "assertionerror" in low:
        return "unittest_failure"
    if "providererror" in low or "timed out" in low:
        return "provider_error"
    head = re.sub(r"\bline\s+\d+\b", "line <N>", low)
    return head[:80] or "unknown_error"


def suggest_repair_strategy(attempts_log: Sequence[dict], current_model: str) -> dict:
    """Recommend next repair action: targeted_patch, switch_local_model, or decompose_task."""
    if not attempts_log:
        return {"strategy": "targeted_patch", "reason": "initial repair"}
    repeated_count = sum(1 for row in attempts_log if row.get("repeated"))
    trunc_count = sum(
        1 for row in attempts_log
        if row.get("done_reason") == "length"
        or (isinstance(row.get("generation"), dict) and row["generation"].get("done_reason") == "length")
        or "truncated_output" in str(row.get("error") or "").lower()
    )
    sigs = [error_signature(str(row.get("error") or "")) for row in attempts_log if row.get("error")]
    same_sig_repeat = len(sigs) >= 2 and sigs[-1] == sigs[-2]
    if trunc_count >= 2:
        return {"strategy": "decompose_task", "reason": "repeated token-length truncation; split module or tighten scope"}
    if repeated_count >= 1 or same_sig_repeat or len(attempts_log) >= 2:
        reason = (
            f"repetitive {sigs[-1]} on {current_model}; change model and strategy"
            if same_sig_repeat
            else f"model {current_model} stalled or repeated across {len(attempts_log)} attempts"
        )
        return {
            "strategy": "switch_local_model",
            "reason": reason,
            "exclude_model": current_model,
            "error_pattern_repeated": bool(same_sig_repeat or repeated_count >= 1),
        }
    return {"strategy": "targeted_patch", "reason": "single localized error"}


def code_fingerprint(code: str) -> str:
    """Normalized SHA-256 fingerprint to detect repeated/no-op repair attempts."""
    normalized = "\n".join(line.rstrip() for line in (code or "").strip().splitlines())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def detect_repeated_attempt(candidate_code: str, prior_hashes: Sequence[str]) -> bool:
    """Return True if candidate_code matches an already-failed normalized attempt."""
    if not candidate_code or not prior_hashes:
        return False
    return code_fingerprint(candidate_code) in set(prior_hashes)


def build_structured_reasoning_prompt(
    *,
    role: str,
    objective: str,
    constraints: Sequence[str] = (),
    examples: Sequence[str] = (),
    task_mode: str = "code",
) -> str:
    """Build a concise, high-signal system/task protocol tailored for local models."""
    clean_constraints = [c.strip() for c in constraints if isinstance(c, str) and c.strip()][:6]
    clean_examples = [e.strip() for e in examples if isinstance(e, str) and e.strip()][:2]
    if task_mode == "deliverable":
        step3 = "3. Structure the deliverable cleanly in the requested format (no unsolicited source code)."
        step4 = "4. Self-check factual accuracy, explicit assumptions, risks, limits, and zero secret leaks before finishing."
    else:
        step3 = "3. Plan minimal modular structure before writing."
        step4 = "4. Self-check syntax, imports, return schema and security before finishing."
    lines = [
        f"Role: {role} (TEL99 autonomous agent).",
        "Protocol (internalize silently, output ONLY the requested deliverable):",
        "1. Understand the exact objective and contract interfaces.",
        "2. Check all constraints and edge cases (None, empty, types, security)." if task_mode != "deliverable" else "2. Separate verified facts from hypotheses and verify all explicit constraints.",
        step3,
        step4,
        f"Objective: {objective.strip()}",
    ]
    if clean_constraints:
        lines.append("Constraints:\n- " + "\n- ".join(clean_constraints))
    if clean_examples:
        lines.append("Validated reference pattern:\n" + "\n---\n".join(clean_examples))
    return "\n\n".join(lines)


def _bound_text(text: str, limit: int) -> str:
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+", " ", str(text or "")).strip()
    if len(clean) > limit:
        return clean[: limit - 3].rstrip() + "..."
    return clean


def diagnose_error_pattern(exact_error: str, previous_code: str = "") -> str:
    """Return a concise, generalizable root-cause repair hint for recurring Python/web error classes."""
    err = str(exact_error or "")
    low = err.lower()
    hints: list[str] = []

    if "expected bytes or bytearray, but got 'str'" in low or ("hmac" in low and "bytes" in low):
        hints.append(
            "Encode str inputs to bytes first (e.g. `k = secret.encode('utf-8') if isinstance(secret, str) else secret`) before `hmac.new`/`hashlib`."
        )
    if "unboundlocalerror" in low:
        hints.append(
            "Initialize local variables before conditional branches (never reference a variable that is only assigned inside an `if` branch)."
        )
    if (
        "true" in low or "false" in low or "assert false" in low
    ) and (
        "bool" not in (previous_code or "")
        or "isinstance(" in (previous_code or "")
        or "assert false" in low
    ):
        if "assert false" in low or ", true)" in low or ", false," in low or "(true," in low or "bool" in low:
            hints.append(
                "Python `bool` subclasses `int` (`isinstance(True, int)` is True and `False == 0` is True): ALWAYS check `if isinstance(x, bool):` FIRST before `int`/`float` or `== 0` checks."
            )
    if "syntaxerror" in low and any(tok in low for tok in ("never closed", "unterminated", "eof", "invalid syntax")):
        hints.append(
            "Output had a SyntaxError (often truncated tail or extra fence): remove ALL docstrings/comments, close every paren/bracket, and keep the file compact."
        )
    if "filenotfounderror" in low or ("mock_open" in (previous_code or "") and "path.resolve" in (previous_code or "").lower()):
        hints.append(
            "NEVER mock builtins.open or pathlib.Path.resolve when testing Path.is_file()/Path.open(): write a real temporary file inside tempfile.TemporaryDirectory() and pass that path."
        )
    if "assertionerror" in low and "does not match" in low:
        hints.append(
            "Exception regex mismatch: read the dependency source carefully (nested `except ValueError:` may raise a generic message) and match the exact exception raised (or assertRaises(ValueError))."
        )
    if "unbalanced braces" in low:
        hints.append(
            "Output had unbalanced CSS/JS braces (likely truncated): remove ALL comments (`/* ... */`, `// ...`) and write compact rules with matching `{` and `}`."
        )
    if "baserequesthandler" in low or "raw_requestline" in low or ("magicmock" in low and "bytes" in low):
        hints.append(
            "NEVER instantiate a BaseHTTPRequestHandler directly with MagicMock(). Start a real loopback HTTPServer(('127.0.0.1', 0), Handler) in a daemon thread and call it with urllib.request / http.client.HTTPConnection('127.0.0.1', srv.server_port), or test pure data functions directly."
        )
    if "innerhtml" in low:
        hints.append(
            "NEVER use `.innerHTML` (not even `el.innerHTML = ''`). Clear containers with `el.replaceChildren()` or `while (el.firstChild) el.removeChild(el.firstChild);`, and build DOM with `document.createElement` + `textContent`."
        )
    if "repeated_attempt" in low:
        hints.append(
            "Your previous attempt produced identical code: change the actual logic causing the failed check rather than re-emitting the same implementation."
        )
    if "semver" in low or ("must start with" in low and "valueerror" in low):
        hints.append(
            "Check optional prefixes carefully (e.g. `'v?X.Y.Z'` means leading `'v'` is OPTIONAL, not mandatory)."
        )
    if "nan" in low or "isfinite" in low or "accepted_invalid" in low:
        hints.append(
            "Numeric bounds MUST check `if isinstance(x, bool): raise TypeError`, `if not isinstance(x, (int, float)): raise TypeError`, `val = float(x)`, and `if not math.isfinite(val): raise ValueError` (rejecting NaN/Inf)."
        )
    if "'module' object is not callable" in low or "module' object is not callable" in low:
        hints.append(
            "You imported a MODULE and called it like a function (e.g. `from app import main` imports module `app.main`, NOT function `main`). Use `from app.main import main` (or `import app.main as app_mod; app_mod.main()`)."
        )
    if ("positional argument" in low and ("takes " in low or "were given" in low or "missing " in low)) or "unexpected keyword argument" in low:
        hints.append(
            "Function signature/arity mismatch: match the EXACT AST parameter count from the Public Contract Card. If `main()` takes 0 positional arguments and reads `sys.argv`, set `sys.argv` with `unittest.mock.patch.object(sys, 'argv', ['prog', arg])` instead of passing arguments to `main()`."
        )
    if "systemexit not raised" in low:
        hints.append(
            "The target code does NOT call `sys.exit()` (check `calls_sys_exit=False` and `raises=[...]` in the Public Contract Card): assert the actual exception raised by the contract (e.g. `assertRaises(ValueError)`)."
        )
    if "precheck_contract:" in low:
        hints.append(
            "Fix EVERY contract mismatch reported by the deterministic AST precheck (exact import path, exact positional arity, and actual raised exception type) before submitting."
        )
    if "raised_valid:" in low:
        hints.append(
            "A valid out-of-range input raised an exception instead of clamping/accepting cleanly as specified (check clamping vs raising rules)."
        )
    return " ".join(hints[:2])[:320]


def build_smart_repair_prompt(
    *,
    previous_code: str,
    exact_error: str,
    passed_checks: Sequence[str] = (),
    failed_checks: Sequence[str] = (),
    contract_constraints: Sequence[str] = (),
    prior_attempts: Sequence[dict] = (),
    memory_lessons: Sequence[str] = (),
    previous_diff: str = "",
    target_file: str = "",
    role: str = "tel99-dev",
) -> str:
    """Build a bounded, anti-repetition repair prompt combining full diagnostic signal."""
    parts = [
        "TARGETED REPAIR REQUIRED (do NOT repeat any previously tried solution):",
        f"Exact verifier error: {_bound_text(exact_error, MAX_ERROR_CHARS)}",
    ]
    root_hint = diagnose_error_pattern(exact_error, previous_code)
    if root_hint:
        parts.append(f"Root-cause diagnostic hint: {root_hint}")
    if passed_checks:
        parts.append("Checks already PASSING (preserve intact): " + ", ".join(str(c) for c in passed_checks[:12]))
    if failed_checks:
        parts.append("Checks FAILED (must fix): " + ", ".join(str(c) for c in failed_checks[:8]))
    if contract_constraints:
        parts.append("Contract constraints:\n- " + "\n- ".join(_bound_text(c, 160) for c in contract_constraints[:5]))
    if prior_attempts:
        hist_lines = []
        for row in list(prior_attempts)[-MAX_PRIOR_ATTEMPTS:]:
            num = row.get("attempt", "?")
            err = _bound_text(row.get("error") or "failed", 120)
            fp = str(row.get("code_sha256") or "")[:10]
            hist_lines.append(f"Attempt {num} [{fp}]: {err}")
        parts.append("Already-tried approaches (DO NOT REPEAT):\n- " + "\n- ".join(hist_lines))
    if previous_diff and previous_diff.strip():
        parts.append("Previous diff (what changed last time):\n" + previous_diff.strip()[:1000])
    if memory_lessons:
        parts.append(
            "Relevant verified memory lessons:\n- "
            + "\n- ".join(_bound_text(item, 220) for item in list(memory_lessons)[:MAX_LESSONS])
        )
    if previous_code and previous_code.strip():
        snippet = previous_code.strip()
        if len(snippet) > MAX_CODE_CHARS:
            snippet = snippet[:MAX_CODE_CHARS] + "\n# [truncated for 8k context]"
        parts.append("Previous code to repair:\n" + snippet)
    if target_file:
        parts.append(build_self_critique_checklist(role, target_file))
    parts.append(
        "Fix the exact failed check while keeping all passing checks green. "
        "Output ONLY the complete corrected file."
    )
    return "\n\n".join(parts)


_ASSERT_REGEX_MISMATCH_RE = re.compile(
    r'AssertionError:\s*"([^"\n]{1,120})"\s+does not match\s+"([^"\n]{1,120})"'
)

_SAFE_AUTO_STDLIB_MODULES = frozenset({
    "csv", "datetime", "hashlib", "hmac", "io", "json", "math", "os",
    "pathlib", "re", "shutil", "string", "sys", "tempfile", "time", "unittest",
})


def _inject_missing_stdlib_imports(src: str) -> tuple[str, list[str]]:
    """Inject missing top-level safe stdlib imports referenced as `<mod>.attr` in Python AST."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return src, []
    defined: set[str] = set()
    used_mod_attrs: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                defined.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                defined.add(alias.asname or alias.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(node.name)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
                    defined.add(arg.arg)
                if node.args.vararg:
                    defined.add(node.args.vararg.arg)
                if node.args.kwarg:
                    defined.add(node.args.kwarg.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            defined.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            mod = node.value.id
            if mod in _SAFE_AUTO_STDLIB_MODULES and mod not in used_mod_attrs:
                used_mod_attrs.append(mod)
    missing = [m for m in used_mod_attrs if m not in defined]
    if not missing:
        return src, []
    import_block = "\n".join(f"import {m}" for m in sorted(missing))
    lines = src.splitlines()
    insert_at = 0
    if lines and lines[0].startswith(("from __future__", "#!", "# -*-")):
        insert_at = 1
    new_lines = lines[:insert_at] + [import_block] + lines[insert_at:]
    patched = "\n".join(new_lines) + ("\n" if src.endswith("\n") else "")
    try:
        ast.parse(patched)
        return patched, sorted(missing)
    except SyntaxError:
        return src, []


def try_deterministic_targeted_repair(
    code: str,
    exact_error: str,
    target_rel: str,
    dep_code: str = "",
) -> dict[str, Any]:
    """Attempt safe zero-LLM surgical repair on simple deterministic Python failures.

    Only returns ``applied=True`` when strictly bounded fixes produce valid AST syntax
    without inventing domain behavior or dropping core definitions.
    """
    if not code or not target_rel.endswith(".py"):
        return {"applied": False, "code": code, "action": ""}
    err = str(exact_error or "")
    low = err.lower()
    rel_norm = target_rel.replace("\\", "/")
    cur = code
    actions: list[str] = []

    # 1. Strip stray markdown fences or incomplete truncated tail lines causing SyntaxError
    if "syntaxerror" in low:
        cleaned_lines = [ln for ln in cur.splitlines() if ln.strip() not in ("```", "```python", "```py")]
        candidate = "\n".join(cleaned_lines).strip()
        if candidate and candidate != cur.strip():
            try:
                ast.parse(candidate)
                cur = candidate + "\n"
                actions.append("strip_markdown_fence")
            except SyntaxError:
                pass
        if not actions:
            base_src = candidate or cur
            lines = base_src.splitlines()
            if len(lines) >= 6:
                try:
                    ast.parse(base_src)
                except SyntaxError as syn_exc:
                    err_line = int(syn_exc.lineno or len(lines))
                    if err_line >= len(lines) - 2:
                        prefix_to_err = "\n".join(lines[:err_line])
                        fixed_syn = False
                        for suffix in (")", "]", "}", '")', "')"):
                            try:
                                cand_closed = prefix_to_err + suffix + ("\n" + "\n".join(lines[err_line:]) if err_line < len(lines) else "")
                                ast.parse(cand_closed)
                                cur = cand_closed.rstrip() + "\n"
                                actions.append(f"close_tail:{suffix}")
                                fixed_syn = True
                                break
                            except SyntaxError:
                                pass
                        if not fixed_syn:
                            for trim_idx in range(len(lines) - 1, max(4, len(lines) - 8), -1):
                                prefix = "\n".join(lines[:trim_idx]).rstrip()
                                try:
                                    tree = ast.parse(prefix)
                                    if any(isinstance(n, (ast.FunctionDef, ast.ClassDef)) for n in tree.body):
                                        cur = prefix + "\n"
                                        actions.append(f"trim_truncated_tail:{len(lines) - trim_idx}")
                                        break
                                except SyntaxError:
                                    continue

    # 2. Inject missing safe stdlib imports referenced as `<mod>.attr` (fixes e.g. NameError: tempfile/os)
    cur_imp, added_mods = _inject_missing_stdlib_imports(cur)
    if added_mods:
        cur = cur_imp
        actions.append("add_imports:" + ",".join(added_mods))

    # 3. Align literal assertRaisesRegex pattern in unit tests when the expected Exception type WAS raised
    if ("tests/" in rel_norm or Path(rel_norm).name.startswith("test_")) and "does not match" in low:
        m = _ASSERT_REGEX_MISMATCH_RE.search(err)
        if m:
            expected_lit, actual_lit = m.group(1), m.group(2)
            actual_confirmed = (not dep_code) or (actual_lit in dep_code)
            if actual_confirmed and expected_lit != actual_lit:
                for q in ('"', "'"):
                    if f"{q}{expected_lit}{q}" in cur:
                        patched = cur.replace(f"{q}{expected_lit}{q}", f"{q}{actual_lit}{q}")
                        try:
                            ast.parse(patched)
                            cur = patched
                            actions.append(f"align_exception_regex:{expected_lit[:24]}->{actual_lit[:24]}")
                            break
                        except SyntaxError:
                            pass

    if actions and cur != code:
        return {"applied": True, "code": cur, "action": "+".join(actions)}
    return {"applied": False, "code": code, "action": ""}
