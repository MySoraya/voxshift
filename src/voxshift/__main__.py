"""`python -m voxshift` lance l'interface graphique ; `python -m voxshift <commande>` la CLI."""

import sys


def _entry() -> int:
    if len(sys.argv) > 1:
        from voxshift.app.cli import main as cli_main

        return cli_main(sys.argv[1:])
    from voxshift.app.main import main as gui_main

    return gui_main()


if __name__ == "__main__":
    sys.exit(_entry())
