"""Entry point equivalent to `python -m artheia.cli` for the locked Artheia."""
import sys

from artheia.cli import main

if __name__ == "__main__":
    sys.exit(main())
