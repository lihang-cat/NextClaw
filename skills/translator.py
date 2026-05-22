"""
NextClaw Desktop - Translator Skill
Prompt auto-loaded lazily from skills/translator.md via get_skill_prompt()
"""
from __future__ import annotations

from .base import SkillBase


class TranslatorSkill(SkillBase):
    name = "translator"
    description = "Cross-language high-fidelity translation guided by specialized prompt"