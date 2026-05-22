"""
NextClaw Desktop - Master Orchestrator (Unified Architecture)

Two-mode routing: single agent vs multi agent
- Unified tool-call loop: orchestrator owns the loop, no SkillSandbox
- Lazy loading: tool schemas injected on-demand when LLM calls a tool
- Skill injection: <use_skill> tag triggers prompt injection into context
- Raw sub-agent results: no distillation, master synthesizes
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncGenerator

import litellm

from tools import get_manifest_text, get_tool, get_tool_schema_text
from skills import get_menu_text, get_skill_prompt
from app.database import save_core_fact
from app.config_manager import load_config
from app.memory import MemoryGrid
from app.guard import audit_command, should_confirm_tool_action, hitl_confirm

litellm.suppress_debug_info = True

# ── Prompt template paths ──
PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
SINGLE_PROMPT_PATH = PROMPTS_DIR / "master_single.md"
MULTI_PROMPT_PATH = PROMPTS_DIR / "master_multi.md"
CLASSIFY_PROMPT_PATH = PROMPTS_DIR / "task_classify.md"
SUB_AGENT_PROMPT_PATH = PROMPTS_DIR / "sub_agent.md"

# ── Regex patterns ──
# Full call: <use_tool name="X">JSON params</use_tool>
USE_TOOL_CALL_PATTERN = re.compile(
    r'<use_tool\s+name="([^"]+)">\s*(.*?)\s*</use_tool>',
    re.DOTALL,
)
# Declaration: <use_tool name="X"> — no params, LLM wants to see schema first
USE_TOOL_DECLARE_PATTERN = re.compile(
    r'<use_tool\s+name="([^"]+)">',
)
USE_SKILL_PATTERN = re.compile(
    r'<use_skill\s+name="([^"]+)">',
)

MAX_AGENT_STEPS = 8


def _load_prompt(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def _clean_json(raw: str) -> str:
    """Strip markdown fences and whitespace from JSON string."""
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1]
    if cleaned.endswith("```"):
        cleaned = cleaned.rsplit("```", 1)[0]
    return cleaned.strip()


@dataclass
class TokenMeter:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    total_cost: float = 0.0

    def accumulate(self, usage: dict[str, Any] | None) -> None:
        if usage is None:
            return
        self.prompt_tokens += usage.get("prompt_tokens", 0)
        self.completion_tokens += usage.get("completion_tokens", 0)
        self.total_tokens += usage.get("total_tokens", 0)
        cost = usage.get("total_cost")
        if cost is not None:
            self.total_cost += cost

    def snapshot(self) -> dict[str, Any]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "total_cost": round(self.total_cost, 6),
        }

    def reset(self) -> None:
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.total_tokens = 0
        self.total_cost = 0.0


@dataclass
class DecisionRecord:
    timestamp: float = field(default_factory=time.time)
    mode: str = "single"
    task_count: int = 0
    status: str = "pending"
    result_summary: str = ""
    duration_ms: float = 0.0


class Orchestrator:
    """
    Master Orchestrator — unified tool-call loop + skill injection.

    1. classify_task → LLM decides single or multi
    2. single mode: orchestrator runs tool-call loop directly (0 to N tool calls)
    3. multi mode: master decomposes → sub-agents execute → master synthesizes
    4. Tool schemas injected lazily when LLM calls a tool
    5. Skill prompts injected lazily when LLM outputs <use_skill>
    """

    def __init__(self):
        self._decision_log: list[DecisionRecord] = []
        self._tool_manifest = get_manifest_text()
        self._skill_menu = get_menu_text()
        self.token_meter = TokenMeter()
        self._messages: list[dict[str, str]] = []
        self._compressed_summary: str = ""
        self._memory_grid = MemoryGrid()

    def _get_model_id(self) -> str:
        config = load_config()
        models = config.get("models", {})
        model = models.get("default", "deepseek/deepseek-chat")
        api_base = models.get("default_api_base", "")
        if api_base and "/" not in model:
            model = f"openai/{model}"
        return model

    def _get_call_params(self) -> dict[str, Any]:
        config = load_config()
        models = config.get("models", {})
        params: dict[str, Any] = {}
        api_key = models.get("default_api_key", "")
        if api_key:
            params["api_key"] = api_key
        api_base = models.get("default_api_base", "")
        if api_base:
            params["api_base"] = api_base
        return params

    def _get_sandbox_model_and_params(self) -> tuple[str, dict[str, Any]]:
        """Model + params for sub-agent execution and classification."""
        config = load_config()
        models = config.get("models", {})
        model = models.get("sandbox_model", models.get("default", "deepseek/deepseek-chat"))
        params: dict[str, Any] = {}
        api_key = models.get("sandbox_api_key", "") or models.get("default_api_key", "")
        if api_key:
            params["api_key"] = api_key
        api_base = models.get("sandbox_api_base", "") or models.get("default_api_base", "")
        if api_base:
            params["api_base"] = api_base
        if params.get("api_base") and "/" not in model:
            model = f"openai/{model}"
        return model, params

    async def _get_injection_text(self, current_query: str = "") -> str:
        try:
            await self._memory_grid.load_profile()
            return await self._memory_grid.build_full_injection(current_query)
        except Exception:
            return "(profile not loaded)"

    # ━━━━━━ System prompt building ━━━━━━

    async def build_system_prompt(self, mode: str, current_query: str = "") -> str:
        """Build system prompt based on routing mode — includes skill_menu."""
        injection_text = await self._get_injection_text(current_query)
        compress_section = ""
        if self._compressed_summary:
            compress_section = f"\n\n[Compressed History Summary]\n{self._compressed_summary}"

        if mode == "single":
            template = _load_prompt(SINGLE_PROMPT_PATH)
            if template:
                prompt = template.replace("{{context_injection}}", injection_text)
                prompt = prompt.replace("{{tool_manifest}}", self._tool_manifest)
                prompt = prompt.replace("{{skill_menu}}", self._skill_menu)
                return prompt + compress_section
            return (
                "You are the sole agent handling this task directly.\n"
                "Use <use_tool name=\"tool\">JSON params</use_tool> to call tools.\n"
                "Use <use_skill name=\"skill_name\"> to invoke a skill for specialized guidance.\n\n"
                f"{injection_text}\n\n{self._tool_manifest}\n{self._skill_menu}\n"
                + compress_section
            )

        elif mode == "multi":
            template = _load_prompt(MULTI_PROMPT_PATH)
            if template:
                prompt = template.replace("{{context_injection}}", injection_text)
                prompt = prompt.replace("{{tool_manifest}}", self._tool_manifest)
                prompt = prompt.replace("{{skill_menu}}", self._skill_menu)
                return prompt + compress_section
            return (
                "You are the Master Supervisor. Decompose this task into independent sub-tasks.\n"
                "Output <plan><task id=\"1\">description</task></plan>.\n\n"
                f"{injection_text}\n\n{self._tool_manifest}\n{self._skill_menu}\n"
                + compress_section
            )

        return "You handle tasks. Respond in the user's language." + compress_section

    async def build_sub_agent_prompt(self, task: str = "") -> str:
        """Build system prompt for sub-agent — includes tool manifest + skill menu."""
        injection_text = await self._get_injection_text(task)
        template = _load_prompt(SUB_AGENT_PROMPT_PATH)
        if template:
            prompt = template.replace("{{tool_manifest}}", self._tool_manifest)
            prompt = prompt.replace("{{skill_menu}}", self._skill_menu)
            prompt = prompt.replace("{{context_injection}}", injection_text)
            return prompt

        return (
            "You are an autonomous sub-agent. Use <use_tool> to call tools, "
            "<use_skill> to invoke skill guidance.\n"
            "When done, output your final result as plain text.\n\n"
            f"{self._tool_manifest}\n{self._skill_menu}\n{injection_text}"
        )

    # ━━━━━━ Classification ━━━━━━

    async def classify_task(self, user_input: str) -> str:
        """LLM-based classification: single or multi."""
        template = _load_prompt(CLASSIFY_PROMPT_PATH)
        if not template:
            return "single"

        classify_prompt = template.replace("{{user_input}}", user_input)
        messages = [{"role": "user", "content": classify_prompt}]

        model, params = self._get_sandbox_model_and_params()

        try:
            response = await litellm.acompletion(
                model=model, messages=messages, stream=False, max_tokens=10, **params,
            )
            result = (response.choices[0].message.content or "single").strip().lower()
            if "multi" in result:
                return "multi"
            return "single"
        except Exception:
            return "single"

    # ━━━━━━ Plan parsing ━━━━━━

    PLAN_PATTERN = re.compile(r"<plan>(.*?)</plan>", re.DOTALL | re.IGNORECASE)
    TASK_PATTERN = re.compile(
        r'<task\s+id="([^"]+)">(.*?)</task>',
        re.DOTALL | re.IGNORECASE,
    )

    def parse_plan(self, llm_output: str) -> list[dict[str, str]]:
        """Parse <plan> topology — only id + task description."""
        plan_match = self.PLAN_PATTERN.search(llm_output)
        if not plan_match:
            return []
        tasks = []
        for match in self.TASK_PATTERN.finditer(plan_match.group(1)):
            tasks.append({
                "id": match.group(1),
                "task": match.group(2).strip(),
            })
        return tasks

    # ━━━━━━ LLM call ━━━━━━

    async def call_llm(
        self, messages: list[dict[str, str]], stream: bool = True,
        model_override: str | None = None,
    ) -> AsyncGenerator[tuple[str, dict[str, Any] | None], None]:
        model = model_override or self._get_model_id()
        call_params = self._get_call_params()

        if stream:
            response = await litellm.acompletion(model=model, messages=messages, stream=True, **call_params)
            full_text = ""
            usage_data = None
            async for chunk in response:
                delta = chunk.choices[0].delta.content or ""
                full_text += delta
                yield delta, None
                if hasattr(chunk, "usage") and chunk.usage:
                    usage_data = {
                        "prompt_tokens": chunk.usage.prompt_tokens or 0,
                        "completion_tokens": chunk.usage.completion_tokens or 0,
                        "total_tokens": chunk.usage.total_tokens or 0,
                    }
            if usage_data is None:
                try:
                    usage_data = {
                        "prompt_tokens": litellm.token_counter(model=model, messages=messages),
                        "completion_tokens": litellm.token_counter(model=model, text=full_text),
                        "total_tokens": litellm.token_counter(model=model, messages=messages)
                                       + litellm.token_counter(model=model, text=full_text),
                    }
                except Exception:
                    usage_data = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
            self.token_meter.accumulate(usage_data)
            yield "", usage_data
        else:
            response = await litellm.acompletion(model=model, messages=messages, stream=False, **call_params)
            usage_data = {
                "prompt_tokens": response.usage.prompt_tokens if response.usage else 0,
                "completion_tokens": response.usage.completion_tokens if response.usage else 0,
                "total_tokens": response.usage.total_tokens if response.usage else 0,
            }
            self.token_meter.accumulate(usage_data)
            yield response.choices[0].message.content or "", usage_data

    # ━━━━━━ Unified agent loop (tool + skill injection) ━━━━━━

    async def _run_agent_loop(
        self, messages: list[dict[str, str]], stream: bool = True,
        model_override: str | None = None,
        max_steps: int = MAX_AGENT_STEPS,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """
        Two-phase tool-call loop with lazy schema injection.

        Phase 1: LLM outputs <use_tool name="X"> → system injects schema
        Phase 2: LLM sees schema, outputs <use_tool name="X">{params}</use_tool> → execute

        Also handles <use_skill name="X"> → inject skill .md prompt.
        If neither tag → final answer, loop ends.
        """
        injected_schemas: set[str] = set()
        injected_skills: set[str] = set()

        for step in range(max_steps):
            full_output = ""
            if stream:
                async for chunk, usage in self.call_llm(messages, stream=True, model_override=model_override):
                    if chunk:
                        full_output += chunk
                        yield {"type": "stream", "text": chunk}
                    if usage:
                        yield {"type": "usage", "meter": self.token_meter.snapshot()}
            else:
                async for chunk, usage in self.call_llm(messages, stream=False, model_override=model_override):
                    full_output += chunk
                    if usage:
                        yield {"type": "usage", "meter": self.token_meter.snapshot()}

            messages.append({"role": "assistant", "content": full_output})

            # ── 1. Check for skill injection ──
            skill_match = USE_SKILL_PATTERN.search(full_output)
            if skill_match:
                skill_name = skill_match.group(1)
                if skill_name not in injected_skills:
                    skill_prompt = get_skill_prompt(skill_name)
                    if skill_prompt:
                        messages.append({
                            "role": "system",
                            "content": f"Skill '{skill_name}' guidance injected:\n{skill_prompt}",
                        })
                        injected_skills.add(skill_name)
                        yield {"type": "skill_inject", "skill": skill_name}
                    else:
                        messages.append({
                            "role": "system",
                            "content": f"Skill '{skill_name}' not found. Continue without it.",
                        })
                continue

            # ── 2. Check for tool full call (has params) ──
            call_match = USE_TOOL_CALL_PATTERN.search(full_output)
            # ── 3. Check for tool declaration (no params, wants schema) ──
            # Only match declaration if it's NOT part of a full call
            declare_name = None
            if not call_match:
                declare_match = USE_TOOL_DECLARE_PATTERN.search(full_output)
                if declare_match:
                    declare_name = declare_match.group(1)

            # ── No tags found → final answer ──
            if not call_match and not declare_name:
                yield {"type": "final_answer", "text": full_output.strip()}
                return

            # ── Phase 1: Tool declaration — inject schema, ask LLM to fill params ──
            if declare_name:
                tool_name = declare_name
                schema_text = get_tool_schema_text(tool_name)
                if schema_text and not schema_text.startswith("Tool '"):
                    messages.append({
                        "role": "system",
                        "content": f"Tool '{tool_name}' input schema:\n{schema_text}",
                    })
                    injected_schemas.add(tool_name)
                    yield {"type": "schema_inject", "tool": tool_name}
                    messages.append({
                        "role": "user",
                        "content": (
                            f"You declared intent to use tool '{tool_name}'. "
                            f"Its schema has been injected above. "
                            f"Now output the complete call with valid JSON parameters:\n"
                            f"<use_tool name=\"{tool_name}\">\n"
                            f"{{valid JSON params matching the schema}}\n"
                            f"</use_tool>"
                        ),
                    })
                else:
                    messages.append({
                        "role": "user",
                        "content": f"Tool '{tool_name}' not found. Choose a different tool or output your answer directly.",
                    })
                continue

            # ── Phase 2: Full tool call — parse params, execute ──
            tool_name = call_match.group(1)
            raw_params = call_match.group(2).strip()

            # Inject schema if not yet injected (for repeat calls)
            if tool_name not in injected_schemas:
                schema_text = get_tool_schema_text(tool_name)
                if schema_text and not schema_text.startswith("Tool '"):
                    messages.append({
                        "role": "system",
                        "content": f"Tool '{tool_name}' input schema:\n{schema_text}",
                    })
                    injected_schemas.add(tool_name)
                    yield {"type": "schema_inject", "tool": tool_name}

            # ── Parse params ──
            cleaned = _clean_json(raw_params)
            if not cleaned:
                messages.append({
                    "role": "user",
                    "content": f"Empty params for tool '{tool_name}'. Schema has been injected above. Retry with valid JSON.",
                })
                yield {"type": "tool_parse_error", "tool": tool_name}
                continue

            try:
                params = json.loads(cleaned)
            except json.JSONDecodeError:
                messages.append({
                    "role": "user",
                    "content": f"Invalid JSON params for tool '{tool_name}'. Schema has been injected above. Retry with valid JSON.",
                })
                yield {"type": "tool_parse_error", "tool": tool_name}
                continue

            # ── HITL guard ──
            guard_result = self._check_hitl_guard(tool_name, params)
            if guard_result and guard_result.requires_hitl:
                approved = await hitl_confirm(guard_result.reason, guard_result.reason)
                if not approved:
                    messages.append({
                        "role": "user",
                        "content": (
                            f"⚠ HUMAN REJECTED this action: {guard_result.reason}\n"
                            f"The user explicitly refused this destructive operation.\n"
                            f"You MUST NOT attempt alternative ways to achieve the same result "
                            f"(different shell commands, Python scripts, other tools, etc).\n"
                            f"Report what you could accomplish WITHOUT this action."
                        ),
                    })
                    yield {"type": "hitl_rejected", "tool": tool_name, "reason": guard_result.reason}
                    continue

            # ── Execute tool ──
            yield {"type": "tool_call", "tool": tool_name}
            result = await self._execute_tool(tool_name, **params)

            # ── Feed result back ──
            result_text = self._format_tool_result(result)
            messages.append({"role": "user", "content": f"Tool result ({tool_name}): {result_text}"})
            yield {"type": "tool_result", "tool": tool_name}

        # Max steps reached
        yield {"type": "final_answer", "text": messages[-1]["content"] if messages else "Task incomplete"}

    def _check_hitl_guard(self, tool_name: str, params: dict) -> Any | None:
        """Check HITL guard for dangerous operations."""
        if tool_name == "execute_bash":
            return audit_command(params.get("command", ""))
        return should_confirm_tool_action(tool_name, params)

    async def _execute_tool(self, tool_name: str, **params: Any) -> dict[str, Any]:
        """Execute tool via lazy-loaded instance with retry."""
        tool = get_tool(tool_name)
        if tool is None:
            return {"status": "error", "message": f"Tool '{tool_name}' not registered"}

        max_retries = 3
        for attempt in range(max_retries):
            result = await tool.safe_execute(**params)
            if result["status"] == "ok":
                return result
            if attempt + 1 >= max_retries:
                return {
                    "status": "circuit_break",
                    "message": f"Tool '{tool_name}' hit retry limit ({max_retries})",
                    "error": result.get("error"),
                }

        return {"status": "error", "message": "Retry logic anomaly"}

    def _format_tool_result(self, result: dict[str, Any]) -> str:
        """Format tool result for LLM context injection."""
        if result["status"] == "ok":
            text = str(result.get("result", ""))
            if len(text) > 3000:
                text = text[:3000] + "\n... (truncated)"
            return text
        elif result["status"] == "circuit_break":
            return f"Circuit-break: {result.get('message', 'retries exhausted')}. You cannot retry this."
        elif result["status"] == "hitl_rejected":
            return f"Rejected by human: {result.get('message', '')}. You cannot retry this."
        else:
            return f"Error: {result.get('message', 'unknown error')}. You may retry with corrected parameters."

    # ━━━━━━ Sub-agent dispatch ━━━━━━

    async def dispatch_sub_agent(self, task: str) -> dict[str, Any]:
        """Create fresh conversation for sub-agent, run tool loop, return raw result."""
        sub_system = await self.build_sub_agent_prompt(task)
        sub_messages = [
            {"role": "system", "content": sub_system},
            {"role": "user", "content": task},
        ]

        model, _ = self._get_sandbox_model_and_params()

        final_answer = ""
        async for event in self._run_agent_loop(sub_messages, stream=False, model_override=model):
            if event.get("type") == "stream":
                final_answer += event.get("text", "")
            elif event.get("type") == "final_answer":
                final_answer = event.get("text", final_answer)

        return {
            "task": task,
            "status": "ok",
            "raw_result": final_answer,
        }

    async def multi_execute(self, tasks: list[dict[str, str]]) -> list[dict[str, Any]]:
        """Parallel dispatch — asyncio.gather, each sub-agent autonomous."""
        coros = [self.dispatch_sub_agent(t["task"]) for t in tasks]
        results = await asyncio.gather(*coros, return_exceptions=True)

        final = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                final.append({
                    "task": tasks[i]["task"],
                    "status": "error",
                    "raw_result": f"Dispatch exception: {result}",
                })
            else:
                final.append(result)
        return final

    # ━━━━━━ Main processing flow ━━━━━━

    async def process_user_input_stream(
        self, user_input: str, context: dict[str, Any] | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        decision = DecisionRecord()
        mode = await self.classify_task(user_input)
        decision.mode = mode
        start_time = time.time()

        yield {"type": "route", "mode": mode}

        self._messages.append({"role": "user", "content": user_input})
        system_prompt = await self.build_system_prompt(mode, user_input)

        if mode == "single":
            # ── Single mode: unified tool-call loop ──
            messages = [{"role": "system", "content": system_prompt}] + self._messages
            final_answer = ""

            async for event in self._run_agent_loop(messages, stream=True):
                yield event
                if event.get("type") == "stream":
                    final_answer += event.get("text", "")
                elif event.get("type") == "final_answer":
                    final_answer = event.get("text", final_answer)

            self._messages.append({"role": "assistant", "content": final_answer})
            decision.status = "ok"
            decision.result_summary = final_answer[:200]
            decision.duration_ms = (time.time() - start_time) * 1000
            self._decision_log.append(decision)

            # Compression
            compress_result = await self._memory_grid.compress_task_boundary(
                messages=self._messages, token_budget=self.token_meter.total_tokens, max_tokens=100000,
            )
            if compress_result["action"] == "compress":
                self._messages = compress_result["compressed_messages"]
                self._compressed_summary = compress_result.get("compression_summary", "")
                yield {"type": "compress", "stats": compress_result["stats"]}

            yield {"type": "done", "decision": decision, "llm_output": final_answer}

        elif mode == "multi":
            # ── Multi mode: master fully autonomous — no round limit, no forced termination ──
            messages = [{"role": "system", "content": system_prompt}] + self._messages
            final_output = ""

            while True:
                # ── Master decides: decompose new tasks, or output final answer ──
                master_output = ""
                async for chunk, usage in self.call_llm(messages, stream=True):
                    if chunk:
                        yield {"type": "stream", "text": chunk}
                        master_output += chunk
                    if usage:
                        yield {"type": "usage", "meter": self.token_meter.snapshot()}

                self._messages.append({"role": "assistant", "content": master_output})
                messages.append({"role": "assistant", "content": master_output})

                # ── Check if master output a <plan> → more sub-tasks needed ──
                tasks = self.parse_plan(master_output)

                if not tasks:
                    # No <plan> → master decided task is done, this is the final answer
                    final_output = master_output
                    decision.status = "ok"
                    decision.result_summary = final_output[:200]
                    break

                yield {"type": "plan", "tasks": tasks}
                decision.task_count += len(tasks)
                decision.status = "running"

                # ── Execute sub-tasks in parallel ──
                results = await self.multi_execute(tasks)
                yield {"type": "sub_results", "results": results}

                # ── Feed raw sub-agent results back to master ──
                results_summary = "\n".join(
                    f"- Task '{r.get('task', '?')[:60]}' ({r.get('status', '?')}): {r.get('raw_result', 'no result')[:500]}"
                    for r in results
                )
                results_msg = f"Sub-agent results:\n{results_summary}"
                self._messages.append({"role": "user", "content": results_msg})
                messages.append({"role": "user", "content": results_msg})

                await save_core_fact(user_input[:200], source="orchestrator")

            # ── Master ended the loop by itself ──
            decision.duration_ms = (time.time() - start_time) * 1000
            self._decision_log.append(decision)

            compress_result = await self._memory_grid.compress_task_boundary(
                messages=self._messages, token_budget=self.token_meter.total_tokens, max_tokens=100000,
            )
            if compress_result["action"] == "compress":
                self._messages = compress_result["compressed_messages"]
                self._compressed_summary = compress_result.get("compression_summary", "")
                yield {"type": "compress", "stats": compress_result["stats"]}

            yield {"type": "done", "decision": decision, "llm_output": final_output}

    # ━━━━━━ Non-streaming wrapper ━━━━━━

    async def process_user_input(
        self, user_input: str, context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Non-streaming wrapper — collects all events into a single result dict."""
        mode = await self.classify_task(user_input)
        self._messages.append({"role": "user", "content": user_input})
        system_prompt = await self.build_system_prompt(mode, user_input)

        decision = DecisionRecord(mode=mode)
        start_time = time.time()

        if mode == "single":
            messages = [{"role": "system", "content": system_prompt}] + self._messages
            final_answer = ""

            async for event in self._run_agent_loop(messages, stream=False):
                if event.get("type") == "stream":
                    final_answer += event.get("text", "")
                elif event.get("type") == "final_answer":
                    final_answer = event.get("text", final_answer)

            self._messages.append({"role": "assistant", "content": final_answer})
            decision.status = "ok"
            decision.result_summary = final_answer[:200]
            decision.duration_ms = (time.time() - start_time) * 1000
            self._decision_log.append(decision)

            compress_result = await self._memory_grid.compress_task_boundary(
                messages=self._messages, token_budget=self.token_meter.total_tokens, max_tokens=100000,
            )
            if compress_result["action"] == "compress":
                self._messages = compress_result["compressed_messages"]
                self._compressed_summary = compress_result.get("compression_summary", "")

            return {
                "mode": mode, "llm_output": final_answer, "tasks": [],
                "decision": decision, "token_meter": self.token_meter.snapshot(),
            }

        elif mode == "multi":
            # ── Multi mode: master fully autonomous — no round limit, no forced termination ──
            messages = [{"role": "system", "content": system_prompt}] + self._messages
            final_output = ""
            all_results: list[dict[str, Any]] = []
            all_tasks: list[dict[str, str]] = []

            while True:
                # ── Master decides: decompose new tasks, or output final answer ──
                master_output = ""
                async for chunk, usage in self.call_llm(messages, stream=False):
                    master_output += chunk
                    if usage:
                        self.token_meter.accumulate(usage)

                self._messages.append({"role": "assistant", "content": master_output})
                messages.append({"role": "assistant", "content": master_output})

                # ── Check if master output a <plan> → more sub-tasks needed ──
                tasks = self.parse_plan(master_output)

                if not tasks:
                    # No <plan> → master decided task is done, this is the final answer
                    final_output = master_output
                    decision.status = "ok"
                    decision.result_summary = final_output[:200]
                    break

                all_tasks.extend(tasks)
                decision.task_count += len(tasks)
                decision.status = "running"

                # ── Execute sub-tasks in parallel ──
                results = await self.multi_execute(tasks)
                all_results.extend(results)

                # ── Feed raw sub-agent results back to master ──
                results_summary = "\n".join(
                    f"- Task '{r.get('task', '?')[:60]}' ({r.get('status', '?')}): {r.get('raw_result', 'no result')[:500]}"
                    for r in results
                )
                results_msg = f"Sub-agent results:\n{results_summary}"
                self._messages.append({"role": "user", "content": results_msg})
                messages.append({"role": "user", "content": results_msg})

                await save_core_fact(user_input[:200], source="orchestrator")

            # ── Master ended the loop by itself ──
            decision.duration_ms = (time.time() - start_time) * 1000
            self._decision_log.append(decision)

            compress_result = await self._memory_grid.compress_task_boundary(
                messages=self._messages, token_budget=self.token_meter.total_tokens, max_tokens=100000,
            )
            if compress_result["action"] == "compress":
                self._messages = compress_result["compressed_messages"]
                self._compressed_summary = compress_result.get("compression_summary", "")

            return {
                "mode": mode, "llm_output": final_output,
                "tasks": all_tasks, "results": all_results,
                "decision": decision, "token_meter": self.token_meter.snapshot(),
            }

    def get_decision_log(self) -> list[DecisionRecord]:
        return self._decision_log.copy()

    def get_conversation_history(self) -> list[dict[str, str]]:
        return self._messages.copy()

    def clear_conversation(self) -> None:
        self._messages.clear()
        self._compressed_summary = ""

    async def reflect_session(self) -> dict[str, Any]:
        log_dicts = [
            {"mode": d.mode, "task_count": d.task_count,
             "status": d.status, "result_summary": d.result_summary[:100],
             "duration_ms": d.duration_ms}
            for d in self._decision_log
        ]
        return await self._memory_grid.reflect_session(
            messages=self._messages, decision_log=log_dicts,
        )