# Copyright 2025 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Entry point for Buildozer builds (Android/iOS): runs the application from `src/`."""

import os
import sys
import traceback

SRC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'src')
sys.path.insert(0, SRC_DIR)
os.chdir(SRC_DIR)

if __name__ == '__main__':
    print("=== TLUM APP STARTING ===")
    try:
        from main import MainApp  # src/main.py: shadows this module via sys.path

        MainApp().run()
    except Exception:
        traceback.print_exc()
        # Marker searched by android/smoke_test.sh and ios/smoke_test.sh
        print("=== APP CRASHED ===")
    print("=== TLUM APP ENDED ===")
