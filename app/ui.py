"""
NextClaw Desktop - NiceGUI dashboard
Modern dark-themed UI with glass cards, gradient accents, and animated token telemetry
"""
from __future__ import annotations

import asyncio
from typing import Any

from nicegui import ui, app as nicegui_app

from app.orchestrator import Orchestrator, DecisionRecord
from app.memory import MemoryGrid
from app.database import init_db
from app.config_manager import (
    load_config,
    save_config,
    desensitize_config,
    desensitize_key,
)
from app.guard import hitl_confirm
from tools import get_manifest_text, get_all_tools
from skills import get_menu_text, get_all_skills


orchestrator = Orchestrator()
memory_grid = MemoryGrid()


async def startup_init() -> None:
    await init_db()
    await memory_grid.load_profile()


# ── Lifecycle hooks: session-end reflection ──
@nicegui_app.on_disconnect
async def _on_disconnect() -> None:
    """Trigger session-end reflection when client disconnects."""
    if orchestrator._messages:
        try:
            result = await orchestrator.reflect_session()
            print(f"[NextClaw] Session reflection completed: {result.get('reflection_summary', '')[:100]}")
        except Exception as e:
            print(f"[NextClaw] Session reflection error: {e}")


@nicegui_app.on_shutdown
async def _on_shutdown() -> None:
    """Final reflection on app shutdown."""
    if orchestrator._messages:
        try:
            result = await orchestrator.reflect_session()
            print(f"[NextClaw] Shutdown reflection completed")
        except Exception as e:
            print(f"[NextClaw] Shutdown reflection error: {e}")


# ── Custom CSS: dark theme, glass effects, animations ──
CUSTOM_CSS = """
<style>
:root {
    --bg-primary: #0f0f1a;
    --bg-card: #1a1a2e;
    --bg-glass: rgba(26,26,46,0.85);
    --accent-indigo: #6366f1;
    --accent-violet: #8b5cf6;
    --accent-emerald: #34d399;
    --accent-rose: #f43f5e;
    --accent-orange: #f97316;
    --accent-sky: #38bdf8;
    --text-primary: #e2e8f0;
    --text-muted: #94a3b8;
    --border-subtle: rgba(99,102,241,0.25);
}
body { background: var(--bg-primary); color: var(--text-primary); }
.nicegui-content { background: var(--bg-primary) !important; }

/* Glass card */
.glass-card {
    background: var(--bg-glass);
    backdrop-filter: blur(12px);
    border: 1px solid var(--border-subtle);
    border-radius: 16px;
    box-shadow: 0 8px 32px rgba(0,0,0,0.3);
    transition: transform 0.2s, box-shadow 0.2s;
}
.glass-card:hover {
    transform: translateY(-2px);
    box-shadow: 0 12px 40px rgba(99,102,241,0.15);
}

/* Token meter pills */
.token-pill {
    background: rgba(52,211,153,0.15);
    border: 1px solid rgba(52,211,153,0.3);
    border-radius: 20px;
    padding: 4px 12px;
    font-size: 11px;
    color: #34d399;
    font-weight: 600;
}
.token-pill.cost {
    background: rgba(249,115,22,0.15);
    border-color: rgba(249,115,22,0.3);
    color: #f97316;
}

/* Message bubbles */
.msg-user {
    background: linear-gradient(135deg, #6366f1, #8b5cf6);
    border-radius: 16px 16px 4px 16px;
    padding: 12px 16px;
    color: white;
    max-width: 85%;
    margin-left: auto;
}
.msg-system {
    background: var(--bg-card);
    border: 1px solid var(--border-subtle);
    border-radius: 16px 16px 16px 4px;
    padding: 12px 16px;
    color: var(--text-primary);
    max-width: 85%;
}

/* Route badge */
.badge-single {
    background: linear-gradient(135deg, #34d399, #6ee7b7);
    color: #064e3b;
    border-radius: 8px;
    padding: 4px 10px;
    font-weight: 700;
    font-size: 12px;
}
.badge-multi {
    background: linear-gradient(135deg, #8b5cf6, #c084fc);
    color: #3b0764;
    border-radius: 8px;
    padding: 4px 10px;
    font-weight: 700;
    font-size: 12px;
}
.badge-error {
    background: linear-gradient(135deg, #f43f5e, #fb7185);
    color: #4c0519;
    border-radius: 8px;
    padding: 4px 10px;
    font-weight: 700;
    font-size: 12px;
}

/* Section card with colored left border */
.section-card {
    background: var(--bg-card);
    border-radius: 12px;
    border-left: 4px solid;
    padding: 16px 20px;
    margin-bottom: 12px;
}

/* Input styling */
.q-field--filled .q-field__control {
    background: rgba(26,26,46,0.6) !important;
    border-radius: 10px !important;
}
.q-field__label { color: var(--text-muted) !important; }
.q-field__native, .q-field__input { color: var(--text-primary) !important; }

/* Button glow */
.btn-glow {
    border-radius: 12px !important;
    font-weight: 600 !important;
    letter-spacing: 0.5px !important;
    transition: all 0.2s !important;
}
.btn-glow:hover {
    filter: brightness(1.15);
    box-shadow: 0 4px 16px rgba(99,102,241,0.4);
}

/* Subtle scrollbar */
::-webkit-scrollbar { width: 6px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb { background: rgba(99,102,241,0.3); border-radius: 3px; }

/* NiceGUI overrides for dark theme */
.q-tab { color: var(--text-muted) !important; }
.q-tab--active { color: var(--accent-indigo) !important; }
.q-separator { background: var(--border-subtle) !important; }
.q-expansion-item__container { background: transparent !important; }
</style>
"""


@ui.page("/")
async def main_page():
    # ── Inject custom CSS ──
    ui.add_head_html(CUSTOM_CSS)

    # ── Header: brand + live token meter ──
    with ui.header().classes(
        "items-center px-5 py-2"
    ).style("background: linear-gradient(135deg, #0f0f1a 0%, #1a1a2e 50%, #2d1b69 100%); border-bottom: 1px solid rgba(99,102,241,0.2);"):
        # Brand
        with ui.row().classes("items-center gap-2"):
            ui.icon("brain", size="sm").classes("text-indigo-400")
            ui.label("NextClaw").classes("text-lg font-bold text-white tracking-wider")
            ui.html('<span style="font-size:11px;color:#818cf8;font-weight:400;margin-left:4px;">Desktop</span>')

        ui.space()

        # Token meter pills
        with ui.row().classes("items-center gap-2"):
            ui.icon("speed", size="xs").classes("text-emerald-400")
            token_prompt_label = ui.html('<span class="token-pill">P: 0</span>')
            token_completion_label = ui.html('<span class="token-pill">C: 0</span>')
            token_total_label = ui.html('<span class="token-pill">T: 0</span>')
            token_cost_label = ui.html('<span class="token-pill cost">$0.00</span>')

        ui.space()

        # Status indicator
        status_dot = ui.icon("circle", size="xs").classes("text-emerald-400")
        status_label = ui.label("Ready").classes("text-xs text-emerald-400 font-semibold")

    # ── Tabs ──
    with ui.tabs().classes("w-full px-4 pt-2").style(
        "background: var(--bg-primary); border-bottom: 1px solid var(--border-subtle);"
    ).props("active-color=indigo-5 indicator-color=indigo-5") as tabs:
        chat_tab = ui.tab("Chat", icon="smart_toy")
        config_tab = ui.tab("Provider", icon="hub")
        memory_tab = ui.tab("Memory", icon="psychology")

    with ui.tab_panels(tabs, value=chat_tab).classes("w-full min-h-screen px-4 pt-4 pb-6 overflow-y-auto").style(
        "background: var(--bg-primary);"
    ):
        # ━━━━━━━━━━━━ Chat Tab ━━━━━━━━━━━━
        with ui.tab_panel(chat_tab):
            waterfall_container = ui.column().classes("w-full max-w-4xl mx-auto gap-3 pb-4")

            # ── Compact registry bar ──
            with ui.row().classes("w-full max-w-4xl mx-auto items-center gap-3 mb-3"):
                with ui.element("div").classes("glass-card px-4 py-2 flex items-center gap-2"):
                    ui.icon("construction", size="xs").classes("text-sky-400")
                    ui.label(f"{len(get_all_tools())} Tools").classes("text-xs text-sky-400 font-semibold")
                with ui.element("div").classes("glass-card px-4 py-2 flex items-center gap-2"):
                    ui.icon("robot_2", size="xs").classes("text-violet-400")
                    ui.label(f"{len(get_all_skills())} Skills").classes("text-xs text-violet-400 font-semibold")
                ui.space()
                with ui.expansion("Registry Detail", value=False).classes("glass-card text-xs"):
                    ui.label(get_manifest_text()).classes("text-slate-400 whitespace-pre-line")
                    ui.separator()
                    ui.label(get_menu_text()).classes("text-slate-400 whitespace-pre-line")

            # ── Input area ──
            with ui.element("div").classes("glass-card p-5 w-full max-w-4xl mx-auto"):
                with ui.row().classes("items-center gap-2 mb-2"):
                    ui.icon("edit_note", size="sm").classes("text-indigo-400")
                    ui.label("Task Input").classes("text-sm font-bold text-white")
                input_box = ui.textarea(
                    placeholder="Type your task here..."
                ).classes("w-full").props("rows=3 outlined dense dark")

                with ui.row().classes("w-full items-center gap-2 mt-3"):
                    ui.button("Send", on_click=lambda: handle_submit(
                        input_box, waterfall_container, status_label, status_dot,
                        token_prompt_label, token_completion_label, token_total_label, token_cost_label,
                    )).classes("btn-glow bg-indigo-600 text-white").props("rounded icon=send")
                    ui.button("Parallel Demo", on_click=lambda: handle_simulate_parallel(
                        waterfall_container, status_label, status_dot,
                    )).classes("btn-glow bg-violet-600 text-white").props("rounded icon=call_split")
                    ui.button("Self-Heal Demo", on_click=lambda: handle_simulate_error_healing(
                        waterfall_container, status_label, status_dot,
                    )).classes("btn-glow bg-orange-600 text-white").props("rounded icon=healing")
                    ui.button("HITL Demo", on_click=lambda: handle_simulate_hitl(
                        waterfall_container, status_label, status_dot,
                    )).classes("btn-glow bg-rose-600 text-white").props("rounded icon=shield")
                    ui.space()
                    ui.button("", on_click=lambda: handle_clear(waterfall_container)).classes(
                        "btn-glow bg-slate-700 text-slate-400"
                    ).props("rounded flat icon=delete_outline dense")

        # ━━━━━━━━━━━━ Provider/Config Tab ━━━━━━━━━━━━
        with ui.tab_panel(config_tab):
            with ui.element("div").classes("w-full max-w-4xl mx-auto gap-4"):
                # ── Master model section ──
                config = load_config()
                models_cfg = config.get("models", {})
                safe_config = desensitize_config(config)

                with ui.element("div").classes("glass-card p-5"):
                    with ui.row().classes("items-center gap-2 mb-1"):
                        ui.icon("hub", size="sm").classes("text-indigo-400")
                        ui.label("Master Model (Single/Multi)").classes("text-sm font-bold text-white")
                    ui.html("""
                        <div style='font-size:11px;color:#818cf8;line-height:1.4;margin-bottom:12px'>
                            LiteLLM model ID: <code style='color:#e2e8f0'>provider/model</code>
                            &nbsp;|&nbsp; DeepSeek <code>deepseek/deepseek-chat</code>
                            &nbsp;|&nbsp; OpenAI <code>gpt-4o</code>
                            &nbsp;|&nbsp; Claude <code>claude-sonnet-4-6</code>
                            &nbsp;|&nbsp; Ollama <code>ollama/llama3</code>
                            &nbsp;|&nbsp; vLLM/LMStudio <code>openai/model</code> + custom URL
                        </div>
                    """)

                    default_model_input = ui.input(
                        "Model ID",
                        value=models_cfg.get("default", "deepseek/deepseek-chat"),
                    ).classes("w-full").props("outlined dense dark")

                    default_api_base_input = ui.input(
                        "API Base URL (empty = official endpoint)",
                        value=models_cfg.get("default_api_base", ""),
                    ).classes("w-full").props("outlined dense dark")

                    default_api_key_input = ui.input(
                        "API Key (masked after apply)",
                        value=safe_config.get("models", {}).get("default_api_key", ""),
                    ).classes("w-full").props("outlined dense dark type=password")

                # ── Sandbox model section ──
                with ui.element("div").classes("glass-card p-5 mt-3"):
                    with ui.row().classes("items-center gap-2 mb-1"):
                        ui.icon("shield", size="sm").classes("text-violet-400")
                        ui.label("Sandbox Model (Sub-Agent)").classes("text-sm font-bold text-white")
                    ui.html("""
                        <div style='font-size:11px;color:#818cf8;line-height:1.4;margin-bottom:12px'>
                            Separate provider for privacy. e.g. local Ollama for code audit.
                        </div>
                    """)

                    sandbox_model_input = ui.input(
                        "Model ID",
                        value=models_cfg.get("sandbox_model", models_cfg.get("default", "deepseek/deepseek-chat")),
                    ).classes("w-full").props("outlined dense dark")

                    sandbox_api_base_input = ui.input(
                        "API Base URL",
                        value=models_cfg.get("sandbox_api_base", ""),
                    ).classes("w-full").props("outlined dense dark")

                    sandbox_api_key_input = ui.input(
                        "API Key (leave empty for local models)",
                        value=safe_config.get("models", {}).get("sandbox_api_key", ""),
                    ).classes("w-full").props("outlined dense dark type=password")

                # ── Actions ──
                with ui.row().classes("items-center gap-3 mt-4"):
                    ui.button("Apply & Hot-Reload", on_click=lambda: apply_config(
                        default_model_input, default_api_base_input, default_api_key_input,
                        sandbox_model_input, sandbox_api_base_input, sandbox_api_key_input,
                        config_preview, apply_notify,
                        token_prompt_label, token_completion_label, token_total_label, token_cost_label,
                    )).classes("btn-glow bg-indigo-600 text-white").props("rounded icon=sync")
                    ui.button("Reset Meter", on_click=lambda: reset_token_meter(
                        token_prompt_label, token_completion_label, token_total_label, token_cost_label,
                    )).classes("btn-glow bg-slate-700 text-slate-300").props("rounded flat icon=restart_alt dense")

                apply_notify = ui.label("").classes("text-xs font-semibold mt-2").style("color: #34d399")

                # ── Config preview ──
                with ui.expansion("Current Config (keys masked)", value=False).classes("glass-card mt-3 text-xs"):
                    config_preview = ui.html("").classes("whitespace-pre-line").style("color: var(--text-muted); font-size: 11px;")
                    config_preview.content = f'<div style="color:var(--text-muted);font-size:11px;white-space:pre-line">{str(safe_config)}</div>'

        # ━━━━━━━━━━━━ Memory Tab ━━━━━━━━━━━━
        with ui.tab_panel(memory_tab):
            with ui.element("div").classes("w-full max-w-4xl mx-auto gap-4"):
                # ── Profile card ──
                with ui.element("div").classes("glass-card p-5"):
                    with ui.row().classes("items-center gap-2 mb-3"):
                        ui.icon("person", size="sm").classes("text-emerald-400")
                        ui.label("User Profile").classes("text-sm font-bold text-white")
                    profile_display = ui.html('<div style="color:var(--text-muted);font-size:12px;line-height:1.5">(click Refresh to load)</div>')
                    ui.button("Refresh Profile", on_click=lambda: refresh_profile(profile_display)).classes(
                        "btn-glow bg-emerald-600 text-white"
                    ).props("rounded icon=refresh dense")

                # ── Warm memory card ──
                with ui.element("div").classes("glass-card p-5 mt-3"):
                    with ui.row().classes("items-center gap-2 mb-3"):
                        ui.icon("local_fire_department", size="sm").classes("text-orange-400")
                        ui.label("Warm Memories").classes("text-sm font-bold text-white")
                    memory_display = ui.html('<div style="color:var(--text-muted);font-size:12px;line-height:1.5">(click Refresh to load)</div>')
                    ui.button("Refresh Memory", on_click=lambda: refresh_memory(memory_display)).classes(
                        "btn-glow bg-violet-600 text-white"
                    ).props("rounded icon=refresh dense")

                # ── Compression engine card ──
                with ui.element("div").classes("glass-card p-5 mt-3"):
                    with ui.row().classes("items-center gap-2 mb-3"):
                        ui.icon("compress", size="sm").classes("text-rose-400")
                        ui.label("50% Boundary Compression").classes("text-sm font-bold text-white")
                    ui.html("""
                        <div style="font-size:11px;color:#818cf8;line-height:1.4;margin-bottom:8px">
                            When token count exceeds 50% of model limit, inactive task history
                            is compressed into warm summaries. Active tasks are fully preserved.
                        </div>
                    """)
                    compress_display = ui.html('<div style="color:var(--text-muted);font-size:12px">(click Simulate to test)</div>')
                    ui.button("Simulate", on_click=lambda: simulate_compress(compress_display)).classes(
                        "btn-glow bg-rose-600 text-white"
                    ).props("rounded icon=science dense")

                # ── Session reflection card ──
                with ui.element("div").classes("glass-card p-5 mt-3"):
                    with ui.row().classes("items-center gap-2 mb-3"):
                        ui.icon("auto_awesome", size="sm").classes("text-indigo-400")
                        ui.label("Session Reflection").classes("text-sm font-bold text-white")
                    ui.html("""
                        <div style="font-size:11px;color:#818cf8;line-height:1.4;margin-bottom:8px">
                            On session end, deep analysis extracts user profile, preferences,
                            and tech stack from conversation history. Auto-triggered on window close.
                        </div>
                    """)
                    reflection_display = ui.html('<div style="color:var(--text-muted);font-size:12px">(click Reflect to test manually)</div>')
                    ui.button("Reflect Now", on_click=lambda: manual_reflect(reflection_display)).classes(
                        "btn-glow bg-indigo-600 text-white"
                    ).props("rounded icon=auto_awesome dense")


# ── Helper: update token meter HTML pills ──
def _update_token_display(p_l, c_l, t_l, cost_l, meter: dict[str, Any]) -> None:
    p_l.content = f'<span class="token-pill">P: {meter.get("prompt_tokens", 0)}</span>'
    c_l.content = f'<span class="token-pill">C: {meter.get("completion_tokens", 0)}</span>'
    t_l.content = f'<span class="token-pill">T: {meter.get("total_tokens", 0)}</span>'
    cost_l.content = f'<span class="token-pill cost">${meter.get("total_cost", 0):.4f}</span>'


def reset_token_meter(p_l, c_l, t_l, cost_l) -> None:
    orchestrator.token_meter.reset()
    _update_token_display(p_l, c_l, t_l, cost_l, orchestrator.token_meter.snapshot())
    ui.notify("Token meter reset", type="info")


# ── Config apply ──
async def apply_config(
    default_model_input, default_api_base_input, default_api_key_input,
    sandbox_model_input, sandbox_api_base_input, sandbox_api_key_input,
    config_preview, apply_notify,
    p_l, c_l, t_l, cost_l,
) -> None:
    new_config = load_config()
    new_config.setdefault("models", {})
    new_config["models"]["default"] = default_model_input.value
    new_config["models"]["default_api_base"] = default_api_base_input.value
    mk = default_api_key_input.value
    if mk and "***" not in mk:
        new_config["models"]["default_api_key"] = mk
    elif not mk:
        new_config["models"].pop("default_api_key", None)

    new_config["models"]["sandbox_model"] = sandbox_model_input.value
    new_config["models"]["sandbox_api_base"] = sandbox_api_base_input.value
    sk = sandbox_api_key_input.value
    if sk and "***" not in sk:
        new_config["models"]["sandbox_api_key"] = sk
    elif not sk:
        new_config["models"].pop("sandbox_api_key", None)

    new_config.pop("api_keys", None)
    new_config["models"].pop("local_enabled", None)
    new_config["models"].pop("local_endpoint", None)

    save_config(new_config)

    safe = desensitize_config(new_config)
    config_preview.content = f'<div style="color:var(--text-muted);font-size:11px;white-space:pre-line">{str(safe)}</div>'
    for inp, fn in [(default_api_key_input, "default_api_key"), (sandbox_api_key_input, "sandbox_api_key")]:
        raw = new_config["models"].get(fn, "")
        inp.set_value(desensitize_key(raw) if raw else "")

    apply_notify.set_text("Config hot-reloaded! Next interaction uses new settings.")
    ui.notify("Config applied!", type="positive")


# ━━━━━━━━━━━━ Chat handlers ━━━━━━━━━━━━

async def handle_submit(
    input_box, container, status_label, status_dot,
    p_l, c_l, t_l, cost_l,
) -> None:
    user_input = input_box.value.strip()
    if not user_input:
        ui.notify("Enter a task first", type="warning")
        return

    status_dot.classes(remove="text-emerald-400", add="text-yellow-400")
    status_label.set_text("Processing...")
    status_label.classes(remove="text-emerald-400", add="text-yellow-400")

    # ── User message bubble ──
    with container:
        ui.html(f'<div class="msg-user" style="margin-bottom:8px">{user_input}</div>')

    # ── Response card ──
    with container:
        with ui.element("div").classes("section-card").style("border-left-color: #6366f1"):
            mode_badge_html = ui.html('<span class="badge-single">Single</span>')
            route_meta = ui.html(f'<span style="font-size:11px;color:var(--text-muted)">...</span>')
            output_label = ui.html('<div style="color:var(--text-primary);font-size:13px;line-height:1.5;padding:8px 12px;white-space:pre-line"></div>')
            track_section = ui.column().classes("w-full")
            result_section = ui.column().classes("w-full")

    full_output = ""
    async for event in orchestrator.process_user_input_stream(user_input):
        etype = event.get("type")

        if etype == "route":
            mode = event["mode"]
            badge_cls = "badge-single" if mode == "single" else "badge-multi"
            badge_text = "Single" if mode == "single" else "Multi"
            mode_badge_html.content = f'<span class="{badge_cls}">{badge_text}</span>'
            route_meta.content = f'<span style="font-size:11px;color:var(--text-muted)">Route: {mode}</span>'

        elif etype == "stream":
            chunk = event.get("text", "")
            if chunk:
                full_output += chunk
                output_label.content = (
                    f'<div style="color:var(--text-primary);font-size:13px;line-height:1.5;padding:8px 12px;white-space:pre-line">{full_output}</div>'
                )

        elif etype == "usage":
            meter = event.get("meter", {})
            _update_token_display(p_l, c_l, t_l, cost_l, meter)

        elif etype == "plan":
            tasks = event.get("tasks", [])
            with track_section:
                for t in tasks:
                    ui.html(
                        f'<div style="font-size:11px;color:#c084fc;padding:2px 8px">'
                        f'<b>Track {t["id"]}</b>: {t["task"]}</div>'
                    )

        elif etype == "sub_results":
            results = event.get("results", [])
            with result_section:
                ui.html('<div style="font-size:11px;color:#818cf8;font-weight:600;margin-top:4px">Sub-Agent Results:</div>')
                for r in results:
                    status = r.get("status", "unknown")
                    icon = "+" if status == "ok" else "x"
                    color = "#34d399" if status == "ok" else "#f43f5e"
                    ui.html(
                        f'<div style="font-size:12px;color:var(--text-muted);padding:2px 0">'
                        f'<span style="color:{color};font-weight:bold">[{icon}]</span> '
                        f'{r.get("raw_result","no result")[:120]}</div>'
                    )

        elif etype == "schema_inject":
            tool = event.get("tool", "")
            with track_section:
                ui.html(
                    f'<div style="font-size:11px;color:#38bdf8;padding:2px 8px">'
                    f'Schema injected: <b>{tool}</b></div>'
                )

        elif etype == "skill_inject":
            skill = event.get("skill", "")
            with track_section:
                ui.html(
                    f'<div style="font-size:11px;color:#c084fc;padding:2px 8px">'
                    f'Skill injected: <b>{skill}</b></div>'
                )

        elif etype == "tool_call":
            tool = event.get("tool", "")
            with track_section:
                ui.html(
                    f'<div style="font-size:11px;color:#34d399;padding:2px 8px">'
                    f'Tool called: <b>{tool}</b></div>'
                )

        elif etype == "done":
            d = event.get("decision", DecisionRecord())
            route_meta.content = (
                f'<span style="font-size:11px;color:var(--text-muted)">'
                f'{d.mode} | {d.task_count} tasks | {d.duration_ms:.0f}ms</span>'
            )

        elif etype == "compress":
            stats = event.get("stats", {})
            ui.notify(
                f"Compression triggered! {stats.get('saved_tokens', 0)} tokens saved "
                f"(ratio: {stats.get('ratio', 0)})",
                type="info",
            )

    input_box.set_value("")
    status_dot.classes(remove="text-yellow-400", add="text-emerald-400")
    status_label.set_text("Ready")
    status_label.classes(remove="text-yellow-400", add="text-emerald-400")


async def handle_simulate_parallel(container, status_label, status_dot) -> None:
    status_dot.classes(remove="text-emerald-400", add="text-yellow-400")
    status_label.set_text("Simulating...")
    status_label.classes(remove="text-emerald-400", add="text-yellow-400")

    result = await orchestrator.process_user_input("parallel: audit code and translate docs")

    with container:
        with ui.element("div").classes("section-card").style("border-left-color: #8b5cf6"):
            ui.html('<span class="badge-multi">Multi</span>')
            if result.get("tasks"):
                for t in result["tasks"]:
                    ui.html(
                        f'<div style="font-size:11px;color:#c084fc;padding:2px 8px">'
                        f'<b>Track {t["id"]}</b>: {t["task"]}</div>'
                    )
            if result.get("results"):
                ui.html('<div style="font-size:11px;color:#818cf8;font-weight:600;margin-top:6px">Sub-Agent Results:</div>')
                for r in result["results"]:
                    icon = "+" if r.get("status") == "ok" else "x"
                    color = "#34d399" if r.get("status") == "ok" else "#f43f5e"
                    ui.html(
                        f'<div style="font-size:12px;color:var(--text-muted)">'
                        f'<span style="color:{color};font-weight:bold">[{icon}]</span> '
                        f'{r.get("raw_result","")}</div>'
                    )

    status_dot.classes(remove="text-yellow-400", add="text-emerald-400")
    status_label.set_text("Ready")
    status_label.classes(remove="text-yellow-400", add="text-emerald-400")


async def handle_simulate_error_healing(container, status_label, status_dot) -> None:
    status_dot.classes(remove="text-emerald-400", add="text-yellow-400")
    status_label.set_text("Simulating...")
    status_label.classes(remove="text-emerald-400", add="text-yellow-400")

    with container:
        with ui.element("div").classes("section-card").style("border-left-color: #f97316"):
            ui.html('<span class="badge-error">Self-Heal Demo</span>')

            # Step 1: Tool error on nonexistent file
            error_result = await orchestrator._execute_tool("read_file", path="/nonexistent/test.py")
            ui.html(
                f'<div style="font-size:12px;margin-top:8px"><b>Step 1</b>: read_file on nonexistent file</div>'
                f'<div style="font-size:11px;color:#f43f5e;padding-left:12px">{error_result["status"]} - {error_result.get("message","")[:60]}</div>'
            )

            # Step 2: Circuit-break on repeated failures
            circuit_result = await orchestrator._execute_tool("read_file", path="/nonexistent/test.py")
            cb_color = "#f43f5e" if circuit_result["status"] == "circuit_break" else "var(--text-muted)"
            ui.html(
                f'<div style="font-size:12px;margin-top:6px"><b>Step 2</b>: Retry limit -> circuit-break</div>'
                f'<div style="font-size:11px;color:{cb_color};font-weight:bold;padding-left:12px">{circuit_result["status"]}</div>'
            )

    status_dot.classes(remove="text-yellow-400", add="text-emerald-400")
    status_label.set_text("Ready")
    status_label.classes(remove="text-yellow-400", add="text-emerald-400")


async def handle_clear(container) -> None:
    container.clear()
    orchestrator.clear_conversation()
    ui.notify("History cleared", type="info")


async def handle_simulate_hitl(container, status_label, status_dot) -> None:
    """HITL Demo: attempt dangerous shell command -> trigger modal -> show result."""
    status_dot.classes(remove="text-emerald-400", add="text-yellow-400")
    status_label.set_text("HITL Demo...")
    status_label.classes(remove="text-emerald-400", add="text-yellow-400")

    with container:
        with ui.element("div").classes("section-card").style("border-left-color: #f43f5e"):
            ui.html('<span class="badge-error">HITL Demo</span>')
            ui.html(
                '<div style="font-size:12px;margin-top:8px">'
                '<b>Step 1</b>: Attempting execute_bash with dangerous command...</div>'
                '<div style="font-size:11px;color:#f97316;padding-left:12px">'
                'Command: <code>rm -rf /tmp/old_cache</code> - triggers HITL guard check</div>'
            )

            guard_result = orchestrator._check_hitl_guard("execute_bash", {"command": "rm -rf /tmp/old_cache"})
            if guard_result and guard_result.requires_hitl:
                approved = await hitl_confirm(guard_result.reason, guard_result.reason)
                if not approved:
                    ui.html(
                        '<div style="font-size:12px;margin-top:6px"><b>Step 2</b>: Human REJECTED the command</div>'
                        '<div style="font-size:11px;color:#f43f5e;padding-left:12px">'
                        'Orchestrator received rejection -> graceful degradation</div>'
                    )
                else:
                    ui.html(
                        '<div style="font-size:12px;margin-top:6px"><b>Step 2</b>: Human APPROVED the command</div>'
                        '<div style="font-size:11px;color:#34d399;padding-left:12px">'
                        'Command execution proceeds</div>'
                    )

    status_dot.classes(remove="text-yellow-400", add="text-emerald-400")
    status_label.set_text("Ready")
    status_label.classes(remove="text-yellow-400", add="text-emerald-400")


async def refresh_profile(display) -> None:
    await memory_grid.load_profile()
    text = memory_grid.build_profile_injection()
    display.content = f'<div style="color:var(--text-primary);font-size:12px;white-space:pre-line;line-height:1.5">{text}</div>'


async def refresh_memory(display) -> None:
    text = await memory_grid.get_warm_memories_text()
    display.content = f'<div style="color:var(--text-primary);font-size:12px;white-space:pre-line;line-height:1.5">{text}</div>'


async def simulate_compress(display) -> None:
    """Simulate compression engine with sample conversation history."""
    # Build sample messages to simulate a long conversation
    sample_messages = [
        {"role": "user", "content": "帮我写一个Python爬虫脚本"},
        {"role": "assistant", "content": "好的，这是一个Python爬虫脚本示例：...(200 token output)"},
        {"role": "user", "content": "现在帮我审计这个代码的安全性"},
        {"role": "assistant", "content": "代码审计结果：...(150 token output)"},
        {"role": "user", "content": "接下来帮我翻译一份文档"},
        {"role": "assistant", "content": "翻译结果：...(100 token output)"},
        {"role": "user", "content": "请帮我优化这个函数的性能"},
        {"role": "assistant", "content": "性能优化建议：...(180 token output)"},
    ]
    result = await memory_grid.compress_task_boundary(
        messages=sample_messages,
        token_budget=80000,
        max_tokens=100000,
    )
    stats = result.get("stats", {})
    display.content = (
        f'<div style="color:var(--text-primary);font-size:12px;white-space:pre-line;line-height:1.5">'
        f'<b>Action:</b> {result["action"]}\n<b>Reason:</b> {result["reason"]}\n'
        f'<b>Original tokens:</b> {stats.get("original_tokens", "?")}\n'
        f'<b>Compressed tokens:</b> {stats.get("compressed_tokens", "?")}\n'
        f'<b>Saved:</b> {stats.get("saved_tokens", 0)} tokens\n'
        f'<b>Ratio:</b> {stats.get("ratio", "?")}\n'
        f'<b>Inactive messages:</b> {stats.get("inactive_messages", "?")}\n'
        f'<b>Active messages:</b> {stats.get("active_messages", "?")}</div>'
    )


async def manual_reflect(display) -> None:
    """Manual session-end reflection trigger."""
    if not orchestrator._messages:
        display.content = (
            '<div style="color:var(--text-muted);font-size:12px">'
            'No conversation history to reflect on. Send some messages first.</div>'
        )
        return

    result = await orchestrator.reflect_session()
    profile = result.get("extracted_profile", {})
    summary = result.get("reflection_summary", "")

    profile_lines = "\n".join(f"- {k}: {v}" for k, v in profile.items()) if profile else "(none extracted)"
    display.content = (
        f'<div style="color:var(--text-primary);font-size:12px;white-space:pre-line;line-height:1.5">'
        f'<b>Extracted Profile:</b>\n{profile_lines}\n\n'
        f'<b>Session Summary:</b>\n{summary}</div>'
    )
    ui.notify("Session reflection completed! Profile saved to SQLite + ChromaDB.", type="positive")