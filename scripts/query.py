#!/usr/bin/env python3
"""
query.py — ask a question against the wiki, write the answer to wiki/output/.

Usage:
    python -m scripts.query "how does DAG compression affect traversal speed?"
    python -m scripts.query "summarise all notes related to WebGL constraints"
"""

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent

from scripts.common import llm_call, load_config, load_prompt

MAX_ROUNDS = 5


def load_meta_notes(meta_dir: Path) -> str:
    if not meta_dir.exists() or not any(meta_dir.glob("*.md")):
        return "(No meta notes found. The wiki may be empty.)"
    parts = []
    for path in sorted(meta_dir.glob("*.md")):
        parts.append(f"## {path.name}\n\n{path.read_text().strip()}")
    return "\n\n---\n\n".join(parts)


def load_note_files(notes_dir: Path, filenames: list[str]) -> str:
    parts = []
    for name in filenames:
        candidate = notes_dir / Path(name).name
        if candidate.exists():
            parts.append(f"## {candidate.name}\n\n{candidate.read_text().strip()}")
        else:
            parts.append(f"## {Path(name).name}\n\n(Note not found.)")
    return "\n\n---\n\n".join(parts)


def slug(question: str) -> str:
    s = question.lower()
    s = re.sub(r"[^\w\s-]", "", s)
    s = re.sub(r"[\s_]+", "-", s).strip("-")
    return s[:60]


def main() -> None:
    if len(sys.argv) < 2:
        print('Usage: python -m scripts.query "your question here"')
        sys.exit(1)

    question = " ".join(sys.argv[1:])
    config = load_config(REPO_ROOT)
    paths = config["paths"]

    notes_dir = REPO_ROOT / paths["notes"]
    meta_dir = REPO_ROOT / paths["meta"]
    output_dir = REPO_ROOT / paths["output"]
    output_dir.mkdir(parents=True, exist_ok=True)

    system_prompt = load_prompt(REPO_ROOT, "query", config)
    meta_content = load_meta_notes(meta_dir)
    notes_consulted: list[str] = []
    extra_notes = ""

    answer: str | None = None

    for round_num in range(1, MAX_ROUNDS + 1):
        user = (
            f"Wiki meta/index notes:\n\n{meta_content}\n\n"
            f"{extra_notes}"
            f"Question: {question}"
        )
        response = llm_call(system_prompt, user)
        stripped = response.strip()

        # Check if the LLM is requesting specific notes
        if stripped.startswith("{") and '"action"' in stripped:
            try:
                req = json.loads(stripped)
            except json.JSONDecodeError:
                match = re.search(r'\{[^{}]*"action"[^{}]*\}', stripped, re.DOTALL)
                req = json.loads(match.group()) if match else {}

            if req.get("action") == "read":
                files = req.get("files", [])
                if not files:
                    answer = response
                    break
                notes_consulted.extend(files)
                print(f"  [round {round_num}] reading {len(files)} note(s): "
                      f"{', '.join(Path(f).name for f in files)}")
                note_content = load_note_files(notes_dir, files)
                extra_notes += f"Requested notes:\n\n{note_content}\n\n"
                continue

        answer = response
        break

    if answer is None:
        print("[warn] max rounds reached without a final answer; using last response.")
        answer = response

    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out_path = output_dir / f"{date_str}-{slug(question)}.md"

    consulted_section = ""
    if notes_consulted:
        consulted_section = (
            "notes_consulted:\n" + "".join(f"  - {n}\n" for n in notes_consulted)
        )

    header = (
        "---\n"
        f"type: query\n"
        f'question: "{question}"\n'
        f"date: {date_str}\n"
        f"{consulted_section}"
        "---\n\n"
    )

    out_path.write_text(header + answer.strip() + "\n")
    print(f"Answer written to {out_path.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
