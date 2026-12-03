"""``python -m wsm`` starts the Workspace Manager app (``python -m wsm.cli`` is the command line)."""

from __future__ import annotations

import sys

from wsm.app import main

if __name__ == "__main__":
    sys.exit(main())
