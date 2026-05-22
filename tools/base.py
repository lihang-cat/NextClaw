"""
NextClaw Desktop - MCP 原子工具基类
严格遵循 MCP 标准规范：name, description, input_schema, 标准错误包裹器
"""
from __future__ import annotations

import traceback
from abc import ABC, abstractmethod
from typing import Any


class MCPToolError(Exception):
    """MCP 工具执行标准异常，携带结构化上下文供沙箱自愈闭环使用"""

    def __init__(self, tool_name: str, raw_exception: Exception, context: dict[str, Any] | None = None):
        self.tool_name = tool_name
        self.raw_exception = raw_exception
        self.context = context or {}
        super().__init__(f"[MCPToolError] {tool_name}: {raw_exception}")


class MCPToolBase(ABC):
    """
    MCP 原子工具基类 — 所有 tools/ 下的工具必须继承此基类。

    设计原则：
    - 初始注册阶段仅暴露 name + description（延迟加载，不泄露 input_schema）
    - input_schema 在沙箱内部实际调用时才被读取
    - 执行异常统一捕获并转换为 MCPToolError，喂回沙箱执行体自愈
    """

    name: str = ""
    description: str = ""

    @property
    def input_schema(self) -> dict[str, Any]:
        """工具参数 Schema — 仅在沙箱内调用时使用，注册阶段不暴露"""
        return {}

    @abstractmethod
    async def execute(self, **params: Any) -> Any:
        """原子执行入口 — 子类实现具体逻辑"""
        ...

    async def safe_execute(self, **params: Any) -> dict[str, Any]:
        """
        安全执行包装器：
        - 正常返回 → {"status": "ok", "result": ...}
        - 异常捕获 → 转为 MCPToolError 结构化差错报文 {"status": "error", "error": MCPToolError}
        """
        try:
            result = await self.execute(**params)
            return {"status": "ok", "result": result}
        except Exception as exc:
            tb = traceback.format_exc()
            error = MCPToolError(
                tool_name=self.name,
                raw_exception=exc,
                context={"traceback": tb, "params": params},
            )
            return {"status": "error", "error": error, "traceback": tb}