"""Do not spawn the application until this interpreter belongs to its Job."""

import os
import subprocess
import sys

if __name__ == "__main__":
    if os.read(0, 1) != b"1":
        sys.exit(1)
    # GUI-subsystem executables such as Electron need explicit standard handles.
    sys.exit(subprocess.call(sys.argv[1:], stdin=0, stdout=1, stderr=2))
