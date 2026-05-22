"""
NextClaw Desktop - Code Auditor Skill
Prompt auto-loaded lazily from skills/code_auditor.md via get_skill_prompt()
"""
from __future__ import annotations

from .base import SkillBase


class CodeAuditorSkill(SkillBase):
    name = "code_auditor"
    description = "Code audit — security & quality review guided by specialized prompt"