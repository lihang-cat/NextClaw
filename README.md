# NextClaw Desktop

Multi-agent collaboration system with adaptive routing, lazy-loaded tools, skill-as-prompt injection, and human-in-the-loop security guard.

---

## Architecture Overview

```
  User Input
      │
  ┌───▼───┐
  │ Classify│  ← sandbox model, outputs "single" or "multi"
  └────┬───┘
      │
 ┌────┴────────────────────┐
 │                          │
 ┌▼──────┐            ┌──▼──────┐
 │ Single│            │  Multi  │
 │ Mode  │            │  Mode   │
 └───────┘            └────┬────┘
  │                        │
  │ Unified               │ Master decomposes
  │ Tool Loop             │ <plan><task id="1">...</task></plan>
  │                       │
  │ ┌─ _run_agent_loop ─┐ │ ┌─ dispatch_sub_agent ───────────┐
  │ │ Two-phase protocol │ │ │ Fresh conversation per task    │
  │ │ Skill injection    │ │ │ Autonomous tool loop           │
  │ │ HITL guard         │ │ │ Raw result (no distillation)   │
  │ └────────────────────┘ │ └────────────────────────────────┘
  │                        │
  │                        │ Raw results → feed back to master
  │                        │ Master decides: <plan> (continue) or no <plan> (done)
  │                        │ No round limit — fully autonomous
  └────────────────────────┘
```

---

## Key Features

### Two-Phase Tool Protocol

The LLM never guesses tool parameters blindly. Instead:

1. **Declare intent**: `<use_tool name="read_file">` — no parameters
2. **Schema injected**: system injects the tool's full input schema into context
3. **Fill parameters**: `<use_tool name="read_file">{"path": "/src/main.py"}</use_tool>`

For tools already called (schema already in context), the LLM may skip Phase 1 and go directly to Phase 2.

### Skill = Prompt Text

Skills are not separate agent loops. When the LLM outputs `<use_skill name="code_auditor">`, the system:

1. Lazy-loads `skills/code_auditor.md`
2. Injects the prompt as a system message into the same conversation
3. The LLM continues operating with that specialized guidance

### Lazy Loading

Startup registers only `name + description` metadata. Tool instances and schemas are created on first call. Skill `.md` prompts are loaded on first `<use_skill>` invocation. No upfront memory cost for 14 tools and 2 skills.

### HITL Security Guard

Dangerous operations require human confirmation via a modal dialog before execution:

| Trigger | Behavior |
|---------|----------|
| `rm -rf /`, fork bombs, `curl \| sh` | DANGER — hard block |
| `rm`, `sudo`, `kill`, `os.remove`, `shutil.rmtree` | CAUTION — soft confirm |
| `write_file` overwriting existing file | Confirm overwrite |
| `send_email` | Always confirm |
| `http_request` DELETE/PUT/PATCH | Confirm destructive method |

On rejection, the LLM is told: "You **MUST NOT** attempt alternative ways to achieve the same result." Python bypass patterns (`os.remove`, `shutil.rmtree`, `Path.unlink`) are also caught.

### Memory System

- **Warm memory**: recent facts in SQLite, injected into every conversation
- **Cold memory**: aged-out warm facts, archived
- **ChromaDB RAG**: persistent vector store, similarity search for relevant context
- **50% compression**: when token count exceeds threshold, inactive history is compressed via LLM
- **Session reflection**: on disconnect, deep analysis extracts user profile, preferences, tech stack

---

## 14 Tools

| Category | Tool | Description |
|----------|------|-------------|
| **File** | `list_directory` | List files/subdirs (supports recursive, glob pattern) |
| | `read_file` | Read file content |
| | `write_file` | Write content to file (auto-creates parent dirs) |
| | `patch_file` | Search-and-replace a few lines in a file |
| **Web** | `web_search` | DuckDuckGo search (titles, URLs, snippets) |
| | `fetch_webpage` | Fetch URL → convert HTML to Markdown |
| | `browse_screenshot` | Headless browser screenshot (base64 PNG) |
| | `http_request` | Generic HTTP GET/POST/PUT/DELETE/PATCH |
| **System** | `execute_bash` | Execute shell command (stdout/stderr) |
| | `get_system_status` | System time, disk space, OS type |
| | `get_current_time` | Precise time with timezone |
| **Office** | `send_email` | Send email via SMTP |
| | `manage_calendar` | Add/delete/query calendar events (JSON) |
| | `add_todo_item` | Add todo with priority and due date (JSON) |

---

## 2 Skills

| Skill | Description |
|-------|-------------|
| `code_auditor` | Structured security & quality audit — severity-ranked findings |
| `translator` | High-fidelity cross-language translation — no paraphrasing, no commentary |

---

## Project Structure

```
nextclaw/
├── app/
│   ├── orchestrator.py      # Unified tool loop, routing, multi-mode decision loop
│   ├── ui.py                # NiceGUI dashboard (Chat / Provider / Memory tabs)
│   ├── guard.py             # HITL security guard (danger/caution patterns, modal dialog)
│   ├── memory.py            # MemoryGrid (compression, reflection, RAG injection)
│   ├── database.py          # SQLite + ChromaDB (profile, facts, vectors)
│   ├── config_manager.py    # TOML config with hot-reload & desensitize
│   └── __init__.py
├── tools/
│   ├── file_ops.py          # list_directory, read_file, write_file, patch_file
│   ├── web_ops.py           # web_search, fetch_webpage, browse_screenshot, http_request
│   ├── system_ops.py        # execute_bash, get_system_status, get_current_time
│   ├── office_ops.py        # send_email, manage_calendar, add_todo_item
│   ├── base.py              # MCPToolBase (safe_execute, schema, retry)
│   └── __init__.py          # Lazy registry (metadata only, instantiate on demand)
├── skills/
│   ├── code_auditor.py/.md  # Code audit skill
│   ├── translator.py/.md    # Translation skill
│   ├── base.py              # SkillBase (name + description metadata carrier)
│   └── __init__.py          # Lazy registry + get_skill_prompt()
├── prompts/
│   ├── master_single.md     # Single-agent system prompt
│   ├── master_multi.md      # Multi-agent master system prompt
│   ├── sub_agent.md         # Sub-agent system prompt
│   ├── task_classify.md     # Task routing classifier
│   ├── compress_engine.md   # Conversation compression prompt
│   ├── reflect_session.md   # Session-end reflection prompt
├── data/
│   ├── nextclaw.db          # SQLite (profile, facts, memory_store)
│   ├── chroma_db/           # ChromaDB persistent vectors
│   ├── calendar.json        # Calendar events
│   └ todo.json              # Todo items
├── config.toml              # Model, orchestrator, memory, email settings
├── requirements.txt         # 16 dependencies
├── run.py                   # Entry point (NiceGUI native=True, port 8088)
├── install.sh               # Linux/macOS sandbox installer
├── install.ps1              # Windows sandbox installer (pythonw, hidden console)
```

---

## Quick Start

### Linux & macOS

```bash
chmod +x install.sh
./install.sh
# Edit config.toml — set your model ID, API base, API key
./launch.sh
```

### Windows

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1
# Edit config.toml — set your model ID, API base, API key
# Double-click launch.cmd (no console window)
```

> Error log on Windows: `data/nextclaw.log`

### Uninstall

Delete `.venv/` — nothing else on your system is touched.

---

## Configuration

Edit `config.toml` to connect your LLM provider:

```toml
[models]
default = "deepseek/deepseek-chat"
default_api_base = "https://dashscope.aliyuncs.com/compatible-mode/v1"
default_api_key = "sk-xxxxxxxx"

sandbox_model = "deepseek/deepseek-chat"
sandbox_api_base = "https://dashscope.aliyuncs.com/compatible-mode/v1"
sandbox_api_key = "sk-xxxxxxxx"
```

LiteLLM routes to any provider:

| Provider | Model ID | Notes |
|----------|----------|-------|
| DeepSeek | `deepseek/deepseek-chat` | Aliyun DashScope: add `api_base` |
| OpenAI | `gpt-4o` | |
| Claude | `claude-sonnet-4-6` | |
| Ollama | `ollama/llama3` | Local, no API key needed |
| LMStudio | `openai/model-name` | Add `api_base` to local URL |

Hot-reload from the UI: **Provider** tab → **Apply & Hot-Reload**.

---

## Multi-Agent Mode

When the classifier routes to "multi":

1. Master decomposes the task into independent sub-tasks via `<plan>` topology
2. Each sub-task dispatched to an autonomous sub-agent (fresh conversation, own tool loop)
3. Sub-agents return raw results (no distillation)
4. Master receives results → decides:
   - Output `<plan>` → more sub-tasks needed → loop continues
   - No `<plan>` → task done → final answer
5. No round limit, no forced termination — master is fully autonomous

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| UI | NiceGUI 2.0 + PyWebView (native desktop window) |
| LLM Routing | LiteLLM (DeepSeek, OpenAI, Claude, Ollama, vLLM, LMStudio) |
| Memory | SQLite (profile, facts, warm/cold) + ChromaDB (vector RAG) |
| Security | HITL guard (asyncio.Event + NiceGUI modal, regex patterns) |
| Office | JSON file storage (calendar, todo) + aiosmtplib (email) |
| Web | DuckDuckGo search, httpx + markdownify, Playwright (screenshots) |

---

## License

MIT