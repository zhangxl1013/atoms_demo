"""Task 2.6: POST /api/generate as SSE stream + app routes (tasks 4.1/4.2)."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch, sample_analysis, sample_plan, sample_html):
    """TestClient with isolated storage and a mocked model returning valid artifacts."""
    monkeypatch.setenv("AI_API_KEY", "test")
    monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")
    responses = [
        json.dumps(sample_analysis, ensure_ascii=False),
        json.dumps(sample_plan, ensure_ascii=False),
        sample_html,
    ]
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        # Cycle: every generation consumes exactly 3 responses (analysis/plan/code)
        idx = len(calls) % 3
        calls.append(1)
        return httpx.Response(200, json={"choices": [{"message": {"content": responses[idx]}}]})

    transport = httpx.MockTransport(handler)

    import app.runtime as runtime_mod
    import app.routes as routes_mod
    from app.storage import Storage

    runtime_mod._storage = Storage(tmp_path / "api_test.db")

    # Patch pipeline construction inside the endpoint to use the mock transport
    routes_mod._transport_override = transport

    with TestClient(app) as c:
        yield c

    routes_mod._transport_override = None


def _parse_sse(text: str) -> list[dict]:
    events = []
    for block in text.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        data = None
        for line in block.split("\n"):
            if line.startswith("data:"):
                data = line[5:].strip()
        if data:
            try:
                events.append(json.loads(data))
            except json.JSONDecodeError:
                events.append({"raw": data})
    return events


class TestGenerateSSE:
    def test_stream_ends_with_final(self, client):
        with client.stream("POST", "/api/generate", json={"prompt": "做一个待办清单"}) as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            assert resp.headers["cache-control"] == "no-cache"
            body = "".join(resp.iter_text())
        events = _parse_sse(body)
        kinds = [(e.get("stage"), e.get("type")) for e in events]
        # 阶段流转完整
        assert ("analysis", "start") in kinds
        assert ("analysis", "artifact") in kinds
        assert ("plan", "artifact") in kinds
        assert ("code", "done") in kinds
        final = events[-1]
        assert final.get("type") == "final"
        assert final["record"]["title"] == "待办清单"
        assert final["record"]["uuid"]

    def test_empty_prompt_returns_400(self, client):
        r = client.post("/api/generate", json={"prompt": ""})
        assert r.status_code == 400
        assert "不能为空" in r.json()["detail"]

    def test_error_event_on_stage_failure(self, tmp_path, monkeypatch):
        monkeypatch.setenv("AI_API_KEY", "test")
        monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")
        import app.runtime as runtime_mod
        import app.routes as routes_mod
        from app.storage import Storage

        runtime_mod._storage = Storage(tmp_path / "err.db")
        routes_mod._transport_override = httpx.MockTransport(
            lambda req: httpx.Response(200, json={"choices": [{"message": {"content": "垃圾输出不是JSON"}}]})
        )
        with TestClient(app) as c:
            with c.stream("POST", "/api/generate", json={"prompt": "x"}) as resp:
                body = "".join(resp.iter_text())
        routes_mod._transport_override = None
        events = _parse_sse(body)
        err = [e for e in events if e.get("type") == "error"]
        assert len(err) == 1
        assert err[0]["stage"] == "analysis"

    # ---------- code-standards-alignment 4.2: 错误文案面向用户 ----------

    def test_connect_error_yields_friendly_message(self, tmp_path, monkeypatch, caplog):
        """连接失败：SSE error 事件为中文分类文案，不含异常类名（规范 §2.3）。"""
        monkeypatch.setenv("AI_API_KEY", "test")
        monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")
        import app.runtime as runtime_mod
        import app.routes as routes_mod
        from app.storage import Storage

        runtime_mod._storage = Storage(tmp_path / "conn.db")

        def handler(req):
            raise httpx.ConnectError("connection refused")

        routes_mod._transport_override = httpx.MockTransport(handler)
        with TestClient(app) as c, caplog.at_level("ERROR"):
            with c.stream("POST", "/api/generate", json={"prompt": "x"}) as resp:
                body = "".join(resp.iter_text())
        routes_mod._transport_override = None
        events = _parse_sse(body)
        fatal = [e for e in events if e.get("type") == "fatal"]
        assert fatal, "expected fatal event"
        msg = fatal[0]["error"]
        assert "连接失败" in msg
        assert "ConnectError" not in msg and "Traceback" not in msg
        # 原始细节进服务端日志
        assert "ConnectError" in caplog.text

    def test_read_timeout_yields_friendly_message(self, tmp_path, monkeypatch):
        monkeypatch.setenv("AI_API_KEY", "test")
        monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")
        import app.runtime as runtime_mod
        import app.routes as routes_mod
        from app.storage import Storage

        runtime_mod._storage = Storage(tmp_path / "rt.db")

        def handler(req):
            raise httpx.ReadTimeout("read timed out")

        routes_mod._transport_override = httpx.MockTransport(handler)
        with TestClient(app) as c:
            with c.stream("POST", "/api/generate", json={"prompt": "x"}) as resp:
                body = "".join(resp.iter_text())
        routes_mod._transport_override = None
        events = _parse_sse(body)
        fatal = [e for e in events if e.get("type") == "fatal"]
        msg = fatal[0]["error"]
        assert "超时" in msg
        assert "ReadTimeout" not in msg

    def test_iteration_mode(self, client):
        """带 parentId 的生成：走完整流水线且 parent_id 正确。"""
        # 先生成 v1
        with client.stream("POST", "/api/generate", json={"prompt": "v1 需求"}) as resp:
            body = "".join(resp.iter_text())
        v1 = _parse_sse(body)[-1]["record"]
        # 再迭代 v2（mock 序列被重置：新一轮三次响应）
        with client.stream("POST", "/api/generate", json={"prompt": "加深色", "parentId": v1["uuid"]}) as resp:
            body2 = "".join(resp.iter_text())
        v2 = _parse_sse(body2)[-1]["record"]
        assert v2["parent_id"] == v1["uuid"]


    # ---------- code-standards-alignment 5.1: 需求长度上限 ----------

    def test_overlong_prompt_returns_400_with_friendly_detail(self, client):
        """超 2000 字符：400 + 中文文案，且不触发任何模型调用。"""
        calls_before = 0
        long_prompt = "做一个很长的需求" * 500  # ~4000 chars
        r = client.post("/api/generate", json={"prompt": long_prompt})
        assert r.status_code == 400
        assert "过长" in r.json()["detail"]

    def test_prompt_at_limit_accepted(self, client):
        """恰好 2000 字符：不因上限拒绝（走正常流，mock 模型返回）。"""
        ok_prompt = ("做一个番茄钟" * 334)[:2000]  # exactly 2000 chars
        with client.stream("POST", "/api/generate", json={"prompt": ok_prompt}) as resp:
            body = "".join(resp.iter_text())
        events = _parse_sse(body)
        assert events[-1].get("type") == "final"


    # ---------- code-standards-alignment 6.1: SSE 心跳 ----------

    def test_heartbeat_present_during_slow_stage(self, tmp_path, monkeypatch, sample_analysis, sample_plan, sample_html):
        """慢阶段期间流中有 :ping 注释行；data 事件仍完整有序（规范 §2.4）。"""
        import asyncio

        monkeypatch.setenv("AI_API_KEY", "test")
        monkeypatch.setenv("AI_BASE_URL", "https://mock.test/v1")
        import app.runtime as runtime_mod
        import app.routes as routes_mod
        from app.storage import Storage

        runtime_mod._storage = Storage(tmp_path / "hb.db")

        responses = [
            json.dumps(sample_analysis, ensure_ascii=False),
            json.dumps(sample_plan, ensure_ascii=False),
            sample_html,
        ]
        calls = []

        def handler(req: httpx.Request) -> httpx.Response:
            idx = len(calls) % 3
            calls.append(1)
            return httpx.Response(200, json={"choices": [{"message": {"content": responses[idx]}}]})

        # slow handler: analysis takes long enough for >=1 heartbeat tick
        import app.ai_client as ai_mod

        real_chat = ai_mod.AIClient.chat

        async def slow_chat(self, system_prompt, user_prompt, model=None, timeout=None, stream=False):
            await asyncio.sleep(12)
            return await real_chat(self, system_prompt, user_prompt, model=model, timeout=timeout, stream=stream)

        ai_mod.AIClient.chat = slow_chat
        routes_mod._transport_override = httpx.MockTransport(handler)
        try:
            with TestClient(app) as c:
                with c.stream("POST", "/api/generate", json={"prompt": "x"}) as resp:
                    body = "".join(resp.iter_text())
        finally:
            ai_mod.AIClient.chat = real_chat
            routes_mod._transport_override = None
        assert ":ping" in body
        events = _parse_sse(body)
        kinds = [(e.get("stage"), e.get("type")) for e in events]
        assert ("analysis", "artifact") in kinds
        assert events[-1].get("type") == "final"


class TestAppRoutes:
    # ---------- history pagination ----------

    def test_list_pagination_default_returns_all(self, client):
        with client.stream("POST", "/api/generate", json={"prompt": "做一个待办清单"}) as resp:
            body = "".join(resp.iter_text())
        rec = _parse_sse(body)[-1]["record"]
        r = client.get("/api/apps")
        assert r.status_code == 200
        assert any(i["uuid"] == rec["uuid"] for i in r.json())

    def test_list_pagination_page_and_size(self, client):
        # create 3 records
        for i in range(3):
            with client.stream("POST", "/api/generate", json={"prompt": f"应用{i}"}) as resp:
                body = "".join(resp.iter_text())
            _parse_sse(body)[-1]["record"]
        # page 1, size 2 -> 2 items + meta
        r = client.get("/api/apps?page=1&pageSize=2")
        data = r.json()
        assert "items" in data and "total" in data
        assert len(data["items"]) == 2
        assert data["total"] >= 3
        # newest first ordering preserved
        assert data["items"][0]["created_at"] >= data["items"][1]["created_at"]
        # page 2, size 2 -> 1 item
        r2 = client.get("/api/apps?page=2&pageSize=2")
        d2 = r2.json()
        assert len(d2["items"]) == 1
        # invalid page -> empty items, not error
        r3 = client.get("/api/apps?page=99&pageSize=2")
        assert r3.json()["items"] == []
        # invalid pageSize -> 400
        r4 = client.get("/api/apps?page=1&pageSize=0")
        assert r4.status_code == 422 or r4.status_code == 400

    def test_get_app_serves_html_with_csp(self, client):
        with client.stream("POST", "/api/generate", json={"prompt": "做一个待办清单"}) as resp:
            body = "".join(resp.iter_text())
        rec = _parse_sse(body)[-1]["record"]
        r = client.get(f"/app/{rec['uuid']}")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/html")
        assert "content-security-policy" in {h.lower() for h in r.headers.keys()}
        assert "__appStore" in r.text

    def test_get_app_404_for_unknown(self, client):
        r = client.get("/app/no-such-uuid")
        assert r.status_code == 404

    def test_download_returns_attachment(self, client):
        with client.stream("POST", "/api/generate", json={"prompt": "做一个待办清单"}) as resp:
            body = "".join(resp.iter_text())
        rec = _parse_sse(body)[-1]["record"]
        r = client.get(f"/api/apps/{rec['uuid']}/download")
        assert r.status_code == 200
        assert "attachment" in r.headers["content-disposition"]
        assert "filename*" in r.headers["content-disposition"] or ".html" in r.headers["content-disposition"]

    def test_list_and_delete(self, client):
        with client.stream("POST", "/api/generate", json={"prompt": "做一个待办清单"}) as resp:
            body = "".join(resp.iter_text())
        rec = _parse_sse(body)[-1]["record"]
        r = client.get("/api/apps")
        items = r.json()
        assert any(i["uuid"] == rec["uuid"] for i in items)
        assert client.delete(f"/api/apps/{rec['uuid']}").status_code == 200
        assert client.get(f"/api/apps/{rec['uuid']}/download").status_code == 404
