# Atoms Demo — AI 智能体应用生成器

用自然语言描述需求，一组 AI 智能体（**分析师 → 架构师 → 开发者**）像产品团队一样协作，生成一个完整可运行的单文件 Web 应用；页面内沙箱预览、真实交互、数据持久化、自然语言迭代出新版本。

## 功能总览

| 能力 | 说明 |
|---|---|
| 多智能体流水线 | 三角色串行：需求结构化分析 → 设计方案（页面/存储键/交互）→ 编码实现，阶段产物逐级传递 |
| 生成过程实时可视 | SSE 事件流：每个阶段的开始/产物摘要/完成实时推送到前端时间线，编码前即可看到功能清单与方案 |
| 沙箱预览 + 真实交互 | 生成结果在 iframe（`sandbox="allow-scripts"`）中渲染，表单/按钮可真实操作 |
| 数据持久化（双层） | 服务端 SQLite 保存全部记录与中间产物；应用内业务数据经注入的 `__appStore` 适配层写入 localStorage，刷新不丢 |
| 历史管理 | 列表（倒序）、打开、新窗口独立运行、下载 HTML、删除（确认） |
| 自然语言迭代 | 选中应用输入反馈（如「增加深色模式」），走完整流水线生成 v2；版本链可视、可切换；同链共享存储键前缀 → **旧数据在新版本延续** |
| 过程回溯 | 每个版本的分析/方案中间产物随时可查 |

## 快速开始

```bash
# 1. 安装依赖（Python 3.10+）
pip install -r requirements.txt

# 2. 配置模型服务（OpenAI 兼容协议，任选一家）
set AI_API_KEY=sk-xxx          # 必填
set AI_BASE_URL=https://api.openai.com/v1   # 可选，默认 OpenAI
set AI_MODEL=gpt-4o-mini        # 可选

# 3. 启动
python run.py
# 浏览器打开 http://localhost:8000
```

> PowerShell 环境变量：`$env:AI_API_KEY="sk-xxx"`。任何 OpenAI 兼容网关（DeepSeek、GLM、Qwen、Ollama 本地等）均可通过 `AI_BASE_URL` 接入。

## 环境变量

| 变量 | 必填 | 说明 |
|---|---|---|
| `AI_API_KEY` | 是 | 模型服务密钥，仅存在服务端进程，不出现在任何前端资源 |
| `AI_BASE_URL` | 否 | OpenAI 兼容 API 地址，默认 `https://api.openai.com/v1` |
| `AI_MODEL` | 否 | 模型名，默认 `gpt-4o-mini` |

## 技术架构

```
用户输入需求
   │
   ▼  POST /api/generate (SSE: text/event-stream)
┌─────────────────────────────────────────────┐
│  分析师 Agent ──JSON──▶ 架构师 Agent ──JSON──▶ 开发者 Agent  │
│  (Pydantic 契约校验，失败即整链失败可重试)                     │
└─────────────────────────────────────────────┘
   │ 阶段事件实时推送                │ 最终 HTML
   ▼                               ▼
 前端时间线                 后处理：骨架校验 + 注入 __appStore
                                   │
                                   ▼
                        SQLite (data/apps.db，含 analysis/plan/html)
                                   │
                     GET /app/:uuid 独立访问 / iframe srcdoc 预览 / 下载
```

- **后端**：Python 3.10+ / FastAPI / uvicorn / httpx（异步）/ 标准库 sqlite3 —— 单进程单端口，`python run.py` 一条命令启动
- **前端**：原生 HTML/CSS/JS（ES Modules，零构建），`fetch` 流式读取 SSE
- **测试**：pytest，41 个用例（存储 8 + AI 客户端 5 + Agent 12 + 流水线 6 + API/E2E 10），`python -m pytest tests/ -q`

## 目录结构

```
atoms_demo/
├── run.py                  # 一条命令启动入口
├── requirements.txt
├── app/
│   ├── main.py             # FastAPI 实例 + 静态托管
│   ├── routes.py           # REST API（generate SSE / apps CRUD / app 服务 / 下载）
│   ├── runtime.py          # 存储单例
│   ├── storage.py          # SQLite 单表存储（apps）
│   ├── ai_client.py        # OpenAI 兼容客户端（httpx async，唯一持密钥处）
│   ├── contracts.py        # Pydantic 阶段产物契约（Analysis/Plan）
│   ├── pipeline.py         # 三阶段编排器（事件流 + 失败处理）
│   └── agents/
│       ├── analyst.py      # 分析师：需求 → 结构化分析
│       ├── architect.py    # 架构师：分析 → 设计方案
│       └── developer.py    # 开发者：方案 → 单文件 HTML + __appStore 注入
├── public/
│   ├── index.html          # 宿主页面
│   └── app.js              # 前端逻辑（时间线/预览/历史/版本链/迭代）
├── tests/                  # pytest 测试套件
└── data/                   # SQLite 数据库（运行时生成）
```

## 在线访问

已部署到 Vercel（Python Serverless）：

- 在线地址：https://atomsdemo-alpha.vercel.app
- 部署方式：`vercel deploy --prod`（`vercel.json` 配置 `api/index.py` 为 Python 函数，静态页由 Vercel CDN 提供；`AI_API_KEY` / `AI_BASE_URL` / `AI_MODEL` 通过 `vercel env add` 写入 Production 环境变量）
- 服务端数据目录在 Serverless 下指向 `/tmp/atoms_data`（每实例临时存储，冷启动后历史记录不保证保留）；本地运行仍用 `data/apps.db` 持久化

## 开发过程（vibe coding 记录）

本项目全程以 AI 工具链驱动开发，工作流为 **OpenSpec 规划 → TDD 实现 → 端到端验证**：

- **工具链**：Claude Code（agent）+ OpenSpec（规划 artifacts）+ pytest（TDD harness）
- **规划驱动**：先产出 proposal / specs（4 个 capability 的行为契约，含 30+ 个可验证场景）/ design（9 项技术决策 D1-D9，每项含替代方案对比）/ tasks（21 个带验收标准的任务），再进入实现。规划期间经历两次重大修订：对标 Atoms.dev 升级为多智能体流水线架构、技术栈从 Node.js 切换为 Python FastAPI——两次修订都只改规划文件、spec 行为契约零改动，验证了 spec 与实现解耦的价值
- **TDD 循环**：每个任务先写测试（红）→ 实现（绿）→ 勾选任务。41 个测试覆盖存储持久化、契约校验、流水线编排、SSE 端点与完整 API 行为
- **典型修正案例**（真实踩坑）：
  1. `Storage.list` 方法名遮蔽内置 `list`，类型注解 `list[dict]` 在类体解析时触发 `TypeError` → 重命名为 `list_all`。教训：Python 中方法名不要与内置类型同名
  2. `str.format` 注入 `__appStore` 脚本时，JS 大括号与 format 占位符冲突抛 `KeyError` → 改为纯字符串 replace 模板
  3. 迭代记录复用链根 uuid 作主键导致 SQLite UNIQUE 冲突 → 理清「记录 uuid」与「链根存储前缀」两个概念：迭代记录有自己的 uuid，但共享链根前缀（这正是数据延续的实现机制）
  4. `Content-Disposition` 中文文件名触发 `latin-1` 编码错误 → 按 RFC 5987 加 `filename*=UTF-8''`
  5. `routes` ↔ `main` 循环导入 → 抽出 `runtime.py` 单例模块

## 已知限制

- 单用户设计：无并发控制与配额（Demo 定位）
- 预览 iframe 沙箱中 localStorage 被部分浏览器禁用时会降级为内存存储（有提示）；「新窗口打开」为完全持久化路径
- 阶段失败重试会重跑整条流水线（分析阶段产出稳定，代价可接受；未做断点续跑）
- 生成质量依赖模型能力：产物经骨架校验与契约校验兜底，极端情况下需手动重试

## 能力边界（生成产物为纯前端单文件应用）

生成的是**单机单浏览器的「工具」**，不是「服务」。以下需求类型超出本 Demo 能力范围：

**架构上做不了**（产物无后端、无账号、禁外联）：

| 需求类型 | 原因 |
|---|---|
| 多用户/联网协作 | 聊天室、协作白板、评论区——生成物纯前端，用户之间无通信通道 |
| 跨设备数据同步 | 数据存于 localStorage，绑定「当前设备当前浏览器」；换设备打开为空 |
| 外部服务集成 | 实时天气/地图/汇率、发邮件、支付、OAuth 第三方登录均被提示词禁止 |
| 服务端计算/定时任务 | 网页关闭即停止：定时提醒、爬虫、每日报表无法运行 |
| 大数据量应用 | localStorage 约 5–10MB 上限，万条记录级别的进销存会溢出 |
| 浏览器原生能力 | 系统推送通知、文件系统写入、蓝牙、打印硬件 |
| 敏感数据管理 | localStorage 明文存储，密码管理器类应用属安全反模式 |

**能做但一次成功率较低**（模型能力边界）：

- 复杂 UI 工程（类 Excel 公式联动、专业级拖拽看板）——单文件手写 JS 复杂度易失控
- Canvas 游戏——简单小游戏可以，物理引擎级别质量不稳定
- 硬算法需求（加密实现、路径规划）——无执行测试兜底，正确性无保障
- 超长需求（一次 20 个功能）——建议先生成核心再迭代追加，正好对应本应用的 v1→v2 工作流

> 多用户与外部服务集成（数据库、托管）属于平台级能力，本 Demo 在设计阶段已明确划出范围（见 openspec/design.md Non-goals）；向该方向演进需要为生成物提供「后端即服务」层，是从 Demo 走向产品的分界线。
