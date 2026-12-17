# Tasks

> 优先级（design.md D8）：组 1-4 = P0 必做（核心主流程）；组 5-6 = P1 应做（两个延展能力）；组 7 = 交付必备；打磨项为 P2。任务顺序即收敛顺序。在线访问/部署不在本任务清单内（design.md D7：后置）。

## 1. 项目骨架与服务端基座

- [x] 1.1 初始化 Python 项目：`requirements.txt`（fastapi/uvicorn/httpx/pydantic）、`app/main.py` 入口（FastAPI 实例 + `StaticFiles` 挂载 `public/`）、`public/` 与 `data/` 目录、根目录 `run.py` 一条命令启动（默认 8000 端口）；验证 `python run.py` 后 `GET /` 返回占位页面
- [x] 1.2 实现存储模块 `app/storage.py`（标准库 sqlite3，单表 `apps`：uuid/title/prompt/analysis/plan/html/parent_id/created_at），提供 create/list/get/remove；验证单元冒烟：写入后重启进程仍可读出

## 2. 多智能体流水线（核心主流程）

- [x] 2.1 实现服务端 AI 客户端模块 `app/ai_client.py`（httpx async）：读取 `AI_API_KEY`/`AI_BASE_URL` 环境变量，调用 OpenAI 兼容 Chat Completions（支持按角色传入不同系统提示词，单阶段超时）；验证用假需求发起调用能拿到模型响应
- [x] 2.2 实现分析师智能体 `app/agents/analyst.py`：输入自然语言需求，输出 JSON 分析产物，用 Pydantic 模型（`Analysis`：title/features/dataEntities，迭代时含 changeSummary）做契约校验；验证：合法 JSON 通过、缺字段 JSON 被判失败
- [x] 2.3 实现架构师智能体 `app/agents/architect.py`：输入分析产物，输出 JSON 设计方案，用 Pydantic 模型（`Plan`：pages/storageKeys/interactions/designNotes）做契约校验；验证：合法方案通过、缺 storageKeys 被判失败
- [x] 2.4 实现开发者智能体 `app/agents/developer.py`：输入设计方案全文，输出自包含单 HTML（无外链、无外部请求、数据读写必须用 `__appStore` 且键名与方案 storageKeys 一致）；实现产物校验与存储适配层注入：校验 `<html>`/`<body>` 骨架，向 `<head>` 注入 `__appStore`（localStorage 底层、内存降级、`app:{rootUuid}:` 键前缀），失败抛出可读错误；验证：截断 HTML 判失败、合法 HTML 注入后含 `__appStore` 脚本
- [x] 2.5 实现流水线编排器 `app/pipeline.py`：串行调度三个阶段、逐阶段校验、失败即中断并携带阶段名与原因；验证：mock 一个阶段失败时整体返回该阶段错误信息
- [x] 2.6 实现 `POST /api/generate` 以 `StreamingResponse`（`text/event-stream`，含 `Cache-Control: no-cache`/`X-Accel-Buffering: no` 头）返回：推送 `stage:start`/`stage:artifact`（阶段产物摘要）/`stage:done`/`final`（完整记录，含 analysis/plan/html）/`error` 事件，空需求返回 400；验证 curl 发起请求能看到逐阶段事件流并以 `final` 结束

## 3. 前端宿主页面（输入、过程时间线、预览）

- [x] 3.1 实现主页面布局与需求输入表单（需求文本框、生成按钮、失败重试按钮、首次访问示例需求快捷填入）；验证：空需求提交被拦截提示、页面不锁死、无历史记录时示例点击即填入
- [x] 3.2 实现生成过程时间线：fetch 流式读取 SSE 事件，展示阶段状态（排队/分析中/方案中/编码中/成功/失败）与已完成阶段产物摘要（功能清单、方案要点）；验证：编码开始前界面已展示分析产物摘要，阶段流转实时可见
- [x] 3.3 实现预览区：iframe `srcdoc` + `sandbox="allow-scripts"` 渲染生成应用、源码只读视图切换、「在新窗口打开」入口；验证生成成功后预览立即可交互，源码/预览标签可切换
- [x] 3.4 端到端验证：输入「待办清单」需求 → 时间线走完三阶段 → 预览中出现可操作应用

## 4. 应用独立访问路由

- [x] 4.1 实现 `GET /app/:uuid`：返回该应用完整 HTML 文档（含注入的存储层），带基础 CSP 头；验证：浏览器直接访问该地址应用可运行、录入数据后刷新数据仍在、两应用数据互不可见
- [x] 4.2 实现 `GET /api/apps/:uuid/download`：以 `.html` 附件形式下载源码；验证下载文件本地双击可运行

## 5. 历史记录管理（延展能力一）

- [x] 5.1 实现 `GET /api/apps`（列表，含删除接口对接）与前端历史面板：倒序列表、标题/需求摘要/时间、空状态引导、打开进预览、删除前确认；验证：生成 2 个应用后刷新页面列表完整，删除一条后列表与直接访问均不可见
- [x] 5.2 前端把「下载」「新窗口打开」动作接入历史面板条目；验证从历史面板可完成下载与独立打开

## 6. 自然语言迭代反馈（延展能力二）

- [x] 6.1 实现 `POST /api/generate` 的迭代模式：接收 `parentId` 与自然语言反馈，前驱记录的标题/功能清单/源码随反馈进入完整流水线，新记录的 `rootUuid` 沿用前驱（存储键不变实现数据延续），`parent_id` 指向前驱；验证：对 v1 迭代生成 v2 后，v2 记录可追溯 v1，且 v2 独立打开时能读到 v1 存过的数据
- [x] 6.2 实现前端迭代入口与版本链 UI：在应用详情中输入反馈生成新版本、展示版本列表并可切换预览、按阶段查看该版本的中间产物（分析/方案）；验证：v1→v2 场景中版本切换正确渲染对应源码，过程产物可回溯

## 7. 本地端到端验证与交付

- [x] 7.1 编写 README：环境准备（Python 3.10+、`pip install -r requirements.txt`）、本地启动方式（`python run.py` → `http://localhost:8000`）、环境变量说明、「在线访问」占位章节（后续补充部署方式）、**vibe coding 开发过程章节**（AI 工具链构成、规划驱动工作流、典型修正案例与踩坑记录，对齐 design.md D9）；验证按 README 从零启动成功
- [x] 7.2 端到端验收走查（本地）：完整跑通「首次访问示例引导→输入需求→阶段时间线（含产物摘要）→预览交互→数据持久（刷新/独立打开）→历史列表→下载→自然语言反馈迭代 v2→版本切换→过程产物回溯→删除」全链路，对照 specs/app-* 四个 spec 的场景逐条核对；验证全部场景通过
- [x] 7.3 交付自检（P2）：按 D8 复核 P0/P1 覆盖情况，在 README 声明已知限制；验证：从零启动后核心场景全部可演示
