# Todo:
# -> register project root on sys.path so pytest runs from any working directory

from pathlib import Path
import sys

# --- Path Bootstrap -----------------------------------------------------------

_ROOT = str(Path(__file__).resolve().parents[1])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

# --- end of Path Bootstrap ----------------------------------------------------
