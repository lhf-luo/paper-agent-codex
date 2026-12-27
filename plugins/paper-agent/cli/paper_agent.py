"""Paper Agent Codex plugin launcher. Keep the caller's workspace as cwd."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

MARKET = "paper-agent-local"
NAME = "paper-agent"


def installed():
    home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").expanduser()
    if not home.is_absolute():
        raise ValueError("CODEX_HOME must be an absolute path")
    cache = home / "plugins/cache" / MARKET / NAME
    codex = shutil.which("codex.exe")
    if codex:
        result = subprocess.run(
            [codex, "plugin", "list", "--marketplace", MARKET, "--json"],
            capture_output=True,
            encoding="utf-8",
            check=True,
            timeout=15,
        )
        versions = [
            item["version"]
            for item in json.loads(result.stdout)["installed"]
            if item["pluginId"] == f"{NAME}@{MARKET}" and item["enabled"]
        ]
    else:
        # Desktop may only put codex.exe on PATH in its own terminal.
        versions = [
            p.name
            for p in cache.glob("*")
            if (p / ".codex-plugin/plugin.json").is_file()
        ]
    if len(versions) != 1 or not re.fullmatch(r"\d+\.\d+\.\d+", versions[0]):
        raise ValueError(
            "Cannot identify one installed paper-agent@paper-agent-local. Check the plugin in Codex."
        )
    root = cache / versions[0]
    manifest = json.loads(
        (root / ".codex-plugin/plugin.json").read_text(encoding="utf-8")
    )
    if manifest.get("name") != NAME or manifest.get("version") != root.name:
        raise ValueError(
            "Paper Agent installation is inconsistent; reinstall the plugin"
        )
    return root


def panel_url(root, view):
    skills = root / "skills"
    sdk = skills / "paper-search/assets/sdk"
    server = skills / "paper-panel/scripts/panel_server.py"
    cmd = [
        "uv",
        "run",
        "-q",
        "--no-config",
        "--isolated",
        "--frozen",
        "--project",
        str(sdk),
        "python",
        "-E",
        "-B",
        "-X",
        "utf8",
        str(server),
        "--open",
    ]
    if view:
        cmd.extend(["--view", view])
    url = subprocess.check_output(cmd, encoding="utf-8").strip()
    if not re.fullmatch(
        r"http://127\.0\.0\.1:\d{1,5}/(?:\?(?:view=(?:library|search)|run=SR_[\w]+))?",
        url,
    ):
        raise ValueError("Panel did not return a valid local address")
    return url


def main():
    parser = argparse.ArgumentParser(prog=NAME, description="Paper Agent for Codex")
    parser.add_argument(
        "--version", action="store_true", help="Show the installed plugin version"
    )
    commands = parser.add_subparsers(dest="command")
    index = commands.add_parser(
        "index", add_help=False, help="Query or maintain Markdown paper indexes"
    )
    index.add_argument("action", nargs="?")
    index.add_argument("options", nargs=argparse.REMAINDER)
    index.add_argument("-h", "--help", action="store_true")
    duplicates = commands.add_parser(
        "duplicates", help="Review duplicate Zotero records and note bindings"
    )
    duplicates.add_argument("--collection", help="Collection key or full path")
    duplicates.add_argument(
        "--recursive", action="store_true", help="Include child collections"
    )
    sync = commands.add_parser(
        "sync", help="Align Obsidian notes with Zotero collections"
    )
    sync.add_argument(
        "--dry-run", action="store_true", help="List proposed changes without writing"
    )
    panel = commands.add_parser(
        "panel", help="Start or reuse the panel for this directory"
    )
    views = panel.add_mutually_exclusive_group()
    for name in ("library", "search"):
        views.add_argument("--" + name, dest="view", action="store_const", const=name)
    panel.add_argument(
        "--browser", action="store_true", help="Also open the system browser"
    )
    if not sys.argv[1:]:
        return parser.print_help()
    args = parser.parse_args()
    root = installed()
    if args.version:
        return print(f"Paper Agent {root.name}")
    if args.command in ("sync", "index", "duplicates"):
        skill = root / "skills/research-notes"
        command = [
            "uv",
            "run",
            "-q",
            "--no-config",
            "--isolated",
            "--frozen",
            "--project",
            str(skill),
            "python",
            "-E",
            "-B",
            "-X",
            "utf8",
            str(skill / "scripts/research_notes.py"),
            *sys.argv[1:],
        ]
        if sys.argv[1:] == ["index"]:
            command.append("--help")
        raise SystemExit(subprocess.run(command).returncode)
    url = panel_url(root, args.view)
    print(url, flush=True)
    if args.browser and not webbrowser.open(url):
        sys.exit("Open the URL above manually.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(f"paper-agent: {exc}")
