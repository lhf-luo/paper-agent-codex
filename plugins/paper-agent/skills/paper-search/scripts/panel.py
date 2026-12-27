"""Compatibility entry for the shared Paper Agent desk."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "paper-panel/scripts"))
from panel_server import (  # noqa: E402,F401
    Panel,
    WorkspaceServer,
    active_port,
    default_run,
    history,
    launch,
    main,
    reader,
)

if __name__ == "__main__":
    main()
