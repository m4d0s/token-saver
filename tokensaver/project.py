"""Идентификация проекта и его изолированный каталог состояния.

Каждый проект (корень git или рабочая директория) получает свой каталог
~/.tokensaver/projects/<hash>/, поэтому данные разных проектов не смешиваются.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path
from typing import Optional, Tuple

from . import config


def _git(cwd: Path, *args: str) -> Optional[str]:
    try:
        out = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.strip() or None


def identify(cwd: Optional[str] = None) -> Tuple[Path, Optional[str]]:
    """Вернуть (корень проекта, ветка). Без git корнем считается cwd."""
    base = Path(cwd or os.getcwd()).resolve()
    top = _git(base, "rev-parse", "--show-toplevel")
    root = Path(top).resolve() if top else base
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD") if top else None
    return root, branch


def state_dir(root: Path) -> Path:
    key = hashlib.sha256(str(root).encode("utf-8")).hexdigest()[:16]
    path = config.home_dir() / "projects" / key
    path.mkdir(parents=True, exist_ok=True)
    marker = path / "project.txt"
    if not marker.exists():
        try:
            marker.write_text(str(root) + "\n", encoding="utf-8")
        except OSError:
            pass
    return path
