# Mini VCS (Python) — From Scratch

A minimal Git-like version-control system implemented in Python for learning and projects.
Everything is stored locally in `.myvcs/` — no external database.

## What it supports
- init, add, commit, status, log, checkout, diff
- branches (create/list/switch)
- three-way merge with conflict markers
- safety checks: prevents `checkout` and `merge` if working tree is dirty (unstaged/uncommitted changes)
- object storage for file blobs, commits as JSON files

## Files
- `vcs.py` — main script (run from project root)
- `.myvcs/` — created after `init` (kept private)

## Setup & Basic Usage
1. Initialize repository
```bash
python3 vcs.py init
