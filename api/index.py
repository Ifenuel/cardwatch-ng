"""Vercel entry point. The whole app is one Python function."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.bootstrap import ready  # noqa: E402

ready()

from app.main import app  # noqa: E402,F401
