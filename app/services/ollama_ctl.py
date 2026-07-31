"""Turning the local model on and off — status, start, stop.

Ollama taxes integrated GPUs hard enough to be noticeable, so the default
posture is off. It should only be running when you press On in the UI, or for
the few minutes the daily scout needs it.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from typing import Any

import httpx

from app.config import get_settings

IS_MACOS = sys.platform == "darwin"


def _ollama_bin() -> str:
    return shutil.which("ollama") or "ollama"


def status() -> dict[str, Any]:
    """Probe whether the server is up and whether the model is loaded in VRAM."""
    settings = get_settings()
    base = settings.ollama_base_url.rstrip("/")
    running = False
    model_loaded = False
    models: list[str] = []
    error: str | None = None
    try:
        tags = httpx.get(f"{base}/api/tags", timeout=2.0)
        tags.raise_for_status()
        running = True
        models = [m.get("name", "") for m in tags.json().get("models", [])]
        ps = httpx.get(f"{base}/api/ps", timeout=2.0)
        if ps.status_code == 200:
            loaded = [m.get("name", "") for m in ps.json().get("models", [])]
            model_loaded = any(
                settings.ollama_model in name or name.startswith(settings.ollama_model)
                for name in loaded
            )
    except httpx.HTTPError as exc:
        error = str(exc)
    return {
        "running": running,
        "model": settings.ollama_model,
        "model_loaded": model_loaded,
        "models_available": models,
        "error": error,
    }


def start(wait_seconds: float = 25.0) -> dict[str, Any]:
    """Ensure `ollama serve` is up. Does not keep the model pinned in VRAM
    until something (fit analysis / scout) actually calls generate."""
    current = status()
    if current["running"]:
        return {**current, "action": "already_running"}

    bin_path = _ollama_bin()
    try:
        subprocess.Popen(  # noqa: S603 — local control plane, fixed argv
            [bin_path, "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        return {**status(), "action": "failed", "error": f"could not start ollama: {exc}"}

    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        time.sleep(0.5)
        current = status()
        if current["running"]:
            return {**current, "action": "started"}
    return {**status(), "action": "failed", "error": "ollama serve did not become ready in time"}


def stop(*, quit_app: bool = True) -> dict[str, Any]:
    """Unload the model from memory, then optionally quit the background app.

    Unloading the model is what actually frees RAM and stops the GPU work.
    Quitting the app is a macOS extra: the menubar app owns `ollama serve`
    there, so unloading alone leaves the server process running.
    """
    settings = get_settings()
    bin_path = _ollama_bin()
    actions: list[str] = []

    try:
        subprocess.run(  # noqa: S603
            [bin_path, "stop", settings.ollama_model],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        actions.append(f"stopped_model:{settings.ollama_model}")
    except (OSError, subprocess.TimeoutExpired) as exc:
        actions.append(f"stop_model_failed:{exc}")

    if quit_app and IS_MACOS:
        try:
            r = subprocess.run(
                ["osascript", "-e", 'quit app "Ollama"'],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            actions.append("quit_app" if r.returncode == 0 else "quit_app_noop")
        except (OSError, subprocess.TimeoutExpired):
            actions.append("quit_app_unavailable")

        # Quitting the menubar app can leave a headless serve behind.
        try:
            subprocess.run(
                ["pkill", "-f", "ollama serve"],
                capture_output=True,
                timeout=5,
                check=False,
            )
            actions.append("pkill_serve")
        except (OSError, subprocess.TimeoutExpired):
            pass
    elif quit_app:
        actions.append("quit_app_skipped:not_macos")

    time.sleep(0.4)
    return {**status(), "action": "stopped", "details": actions}
