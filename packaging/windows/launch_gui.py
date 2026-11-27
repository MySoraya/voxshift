"""Point d'entrée de l'exécutable Windows VoxShift.exe (PyInstaller)."""

import sys

from voxshift.app.main import main

if __name__ == "__main__":
    sys.exit(main())
