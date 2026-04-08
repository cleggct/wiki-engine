#!/usr/bin/env python3
"""
ingest.py — process new/changed source files, write atomic notes, update meta notes.

Usage:
    python -m scripts.ingest                  # process all new/changed sources
    python -m scripts.ingest raw/paper.pdf    # process a single file
    python -m scripts.ingest --force          # re-process everything
"""

import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import fitz  # pymupdf
import pdfplumber

REPO_ROOT = Path(__file__).parent.parent

from scripts.common import (
    file_hash,
    llm_call,
    load_config,
    load_index,
    load_prompt,
    save_index,
)


# ---------------------------------------------------------------------------
# Text extraction
# ---------------------------------------------------------------------------

def extract_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in (".md", ".txt"):
        return path.read_text(errors="replace")
    if suffix == ".pdf":
        return _extract_pdf_text(path)
    print(f"  [skip] unsupported format: {path.name}", file=sys.stderr)
    return ""


def _extract_pdf_text(path: Path) -> str:
    try:
        doc = fitz.open(str(path))
        text = "\n\n".join(page.get_text() for page in doc).strip()
        if text:
            return text
    except Exception as e:
        print(f"  [warn] pymupdf failed ({e}), trying pdfplumber", file=sys.stderr)
    with pdfplumber.open(path) as pdf:
        return "\n\n".join(page.extract_text() or "" for page in pdf.pages).strip()


# ---------------------------------------------------------------------------
# Image extraction
# ---------------------------------------------------------------------------

MIN_IMAGE_BYTES = 10 * 1024  # skip images smaller than 10KB


def extract_images(source_path: Path, figures_dir: Path) -> list[dict]:
    """
    Extract images from a source file. Returns a list of dicts:
        {"path": Path, "context": str}
    where context is ~500 words of surrounding text.
    """
    suffix = source_path.suffix.lower()
    if suffix == ".pdf":
        return _extract_pdf_images(source_path, figures_dir)
    if suffix == ".md":
        return _extract_markdown_images(source_path, figures_dir)
    return []


def _extract_pdf_images(path: Path, figures_dir: Path) -> list[dict]:
    figures_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(str(path))
    images = []

    for page_num, page in enumerate(doc):
        page_text = page.get_text()
        context = _first_n_words(page_text, 500)

        for img_idx, img in enumerate(page.get_images(full=True)):
            xref = img[0]
            base_image = doc.extract_image(xref)
            image_bytes = base_image["image"]

            if len(image_bytes) < MIN_IMAGE_BYTES:
                continue

            ext = base_image["ext"]
            filename = f"{path.stem}-p{page_num + 1}-img{img_idx + 1}.{ext}"
            out_path = figures_dir / filename
            out_path.write_bytes(image_bytes)
            images.append({"path": out_path, "context": context})

    return images


def _extract_markdown_images(path: Path, figures_dir: Path) -> list[dict]:
    figures_dir.mkdir(parents=True, exist_ok=True)
    text = path.read_text(errors="replace")
    images = []

    for match in re.finditer(r'!\[([^\]]*)\]\(([^)]+)\)', text):
        img_rel = match.group(2)
        img_path = (path.parent / img_rel).resolve()
        if not img_path.exists():
            continue
        dest = figures_dir / img_path.name
        shutil.copy2(img_path, dest)
        context = _words_around(text, match.start(), 500)
        images.append({"path": dest, "context": context})

    return images


def _first_n_words(text: str, n: int) -> str:
    return " ".join(text.split()[:n])


def _words_around(text: str, pos: int, n: int) -> str:
    """Return n words centered on character position pos."""
    before = text[:pos].split()
    after = text[pos:].split()
    half = n // 2
    return " ".join(before[-half:] + after[:half])


# ---------------------------------------------------------------------------
# LLM steps
# ---------------------------------------------------------------------------

def ingest_source(system_prompt: str, source_path: Path,
                  existing_notes: list[str]) -> list[dict]:
    """Extract atomic notes from a source document's text."""
    text = extract_text(source_path)
    if not text:
        return []

    existing_section = ""
    if existing_notes:
        existing_section = (
            "\n\nExisting notes in the wiki (link to these where relevant):\n"
            + "\n".join(f"- {n}" for n in existing_notes)
        )

    user = (
        f"Source file: {source_path.name}\n\n"
        f"{text}"
        f"{existing_section}"
    )

    raw = llm_call(system_prompt, user)
    return _parse_notes_json(raw, source_path)


def generate_figure_note(system_prompt: str, image: dict, source_path: Path,
                         existing_notes: list[str]) -> dict | None:
    """Generate a single figure note for an extracted image."""
    existing_section = ""
    if existing_notes:
        existing_section = (
            "\n\nExisting notes in the wiki (link to these where relevant):\n"
            + "\n".join(f"- {n}" for n in existing_notes)
        )

    user = (
        f"Source file: {source_path.name}\n"
        f"Image: {image['path']}\n\n"
        f"Read the image at '{image['path']}' and generate a figure note for it.\n\n"
        f"Surrounding text from source:\n{image['context']}"
        f"{existing_section}"
    )

    raw = llm_call(system_prompt, user, allowed_tools="Read")
    notes = _parse_notes_json(raw, source_path)
    return notes[0] if notes else None


def update_meta_notes(meta_dir: Path, new_note_names: list[str], config: dict) -> None:
    """Ask the LLM to create/update meta notes given newly added notes."""
    system_prompt = (
        f"You maintain meta/index notes for a personal wiki on: {config['wiki']['topic']}.\n"
        f"{config['wiki']['description']}\n\n"
        "Meta notes are high-level index notes that group related atomic notes. "
        "Each meta note has YAML frontmatter (type: meta, title, tags) and a ## Notes "
        "section with [[wikilinks]] to atomic notes, plus an ## Open questions section.\n\n"
        "You will be given the current meta notes and a list of newly added atomic notes. "
        "Update existing meta notes or create new ones as needed. "
        "A new meta note is warranted when a new cluster of 3+ related notes exists "
        "that isn't covered by any existing meta note.\n\n"
        "Respond with a JSON array of meta notes to write (create or overwrite). Each element:\n"
        '{\n'
        '  "filename": "kebab-case-title.md",\n'
        '  "content": "full markdown content including frontmatter"\n'
        '}\n\n'
        "Respond with JSON only. No preamble."
    )

    existing_meta = {}
    if meta_dir.exists():
        for f in meta_dir.glob("*.md"):
            existing_meta[f.name] = f.read_text()

    meta_section = (
        "Current meta notes:\n\n" + "\n\n---\n\n".join(
            f"# {name}\n{content}" for name, content in existing_meta.items()
        ) if existing_meta else "No meta notes exist yet."
    )

    user = (
        f"{meta_section}\n\n"
        "Newly added notes:\n"
        + "\n".join(f"- {n}" for n in new_note_names)
    )

    raw = llm_call(system_prompt, user)
    raw = _strip_fences(raw)

    try:
        meta_notes = json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"  [warn] failed to parse meta note response: {e}", file=sys.stderr)
        return

    if not isinstance(meta_notes, list):
        return

    meta_dir.mkdir(parents=True, exist_ok=True)
    for meta in meta_notes:
        filename = meta.get("filename", "").strip()
        content = meta.get("content", "").strip()
        if not filename or not content:
            continue
        out_path = meta_dir / filename
        out_path.write_text(content + "\n")
        print(f"  [meta] {out_path.relative_to(REPO_ROOT)}")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1]
        if text.endswith("```"):
            text = text[: text.rfind("```")]
    return text


def _parse_notes_json(raw: str, source_path: Path) -> list[dict]:
    raw = _strip_fences(raw)
    try:
        notes = json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"  [error] JSON parse failed: {e}", file=sys.stderr)
        print(f"  Response preview: {raw[:200]}", file=sys.stderr)
        return []
    if not isinstance(notes, list):
        print("  [error] LLM response is not a JSON array", file=sys.stderr)
        return []
    return notes


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def collect_sources(raw_dir: Path, index: dict, force: bool,
                    explicit: Path | None) -> list[Path]:
    if explicit:
        return [explicit]
    sources = []
    for path in sorted(raw_dir.rglob("*")):
        if not path.is_file():
            continue
        key = str(path.relative_to(REPO_ROOT))
        h = file_hash(path)
        if force or key not in index["sources"] or index["sources"][key]["hash"] != h:
            sources.append(path)
    return sources


def main() -> None:
    args = sys.argv[1:]
    force = "--force" in args
    args = [a for a in args if a != "--force"]
    explicit = Path(args[0]) if args else None

    config = load_config(REPO_ROOT)
    paths = config["paths"]

    raw_dir = REPO_ROOT / paths["raw"]
    notes_dir = REPO_ROOT / paths["notes"]
    meta_dir = REPO_ROOT / paths["meta"]
    figures_dir = REPO_ROOT / "wiki" / "figures"
    index_path = REPO_ROOT / paths["index"]

    notes_dir.mkdir(parents=True, exist_ok=True)

    index = load_index(index_path)
    ingest_prompt = load_prompt(REPO_ROOT, "ingest", config)

    sources = collect_sources(raw_dir, index, force, explicit)
    if not sources:
        print("Nothing to process.")
        return

    existing_notes = [f.name for f in notes_dir.glob("*.md")] if notes_dir.exists() else []

    total_notes = 0
    for source_path in sources:
        rel = source_path.relative_to(REPO_ROOT)
        print(f"Processing {rel} ...")

        # Text-based atomic notes
        notes = ingest_source(ingest_prompt, source_path, existing_notes)
        written = _write_notes(notes, notes_dir)
        existing_notes.extend(written)

        # Figure notes from extracted images
        images = extract_images(source_path, figures_dir)
        if images:
            print(f"  Extracted {len(images)} image(s), generating figure notes ...")
        for image in images:
            figure_note = generate_figure_note(
                ingest_prompt, image, source_path, existing_notes
            )
            if figure_note:
                saved = _write_notes([figure_note], notes_dir)
                existing_notes.extend(saved)
                written.extend(saved)

        if not written:
            print(f"  [warn] no notes produced for {rel}")

        key = str(rel)
        index["sources"][key] = {
            "hash": file_hash(source_path),
            "ingested_at": datetime.now(timezone.utc).isoformat(),
            "notes_generated": [
                str(notes_dir.relative_to(REPO_ROOT) / f) for f in written
            ],
        }
        save_index(index_path, index)
        total_notes += len(written)

        if written:
            print(f"  Updating meta notes ...")
            update_meta_notes(meta_dir, written, config)

    print(f"\nDone. {len(sources)} source(s) processed, {total_notes} note(s) written.")


def _write_notes(notes: list[dict], notes_dir: Path) -> list[str]:
    written = []
    for note in notes:
        filename = note.get("filename", "").strip()
        content = note.get("content", "").strip()
        if not filename or not content:
            continue
        (notes_dir / filename).write_text(content + "\n")
        print(f"  [note] {filename}")
        written.append(filename)
    return written


if __name__ == "__main__":
    main()
