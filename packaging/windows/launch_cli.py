"""Point d'entrée de voxshift-cli.exe (PyInstaller)."""

import sys

from voxshift.app.cli import main

if __name__ == "__main__":
    sys.exit(main())
