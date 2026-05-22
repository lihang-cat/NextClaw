#!/usr/bin/env bash
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  NextClaw Desktop — Isolated Sandbox Installer (Linux & macOS)
#  Creates .venv, installs all deps, sets up data dirs & config,
#  generates a launch helper. No system Python is touched.
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$PROJECT_ROOT/.venv"
DATA_DIR="$PROJECT_ROOT/data"
LAUNCH_SCRIPT="$PROJECT_ROOT/launch.sh"

RED='\033[0;31m'
GREEN='\033[0;32m'
CYAN='\033[0;36m'
YELLOW='\033[1;33m'
NC='\033[0m'

info()  { echo -e "${CYAN}[INFO]${NC}  $1"; }
ok()    { echo -e "${GREEN}[OK]${NC}    $1"; }
warn()  { echo -e "${YELLOW}[WARN]${NC}  $1"; }
fail()  { echo -e "${RED}[FAIL]${NC}  $1"; exit 1; }

# ── 1. Check Python ──
info "Checking Python version..."

PYTHON_CMD=""
for candidate in python3 python; do
    if command -v "$candidate" &>/dev/null; then
        PY_VER=$("$candidate" -c "import sys; print(sys.version_info[:2])" 2>/dev/null || echo "0 0")
        MAJOR=$(echo "$PY_VER" | awk '{print $1}')
        MINOR=$(echo "$PY_VER" | awk '{print $2}')
        if [ "$MAJOR" -ge 3 ] && [ "$MINOR" -ge 10 ]; then
            PYTHON_CMD="$candidate"
            ok "Found Python $(echo "$PY_VER" | tr ' ' '.') via $candidate"
            break
        fi
    fi
done

if [ -z "$PYTHON_CMD" ]; then
    fail "Python 3.10+ not found. Install it first: https://www.python.org/downloads/"
fi

# ── 2. Create isolated venv ──
if [ -d "$VENV_DIR" ]; then
    warn ".venv already exists — skipping creation (delete .venv to reinstall)"
else
    info "Creating isolated sandbox at .venv..."
    "$PYTHON_CMD" -m venv "$VENV_DIR"
    ok "Virtual environment created"
fi

# Activate venv
source "$VENV_DIR/bin/activate"
PYTHON_IN_VENV="$(which python)"
ok "Using venv Python: $PYTHON_IN_VENV"

# ── 3. Upgrade pip ──
info "Upgrading pip..."
python -m pip install --upgrade pip --quiet
ok "pip upgraded"

# ── 4. Install dependencies ──
info "Installing dependencies from requirements.txt..."
if [ -f "$PROJECT_ROOT/requirements.txt" ]; then
    python -m pip install -r "$PROJECT_ROOT/requirements.txt" --quiet
    ok "All dependencies installed"
else
    fail "requirements.txt not found at $PROJECT_ROOT"
fi

# ── 5. Install Playwright browsers ──
info "Installing Playwright Chromium browser..."
python -m playwright install chromium --quiet 2>/dev/null || {
    warn "Playwright browser install failed (optional — browse_screenshot tool won't work)"
    warn "On Linux, you may need: playwright install-deps chromium"
}

# ── 6. Create data directories ──
info "Setting up data directories..."
mkdir -p "$DATA_DIR/chroma_db"

if [ ! -f "$DATA_DIR/calendar.json" ]; then
    echo '[]' > "$DATA_DIR/calendar.json"
fi
if [ ! -f "$DATA_DIR/todo.json" ]; then
    echo '[]' > "$DATA_DIR/todo.json"
fi
ok "data/ structure ready (calendar.json, todo.json, chroma_db)"

# ── 7. Create default config.toml ──
CONFIG_FILE="$PROJECT_ROOT/config.toml"
if [ ! -f "$CONFIG_FILE" ]; then
    info "Creating default config.toml..."
    cat > "$CONFIG_FILE" << 'TOML'
[app]
name = "NextClaw Desktop"
version = "0.2.0"
language = "zh-CN"

[models]
default = "deepseek/deepseek-chat"
default_api_base = ""
default_api_key = ""
sandbox_model = "deepseek/deepseek-chat"
sandbox_api_base = ""
sandbox_api_key = ""

[orchestrator]
max_retries = 3
compress_threshold = 0.5

[memory]
warm_limit = 20
cold_limit = 100

[email]
smtp_host = ""
smtp_port = 465
smtp_user = ""
smtp_pass = ""
from_address = ""
TOML
    ok "config.toml created — edit it to set your model & API key"
else
    ok "config.toml already exists — keeping your settings"
fi

# ── 8. Generate launch helper ──
info "Generating launch.sh..."
cat > "$LAUNCH_SCRIPT" << 'LAUNCH'
#!/usr/bin/env bash
# NextClaw Desktop launcher — activates sandbox venv, starts native window
PROJECT_ROOT="$(cd "$(dirname "$0")" && pwd)"
source "$PROJECT_ROOT/.venv/bin/activate"
export LITELLM_LOG=ERROR
python "$PROJECT_ROOT/run.py"
LAUNCH
chmod +x "$LAUNCH_SCRIPT"
ok "launch.sh created — run it to start NextClaw"

# ── Done ──
echo ""
echo -e "${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo -e "${GREEN}  NextClaw Desktop installed successfully!${NC}"
echo -e "${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo ""
echo -e "  ${CYAN}Next steps:${NC}"
echo -e "  1. Edit ${YELLOW}config.toml${NC} — set your model ID, API base, API key"
echo -e "  2. Launch:  ${YELLOW}./launch.sh${NC}"
echo ""
echo -e "  ${CYAN}Uninstall:${NC}  delete ${YELLOW}.venv/${NC} directory — nothing else is touched"
echo ""