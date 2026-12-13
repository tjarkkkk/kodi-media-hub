# -*- coding: utf-8 -*-
"""Entry point for script.media.hub."""

import os
import sys

# Ensure add-on root is on sys.path for clean absolute imports
ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
if ADDON_DIR not in sys.path:
    sys.path.insert(0, ADDON_DIR)

from resources.lib.controller import launch  # noqa: E402


if __name__ == "__main__":
    launch()
