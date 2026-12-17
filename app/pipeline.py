"""Pipeline orchestrator (design.md D3b/D3c).

Serially drives analyst -> architect -> developer, validating each stage's
artifact, emitting StageEvent objects (for SSE) and yielding the final stored
record. On failure, emits an `error` StageEvent then raises PipelineError
carrying the stage name and reason.
"""
import logging
import uuid as uuidlib
from dataclasses import dataclass

from app.agents.analyst import Analyst, ContractError as AnalystError
from app.agents.architect import Architect, ContractError as ArchitectError
from app.ai_client import AIError
from app.contracts import AnalysisResult, PlanResult

logger = logging.getLogger("atoms.pipeline")


class PipelineError(Exception):
    def __init__(self, stage: str, reason: str):
        self.stage = stage
        self.reason = reason
        super().__init__(f"阶段 [{stage}] 失败: {reason}")


@dataclass
class StageEvent:
    stage: str          # "analysis" | "plan" | "code"
    kind: str           # "start" | "artifact" | "done" | "error"
    data: object = None # artifact summary for artifact events, error text for error


_STAGE_LABELS = {"analysis": "需求分析", "plan": "方案设计", "code": "编码实现"}


class Pipeline:
    def __init__(self, analyst: Analyst, architect: Architect, developer):
        self._analyst = analyst
        self._architect = architect
        self._developer = developer

    async def run(self, prompt: str, storage, parent_uuid: str | None = None):
        """Async generator yielding StageEvent objects, then the final record dict."""
        parent = storage.get(parent_uuid) if parent_uuid else None
        if parent_uuid and parent is None:
            raise PipelineError("pipeline", f"前驱应用不存在: {parent_uuid}")

        root_uuid = _chain_root(parent) if parent else None

        # ---- stage 1: analysis ----
        yield StageEvent("analysis", "start")
        try:
            analysis = await self._analyst.run(
                prompt,
                parent_title=parent["title"] if parent else None,
                parent_features=(parent.get("analysis") or {}).get("features") if parent else None,
            )
        except (AnalystError, AIError) as e:
            logger.error("阶段 [analysis] 失败: %s: %s", type(e).__name__, str(e))
            yield StageEvent("analysis", "error", str(e))
            raise PipelineError("analysis", str(e)) from e
        yield StageEvent("analysis", "artifact", _analysis_summary(analysis))
        yield StageEvent("analysis", "done")

        # ---- stage 2: plan ----
        yield StageEvent("plan", "start")
        try:
            plan = await self._architect.run(analysis)
        except (ArchitectError, AIError) as e:
            logger.error("阶段 [plan] 失败: %s: %s", type(e).__name__, str(e))
            yield StageEvent("plan", "error", str(e))
            raise PipelineError("plan", str(e)) from e
        yield StageEvent("plan", "artifact", _plan_summary(plan))
        yield StageEvent("plan", "done")

        # ---- stage 3: code ----
        yield StageEvent("code", "start")
        try:
            html = await self._developer.run(plan, parent_html=parent["html"] if parent else None)
        except (AIError, Exception) as e:  # developer raises ContractError subclasses
            from app.agents.developer import ContractError as DeveloperError

            if not isinstance(e, (DeveloperError, AIError)):
                raise
            logger.error("阶段 [code] 失败: %s: %s", type(e).__name__, str(e))
            yield StageEvent("code", "error", str(e))
            raise PipelineError("code", str(e)) from e

        # inject store adapter with the CHAIN ROOT uuid (data continuity across versions).
        # Iteration records keep their own unique uuid but share the chain-root prefix.
        from app.agents.developer import inject_app_store

        store_root = root_uuid if parent else None  # None -> use the fresh record's own uuid
        if store_root:
            html = inject_app_store(html, root_uuid=store_root)
            yield StageEvent("code", "done")
            record = storage.create(
                prompt=prompt,
                analysis=analysis.model_dump(by_alias=True, exclude_none=True),
                plan=plan.model_dump(by_alias=True, exclude_none=True),
                html=html,
                title=analysis.title,
                parent_id=parent["uuid"],
            )
        else:
            fresh_uuid = uuidlib.uuid4().hex
            html = inject_app_store(html, root_uuid=fresh_uuid)
            yield StageEvent("code", "done")
            record = storage.create(
                prompt=prompt,
                analysis=analysis.model_dump(by_alias=True, exclude_none=True),
                plan=plan.model_dump(by_alias=True, exclude_none=True),
                html=html,
                title=analysis.title,
                uuid=fresh_uuid,
            )
        yield record


def _chain_root(parent: dict) -> str:
    """The chain root uuid: the prefix baked into the parent's injected store adapter."""
    import re

    m = re.search(r'app:([0-9a-f]+):', parent.get("html") or "")
    if m:
        return m.group(1)
    return parent["uuid"]


def _analysis_summary(a: AnalysisResult) -> dict:
    return {
        "title": a.title,
        "features": a.features,
        "dataEntities": [d.model_dump(by_alias=True) for d in a.data_entities],
        "changeSummary": a.change_summary,
        "stageLabel": _STAGE_LABELS["analysis"],
    }


def _plan_summary(p: PlanResult) -> dict:
    return {
        "pages": [pg.model_dump(by_alias=True) for pg in p.pages],
        "storageKeys": [sk.model_dump(by_alias=True) for sk in p.storage_keys],
        "interactions": [i.model_dump(by_alias=True) for i in p.interactions],
        "designNotes": p.design_notes,
        "stageLabel": _STAGE_LABELS["plan"],
    }
