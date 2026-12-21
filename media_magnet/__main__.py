"""Allow running Media Magnet via `python -m media_magnet`."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
