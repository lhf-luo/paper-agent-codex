"""Print the user's plain-text reading request, falling back to the bundled one."""

from pathlib import Path

PERSONAL = Path.home() / ".config/paper-agent/reading-prompt.txt"
DEFAULT = Path(__file__).resolve().parents[1] / "references/reading-prompt.txt"


def load_prompt():
    try:
        text = PERSONAL.read_text(encoding="utf-8-sig").strip()
    except FileNotFoundError:
        text = ""
    return text or DEFAULT.read_text(encoding="utf-8-sig").strip()


if __name__ == "__main__":
    print(load_prompt())
