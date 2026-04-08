# wiki-engine

A minimal personal knowledge base engine. Drop source documents into `raw/`,
run `ingest.py`, open `wiki/` in Obsidian.

## Setup

```bash
cp config.example.toml config.toml
# edit config.toml: set your topic, description, and model

python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Requires the [Claude Code CLI](https://claude.ai/code) (`claude`) to be
installed and authenticated. Python 3.11+ recommended; 3.10 also works (`tomli`
is included in requirements for that case).

## Usage

```bash
# Ingest new or changed source files
python -m scripts.ingest

# Ingest a specific file
python -m scripts.ingest raw/paper.pdf

# Re-process everything
python -m scripts.ingest --force

# Ask a question
python -m scripts.query "how does DAG compression affect traversal speed?"

# Audit the wiki
python -m scripts.health
```

Results land in `wiki/output/`. Open `wiki/` as a vault in Obsidian to browse
the notes with wikilink navigation.

## Layout

```
raw/          # your source documents (gitignored)
wiki/notes/   # atomic notes, one concept per file (gitignored)
wiki/meta/    # index notes, LLM-maintained (gitignored)
wiki/output/  # query answers and health reports (gitignored)
prompts/      # system prompts — edit to tune behaviour
scripts/      # ingest.py, query.py, health.py
```
