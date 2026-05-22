"""
NextClaw Desktop - Atomic tools: file operations (list, read, write, patch)
"""
from __future__ import annotations

import aiofiles
from pathlib import Path
from typing import Any

from .base import MCPToolBase


class ListDirectoryTool(MCPToolBase):
    name = "list_directory"
    description = "List files and subdirectories in a given directory path"

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute directory path"},
                "recursive": {"type": "boolean", "default": False, "description": "List recursively"},
                "pattern": {"type": "string", "default": "*", "description": "Glob pattern filter (e.g. *.py)"},
            },
            "required": ["path"],
        }

    async def execute(self, path: str, recursive: bool = False, pattern: str = "*", **_kw: Any) -> list[str]:
        target = Path(path)
        if not target.is_dir():
            raise NotADirectoryError(f"Not a directory: {path}")
        if recursive:
            return [str(p) for p in target.rglob(pattern)]
        return [str(p) for p in target.glob(pattern)]


class ReadFileTool(MCPToolBase):
    name = "read_file"
    description = "Read file content at the specified path and return full text"

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute file path"},
                "encoding": {"type": "string", "default": "utf-8", "description": "File encoding"},
            },
            "required": ["path"],
        }

    async def execute(self, path: str, encoding: str = "utf-8", **_kw: Any) -> str:
        target = Path(path)
        if not target.exists():
            raise FileNotFoundError(f"File not found: {path}")
        async with aiofiles.open(target, mode="r", encoding=encoding) as f:
            return await f.read()


class WriteFileTool(MCPToolBase):
    name = "write_file"
    description = "Write text content to a file, auto-creating parent directories"

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute file path"},
                "content": {"type": "string", "description": "Content to write"},
                "encoding": {"type": "string", "default": "utf-8", "description": "File encoding"},
            },
            "required": ["path", "content"],
        }

    async def execute(self, path: str, content: str, encoding: str = "utf-8", **_kw: Any) -> str:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        async with aiofiles.open(target, mode="w", encoding=encoding) as f:
            await f.write(content)
        return f"Written {path} ({len(content)} chars)"


class PatchFileTool(MCPToolBase):
    name = "patch_file"
    description = "Precisely modify a few lines of a file by searching and replacing text, instead of rewriting the entire file"

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute file path"},
                "search_str": {"type": "string", "description": "Exact text to find in the file"},
                "replace_str": {"type": "string", "description": "Text to replace the found content with"},
                "replace_all": {"type": "boolean", "default": False, "description": "Replace all occurrences if true, only first if false"},
            },
            "required": ["path", "search_str", "replace_str"],
        }

    async def execute(
        self, path: str, search_str: str, replace_str: str,
        replace_all: bool = False, **_kw: Any,
    ) -> str:
        target = Path(path)
        if not target.exists():
            raise FileNotFoundError(f"File not found: {path}")

        async with aiofiles.open(target, mode="r", encoding="utf-8") as f:
            content = await f.read()

        if search_str not in content:
            raise ValueError(f"search_str not found in {path}. Use read_file first to verify exact content.")

        count = content.count(search_str)
        if replace_all:
            new_content = content.replace(search_str, replace_str)
            replaced = count
        else:
            new_content = content.replace(search_str, replace_str, 1)
            replaced = 1

        async with aiofiles.open(target, mode="w", encoding="utf-8") as f:
            await f.write(new_content)

        # Build preview: show a few lines around the first replacement
        lines = new_content.splitlines()
        preview_lines = []
        for i, line in enumerate(lines):
            if replace_str in line:
                start = max(0, i - 2)
                end = min(len(lines), i + 3)
                preview_lines = lines[start:end]
                break

        preview = "\n".join(preview_lines) if preview_lines else ""
        return f"Patched {path}: {replaced} replacement(s) made (of {count} total occurrences)\nPreview:\n{preview}"