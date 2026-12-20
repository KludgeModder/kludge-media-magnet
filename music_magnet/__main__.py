"""Allow running Music Magnet via `python -m music_magnet`."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
