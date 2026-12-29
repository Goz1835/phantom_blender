"""Path helper shared by the two builders."""

from __future__ import annotations

import os
from pathlib import Path


def manifest_relpath(target: Path, base: Path) -> str:
    """Path to ``target`` relative to ``base``, or absolute across Windows drives."""
    try:
        return os.path.relpath(target, base).replace(os.sep, "/")
    except ValueError:
        return str(target).replace(os.sep, "/")
