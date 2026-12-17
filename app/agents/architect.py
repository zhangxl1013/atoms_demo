"""Architect agent: Analysis artifact -> design Plan artifact."""
import json
import logging

from pydantic import ValidationError

from app.ai_client import AIClient
from app.contracts import AnalysisResult, PlanResult
from app.llm_json import JsonExtractError, extract_json

logger = logging.getLogger("atoms.architect")

SYSTEM_PROMPT = """你是一名资深前端架构师。输入是产品分析师的结构化分析结果，你负责产出实现设计方案。

输出要求（只输出 JSON，不要任何其他文字）：
{
  "pages": [
    {"name": "页面名", "description": "页面结构描述"}
  ],
  "storageKeys": [                              // 每个数据实体对应的存储键
    {"entity": "todo", "key": "todos", "structure": "Array<{text: string, done: boolean}>"}
  ],
  "interactions": [
    {"action": "用户操作", "effect": "产生的状态变化"}
  ],
  "designNotes": "视觉与布局要点（一句话）"
}

规则：
- storageKeys 的 key 使用英文小驼峰，必须覆盖分析中全部 dataEntities
- 所有页面的交互数据读写都通过 storageKeys 定义的键
- 单页面应用优先（pages 通常只有 1 个）"""


class ContractError(Exception):
    """Stage artifact failed contract validation."""


class Architect:
    stage_name = "plan"

    def __init__(self, client: AIClient):
        self._client = client

    async def run(self, analysis: AnalysisResult) -> PlanResult:
        analysis_json = analysis.model_dump(by_alias=True, exclude_none=True)
        raw = await self._client.chat(SYSTEM_PROMPT, json.dumps(analysis_json, ensure_ascii=False))
        return parse_plan(raw)


def parse_plan(raw: str) -> PlanResult:
    try:
        data = extract_json(raw)
    except JsonExtractError as e:
        logger.error("方案阶段 LLM 输出无法解析，原始片段: %s", str(e)[:220])
        raise ContractError("设计方案格式异常，生成失败，请重试") from e
    try:
        return PlanResult(**data)
    except ValidationError as e:
        missing = [err["loc"][0] for err in e.errors() if err["type"] == "missing"]
        if missing:
            raise ContractError(f"设计方案缺少必填字段: {', '.join(missing)}") from e
        raise ContractError(f"设计方案字段不合法: {e.errors()[0]['msg']}") from e
