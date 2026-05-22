"""
NextClaw Desktop - Long-term Memory Grid
Task boundary compression engine, session-end reflection worker, RAG dynamic injection
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

import litellm

from app.database import (
    batch_upsert_user_profile,
    load_user_profile,
    save_core_fact,
    save_memory,
    load_warm_memories,
    mark_memory_cold,
    vector_add,
    vector_query,
    vector_count,
)
from app.config_manager import load_config

# ── Prompt template paths ──
PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
COMPRESS_PROMPT_PATH = PROMPTS_DIR / "compress_engine.md"
REFLECT_PROMPT_PATH = PROMPTS_DIR / "reflect_session.md"


def _load_prompt(path: Path) -> str:
    """Load a prompt template from .md file."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


# ── Task boundary markers ──
# User messages that contain task-switching keywords mark a new "task boundary"
_TASK_SWITCH_KEYWORDS = [
    "现在", "接下来", "然后", "帮我", "请", "另外", "换个",
    "now", "next", "then", "please", "help", "switch", "also",
]


class MemoryGrid:
    """
    Long-term memory grid with 3 core engines:

    1. Compression Engine: when token count exceeds 50% threshold,
       scan conversation history, lock current active task region,
       compress inactive history into LLM-generated summaries.

    2. Reflection Worker: on session end, deep analysis of all
       interactions -> extract structured profile -> write to
       SQLite user_profile + ChromaDB vector grid.

    3. RAG Injection: on new session, query ChromaDB for relevant
       facts and inject into master system prompt.
    """

    def __init__(self):
        self._profile: dict[str, str] = {}

    async def load_profile(self) -> dict[str, str]:
        """Load user profile from SQLite."""
        self._profile = await load_user_profile()
        return self._profile

    def build_profile_injection(self) -> str:
        """Build profile + warm memories + RAG injection text for system prompt."""
        parts = []

        # Profile section
        if self._profile:
            lines = [f"- {k}: {v}" for k, v in self._profile.items()]
            parts.append("[User Profile]\n" + "\n".join(lines))
        else:
            parts.append("[User Profile] (not yet established)")

        # Warm memories section
        try:
            warm_text = self._get_warm_memories_sync()
            if warm_text:
                parts.append(warm_text)
        except Exception:
            pass

        return "\n\n".join(parts)

    def _get_warm_memories_sync(self) -> str:
        """Synchronous placeholder — actual loading is async, called separately."""
        return ""

    async def get_warm_memories_text(self, limit: int = 10) -> str:
        """Get warm memory summary text for context injection."""
        memories = await load_warm_memories(limit)
        if not memories:
            return "[Warm Memories] (none yet)"
        lines = [f"- [{m['category']}] {m['summary']}" for m in memories]
        return "[Warm Memories]\n" + "\n".join(lines)

    async def rag_injection(self, query: str, n_results: int = 5) -> str:
        """Query ChromaDB vector grid for relevant facts and format for injection."""
        count = vector_count()
        if count == 0:
            return "[RAG Facts] (vector grid empty)"

        docs = vector_query(query, n_results=n_results)
        if not docs:
            return "[RAG Facts] (no relevant documents)"

        lines = []
        for i, doc in enumerate(docs):
            content = doc["content"][:100]
            dist = doc.get("distance", 0.0)
            lines.append(f"- [{i+1}] {content} (similarity: {1 - dist:.2f})")
        return "[RAG Relevant Facts]\n" + "\n".join(lines)

    # ━━━━━━ Compression Engine ━━━━━━

    def _detect_task_boundaries(self, messages: list[dict[str, str]]) -> list[int]:
        """
        Scan conversation messages and detect task boundary positions.
        Each user message containing task-switch keywords marks a new boundary.
        Returns list of indices where new tasks begin.
        """
        boundaries = []
        for i, msg in enumerate(messages):
            if msg.get("role") == "user":
                content = msg.get("content", "")
                # First user message is always a boundary
                if i == 0 or any(kw in content.lower() for kw in _TASK_SWITCH_KEYWORDS):
                    boundaries.append(i)
        return boundaries

    def _find_active_task_region(
        self, messages: list[dict[str, str]], boundaries: list[int]
    ) -> tuple[int, int]:
        """
        Find the "active (unclosed) task" region that gets the immortality lock.
        The active region = last task boundary to end of messages.
        """
        if not boundaries:
            return 0, len(messages)
        last_boundary = boundaries[-1]
        return last_boundary, len(messages)

    def _estimate_token_count(self, messages: list[dict[str, str]]) -> int:
        """Rough token estimate: ~4 chars per token for mixed CJK/English."""
        total_chars = sum(len(msg.get("content", "")) for msg in messages)
        return total_chars // 4

    async def _llm_compress_region(
        self, messages: list[dict[str, str]], region_start: int, region_end: int
    ) -> str:
        """
        Call lightweight LLM to compress a message region into a concise summary.
        Uses sandbox model config for cost efficiency. Prompt loaded from .md file.
        """
        region = messages[region_start:region_end]
        if not region:
            return ""

        # Load prompt template
        compress_template = _load_prompt(COMPRESS_PROMPT_PATH)
        if not compress_template:
            compress_template = "Summarize the following conversation concisely, preserving key decisions, technical details, unresolved questions, and user preferences. Output only the summary paragraph, max 200 tokens."

        # Build conversation text for LLM
        conv_text = ""
        for msg in region:
            role = msg.get("role", "unknown")
            content = msg.get("content", "")
            conv_text += f"{role}: {content}\n"

        config = load_config()
        models = config.get("models", {})

        # Use sandbox model for compression (lighter/cheaper)
        model = models.get("sandbox_model", models.get("default", "deepseek/deepseek-chat"))
        api_base = models.get("sandbox_api_base", models.get("default_api_base", ""))
        api_key = models.get("sandbox_api_key", models.get("default_api_key", ""))

        # Auto-prefix for OpenAI-compatible
        if api_base and "/" not in model:
            model = f"openai/{model}"

        params = {}
        if api_key:
            params["api_key"] = api_key
        if api_base:
            params["api_base"] = api_base

        prompt_messages = [
            {"role": "system", "content": compress_template.replace("{{conversation}}", "")},
            {"role": "user", "content": conv_text},
        ]

        try:
            response = await litellm.acompletion(
                model=model,
                messages=prompt_messages,
                stream=False,
                max_tokens=300,
                **params,
            )
            return response.choices[0].message.content or ""
        except Exception as e:
            # Fallback: simple concatenation compression
            return f"[Compression fallback due to LLM error: {str(e)[:50]}] " + \
                   " | ".join(msg.get("content", "")[:50] for msg in region[:5])

    async def compress_task_boundary(
        self,
        messages: list[dict[str, str]],
        token_budget: int,
        max_tokens: int = 100000,
    ) -> dict[str, Any]:
        """
        50% Task Boundary Compression Engine.

        Algorithm:
        1. Estimate total token count for messages
        2. If token_budget * 2 (i.e. 50% of max) is exceeded, trigger compression
        3. Detect task boundaries in conversation
        4. Lock "current active task" region (immortal — never compressed)
        5. Compress all history before active task into LLM summary
        6. Replace compressed region with summary message
        7. Save compressed content as warm memory + ChromaDB vector
        8. Return new compressed messages list

        Returns dict with:
        - action: "none" | "compress"
        - reason: explanation
        - compressed_messages: new messages list (if compressed)
        - stats: compression statistics
        """
        estimated_tokens = self._estimate_token_count(messages)
        threshold = max_tokens * 0.5

        if estimated_tokens <= threshold:
            return {
                "action": "none",
                "reason": f"Token estimate {estimated_tokens} <= threshold {threshold:.0f}",
                "compressed_messages": messages,
                "stats": {"original_tokens": estimated_tokens, "compressed_tokens": estimated_tokens},
            }

        # ── Trigger compression ──
        boundaries = self._detect_task_boundaries(messages)
        active_start, active_end = self._find_active_task_region(messages, boundaries)

        # Inactive region = everything before active task
        if active_start <= 1:
            # Not enough history to compress meaningfully
            return {
                "action": "none",
                "reason": f"Active task starts at index {active_start}, insufficient inactive history",
                "compressed_messages": messages,
                "stats": {"original_tokens": estimated_tokens, "compressed_tokens": estimated_tokens},
            }

        # Compress inactive region [0, active_start)
        summary = await self._llm_compress_region(messages, 0, active_start)

        # Build new messages: only user/assistant from active region (no system msg injected)
        compressed_messages = messages[active_start:]

        compressed_tokens = self._estimate_token_count(compressed_messages)

        # ── Persist: save original content as warm memory ──
        original_content = " | ".join(
            msg.get("content", "")[:80] for msg in messages[:active_start]
        )
        await save_memory(
            category="warm",
            summary=f"Compressed {active_start} messages (~{estimated_tokens - compressed_tokens} tokens saved)",
            detail=original_content[:500],
        )

        # ── Persist: add summary to ChromaDB vector grid ──
        try:
            vector_add(
                doc_id=f"compress_{int(time.time())}",
                content=summary,
                metadata={"type": "compression_summary", "original_tokens": estimated_tokens},
            )
        except Exception:
            pass  # ChromaDB errors are non-critical for compression

        # Mark old warm memories as cold if we have many
        warm = await load_warm_memories(limit=30)
        if len(warm) > 20:
            old_ids = [m["id"] for m in warm[20:]]
            await mark_memory_cold(old_ids)

        return {
            "action": "compress",
            "reason": f"Token estimate {estimated_tokens} > threshold {threshold:.0f}",
            "compressed_messages": compressed_messages,
            "compression_summary": summary,
            "stats": {
                "original_tokens": estimated_tokens,
                "compressed_tokens": compressed_tokens,
                "saved_tokens": estimated_tokens - compressed_tokens,
                "ratio": round(compressed_tokens / estimated_tokens, 2) if estimated_tokens else 0,
                "inactive_messages": active_start,
                "active_messages": len(messages) - active_start,
            },
        }

    # ━━━━━━ Session-End Reflection Worker ━━━━━━

    async def reflect_session(
        self,
        messages: list[dict[str, str]],
        decision_log: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Session-end reflection: deep analysis of all interactions.

        Algorithm:
        1. Build reflection prompt from full conversation + decision log
        2. Call LLM to extract structured profile: language preference,
           tech stack, interaction style, topics, corrections
        3. Parse LLM output into key-value pairs
        4. Batch upsert to SQLite user_profile
        5. Add reflection summary to ChromaDB vector grid
        6. Save session summary as warm memory
        7. Return extracted profile dict

        Triggered by: NiceGUI client disconnect / window close lifecycle hook
        """
        if not messages:
            return {"extracted_profile": {}, "reflection_summary": ""}

        # Build conversation summary for reflection
        conv_text = ""
        for msg in messages:
            role = msg.get("role", "unknown")
            content = msg.get("content", "")
            conv_text += f"{role}: {content[:200]}\n"

        # Build decision log summary
        log_text = ""
        if decision_log:
            for entry in decision_log:
                log_text += (
                    f"- Mode: {entry.get('mode', '?')} | "
                    f"Tasks: {entry.get('task_count', 0)} | "
                    f"Status: {entry.get('status', '?')} | "
                    f"Duration: {entry.get('duration_ms', 0):.0f}ms\n"
                )

        config = load_config()
        models = config.get("models", {})
        model = models.get("sandbox_model", models.get("default", "deepseek/deepseek-chat"))
        api_base = models.get("sandbox_api_base", models.get("default_api_base", ""))
        api_key = models.get("sandbox_api_key", models.get("default_api_key", ""))

        if api_base and "/" not in model:
            model = f"openai/{model}"

        params = {}
        if api_key:
            params["api_key"] = api_key
        if api_base:
            params["api_base"] = api_base

        # Load prompt template and fill placeholders
        reflect_template = _load_prompt(REFLECT_PROMPT_PATH)
        if reflect_template:
            system_content = reflect_template.replace("{{conversation}}", "").replace("{{decision_log}}", "")
            user_content = f"### Conversation\n\n{conv_text}\n\n### Decision Log\n\n{log_text}"
        else:
            # Fallback inline prompt
            system_content = (
                "You are a session reflection engine. Extract structured user profile.\n"
                "Output YAML-like: language_preference, tech_stack, interaction_style, "
                "topics, corrections, preferences, session_summary. Output ONLY structured lines."
            )
            user_content = f"Conversation:\n{conv_text}\n\nDecision Log:\n{log_text}"

        reflection_prompt = [
            {"role": "system", "content": system_content},
            {"role": "user", "content": user_content},
        ]

        try:
            response = await litellm.acompletion(
                model=model,
                messages=reflection_prompt,
                stream=False,
                max_tokens=400,
                **params,
            )
            reflection_text = response.choices[0].message.content or ""
        except Exception as e:
            # Fallback: basic extraction
            reflection_text = (
                f"language_preference: auto-detected\n"
                f"session_summary: Reflection failed ({str(e)[:50]}), basic profile saved"
            )

        # ── Parse structured profile ──
        profile = self._parse_reflection_output(reflection_text)

        # ── Batch upsert to SQLite ──
        if profile:
            await batch_upsert_user_profile(profile)
            self._profile.update(profile)

        # ── Add session summary to ChromaDB ──
        session_summary = profile.get("session_summary", reflection_text[:300])
        try:
            vector_add(
                doc_id=f"session_{int(time.time())}",
                content=session_summary,
                metadata={
                    "type": "session_reflection",
                    "topics": profile.get("topics", ""),
                    "language": profile.get("language_preference", ""),
                },
            )
        except Exception:
            pass

        # ── Save as warm memory ──
        await save_memory(
            category="warm",
            summary=f"Session reflection: {profile.get('topics', 'unknown topics')}",
            detail=session_summary,
        )

        # ── Save each topic as core fact (dedup) ──
        topics = profile.get("topics", "")
        if topics:
            for topic in topics.split(","):
                topic = topic.strip()
                if topic:
                    await save_core_fact(f"User discussed: {topic}", source="reflection")

        return {
            "extracted_profile": profile,
            "reflection_summary": session_summary,
        }

    def _parse_reflection_output(self, text: str) -> dict[str, str]:
        """Parse structured reflection output into key-value dict."""
        profile = {}
        for line in text.strip().split("\n"):
            line = line.strip()
            if ":" in line:
                key, value = line.split(":", 1)
                key = key.strip().lower().replace(" ", "_")
                value = value.strip()
                if key and value:
                    profile[key] = value
        return profile

    # ━━━━━━ Enhanced Profile Injection ━━━━━━

    async def build_full_injection(self, current_query: str = "") -> str:
        """
        Build complete context injection for master system prompt:
        Profile + Warm memories + RAG-relevant facts.
        """
        parts = []

        # Profile
        await self.load_profile()
        if self._profile:
            lines = [f"- {k}: {v}" for k, v in self._profile.items()]
            parts.append("[User Profile]\n" + "\n".join(lines))
        else:
            parts.append("[User Profile] (not yet established)")

        # Warm memories
        warm_text = await self.get_warm_memories_text(limit=10)
        if warm_text and "(none yet)" not in warm_text:
            parts.append(warm_text)

        # RAG injection (only if there's a current query)
        if current_query:
            rag_text = await self.rag_injection(current_query, n_results=3)
            if rag_text and "(vector grid empty)" not in rag_text and "(no relevant documents)" not in rag_text:
                parts.append(rag_text)

        return "\n\n".join(parts)