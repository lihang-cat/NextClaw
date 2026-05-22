"""
NextClaw Desktop - Atomic tools: office & life operations (email, calendar, todo)
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any

from .base import MCPToolBase

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _load_json(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, ValueError):
        return []


def _save_json(path: Path, data: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


class SendEmailTool(MCPToolBase):
    name = "send_email"
    description = "Send an email to a recipient via configured SMTP server"

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "Recipient email address"},
                "subject": {"type": "string", "description": "Email subject line"},
                "body": {"type": "string", "description": "Email body text"},
            },
            "required": ["to", "subject", "body"],
        }

    async def execute(self, to: str, subject: str, body: str, **_kw: Any) -> str:
        from app.config_manager import load_config

        config = load_config()
        email_cfg = config.get("email", {})

        smtp_host = email_cfg.get("smtp_host", "")
        smtp_port = email_cfg.get("smtp_port", 465)
        smtp_user = email_cfg.get("smtp_user", "")
        smtp_pass = email_cfg.get("smtp_pass", "")
        from_addr = email_cfg.get("from_address", smtp_user)

        if not smtp_host or not smtp_user:
            return "Email not configured. Add [email] section to config.toml with smtp_host, smtp_user, smtp_pass, from_address."

        msg = MIMEText(body, "plain", "utf-8")
        msg["Subject"] = subject
        msg["From"] = from_addr
        msg["To"] = to

        try:
            import aiosmtplib
            await aiosmtplib.smtp.send(
                msg,
                hostname=smtp_host,
                port=smtp_port,
                username=smtp_user,
                password=smtp_pass,
                use_tls=True,
            )
            return f"Email sent to {to}: {subject}"
        except ImportError:
            # Fallback: synchronous smtplib in thread
            import smtplib
            import asyncio

            def _send_sync():
                with smtplib.SMTP_SSL(smtp_host, smtp_port) as server:
                    server.login(smtp_user, smtp_pass)
                    server.sendmail(from_addr, [to], msg.as_string())

            loop = asyncio.get_event_loop()
            await loop.run_in_executor(None, _send_sync)
            return f"Email sent to {to}: {subject}"
        except Exception as exc:
            return f"Failed to send email: {exc}"


class ManageCalendarTool(MCPToolBase):
    name = "manage_calendar"
    description = "Add, delete, or query calendar events stored locally"

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["add", "delete", "query"],
                    "description": "Operation: add a new event, delete by title, or query events",
                },
                "title": {"type": "string", "description": "Event title (used for add and delete)"},
                "start_time": {"type": "string", "description": "Event start time (ISO format, e.g. 2025-06-01T09:00)"},
                "end_time": {"type": "string", "description": "Event end time (ISO format, e.g. 2025-06-01T10:00)"},
            },
            "required": ["action"],
        }

    async def execute(
        self, action: str, title: str = "",
        start_time: str = "", end_time: str = "", **_kw: Any,
    ) -> str:
        cal_path = DATA_DIR / "calendar.json"
        events = _load_json(cal_path)

        if action == "add":
            if not title:
                raise ValueError("title is required for add action")
            event = {
                "id": uuid.uuid4().hex[:8],
                "title": title,
                "start_time": start_time,
                "end_time": end_time,
                "created_at": datetime.now().isoformat(),
            }
            events.append(event)
            _save_json(cal_path, events)
            return f"Calendar event added: {title} ({start_time} - {end_time}), id={event['id']}"

        elif action == "delete":
            if not title:
                raise ValueError("title is required for delete action")
            remaining = [e for e in events if e.get("title") != title]
            deleted_count = len(events) - len(remaining)
            _save_json(cal_path, remaining)
            return f"Deleted {deleted_count} event(s) matching title '{title}'"

        elif action == "query":
            # Optional: filter by start_time range
            if start_time:
                matching = [e for e in events if e.get("start_time", "") >= start_time]
            else:
                matching = events
            if not matching:
                return "No calendar events found."
            lines = []
            for e in matching:
                lines.append(f"  [{e.get('id','')}] {e.get('title','')} | {e.get('start_time','')} - {e.get('end_time','')}")
            return f"Calendar events ({len(matching)}):\n" + "\n".join(lines)

        else:
            raise ValueError(f"Unknown action: {action}. Use add, delete, or query.")


class AddTodoItemTool(MCPToolBase):
    name = "add_todo_item"
    description = "Add a task to the local todo list with optional due date and priority"

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Task title or description"},
                "due_date": {"type": "string", "description": "Due date (ISO format, e.g. 2025-06-01)"},
                "priority": {
                    "type": "string",
                    "enum": ["low", "medium", "high"],
                    "default": "medium",
                    "description": "Priority level",
                },
            },
            "required": ["title"],
        }

    async def execute(
        self, title: str, due_date: str = "",
        priority: str = "medium", **_kw: Any,
    ) -> str:
        todo_path = DATA_DIR / "todo.json"
        items = _load_json(todo_path)

        item = {
            "id": uuid.uuid4().hex[:8],
            "title": title,
            "due_date": due_date,
            "priority": priority,
            "status": "pending",
            "created_at": datetime.now().isoformat(),
        }
        items.append(item)
        _save_json(todo_path, items)

        return f"Todo item added: {title} (priority={priority}, due={due_date}), id={item['id']}"