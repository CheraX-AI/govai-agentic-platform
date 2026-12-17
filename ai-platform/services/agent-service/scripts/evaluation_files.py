"""Bound local evaluation data to the checkout; never read private configuration."""

from pathlib import Path

# Evaluation commands accept JSON data within this checkout, not arbitrary files.
# Resolve links and parent components before checking the actual filesystem target.

DATA_ROOT = Path(__file__).resolve().parents[4]
BLOCKED_PARTS = {".git", ".aws", ".ssh", ".codex", "node_modules", ".venv"}


def json_path(value, *, output=False):
    root = DATA_ROOT.resolve(strict=True)
    path = Path(value)
    if not path.is_absolute():
        path = Path.cwd() / path
    resolved = path.resolve(strict=not output)
    relative = resolved.relative_to(root)
    if not relative.parts or resolved.suffix.lower() != ".json":
        raise ValueError("Expected checkout JSON data")
    if any(part.startswith(".") or part.lower() in BLOCKED_PARTS for part in relative.parts):
        raise ValueError("Private paths are not evaluation data")
    if output:
        resolved.parent.resolve(strict=True).relative_to(root)
        if resolved.exists():
            raise ValueError("Output must be a new JSON file")
    elif not resolved.is_file():
        raise ValueError("Input must be a regular JSON file")
    return resolved
