"""Entry point of the built app (PyInstaller). From source, run ShinobiNexusTL.pyw instead."""
import sys

from tlsvc.ui import main

if __name__ == "__main__":
    sys.exit(main())
