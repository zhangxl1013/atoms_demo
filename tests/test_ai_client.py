"""Task 2.1: OpenAI-compatible Chat Completions client (httpx async, mocked transport).

code-standards-alignment 3.1: per-call timeout tiering; 4.1: user_message mapping.
"""
import json

import httpx
import pytest

from app.ai_client import _CODE_TIMEOUT, _DEFAULT_TIMEOUT, AIClient, AIError


def _mock_transport(payload_body: dict):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload_body)

    return httpx.MockTransport(handler)


def _ok_body(content: str) -> dict:
    return {"choices": [{"message": {"content": content}}]}


@pytest.mark.asyncio
async def test_chat_returns_content(monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "test-key")
    monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")
    client = AIClient(transport=_mock_transport(_ok_body("hello")))
    out = await client.chat("你是一个测试助手", "说 hello")
    assert out == "hello"


@pytest.mark.asyncio
async def test_chat_sends_auth_and_messages(monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "sk-secret")
    monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["auth"] = request.headers.get("authorization")
        captured["url"] = str(request.url)
        captured["json"] = json.loads(request.content.decode())
        return httpx.Response(200, json=_ok_body("ok"))

    client = AIClient(transport=httpx.MockTransport(handler))
    await client.chat("sys prompt", "user prompt", model="gpt-test")
    assert captured["auth"] == "Bearer sk-secret"
    assert captured["url"].endswith("/chat/completions")
    msgs = captured["json"]["messages"]
    assert msgs[0]["role"] == "system" and msgs[0]["content"] == "sys prompt"
    assert msgs[1]["role"] == "user" and msgs[1]["content"] == "user prompt"
    assert captured["json"]["model"] == "gpt-test"


@pytest.mark.asyncio
async def test_chat_api_error_raises_ai_error(monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "k")
    monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")

    def handler(request):
        return httpx.Response(500, json={"error": {"message": "boom"}})

    client = AIClient(transport=httpx.MockTransport(handler))
    with pytest.raises(AIError):
        await client.chat("s", "u")


@pytest.mark.asyncio
async def test_chat_timeout_raises_ai_error(monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "k")
    monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")

    def handler(request):
        raise httpx.ReadTimeout("timed out")

    client = AIClient(transport=httpx.MockTransport(handler))
    with pytest.raises(AIError):
        await client.chat("s", "u")


@pytest.mark.asyncio
async def test_chat_strips_code_fences(monkeypatch):
    """模型常用 ```json ... ``` 包裹输出，客户端应剥离围栏。"""
    monkeypatch.setenv("AI_API_KEY", "k")
    monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")
    fenced = "```json\n{\"a\": 1}\n```"
    client = AIClient(transport=_mock_transport(_ok_body(fenced)))
    out = await client.chat("s", "u")
    assert out == '{"a": 1}'


# ---------- code-standards-alignment 3.1b: streaming mode for the code stage ----------


def _sse_transport(chunks: list[str]):
    """Mock transport returning an OpenAI-compatible SSE stream."""
    lines = []
    for c in chunks:
        lines.append("data: " + json.dumps({"choices": [{"delta": {"content": c}}]}, ensure_ascii=False))
    lines.append("data: [DONE]")
    lines.append("")
    body = "\n\n".join(lines)
    return httpx.MockTransport(lambda req: httpx.Response(200, text=body, headers={"content-type": "text/event-stream"}))


@pytest.mark.asyncio
async def test_chat_stream_accumulates_chunks(monkeypatch):
    """stream=True：按 SSE 分片累积 content，返回完整拼接文本。"""
    monkeypatch.setenv("AI_API_KEY", "k")
    monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")
    client = AIClient(transport=_sse_transport(["<html>", "<body>部分", "</html>"]))
    out = await client.chat("s", "u", stream=True)
    assert out == "<html><body>部分</html>"


@pytest.mark.asyncio
async def test_chat_stream_sends_stream_flag(monkeypatch):
    """stream=True：请求体带 stream:true。"""
    monkeypatch.setenv("AI_API_KEY", "k")
    monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")
    captured = {}

    def handler(request):
        captured["payload"] = json.loads(request.content.decode())
        body = 'data: {"choices": [{"delta": {"content": "ok"}}]}\n\ndata: [DONE]\n'
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    client = AIClient(transport=httpx.MockTransport(handler))
    out = await client.chat("s", "u", stream=True)
    assert captured["payload"]["stream"] is True
    assert out == "ok"


@pytest.mark.asyncio
async def test_chat_stream_skips_reasoning_chunks(monkeypatch):
    """思考型模型的 delta 可能只含 reasoning_content：跳过不报错。"""
    monkeypatch.setenv("AI_API_KEY", "k")
    monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")
    body = (
        'data: {"choices": [{"delta": {"reasoning_content": "思考中"}}]}\n\n'
        'data: {"choices": [{"delta": {"content": "result"}}]}\n\n'
        "data: [DONE]\n"
    )
    client = AIClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, text=body, headers={"content-type": "text/event-stream"}))
    )
    out = await client.chat("s", "u", stream=True)
    assert out == "result"


@pytest.mark.asyncio
async def test_chat_stream_error_status_raises_friendly(monkeypatch):
    """流式响应的状态码错误：读出错误体，走同一套 user_message 映射。"""
    monkeypatch.setenv("AI_API_KEY", "k")
    monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")

    def handler(request):
        return httpx.Response(401, json={"error": {"message": "bad key"}})

    client = AIClient(transport=httpx.MockTransport(handler))
    with pytest.raises(AIError) as ei:
        await client.chat("s", "u", stream=True)
    assert "认证失败" in ei.value.user_message


@pytest.mark.asyncio
async def test_chat_stream_empty_content_raises(monkeypatch):
    """流结束但零 content：视为格式异常（可诊断而非静默空串）。"""
    monkeypatch.setenv("AI_API_KEY", "k")
    monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")
    body = "data: {\"choices\": [{\"delta\": {\"reasoning_content\": \"only thinking\"}}]}\n\ndata: [DONE]\n"
    client = AIClient(transport=httpx.MockTransport(lambda req: httpx.Response(200, text=body)))
    with pytest.raises(AIError):
        await client.chat("s", "u", stream=True)


# ---------- code-standards-alignment 3.1: per-call timeout ----------


@pytest.mark.asyncio
async def test_extended_timeout_does_not_leak_to_next_call(monkeypatch):
    """long_output 原实现永久污染实例超时；修复后按调用传参，后续调用回到默认 90s。"""
    monkeypatch.setenv("AI_API_KEY", "k")
    monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")
    client = AIClient(transport=_mock_transport(_ok_body("ok")))

    # first call: code-stage extended timeout
    await client.chat("s", "u", timeout=_CODE_TIMEOUT)
    # the instance must not have been mutated
    assert client._default_timeout == _DEFAULT_TIMEOUT

    # second call goes through _http(); the built timeout must be the default
    captured = {}
    orig = httpx.AsyncClient

    class SpyClient(orig):
        def __init__(self, **kwargs):
            captured["timeout"] = kwargs.get("timeout")
            super().__init__(**kwargs)

    import app.ai_client as ai_mod

    real_async = ai_mod.httpx.AsyncClient
    ai_mod.httpx.AsyncClient = SpyClient
    try:
        await client.chat("s", "u")
    finally:
        ai_mod.httpx.AsyncClient = real_async
    assert captured["timeout"].read == _DEFAULT_TIMEOUT


@pytest.mark.asyncio
async def test_extended_timeout_used_when_requested(monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "k")
    monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")
    client = AIClient(transport=_mock_transport(_ok_body("ok")))
    captured = {}

    class SpyClient(httpx.AsyncClient):
        def __init__(self, **kwargs):
            captured["timeout"] = kwargs.get("timeout")
            super().__init__(**kwargs)

    import app.ai_client as ai_mod

    real_async = ai_mod.httpx.AsyncClient
    ai_mod.httpx.AsyncClient = SpyClient
    try:
        await client.chat("s", "u", timeout=240.0)
    finally:
        ai_mod.httpx.AsyncClient = real_async
    assert captured["timeout"].read == 240.0


# ---------- code-standards-alignment 4.1: user_message mapping ----------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "exc,expect_substr",
    [
        (httpx.ConnectError("conn"), "连接失败"),
        (httpx.ConnectTimeout("ct"), "连接失败"),
        (httpx.ReadTimeout("rt"), "超时"),
    ],
)
async def test_transport_errors_map_to_friendly_messages(monkeypatch, exc, expect_substr):
    monkeypatch.setenv("AI_API_KEY", "k")
    monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")

    def handler(request):
        raise exc

    client = AIClient(transport=httpx.MockTransport(handler))
    with pytest.raises(AIError) as ei:
        await client.chat("s", "u")
    assert expect_substr in ei.value.user_message
    # 异常类名不进用户文案（规范 §2.3）
    assert "ConnectError" not in ei.value.user_message
    assert "ReadTimeout" not in ei.value.user_message


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,expect_substr",
    [
        (401, "认证失败"),
        (403, "认证失败"),
        (429, "限流"),
        (500, "暂不可用"),
    ],
)
async def test_http_status_errors_map_to_friendly_messages(monkeypatch, status, expect_substr):
    monkeypatch.setenv("AI_API_KEY", "k")
    monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")

    def handler(request):
        return httpx.Response(status, json={"error": {"message": "internal detail"}})

    client = AIClient(transport=httpx.MockTransport(handler))
    with pytest.raises(AIError) as ei:
        await client.chat("s", "u")
    assert expect_substr in ei.value.user_message


@pytest.mark.asyncio
async def test_str_of_ai_error_is_user_friendly(monkeypatch):
    """str(AIError) 直接用于前端文案的兜底场景：也不得含异常类名。"""
    monkeypatch.setenv("AI_API_KEY", "k")
    monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")

    def handler(request):
        raise httpx.ConnectError("boom")

    client = AIClient(transport=httpx.MockTransport(handler))
    with pytest.raises(AIError) as ei:
        await client.chat("s", "u")
    assert str(ei.value) == ei.value.user_message
    assert "ConnectError" not in str(ei.value)
