"""Compatibility entry point for the existing Windows launch scripts."""

from packing_counter import APP
from packing_counter.cli import main
from packing_counter.engine import Engine
from packing_counter.ui import run_qt

__all__ = ["APP", "Engine", "main", "run_qt"]

if __name__ == "__main__":
    main()
