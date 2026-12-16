"""Support existing launchers that run python -m wikifetch from this checkout."""

from komunejo.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
