"""Local, content-addressed cache shared by all workspaces of this user."""

import hashlib
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


def root():
    value = os.getenv("PAPER_AGENT_CACHE_DIR", "").strip()
    folder = Path(value).expanduser() if value else Path.home() / ".paper-agent/cache"
    if not folder.is_absolute():
        raise ValueError("PAPER_AGENT_CACHE_DIR 需要使用绝对路径")
    return folder


def paper(path):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return root() / "papers" / digest


@contextmanager
def atomic_write(target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        yield temp
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def render(folder, page, number):
    scale = min(2.5, 2600 / max(page.get_size()))
    target = folder / "renders" / f"{number:03d}-{scale:.6f}.png"
    if not target.is_file():
        with atomic_write(target) as temp:
            page.render(scale=scale).to_pil().save(temp, format="PNG")
    return target
