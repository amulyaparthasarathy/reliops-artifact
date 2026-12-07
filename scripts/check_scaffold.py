#!/usr/bin/env python3
"""Check scaffold packaging only. No network, Git mutation or runtime execution."""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
IGNORED_PARTS = {".git", ".venv", "venv", "__pycache__", "node_modules"}
REQUIRED = (
    "README.md",
    "AGENTS.md",
    "REPRODUCIBILITY.md",
    "PROVENANCE.md",
    "release-status.json",
    "docs/ARCHITECTURE.md",
    "docs/MIGRATION.md",
    "docs/VALIDATION.md",
    "docs/RELEASE_CHECKLIST.md",
    "reproducibility/documentation-index.json",
)
LINK = re.compile(r"\[[^\]\n]*\]\(([^)\n]+)\)")


def in_scope(path: Path) -> bool:
    return not any(part in IGNORED_PARTS for part in path.relative_to(ROOT).parts)


def under_root(path: Path) -> bool:
    return path.resolve().is_relative_to(ROOT)


def without_fenced_code(text: str) -> str:
    result = []
    fence = None
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("`" * 3) or stripped.startswith("~" * 3):
            marker = stripped[:3]
            if fence is None:
                fence = marker
            elif fence == marker:
                fence = None
            continue
        if fence is None:
            result.append(line)
    return "\n".join(result)


def main() -> int:
    errors: list[str] = []
    paths = sorted(path for path in ROOT.rglob("*") if in_scope(path))
    for path in (ROOT / ".github").glob("*"):
        if path.is_file() and path.name.lower() in {"readme", "readme.md", "readme.rst"}:
            errors.append(f"{path.relative_to(ROOT)} takes precedence over the workshop homepage.")
    for path in paths:
        if path.is_symlink():
            errors.append(f"Symlink requires explicit review: {path.relative_to(ROOT)}")
    files = [path for path in paths if path.is_file() and not path.is_symlink()]
    for name in REQUIRED:
        if not (ROOT / name).is_file():
            errors.append(f"Missing required scaffold file: {name}")

    objects: dict[str, object] = {}
    for path in files:
        if path.suffix == ".json":
            relative = path.relative_to(ROOT).as_posix()
            try:
                objects[relative] = json.loads(path.read_text(encoding="utf-8"))
            except (UnicodeError, ValueError) as exc:
                errors.append(f"Invalid JSON {relative}: {exc}")

    status = objects.get("release-status.json")
    if not isinstance(status, dict):
        errors.append("release-status.json must contain an object.")
    elif status.get("schema_version") != 2 or "capabilities" not in status:
        errors.append("release-status.json requires schema_version 2 and capabilities.")

    index = objects.get("reproducibility/documentation-index.json")
    documents = index.get("files", []) if isinstance(index, dict) else []
    if not isinstance(documents, list) or not documents:
        errors.append("Documentation index requires a nonempty files list.")
        documents = []
    if len({str(name) for name in documents}) != len(documents):
        errors.append("Documentation index contains duplicate entries.")

    links = 0
    for name in documents:
        if not isinstance(name, str):
            errors.append("Documentation index entry must be a relative path string.")
            continue
        path = ROOT / name
        if Path(name).is_absolute() or not under_root(path) or path.suffix != ".md":
            errors.append(f"Invalid documentation path: {name}")
            continue
        if not path.is_file():
            errors.append(f"Registered document is missing: {name}")
            continue
        try:
            text = without_fenced_code(path.read_text(encoding="utf-8"))
        except UnicodeError as exc:
            errors.append(f"Unreadable document {name}: {exc}")
            continue
        for match in LINK.finditer(text):
            target = match.group(1).strip()
            if target.startswith("<") and ">" in target:
                target = target[1:target.index(">")]
            else:
                target = target.split(' "', 1)[0].split(" '", 1)[0]
            parsed = urlsplit(target)
            if parsed.scheme in {"http", "https", "mailto"} or target.startswith("//"):
                continue
            if parsed.scheme:
                errors.append(f"Nonportable link scheme in {name}: {target}")
                continue
            if not parsed.path:
                continue
            relative_target = unquote(parsed.path)
            candidate = ROOT / relative_target.lstrip("/") if relative_target.startswith("/") else path.parent / relative_target
            links += 1
            if not under_root(candidate):
                errors.append(f"Link leaves repository in {name}: {target}")
            elif not candidate.exists():
                errors.append(f"Missing local link target in {name}: {target}")

    if errors:
        print("Scaffold check failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1

    print(
        f"Scaffold check passed: {len(files)} files, "
        f"{len(documents)} registered Markdown files, "
        f"{links} local links, {len(objects)} JSON files."
    )
    print("Scope: scaffold packaging only. External URLs, heading anchors, scientific results, secrets and live infrastructure are not verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
