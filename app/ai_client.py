"""OpenAI-compatible Chat Completions client (design.md D5).

Key point: the only module that touches the model API. `AI_API_KEY` never
leaves the server process. httpx async with per-call timeout (D3b risk item).

code-standards-alignment D4: AIError carries a user-facing Chinese message
(`user_message`); technical details (exception class, raw error body) go to
server-side logs only. str(AIError) returns the user message so SSE error
events are safe by construction.
"""
import json
import logging
import os

import httpx

logger = logging.getLogger("atoms.ai_client")


class AIError(Exception):
    """Raised on transport/API errors from the model service.

    str(e) is the user-facing message; internal detail is logged server-side.
    """

    def __init__(self, user_message: str):
        self.user_message = user_message
        super().__init__(user_message)


# Per-stage caps (design.md Risks): short stages 90s, code generation 240s.
_DEFAULT_TIMEOUT = 90.0
_CODE_TIMEOUT = 240.0


class AIClient:
    def __init__(self, transport: httpx.MockTransport | None = None, timeout: float | None = None):
        self._base_url = os.environ.get("AI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self._api_key = os.environ.get("AI_API_KEY", "")
        self._model = os.environ.get("AI_MODEL", "gpt-4o-mini")
        self._default_timeout = timeout or _DEFAULT_TIMEOUT
        self._transport = transport  # injected in tests only

    def _http(self, timeout: float) -> httpx.AsyncClient:
        # connect timeout short, read timeout long (code gen can take minutes)
        to = httpx.Timeout(timeout, connect=15.0)
        kwargs = {"timeout": to}
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.AsyncClient(**kwargs)

    async def chat(self, system_prompt: str, user_prompt: str, model: str | None = None,
                   timeout: float | None = None, stream: bool = False) -> str:
        """One chat completion; returns assistant message content, fences stripped.

        Timeout is per-call (code-standards-alignment D5): the code stage passes
        _CODE_TIMEOUT; everything else uses the 90s default. The instance is
        never mutated - one extended call must not leak into later calls.

        stream=True (code stage): the read timeout then applies per-chunk, not
        to the whole response - as long as the model keeps producing tokens the
        call lives, so a minutes-long generation cannot blow a fixed read
        timeout (the timeout-hit incident that motivated this flag).
        """
        read_timeout = timeout or self._default_timeout
        payload = {
            "model": model or self._model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.3,
        }
        if stream:
            payload["stream"] = True
        headers = {"Authorization": f"Bearer {self._api_key}"}
        try:
            async with self._http(read_timeout) as http:
                if stream:
                    return await self._chat_streamed(http, payload, headers)
                resp = await http.post(f"{self._base_url}/chat/completions", json=payload, headers=headers)
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            logger.error("模型服务连接失败: %s: %s", type(e).__name__, e)
            raise AIError("模型服务连接失败，请检查网络或 API 地址配置后重试") from e
        except httpx.ReadTimeout as e:
            logger.error("模型服务读超时: %s", type(e).__name__)
            raise AIError("模型响应超时，请重试（生成内容较长时可能偶发）") from e
        except httpx.HTTPError as e:
            logger.error("模型服务传输异常: %s: %s", type(e).__name__, e)
            raise AIError("模型服务连接异常，请重试") from e
        return self._parse_completion(resp)

    async def _chat_streamed(self, http: httpx.AsyncClient, payload: dict, headers: dict) -> str:
        """SSE-streaming completion: accumulate delta.content chunks.

        Reasoning-only deltas (GLM thinking mode) are skipped. Same error
        mapping as non-stream mode. If the upstream ignores the stream flag
        and answers with a plain JSON body, fall back to the non-stream
        parser (some OpenAI-compatible gateways do not support streaming).
        """
        parts: list[str] = []
        req = http.build_request("POST", f"{self._base_url}/chat/completions", json=payload, headers=headers)
        try:
            resp = await http.send(req, stream=True)
            try:
                if resp.status_code >= 400:
                    self._raise_for_status(resp)
                ctype = resp.headers.get("content-type", "")
                if "event-stream" not in ctype:
                    # upstream answered non-stream despite the flag
                    await resp.aread()
                    return self._parse_completion(resp)
                buf = ""
                async for chunk in resp.aiter_text():
                    buf += chunk
                    while "\n" in buf:
                        line, buf = buf.split("\n", 1)
                        self._consume_sse_line(line, parts)
                if buf:
                    self._consume_sse_line(buf, parts)
            finally:
                await resp.aclose()
        except httpx.ReadTimeout as e:
            logger.error("模型服务流式读超时（分片间隔超过 %ss）: %s", self._default_timeout, type(e).__name__)
            raise AIError("模型响应超时，请重试（模型长时间无输出）") from e
        except httpx.HTTPError as e:
            logger.error("模型服务流式传输异常: %s: %s", type(e).__name__, e)
            raise AIError("模型服务连接异常，请重试") from e
        if not parts:
            logger.error("模型流式响应结束但未产出任何内容")
            raise AIError("模型响应格式异常，请重试")
        return _strip_fences("".join(parts))

    @staticmethod
    def _consume_sse_line(line: str, parts: list[str]) -> None:
        """One SSE line: `data: {...}` -> append delta.content; skip [DONE]/comments."""
        line = line.strip()
        if not line.startswith("data:"):
            return  # comment lines (`:ping` keep-alives from upstream) and blanks
        data = line[5:].strip()
        if data == "[DONE]":
            return
        try:
            obj = json.loads(data)
            delta = obj.get("choices", [{}])[0].get("delta", {})
        except (json.JSONDecodeError, IndexError, ValueError, TypeError):
            return  # malformed chunk: skip rather than kill the stream
        content = delta.get("content")
        if content:
            parts.append(content)

    def _raise_for_status(self, resp: httpx.Response) -> None:
        detail = ""
        try:
            body = resp.json()
            detail = body.get("error", {}).get("message", "")
        except Exception:
            pass
        logger.error("模型服务返回 %s: %s", resp.status_code, detail)
        if resp.status_code in (401, 403):
            raise AIError("模型服务认证失败，请检查 AI_API_KEY 配置")
        if resp.status_code == 429:
            raise AIError("模型服务限流，请稍后重试")
        raise AIError(f"模型服务暂不可用（{resp.status_code}），请稍后重试")

    def _parse_completion(self, resp: httpx.Response) -> str:
        if resp.status_code >= 400:
            self._raise_for_status(resp)
        try:
            content = resp.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, ValueError) as e:
            logger.error("模型响应格式异常: %s", e)
            raise AIError("模型响应格式异常，请重试") from e
        return _strip_fences(content)


def _strip_fences(text: str) -> str:
    """Remove leading/trailing markdown code fences if present."""
    t = text.strip()
    if t.startswith("```"):
        # drop first fence line
        t = t.split("\n", 1)[1] if "\n" in t else t[3:]
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    return t.strip()
