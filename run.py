"""
NextClaw Desktop - 统一启动入口
并发拉起 FastAPI/NiceGUI 桌面窗口与状态机
"""
from __future__ import annotations

import sys
import os
from pathlib import Path

# Suppress LiteLLM noisy warnings about missing boto3
os.environ.setdefault("LITELLM_LOG", "ERROR")

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from nicegui import ui, app as nicegui_app

# 导入 UI 模块以注册 @ui.page("/") 路由
from app.ui import startup_init  # noqa: F401
from app.database import init_db


async def on_startup() -> None:
    """NiceGUI 启动回调 - 初始化数据库与记忆网格"""
    await init_db()
    await startup_init()
    print("[NextClaw] Database initialized, memory grid ready")


@nicegui_app.on_startup
async def _nicegui_startup() -> None:
    await on_startup()


def main() -> None:
    """Launch NextClaw Desktop native window"""
    print("[NextClaw] Starting desktop client...")
    print("[NextClaw] Project root:", PROJECT_ROOT)

    ui.run(
        native=True,
        title="NextClaw Desktop",
        port=8088,
        reload=False,
        show=False,
    )


if __name__ == "__main__":
    main()