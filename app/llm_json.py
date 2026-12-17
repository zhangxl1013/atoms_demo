"""Fault-tolerant JSON extractor for LLM output (code-standards-alignment D1).

Single entry point for parsing any LLM stage artifact. Four-stage recovery,
in order of increasing tolerance:
  1. direct json.loads            (most common, zero cost)
  2. markdown fence stripping     (```json ... ```)
  3. first-object depth scan      (prose before/after the JSON)
  4. truncation auto-closing      (missing closing braces appended)

The depth scan is string-aware: braces/escapes inside "..." literals do not
count toward depth, so braces in user content cannot confuse the scan.

Standard ref: code-standards.md §5.2 (LlmJsonExtractor spirit). Parse failures
keep a truncated snippet of the raw output for server-side diagnosis.
"""
import json

_SNIPPET_LEN = 200


class JsonExtractError(ValueError):
    """No JSON object could be recovered from the LLM output."""

    def __init__(self, raw: str):
        snippet = raw.strip()[:_SNIPPET_LEN]
        super().__init__(f"无法从 LLM 输出中提取合法 JSON，原始片段: {snippet}")


def extract_json(raw: str) -> dict:
    """Extract the first JSON object from an LLM response. Raises JsonExtractError."""
    if raw is None:
        raise JsonExtractError("")
    text = raw.strip()
    if not text:
        raise JsonExtractError(raw)

    # --- stage 1: direct parse ---
    obj, ok = _try_loads(text)
    if ok:
        return obj

    # --- stage 2: strip markdown fences ---
    unfenced = _strip_fences(text)
    if unfenced != text:
        obj, ok = _try_loads(unfenced)
        if ok:
            return obj
        text = unfenced

    # --- stage 3+4: depth scan (auto-closing truncation on the way) ---
    extracted = _scan_first_object(text)
    if extracted is not None:
        obj, ok = _try_loads(extracted)
        if ok:
            return obj
        # scan found a brace-balanced span but it's still not valid JSON
        # (e.g. truncated inside a string literal) -> give up

    raise JsonExtractError(raw)


def _try_loads(text: str):
    try:
        obj = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return None, False
    if isinstance(obj, dict):
        return obj, True
    return None, False


def _strip_fences(text: str) -> str:
    """Remove leading/trailing markdown code fences if present."""
    t = text.strip()
    if not t.startswith("```"):
        return text
    # drop first fence line (``` or ```json)
    t = t.split("\n", 1)[1] if "\n" in t else t[3:]
    if t.rstrip().endswith("```"):
        t = t.rstrip()[:-3]
    return t.strip()


def _scan_first_object(text: str) -> str | None:
    """Locate the first brace-balanced {...} span; auto-close truncation.

    String-aware: inside a double-quoted literal, braces and escaped quotes
    do not affect depth. If depth never returns to zero before EOF, the span
    is truncated - append the missing closing braces and return the repaired
    candidate.
    """
    start = text.find("{")
    if start == -1:
        return None
    stack = []  # open delimiters in order, e.g. ['{', '[']
    in_str = False
    i = start
    n = len(text)
    while i < n:
        c = text[i]
        if in_str:
            if c == "\\":
                i += 2  # skip escaped char
                continue
            if c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c in "{[":
                stack.append(c)
            elif c == "}":
                stack.pop()
                if not stack:
                    return text[start : i + 1]
            elif c == "]":
                if stack and stack[-1] == "[":
                    stack.pop()
                # ] matching a { would be malformed input; leave to json.loads to judge
        i += 1
    # truncated output: unclosed delimiters at EOF, auto-close in reverse
    if stack and not in_str:
        closers = "".join("}" if d == "{" else "]" for d in reversed(stack))
        return text[start:] + closers
    # truncated inside a string literal: cannot repair safely
    return None
