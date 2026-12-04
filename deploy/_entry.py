"""The one place an entry puts the toolkit root on sys.path.

Running an entry by path (`python tools/deploy/x.py`) leaves sys.path pointing at tools/deploy, so the
entry cannot import `engine.*`. `python -m mcmodel run x` sets PYTHONPATH instead and needs nothing
here. Importing this module is the entry-scoped bootstrap; ARCHITECTURE.md allows exactly one
sys.path insert in the toolkit and this line is it. Delete this file when the by-path invocation in
the runbooks goes away.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
