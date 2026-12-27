"""Install or remove the Windows Paper Agent command for the current user."""

import argparse
import ctypes
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

FILES = ("paper_agent.py", "paper-agent.cmd")
HERE = Path(__file__).resolve().parent


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def update(directory, raw, uninstall=False):
    receipt = directory / "codex-launcher.json"
    previous = (
        json.loads(receipt.read_text(encoding="utf-8")) if receipt.exists() else {}
    )
    for name in FILES:
        dest = directory / name
        if dest.is_symlink() or (dest.exists() and previous.get(name) != digest(dest)):
            raise ValueError(f"Refusing to replace or remove an unrelated file: {dest}")
    entries = raw.split(";") if raw else []
    owned = previous.get("added_path", False)
    if uninstall:
        if not previous:
            return raw
        for name in FILES:
            (directory / name).unlink(missing_ok=True)
        receipt.unlink()
        if owned and str(directory) in entries:
            entries.remove(str(directory))
    else:
        directory.mkdir(parents=True, exist_ok=True)
        if not any(
            Path(os.path.expandvars(p.strip(' "'))) == directory for p in entries
        ):
            entries.append(str(directory))
            owned = True
        for name in FILES:
            shutil.copyfile(HERE / name, directory / name)
        record = {name: digest(directory / name) for name in FILES}
        receipt.write_text(
            json.dumps({**record, "added_path": owned}), encoding="utf-8"
        )
    return ";".join(entries)


def main():
    import winreg

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()
    directory = Path(os.environ["LOCALAPPDATA"]) / "paper-agent/bin"
    if not args.uninstall:
        if not shutil.which("uv.exe"):
            raise ValueError("Install uv and add it to PATH first.")
        other = shutil.which("paper-agent")
        if other and Path(other) != directory / "paper-agent.cmd":
            raise ValueError(f"A different paper-agent command exists: {other}")
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        "Environment",
        0,
        winreg.KEY_READ | winreg.KEY_SET_VALUE,
    ) as key:
        try:
            raw, kind = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            raw, kind = "", winreg.REG_EXPAND_SZ
        new = update(directory, raw, args.uninstall)
        if new != raw:
            winreg.SetValueEx(key, "Path", 0, kind, new)
            ctypes.windll.user32.SendMessageTimeoutW(
                0xFFFF, 0x1A, 0, "Environment", 2, 2000, None
            )
    print("Removed" if args.uninstall else "Installed", directory / "paper-agent.cmd")


if __name__ == "__main__":
    if os.name != "nt":
        sys.exit("This user command installer is for Windows.")
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(f"paper-agent: {exc}")
