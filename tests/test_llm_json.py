"""Tests for the fault-tolerant LLM JSON extractor (code-standards-alignment D1).

Six shapes: plain JSON, fenced, prose-surrounded, braces inside strings,
truncated (auto-close), and truly-not-JSON.
"""
import pytest

from app.llm_json import JsonExtractError, extract_json


def test_plain_json_passes_through():
    assert extract_json('{"title": "番茄钟"}') == {"title": "番茄钟"}


def test_fenced_json_is_unwrapped():
    raw = '```json\n{"title": "番茄钟", "features": ["计时"]}\n```'
    assert extract_json(raw)["title"] == "番茄钟"


def test_prose_surrounded_json_is_located():
    raw = '好的，以下是分析结果：\n{"title": "记账本", "features": ["记账"]}\n希望对你有帮助。'
    assert extract_json(raw)["title"] == "记账本"


def test_braces_inside_strings_do_not_confuse_scan():
    raw = '说明 {"a": "value with } brace and { brace"} 结尾'
    out = extract_json(raw)
    assert out == {"a": "value with } brace and { brace"}


def test_escaped_quote_inside_string_is_handled():
    raw = '{"title": "say \\"hi\\" }", "n": 1}'
    out = extract_json(f"前缀 {raw} 后缀")
    assert out["n"] == 1


def test_truncated_json_is_auto_closed():
    raw = '{"title": "待办", "features": ["添加", "完成"'
    out = extract_json(raw)
    assert out["title"] == "待办"
    assert out["features"] == ["添加", "完成"]


def test_truncated_nested_is_auto_closed():
    raw = '{"pages": [{"name": "main"'
    out = extract_json(raw)
    assert out["pages"][0]["name"] == "main"


def test_not_json_raises_with_snippet():
    with pytest.raises(JsonExtractError) as ei:
        extract_json("这不是 JSON，只是纯文本。")
    assert "纯文本" in str(ei.value)  # snippet retained for diagnostics


def test_error_snippet_is_truncated_to_200_chars():
    with pytest.raises(JsonExtractError) as ei:
        extract_json("x" * 500)
    # message contains the snippet (first 200 chars) but not the full 500
    assert str(ei.value).count("x") <= 200


def test_empty_and_whitespace_input_raises():
    for bad in ("", "   ", "\n\n"):
        with pytest.raises(JsonExtractError):
            extract_json(bad)
