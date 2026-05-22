"""
NextClaw Desktop - MCP Atomic Tool Registry (Lazy Loading)

Design:
- Startup: scan tools/ modules, register name + description only (NO instantiation)
- Lazy instantiation: tool instances created only when get_tool() is called, then cached
- Manifest: plain text list for LLM context injection (name + description, no schema)
- Schema: injected into LLM context on-demand when the LLM actually calls a tool
"""
from __future__ import annotations

import importlib
import pkgutil
from typing import Any

from .base import MCPToolBase

# ── Metadata registry (no instances at startup) ──
_TOOL_META: dict[str, dict[str, str]] = {}

# ── Lazy instance cache (instantiated only when needed) ──
_TOOL_CACHE: dict[str, MCPToolBase] = {}

# ── Manifest lines (name + description only) ──
_MANIFEST_LINES: list[str] = []


def _scan_and_register() -> None:
    """Scan tools/ modules — register name + description metadata, DON'T instantiate."""
    global _TOOL_META, _TOOL_CACHE, _MANIFEST_LINES

    _TOOL_META.clear()
    _TOOL_CACHE.clear()
    _MANIFEST_LINES.clear()

    package = importlib.import_module(__name__)
    package_path = __path__

    for importer, modname, ispkg in pkgutil.iter_modules(package_path):
        if modname == "base":
            continue
        mod = importlib.import_module(f"{__name__}.{modname}")
        for attr_name in dir(mod):
            attr = getattr(mod, attr_name)
            if (
                isinstance(attr, type)
                and issubclass(attr, MCPToolBase)
                and attr is not MCPToolBase
                and attr.name
            ):
                # Store metadata only — read name + description from class attributes directly
                tool_name = attr.name
                tool_desc = attr.description
                _TOOL_META[tool_name] = {
                    "module": f"{__name__}.{modname}",
                    "cls_name": attr_name,
                    "description": tool_desc,
                }
                _MANIFEST_LINES.append(f"- [TOOL] {tool_name}: {tool_desc}")

    if not _MANIFEST_LINES:
        _MANIFEST_LINES.append("- [TOOL] None registered")


def get_manifest_text() -> str:
    """Return plain text tool manifest (name + description only, no schema)."""
    return "\n".join(_MANIFEST_LINES)


def get_tool(name: str) -> MCPToolBase | None:
    """Lazy-load: instantiate tool only when actually needed, then cache."""
    if name in _TOOL_CACHE:
        return _TOOL_CACHE[name]

    meta = _TOOL_META.get(name)
    if not meta:
        return None

    mod = importlib.import_module(meta["module"])
    cls = getattr(mod, meta["cls_name"])
    instance = cls()
    _TOOL_CACHE[name] = instance
    return instance


def get_all_tools() -> dict[str, MCPToolBase]:
    """Instantiate all tools and return full registry (use sparingly)."""
    for name in _TOOL_META:
        if name not in _TOOL_CACHE:
            get_tool(name)
    return _TOOL_CACHE.copy()


def get_tool_schema_text(name: str) -> str:
    """Lazy-load: return human-readable JSON of a tool's input_schema."""
    tool = get_tool(name)
    if tool is None:
        return f"Tool '{name}' not found."
    import json
    return json.dumps(tool.input_schema, indent=2, ensure_ascii=False)


# ── Startup: register metadata only ──
_scan_and_register()