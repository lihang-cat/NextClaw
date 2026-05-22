"""
NextClaw Desktop - Skill base class (metadata carrier only)

Skills are prompt text injected into LLM context when the model decides
to use a skill via <use_skill name="...">. No separate agent loop needed —
the orchestrator's unified tool loop handles everything.

Convention: skills/{name}.py + skills/{name}.md (co-located prompt)
The .md file is loaded lazily by skills/__init__.py::get_skill_prompt()
only when the LLM actually invokes the skill.
"""
from __future__ import annotations

from abc import ABC
from typing import Any


class SkillBase(ABC):
    """
    Lightweight metadata carrier for skill discovery.

    The registry (skills/__init__.py) reads class-level name + description
    at startup without instantiation. The .md prompt is loaded on-demand
    via get_skill_prompt(). No sandbox, no agent loop, no execute method.
    """
    name: str = ""
    description: str = ""