"""Developer agent: Plan artifact -> self-contained single-file HTML.

Also hosts the post-processing steps (design.md D3):
- validate_html: skeleton check (<html>/<body>)
- inject_app_store: __appStore adapter injected right after <head>
"""
from app.ai_client import _CODE_TIMEOUT, AIClient
from app.contracts import PlanResult

SYSTEM_PROMPT = """你是一名资深前端开发者。输入是架构师的设计方案 JSON，你负责实现一个完整可运行的单文件应用。

硬性要求（必须全部满足）：
1. 输出一个完整的 HTML 文档（<!DOCTYPE html>、<html>、<head>、<body>），所有 CSS 与 JavaScript 内联，不引用任何外部资源（无 CDN、无外链、无网络请求）
2. 所有业务数据的读写必须使用全局对象 window.__appStore（API：get(key)/set(key, value)/remove(key)/subscribe(key, cb)），键名必须与设计方案 storageKeys 中的 key 完全一致
3. 页面必须真实交互：按钮/表单可操作，操作后状态立即更新
4. 界面美观：使用内联 <style>，合理的布局、间距、配色
5. 只输出 HTML 代码本身，不要 markdown 围栏，不要解释文字"""

_APP_STORE_SCRIPT_TEMPLATE = """<script>
(function(){
  var PREFIX = "app:__ROOT_UUID__:";
  var memory = {};
  var available = false;
  try {
    localStorage.setItem(PREFIX + "__probe", "1");
    localStorage.removeItem(PREFIX + "__probe");
    available = true;
  } catch (e) { available = false; }
  var listeners = {};
  function fullKey(k) { return PREFIX + k; }
  function notify(k) {
    (listeners[k] || []).forEach(function(cb) { try { cb(get(k)); } catch (e) {} });
  }
  function get(k) {
    var raw = available ? localStorage.getItem(fullKey(k)) : (memory[k] === undefined ? null : memory[k]);
    if (raw === null || raw === undefined) return null;
    try { return JSON.parse(raw); } catch (e) { return raw; }
  }
  function set(k, v) {
    var raw = JSON.stringify(v);
    if (available) localStorage.setItem(fullKey(k), raw); else memory[k] = raw;
    notify(k);
  }
  function remove(k) {
    if (available) localStorage.removeItem(fullKey(k)); else delete memory[k];
    notify(k);
  }
  function subscribe(k, cb) {
    (listeners[k] = listeners[k] || []).push(cb);
    try { cb(get(k)); } catch (e) {}
  }
  window.__appStore = {
    get: get, set: set, remove: remove, subscribe: subscribe,
    persistent: available
  };
  if (!available) {
    console.warn("__appStore: localStorage 不可用（沙箱环境），数据仅保存在内存中");
  }
})();
</script>"""


class ContractError(Exception):
    """Stage artifact failed contract validation."""


class Developer:
    stage_name = "code"

    def __init__(self, client: AIClient):
        self._client = client

    async def run(self, plan: PlanResult, parent_html: str | None = None) -> str:
        plan_json = plan.model_dump(by_alias=True, exclude_none=True)
        import json

        user_prompt = "设计方案：\n" + json.dumps(plan_json, ensure_ascii=False, indent=2)
        if parent_html:
            user_prompt += (
                "\n\n这是对既有应用的迭代。请尽量保留既有结构与交互逻辑，"
                "在此基础上实现方案的全部要求。既有应用源码：\n" + parent_html
            )
        # stream=True: read timeout applies per-chunk, so a minutes-long
        # generation cannot blow the fixed 240s window (timeout-hit incident)
        raw = await self._client.chat(SYSTEM_PROMPT, user_prompt, timeout=_CODE_TIMEOUT, stream=True)
        return validate_html(raw)


def validate_html(html: str) -> str:
    """Skeleton check: must contain <html>, <body> and closing </html>; returns trimmed html."""
    t = html.strip()
    low = t.lower()
    if "<html" not in low or "<body" not in low:
        raise ContractError("产物缺少 <html>/<body> 骨架，不是合法 HTML 文档")
    if "</html>" not in low:
        raise ContractError("产物缺少 </html> 闭合标签，可能被截断")
    return t


def inject_app_store(html: str, root_uuid: str) -> str:
    """Inject the __appStore adapter right after <head>.

    The key prefix `app:{rootUuid}:` is shared across the whole version chain,
    which is exactly what makes data survive iterations (design.md D3).
    """
    low = html.lower()
    head_pos = low.find("<head>")
    if head_pos == -1:
        raise ContractError("产物缺少 <head>，无法注入存储适配层")
    insert_at = head_pos + len("<head>")
    script = _APP_STORE_SCRIPT_TEMPLATE.replace("__ROOT_UUID__", root_uuid)
    return html[:insert_at] + script + html[insert_at:]
