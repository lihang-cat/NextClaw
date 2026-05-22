"""
NextClaw Desktop - Atomic tools: system operations (bash, status, time)
"""
from __future__ import annotations

import asyncio
import os
import platform
import shutil
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from .base import MCPToolBase


class ExecuteBashTool(MCPToolBase):
    name = "execute_bash"
    description = "Execute a shell command in the terminal and return stdout and stderr"

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Shell command to execute"},
                "timeout": {"type": "integer", "default": 30, "description": "Timeout in seconds"},
            },
            "required": ["command"],
        }

    async def execute(self, command: str, timeout: int = 30, **_kw: Any) -> dict[str, Any]:
        proc = await asyncio.create_subprocess_shell(
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            raise RuntimeError(f"Command timed out ({timeout}s): {command}")

        return {
            "exit_code": proc.returncode,
            "stdout": stdout.decode(errors="replace"),
            "stderr": stderr.decode(errors="replace"),
        }


class GetSystemStatusTool(MCPToolBase):
    name = "get_system_status"
    description = "Get current system time, working directory, disk space, and OS type"

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {},
            "required": [],
        }

    async def execute(self, **_kw: Any) -> dict[str, Any]:
        now = datetime.now()
        cwd = os.getcwd()
        disk = shutil.disk_usage(cwd)
        os_type = platform.system()
        os_version = platform.release()

        return {
            "current_time": now.strftime("%Y-%m-%d %H:%M:%S"),
            "weekday": now.strftime("%A"),
            "cwd": cwd,
            "disk_total_gb": round(disk.total / (1024**3), 2),
            "disk_used_gb": round(disk.used / (1024**3), 2),
            "disk_free_gb": round(disk.free / (1024**3), 2),
            "os_type": os_type,
            "os_version": os_version,
            "python_version": platform.python_version(),
        }


class GetCurrentTimeTool(MCPToolBase):
    name = "get_current_time"
    description = "Get the precise current time with timezone and weekday"

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "timezone": {
                    "type": "string",
                    "default": "local",
                    "description": "Timezone name (e.g. 'Asia/Shanghai', 'UTC', 'US/Eastern'). Use 'local' for system timezone.",
                },
            },
            "required": [],
        }

    async def execute(self, timezone: str = "local", **_kw: Any) -> str:
        if timezone == "local":
            now = datetime.now().astimezone()
            tz_name = now.tzinfo.tzname(now) if now.tzinfo else "local"
        else:
            try:
                tz = ZoneInfo(timezone)
                now = datetime.now(tz)
                tz_name = timezone
            except Exception:
                now = datetime.now().astimezone()
                tz_name = "local (invalid timezone specified)"

        return (
            f"Current time: {now.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"Timezone: {tz_name}\n"
            f"Weekday: {now.strftime('%A')}\n"
            f"ISO format: {now.isoformat()}"
        )