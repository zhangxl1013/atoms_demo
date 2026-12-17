"""REST API routes: generate (SSE), app serving, download, list, delete.

Design ref: D3c (SSE via StreamingResponse), D4 (independent app route + CSP).
code-standards-alignment D3: SSE heartbeat (10s `:ping` comment lines) during
idle model calls, so proxies/SLBs do not cut the stream on a minutes-long
code stage. Comment lines never enter frontend message handling.
"""
import asyncio
import json

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.agents.analyst import Analyst
from app.agents.architect import Architect
from app.agents.developer import Developer
from app.ai_client import AIClient
from app.pipeline import Pipeline, PipelineError, StageEvent
from app.runtime import get_storage

router = APIRouter()

# Test hook: when set, AIClient instances use this transport instead of network.
_transport_override = None


class GenerateRequest(BaseModel):
    # 2000-char cap (code-standards-alignment D6): longer briefs should be
    # split into core-first + iterations (v1->v2) instead of one giant prompt.
    prompt: str = Field(min_length=1, max_length=2000)
    parent_id: str | None = Field(default=None, alias="parentId")

    model_config = {"populate_by_name": True}


def _build_pipeline() -> Pipeline:
    client = AIClient(transport=_transport_override)
    return Pipeline(analyst=Analyst(client), architect=Architect(client), developer=Developer(client))


def _sse(data: dict) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


_HEARTBEAT_INTERVAL = 10.0  # seconds of stream idleness before a `:ping`


@router.post("/api/generate")
async def generate(req: GenerateRequest):
    prompt = (req.prompt or "").strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="需求描述不能为空")

    async def event_stream():
        pipeline = _build_pipeline()
        queue: asyncio.Queue = asyncio.Queue()

        async def run_pipeline():
            try:
                async for ev in pipeline.run(prompt=prompt, storage=get_storage(), parent_uuid=req.parent_id):
                    await queue.put(ev)
            except PipelineError as e:
                await queue.put(e)
            finally:
                await queue.put(None)  # sentinel: pipeline finished

        producer = asyncio.create_task(run_pipeline())
        try:
            while True:
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=_HEARTBEAT_INTERVAL)
                except asyncio.TimeoutError:
                    # idle: heartbeat comment line (never enters frontend message body)
                    yield ":ping\n\n"
                    continue
                if ev is None:
                    break
                if isinstance(ev, PipelineError):
                    # error event already emitted inside pipeline; terminate cleanly
                    yield _sse({"type": "fatal", "stage": ev.stage, "error": str(ev)})
                    continue
                if isinstance(ev, StageEvent):
                    payload = {"type": ev.kind, "stage": ev.stage}
                    if ev.kind == "artifact":
                        payload["data"] = _jsonable(ev.data)
                    elif ev.kind == "error":
                        payload["error"] = str(ev.data)
                    yield _sse(payload)
                else:
                    # final record
                    rec = dict(ev)
                    rec["analysis"] = _jsonable(rec.get("analysis"))
                    rec["plan"] = _jsonable(rec.get("plan"))
                    yield _sse({"type": "final", "record": _jsonable(rec)})
        finally:
            producer.cancel()
            try:
                await producer
            except (asyncio.CancelledError, Exception):
                pass

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


def _jsonable(obj):
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(i) for i in obj]
    return str(obj)


@router.get("/api/apps")
def list_apps(page: int = Query(default=1, ge=1), pageSize: int | None = Query(default=None, ge=1, le=100)):
    """History list. Without pageSize: full list (back-compat, old shape).

    With pageSize: returns {items, total, page, pageSize} (new paginated shape).
    """
    storage = get_storage()
    if not pageSize:
        return storage.list_all()
    items, total = storage.list_page(page=page, page_size=pageSize)
    return {"items": items, "total": total, "page": page, "pageSize": pageSize}


@router.get("/api/apps/{rec_uuid}")
def get_app(rec_uuid: str):
    rec = get_storage().get(rec_uuid)
    if rec is None:
        raise HTTPException(status_code=404, detail="应用不存在")
    rec["analysis"] = _jsonable(rec.get("analysis"))
    rec["plan"] = _jsonable(rec.get("plan"))
    return rec


@router.get("/api/apps/{rec_uuid}/versions")
def get_versions(rec_uuid: str):
    """版本链：从该记录向上追溯到链根，再向下收集全链。"""
    storage = get_storage()
    seen = {}
    cur = storage.get(rec_uuid)
    if cur is None:
        raise HTTPException(status_code=404, detail="应用不存在")
    # walk up
    chain = [cur]
    while chain[0].get("parent_id"):
        parent = storage.get(chain[0]["parent_id"])
        if parent is None:
            break
        chain.insert(0, parent)
    # collect descendants of the root
    frontier = [chain[0]]
    while frontier:
        node = frontier.pop()
        if node["uuid"] in seen:
            continue
        seen[node["uuid"]] = node
        for child in storage.children_of(node["uuid"]):
            child_full = storage.get(child["uuid"])
            if child_full:
                frontier.append(child_full)
    ordered = sorted(seen.values(), key=lambda r: r["created_at"])
    return [
        {
            "uuid": r["uuid"],
            "title": r["title"],
            "created_at": r["created_at"],
            "is_current": r["uuid"] == rec_uuid,
        }
        for r in ordered
    ]


@router.delete("/api/apps/{rec_uuid}")
def delete_app(rec_uuid: str):
    ok = get_storage().remove(rec_uuid)
    if not ok:
        raise HTTPException(status_code=404, detail="应用不存在")
    return {"ok": True}


@router.get("/app/{rec_uuid}")
def serve_app(rec_uuid: str):
    rec = get_storage().get(rec_uuid)
    if rec is None:
        raise HTTPException(status_code=404, detail="应用不存在")
    return HTMLResponse(
        content=rec["html"],
        headers={
            "Content-Security-Policy": "default-src 'self' 'unsafe-inline'; script-src 'unsafe-inline'; style-src 'unsafe-inline'",
        },
    )


@router.get("/api/apps/{rec_uuid}/download")
def download_app(rec_uuid: str):
    rec = get_storage().get(rec_uuid)
    if rec is None:
        raise HTTPException(status_code=404, detail="应用不存在")
    from urllib.parse import quote

    ascii_name = "".join(c for c in rec["title"] if ord(c) < 128 and (c.isalnum() or c in "-_ ")).strip() or "app"
    utf8_name = quote(rec["title"])
    from fastapi.responses import Response

    return Response(
        content=rec["html"],
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{ascii_name}.html\"; filename*=UTF-8''{utf8_name}.html"
            )
        },
    )
