"""One-command local launch: python run.py -> http://localhost:8000"""
import os
from pathlib import Path

import uvicorn


def _load_dotenv():
    """Load .env from the project root into os.environ (existing vars win)."""
    env_file = Path(__file__).parent / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _check_config():
    """Startup self-check (code-standards-alignment D7, 规范踩坑 #13: AI 静默降级无感知).

    Missing AI_API_KEY would surface as per-request 401s with no startup signal
    ("AI 一直失败但没报错"). Warn loudly here; do NOT block startup - browsing
    history and previews do not need the key.
    """
    if not os.environ.get("AI_API_KEY"):
        # GBK 控制台编不了 emoji，用纯文本警告标记（规范踩坑 #12 编码坑）
        print(
            "\n" + "=" * 62 + "\n"
            "[警告] 未配置 AI_API_KEY，应用生成功能将不可用（其他功能不受影响）\n"
            "   配置方法：在项目根目录创建 .env 文件，写入：\n"
            "       AI_API_KEY=你的密钥\n"
            "       AI_BASE_URL=模型服务地址（OpenAI 兼容）\n"
            "       AI_MODEL=模型名\n"
            "   参考 .env.example\n" + "=" * 62 + "\n",
            flush=True,
        )


if __name__ == "__main__":
    _load_dotenv()
    _check_config()
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, log_level="info")
