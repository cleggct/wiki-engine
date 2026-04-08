#!/usr/bin/env python3
"""
health.py — audit the wiki and write a health report to wiki/output/.

Usage:
    python -m scripts.health
"""

import re
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent

from scripts.common import llm_call, load_config, load_prompt


# ---------------------------------------------------------------------------
# Frontmatter parsing (no third-party deps — handles the simple YAML we generate)
# ---------------------------------------------------------------------------

def parse_frontmatter(text: str) -> dict:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    result: dict = {}
    for line in text[3:end].splitlines():
        if ":" not in line:
            continue
        key, _, val = line.partition(":")
        key = key.strip()
        val = val.strip()
        if val.startswith("[") and val.endswith("]"):
            val = [v.strip().strip("\"'") for v in val[1:-1].split(",") if v.strip()]
        result[key] = val
    return result


# ---------------------------------------------------------------------------
# Link graph
# ---------------------------------------------------------------------------

def extract_wikilinks(text: str) -> list[str]:
    targets = re.findall(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]", text)
    result = []
    for t in targets:
        t = t.strip()
        if t.endswith(".md"):
            t = t[:-3]
        result.append(t)
    return result


def build_graph(notes_dir: Path) -> tuple[dict, dict]:
    notes: dict = {}
    for path in sorted(notes_dir.glob("*.md")):
        text = path.read_text(errors="replace")
        notes[path.stem] = {
            "path": path,
            "frontmatter": parse_frontmatter(text),
            "links": extract_wikilinks(text),
        }

    broken: dict = {}
    for stem, data in notes.items():
        missing = [t for t in data["links"] if Path(t).stem not in notes]
        if missing:
            broken[stem] = missing

    return notes, broken


def find_orphans(notes: dict) -> list[str]:
    has_outgoing = {stem for stem, d in notes.items() if d["links"]}
    has_incoming: set[str] = set()
    for data in notes.values():
        for link in data["links"]:
            has_incoming.add(Path(link).stem)
    return sorted(s for s in notes if s not in has_outgoing and s not in has_incoming)


def find_no_source(notes: dict) -> list[str]:
    return sorted(s for s, d in notes.items() if not d["frontmatter"].get("source"))


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    config = load_config(REPO_ROOT)
    paths = config["paths"]

    notes_dir = REPO_ROOT / paths["notes"]
    output_dir = REPO_ROOT / paths["output"]
    output_dir.mkdir(parents=True, exist_ok=True)

    if not notes_dir.exists() or not any(notes_dir.glob("*.md")):
        print("No notes found in wiki/notes/. Run ingest.py first.")
        sys.exit(0)

    print("Building link graph ...")
    notes, broken = build_graph(notes_dir)
    orphans = find_orphans(notes)
    no_source = find_no_source(notes)
    print(f"  {len(notes)} notes, {sum(len(v) for v in broken.values())} broken links, "
          f"{len(orphans)} orphans")

    # Structural issues (no LLM)
    lines = []
    if broken:
        lines.append("## Broken links\n")
        for stem, targets in sorted(broken.items()):
            for t in targets:
                lines.append(f"- `{stem}` → `{t}` (missing)")
        lines.append("")
    if orphans:
        lines.append("## Orphaned notes\n")
        for stem in orphans:
            lines.append(f"- `{stem}`")
        lines.append("")
    if no_source:
        lines.append("## Notes missing source field\n")
        for stem in no_source:
            lines.append(f"- `{stem}`")
        lines.append("")
    structural = "\n".join(lines).strip() or "_No structural issues found._"

    # LLM audit
    print("Running LLM audit ...")
    system_prompt = load_prompt(REPO_ROOT, "health", config)
    note_lines = []
    for stem, data in sorted(notes.items()):
        fm = data["frontmatter"]
        note_lines.append(
            f"- **{stem}** — {fm.get('title', stem)} | "
            f"tags: {fm.get('tags', [])} | links: {data['links']}"
        )
    user = f"Total notes: {len(notes)}\n\n" + "\n".join(note_lines)
    llm_report = llm_call(system_prompt, user)

    # Write report
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out_path = output_dir / f"health-{date_str}.md"
    out_path.write_text(
        f"---\ntype: health\ndate: {date_str}\nnote_count: {len(notes)}\n---\n\n"
        f"# Wiki Health Report — {date_str}\n\n"
        f"## Structural issues\n\n{structural}\n\n---\n\n"
        f"## LLM audit\n\n{llm_report.strip()}\n"
    )
    print(f"Report written to {out_path.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
