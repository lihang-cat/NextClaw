"""
NextClaw Desktop - Security hard interceptor
HITL (Human-in-the-Loop) async suspend via asyncio.Event + modal dialog integration
Danger/caution blacklist regex + graceful degradation on rejection
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from nicegui import ui


class RiskLevel(Enum):
    SAFE = "safe"
    CAUTION = "caution"
    DANGER = "danger"


# ── Danger patterns: hard-block, must always go through HITL ──
DANGER_PATTERNS = [
    re.compile(r"rm\s+-rf\s+/"),
    re.compile(r"rm\s+-rf\s+"),
    re.compile(r"del\s+/[sf]\s+"),
    re.compile(r"rmdir\s+/s\s+/q"),
    re.compile(r"format\s+"),
    re.compile(r"shutdown|reboot"),
    re.compile(r"chmod\s+777"),
    re.compile(r":\(\)\{\s*:\|:\&\s*\}\s*;:\s*"),  # fork bomb
    re.compile(r"curl.*\|\s*(ba)?sh|wget.*\|\s*(ba)?sh"),
    re.compile(r"pip\s+install.*--user\s+--force"),
    re.compile(r"git\s+push\s+--force"),
    re.compile(r"git\s+reset\s+--hard"),
    re.compile(r"dd\s+if=.*of=/dev/"),
    re.compile(r"mkfs"),
    re.compile(r":\s*>\s*/dev/sda"),
    # Python destructive bypasses
    re.compile(r"os\.remove\b"),
    re.compile(r"os\.unlink\b"),
    re.compile(r"os\.rmdir\b"),
    re.compile(r"shutil\.rmtree\b"),
    re.compile(r"Path\(\s*[^)]*\)\.unlink\b"),
    re.compile(r"Path\(\s*[^)]*\)\.rmdir\b"),
]

# ── Caution patterns: soft-confirm, optional HITL ──
CAUTION_PATTERNS = [
    re.compile(r"rm\s+"),
    re.compile(r"del\s+"),
    re.compile(r"rmdir\s+"),
    re.compile(r"mv\s+.*\s+/tmp"),
    re.compile(r"sudo\s+"),
    re.compile(r"pip\s+uninstall"),
    re.compile(r"docker\s+rm"),
    re.compile(r"docker\s+stop"),
    re.compile(r"kill\s+"),
    re.compile(r"taskkill\s+"),
    # Python destructive operations
    re.compile(r"os\.remove\b"),
    re.compile(r"os\.unlink\b"),
    re.compile(r"os\.rmdir\b"),
    re.compile(r"shutil\.rmtree\b"),
    re.compile(r"Path\(\s*[^)]*\)\.unlink\b"),
    re.compile(r"Path\(\s*[^)]*\)\.rmdir\b"),
]


@dataclass
class GuardResult:
    risk_level: RiskLevel
    reason: str
    blocked: bool = False
    requires_hitl: bool = False


def audit_command(command: str) -> GuardResult:
    """Audit shell command risk level."""
    for pattern in DANGER_PATTERNS:
        if pattern.search(command):
            return GuardResult(
                risk_level=RiskLevel.DANGER,
                reason=f"Dangerous command matched: {pattern.pattern}",
                blocked=True,
                requires_hitl=True,
            )

    for pattern in CAUTION_PATTERNS:
        if pattern.search(command):
            return GuardResult(
                risk_level=RiskLevel.CAUTION,
                reason=f"Caution command matched: {pattern.pattern}",
                blocked=False,
                requires_hitl=True,
            )

    return GuardResult(
        risk_level=RiskLevel.SAFE,
        reason="Command assessed as safe",
        blocked=False,
        requires_hitl=False,
    )


def should_confirm(command: str) -> bool:
    """Check if command requires HITL confirmation."""
    result = audit_command(command)
    return result.requires_hitl


# ── Generic HITL confirmation for non-shell dangerous actions ──

CAUTION_TOOLS = {"write_file", "patch_file", "send_email", "http_request"}


def should_confirm_tool_action(tool_name: str, params: dict[str, Any]) -> GuardResult:
    """Check if a tool action requires HITL confirmation beyond shell commands."""
    if tool_name == "write_file":
        # Confirm if overwriting an existing file
        from pathlib import Path
        target_path = params.get("path", "")
        if target_path and Path(target_path).exists():
            return GuardResult(
                risk_level=RiskLevel.CAUTION,
                reason=f"File already exists at {target_path} — will be overwritten",
                blocked=False,
                requires_hitl=True,
            )

    elif tool_name == "patch_file":
        # Confirm if modifying an existing file (lower risk than full overwrite)
        from pathlib import Path
        target_path = params.get("path", "")
        if target_path and Path(target_path).exists():
            return GuardResult(
                risk_level=RiskLevel.CAUTION,
                reason=f"Patching existing file {target_path}",
                blocked=False,
                requires_hitl=False,  # patch is surgical, no HITL needed
            )

    elif tool_name == "send_email":
        # Always confirm email sending
        to = params.get("to", "?")
        subject = params.get("subject", "?")
        return GuardResult(
            risk_level=RiskLevel.CAUTION,
            reason=f"Sending email to {to}: {subject}",
            blocked=False,
            requires_hitl=True,
        )

    elif tool_name == "http_request":
        # Confirm destructive HTTP methods
        method = (params.get("method", "")).upper()
        if method in ("DELETE", "PUT", "PATCH"):
            url = params.get("url", "?")
            return GuardResult(
                risk_level=RiskLevel.CAUTION,
                reason=f"Potentially destructive HTTP {method} request to {url}",
                blocked=False,
                requires_hitl=True,
            )

    return GuardResult(
        risk_level=RiskLevel.SAFE,
        reason="Action assessed as safe",
        blocked=False,
        requires_hitl=False,
    )


# ── Global HITL event registry ──
# Each pending HITL check creates an asyncio.Event + stores result here
_hitl_events: dict[str, asyncio.Event] = {}
_hitl_results: dict[str, bool] = {}


def create_hitl_checkpoint(checkpoint_id: str) -> asyncio.Event:
    """Create an HITL checkpoint — an asyncio.Event that blocks the calling coroutine
    until the human makes a decision via UI modal dialog."""
    event = asyncio.Event()
    _hitl_events[checkpoint_id] = event
    _hitl_results[checkpoint_id] = False  # default: rejected
    return event


def resolve_hitl_checkpoint(checkpoint_id: str, approved: bool) -> None:
    """Resolve an HITL checkpoint — set result and unblock the waiting coroutine."""
    _hitl_results[checkpoint_id] = approved
    event = _hitl_events.pop(checkpoint_id, None)
    if event:
        event.set()


async def hitl_confirm(command: str, risk_reason: str) -> bool:
    """
    HITL confirmation flow:
    1. Create checkpoint with asyncio.Event
    2. Show NiceGUI modal dialog to human
    3. Block the calling coroutine until human clicks Approve/Reject
    4. Return True (approved) or False (rejected)

    This is called from within a sandbox's call_tool() when guard detects danger.
    The sandbox coroutine is suspended here until the human decides.
    """
    checkpoint_id = f"hitl_{id(command)}_{asyncio.get_running_loop().time()}"

    event = create_hitl_checkpoint(checkpoint_id)

    # ── Show modal dialog ──
    _show_hitl_dialog(checkpoint_id, command, risk_reason)

    # ── Suspend coroutine until human decides ──
    await event.wait()

    # ── Clean up and return result ──
    approved = _hitl_results.pop(checkpoint_id, False)
    return approved


def _show_hitl_dialog(checkpoint_id: str, command: str, risk_reason: str) -> None:
    """Show a blocking NiceGUI modal dialog for HITL confirmation."""
    with ui.dialog().props("persistent seamless").classes("bg-slate-900") as dialog:
        with ui.card().classes("w-full max-w-lg p-6").style(
            "background: #1a1a2e; border: 2px solid #f43f5e; border-radius: 16px;"
        ):
            with ui.row().classes("items-center gap-2 mb-3"):
                ui.icon("warning", size="lg").classes("text-rose-400")
                ui.label("Human-in-the-Loop Confirmation").classes(
                    "text-lg font-bold text-white"
                )

            ui.html(
                f'<div style="font-size:12px;color:#f43f5e;margin-bottom:8px;font-weight:600">'
                f'REASON: {risk_reason}</div>'
            )

            ui.html(
                f'<div style="background:#0f0f1a;border:1px solid rgba(99,102,241,0.25);'
                f'border-radius:8px;padding:12px;font-size:13px;color:#e2e8f0;'
                f'white-space:pre-wrap;word-break:break-all;margin-bottom:16px">'
                f'{command}</div>'
            )

            ui.html(
                '<div style="font-size:11px;color:#94a3b8;margin-bottom:16px">'
                'Approve: execute this command in sandbox. Reject: sandbox receives '
                'error context and gracefully degrades.</div>'
            )

            with ui.row().classes("w-full justify-end gap-3"):
                ui.button("Reject", on_click=lambda: _on_hitl_reject(
                    checkpoint_id, dialog
                )).classes("btn-glow bg-rose-600 text-white").props("rounded")

                ui.button("Approve", on_click=lambda: _on_hitl_approve(
                    checkpoint_id, dialog
                )).classes("btn-glow bg-emerald-600 text-white").props("rounded")

    dialog.open()


def _on_hitl_approve(checkpoint_id: str, dialog) -> None:
    """Human approved the dangerous command."""
    resolve_hitl_checkpoint(checkpoint_id, approved=True)
    dialog.close()
    ui.notify("Command approved by human", type="positive")


def _on_hitl_reject(checkpoint_id: str, dialog) -> None:
    """Human rejected the dangerous command."""
    resolve_hitl_checkpoint(checkpoint_id, approved=False)
    dialog.close()
    ui.notify("Command rejected - sandbox will degrade gracefully", type="warning")