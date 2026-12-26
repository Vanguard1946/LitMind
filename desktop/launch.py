"""PyInstaller windowed entry point."""

import io
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    # The windowed bootloader has no console handles.
    sys.stdout = sys.stdout or io.StringIO()
    sys.stderr = sys.stderr or io.StringIO()
    from backend.desktop import main

    main()
