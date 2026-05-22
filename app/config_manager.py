"""
NextClaw Desktop - TOML config read/write, reactive hot-reload watcher, API key desensitization
"""
from __future__ import annotations

import asyncio
import copy
import re
from pathlib import Path
from typing import Any, Callable, Coroutine

import tomli
import tomli_w

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.toml"

# ── In-memory config cache ──
_cached_config: dict[str, Any] = {}
_cache_valid = False


def load_config() -> dict[str, Any]:
    """Load TOML config (cached after first read until invalidated)."""
    global _cached_config, _cache_valid
    if _cache_valid:
        return copy.deepcopy(_cached_config)
    if not CONFIG_PATH.exists():
        return {}
    with open(CONFIG_PATH, "rb") as f:
        _cached_config = tomli.load(f)
        _cache_valid = True
    return copy.deepcopy(_cached_config)


def save_config(config: dict[str, Any]) -> None:
    """Save TOML config and invalidate cache so next load picks up changes."""
    global _cache_valid
    with open(CONFIG_PATH, "wb") as f:
        tomli_w.dump(config, f)
    _cache_valid = False


def reload_config() -> dict[str, Any]:
    """Force reload config from disk (hot-reload trigger)."""
    global _cache_valid
    _cache_valid = False
    return load_config()


def get_config() -> dict[str, Any]:
    """Reactive getter — returns cached config, auto-reloads if invalidated."""
    return load_config()


def get_model_config() -> dict[str, Any]:
    """Get models section."""
    return load_config().get("models", {})


def get_api_keys() -> dict[str, str]:
    """Get raw API keys section."""
    return load_config().get("api_keys", {})


def desensitize_key(key: str) -> str:
    """Mask API key: show first 4 chars + *** + last 4 chars (or full mask if short)."""
    if len(key) <= 12:
        return "***masked***"
    return key[:4] + "***" + key[-4:]


def desensitize_config(config: dict[str, Any]) -> dict[str, Any]:
    """Return a deep copy of config with all api_keys values desensitized."""
    safe = copy.deepcopy(config)
    api_keys = safe.get("api_keys", {})
    for k, v in api_keys.items():
        if isinstance(v, str) and v:
            api_keys[k] = desensitize_key(v)
    # Also mask any key-like fields in model configs
    models = safe.get("models", {})
    for k, v in models.items():
        if isinstance(v, str) and re.search(r"(key|secret|token|password)", k, re.IGNORECASE):
            models[k] = desensitize_key(v)
    return safe


def update_model_field(field: str, value: str) -> None:
    """Update a single model config field and hot-save."""
    config = load_config()
    config.setdefault("models", {})[field] = value
    save_config(config)


def update_api_key(provider: str, key: str) -> None:
    """Update a single API key and hot-save."""
    config = load_config()
    config.setdefault("api_keys", {})[provider] = key
    save_config(config)


class ConfigWatcher:
    """
    Async file-watcher — polls config.toml mtime and fires callbacks on change.
    Callbacks can be sync or async. Used for hot-reload without process restart.
    """

    def __init__(self, poll_interval: float = 5.0):
        self.poll_interval = poll_interval
        self._last_mtime: float = 0.0
        self._running = False
        self._callbacks: list[Callable | Coroutine] = []

    def on_change(self, callback: Callable | Coroutine) -> None:
        """Register a config-change callback."""
        self._callbacks.append(callback)

    async def start(self) -> None:
        """Start async polling loop."""
        self._running = True
        if CONFIG_PATH.exists():
            self._last_mtime = CONFIG_PATH.stat().st_mtime

        while self._running:
            await asyncio.sleep(self.poll_interval)
            if not CONFIG_PATH.exists():
                continue
            try:
                current_mtime = CONFIG_PATH.stat().st_mtime
            except OSError:
                continue
            if current_mtime != self._last_mtime:
                self._last_mtime = current_mtime
                new_config = reload_config()
                for cb in self._callbacks:
                    if asyncio.iscoroutinefunction(cb):
                        await cb(new_config)
                    else:
                        cb(new_config)

    async def stop(self) -> None:
        """Stop polling."""
        self._running = False