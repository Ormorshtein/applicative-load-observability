"""Allow running ``python -m tools.stress``."""

from .stress import main

if __name__ == "__main__":
    raise SystemExit(main())
