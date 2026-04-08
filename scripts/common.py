"""Shared helpers: config loading, index read/write, claude CLI wrapper."""

import hashlib
import json
import subprocess
import sys
import tomllib
from pathlib import Path


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def load_config(repo_root: Path) -> dict:
    path = repo_root / "config.toml"
    if not path.exists():
        sys.exit(
            "config.toml not found. Copy config.example.toml to config.toml and fill it in."
        )
    with open(path, "rb") as f:
        return tomllib.load(f)


def load_prompt(repo_root: Path, name: str, config: dict) -> str:
    path = repo_root / "prompts" / f"{name}.md"
    text = path.read_text()
    text = text.replace("{topic}", config["wiki"]["topic"])
    text = text.replace("{description}", config["wiki"]["description"])
    return text


# ---------------------------------------------------------------------------
# Index
# ---------------------------------------------------------------------------

def load_index(index_path: Path) -> dict:
    if index_path.exists():
        return json.loads(index_path.read_text())
    return {"sources": {}}


def save_index(index_path: Path, index: dict) -> None:
    index_path.write_text(json.dumps(index, indent=2))


def file_hash(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Claude CLI wrapper
# ---------------------------------------------------------------------------

def llm_call(system: str, user: str, allowed_tools: str = "") -> str:
    """Call the claude CLI. User message is piped via stdin. Returns the response text."""
    cmd = [
        "claude", "--print",
        "--system-prompt", system,
        "--output-format", "json",
    ]
    if allowed_tools:
        cmd.extend(["--allowedTools", allowed_tools])
    result = subprocess.run(cmd, input=user, capture_output=True, text=True)
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or "(no output)"
        sys.exit(f"claude CLI error:\n{detail}")
    return json.loads(result.stdout)["result"]
