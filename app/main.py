"""FastAPI application entry: static host + REST API + generated-app serving.

Design ref: design.md D1 (single process, single port).
"""
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

PUBLIC_DIR = Path(__file__).resolve().parents[1] / "public"

app = FastAPI(title="Atoms Demo")


@app.exception_handler(RequestValidationError)
async def validation_to_400(request: Request, exc: RequestValidationError):
    """Pydantic 校验失败（如需求超长）映射为 400 + 中文文案（规范 §2.3 错误语义分层）。

    FastAPI 默认 422 是面向开发者的契约错误形态；本项目面向最终用户。
    """
    for err in exc.errors():
        if err.get("type") == "string_too_long" and "prompt" in err.get("loc", ()):
            return JSONResponse(status_code=400, content={"detail": "需求描述过长（上限 2000 字），建议先生成核心功能再逐步迭代"})
        if err.get("type") == "string_too_short" and "prompt" in err.get("loc", ()):
            return JSONResponse(status_code=400, content={"detail": "需求描述不能为空"})
    return JSONResponse(status_code=400, content={"detail": "请求参数不合法"})

# Static host (public/index.html served at /)
app.mount("/static", StaticFiles(directory=PUBLIC_DIR), name="static")

from app import routes  # noqa: E402  (after app creation to register routes)

app.include_router(routes.router)


@app.get("/")
def index():
    from fastapi.responses import FileResponse

    return FileResponse(PUBLIC_DIR / "index.html")
