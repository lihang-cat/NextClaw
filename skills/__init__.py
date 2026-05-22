"""
NextClaw Desktop - Skill Registry (Lazy Loading)

Design:
- Startup: scan skills/ modules, register name + description only (NO instantiation)
- Skill prompts (.md files) loaded lazily via get_skill_prompt() only when LLM invokes a skill
- Skill instances created lazily via get_skill() only when needed
- Manifest: plain text skill menu for LLM context injection (name + description, no prompt)
"""
from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path
from typing import Any

from .base import SkillBase

SKILLS_DIR = Path(__file__).resolve().parent

# ── Metadata registry (no instances at startup) ──
_SKILL_META: dict[str, dict[str, Any]] = {}

# ── Lazy instance cache ──
_SKILL_CACHE: dict[str, SkillBase] = {}

# ── Skill menu lines (name + description only) ──
_MENU_LINES: list[str] = []


def _scan_and_register() -> None:
    """Scan skills/ modules — register name + description metadata, DON'T instantiate."""
    global _SKILL_META, _SKILL_CACHE, _MENU_LINES

    _SKILL_META.clear()
    _SKILL_CACHE.clear()
    _MENU_LINES.clear()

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
                and issubclass(attr, SkillBase)
                and attr is not SkillBase
                and attr.name
            ):
                skill_name = attr.name
                skill_desc = attr.description
                _SKILL_META[skill_name] = {
                    "module": f"{__name__}.{modname}",
                    "cls_name": attr_name,
                    "description": skill_desc,
                    "md_path": SKILLS_DIR / f"{skill_name}.md",
                }
                _MENU_LINES.append(f"- [SKILL] {skill_name}: {skill_desc}")

    if not _MENU_LINES:
        _MENU_LINES.append("- [SKILL] None: no skills registered yet")


def get_menu_text() -> str:
    """Return plain text skill menu (name + description only, no prompt)."""
    return "\n".join(_MENU_LINES)


def get_skill_prompt(name: str) -> str:
    """Lazy-load: read skill .md prompt only when LLM invokes this skill."""
    meta = _SKILL_META.get(name)
    if not meta:
        return ""
    md_path: Path = meta["md_path"]
    if not md_path.exists():
        return ""
    return md_path.read_text(encoding="utf-8")


def get_skill(name: str) -> SkillBase | None:
    """Lazy-load: instantiate skill only when needed, then cache."""
    if name in _SKILL_CACHE:
        return _SKILL_CACHE[name]

    meta = _SKILL_META.get(name)
    if not meta:
        return None

    mod = importlib.import_module(meta["module"])
    cls = getattr(mod, meta["cls_name"])
    instance = cls()
    _SKILL_CACHE[name] = instance
    return instance


def get_all_skills() -> dict[str, SkillBase]:
    """Instantiate all skills and return full registry (use sparingly)."""
    for name in _SKILL_META:
        if name not in _SKILL_CACHE:
            get_skill(name)
    return _SKILL_CACHE.copy()


# ── Startup: register metadata only ──
_scan_and_register()