"""Task 2.5: pipeline orchestrator - serial stages, per-stage validation, error with stage name."""
import json

import httpx
import pytest

from app.agents.analyst import Analyst
from app.agents.architect import Architect
from app.agents.developer import Developer
from app.pipeline import Pipeline, PipelineError, StageEvent


def _mock_client(content: str):
    from app.ai_client import AIClient

    return AIClient(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
        )
    )


@pytest.fixture
def pipeline(sample_analysis, sample_plan, sample_html):
    """A pipeline whose mocked model returns valid artifacts for every stage."""
    # The mock returns the same content for all three calls; craft a response
    # that satisfies analyst, architect and developer in sequence instead:
    return Pipeline(analyst=None, architect=None, developer=None)


class TestPipelineHappyPath:
    @pytest.mark.asyncio
    async def test_three_stages_in_order(self, sample_analysis, sample_plan, sample_html, tmp_db):
        """串行三阶段：事件流顺序为 analysis -> plan -> code -> final。"""
        responses = [
            json.dumps(sample_analysis, ensure_ascii=False),
            json.dumps(sample_plan, ensure_ascii=False),
            sample_html,
        ]
        calls = []

        def handler(req: httpx.Request) -> httpx.Response:
            calls.append(1)
            return httpx.Response(200, json={"choices": [{"message": {"content": responses[len(calls) - 1]}}]})

        from app.ai_client import AIClient

        client = AIClient(transport=httpx.MockTransport(handler))
        p = Pipeline(analyst=Analyst(client), architect=Architect(client), developer=Developer(client))
        events = []
        rec = None
        async for ev in p.run(prompt="做一个待办清单", storage=tmp_db):
            if isinstance(ev, StageEvent):
                events.append(ev)
            else:
                rec = ev
        stage_names = [e.stage for e in events if e.kind == "start"]
        assert stage_names == ["analysis", "plan", "code"]
        # final record persisted
        assert rec["title"] == "待办清单"
        assert "html" in rec
        assert tmp_db.get(rec["uuid"]) is not None

    @pytest.mark.asyncio
    async def test_artifact_events_carry_summary(self, sample_analysis, sample_plan, sample_html, tmp_db):
        responses = [
            json.dumps(sample_analysis, ensure_ascii=False),
            json.dumps(sample_plan, ensure_ascii=False),
            sample_html,
        ]
        calls = []

        def handler(req):
            calls.append(1)
            return httpx.Response(200, json={"choices": [{"message": {"content": responses[len(calls) - 1]}}]})

        from app.ai_client import AIClient

        client = AIClient(transport=httpx.MockTransport(handler))
        p = Pipeline(analyst=Analyst(client), architect=Architect(client), developer=Developer(client))
        artifact_events = []
        async for ev in p.run(prompt="x", storage=tmp_db):
            if isinstance(ev, StageEvent) and ev.kind == "artifact":
                artifact_events.append(ev)
        assert [e.stage for e in artifact_events] == ["analysis", "plan"]
        assert "待办清单" in str(artifact_events[0].data) or artifact_events[0].data


class TestPipelineFailures:
    @pytest.mark.asyncio
    async def test_stage_failure_names_stage(self, tmp_db):
        """analysis 阶段返回垃圾 -> PipelineError 且 stage == analysis，后续阶段不执行。"""
        from app.ai_client import AIClient

        client = AIClient(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(200, json={"choices": [{"message": {"content": "not json at all"}}]})
            )
        )
        calls = []

        class SpyArchitect(Architect):
            async def run(self, analysis):
                calls.append("architect")
                return await super().run(analysis)

        p = Pipeline(analyst=Analyst(client), architect=SpyArchitect(client), developer=Developer(client))
        with pytest.raises(PipelineError) as exc_info:
            async for _ in p.run(prompt="x", storage=tmp_db):
                pass
        assert exc_info.value.stage == "analysis"
        assert calls == []  # architect never ran

    @pytest.mark.asyncio
    async def test_error_event_before_raise(self, sample_analysis, tmp_db):
        """失败时先产出 error 事件再抛异常，便于 SSE 转发。"""
        from app.ai_client import AIClient

        client = AIClient(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(200, json={"choices": [{"message": {"content": "not json"}}]})
            )
        )
        p = Pipeline(analyst=Analyst(client), architect=Architect(client), developer=Developer(client))
        error_events = []
        with pytest.raises(PipelineError):
            async for ev in p.run(prompt="x", storage=tmp_db):
                if isinstance(ev, StageEvent) and ev.kind == "error":
                    error_events.append(ev)
        assert len(error_events) == 1
        assert error_events[0].stage == "analysis"


class TestPipelineIteration:
    @pytest.mark.asyncio
    async def test_parent_context_flows(self, sample_analysis, sample_plan, sample_html, tmp_db):
        """迭代模式：parentId 存在时，新记录 parent_id 指向前驱。"""
        from app.agents.developer import inject_app_store

        parent_uuid = "root" + "a" * 28  # 32-char chain root
        parent = tmp_db.create(prompt="v1", analysis=sample_analysis, plan=sample_plan,
                               html=inject_app_store(sample_html, root_uuid=parent_uuid),
                               title="待办清单", uuid=parent_uuid)
        responses = [
            json.dumps(dict(sample_analysis, changeSummary="加深色"), ensure_ascii=False),
            json.dumps(sample_plan, ensure_ascii=False),
            sample_html,
        ]
        calls = []

        def handler(req):
            calls.append(1)
            return httpx.Response(200, json={"choices": [{"message": {"content": responses[len(calls) - 1]}}]})

        from app.ai_client import AIClient

        client = AIClient(transport=httpx.MockTransport(handler))
        p = Pipeline(analyst=Analyst(client), architect=Architect(client), developer=Developer(client))
        rec = None
        async for ev in p.run(prompt="加深色模式", storage=tmp_db, parent_uuid=parent["uuid"]):
            if not isinstance(ev, StageEvent):
                rec = ev
        assert rec["parent_id"] == parent["uuid"]

    @pytest.mark.asyncio
    async def test_root_uuid_injection_uses_chain_root(self, sample_analysis, sample_plan, sample_html, tmp_db):
        """版本链的存储前缀取 root（v1 的 uuid），迭代版沿用同前缀 -> 数据延续。"""
        from app.agents.developer import inject_app_store

        parent_uuid = "root" + "b" * 28
        parent = tmp_db.create(prompt="v1", analysis=sample_analysis, plan=sample_plan,
                               html=inject_app_store(sample_html, root_uuid=parent_uuid),
                               title="T", uuid=parent_uuid)
        responses = [
            json.dumps(dict(sample_analysis, changeSummary="c"), ensure_ascii=False),
            json.dumps(sample_plan, ensure_ascii=False),
            sample_html,
        ]
        calls = []

        def handler(req):
            calls.append(1)
            return httpx.Response(200, json={"choices": [{"message": {"content": responses[len(calls) - 1]}}]})

        from app.ai_client import AIClient

        client = AIClient(transport=httpx.MockTransport(handler))
        p = Pipeline(analyst=Analyst(client), architect=Architect(client), developer=Developer(client))
        rec = None
        async for ev in p.run(prompt="v2", storage=tmp_db, parent_uuid=parent["uuid"]):
            if not isinstance(ev, StageEvent):
                rec = ev
        assert f"app:{parent['uuid']}:" in rec["html"]
