"""
VietLawAssist Unified — PyTest Configuration & Fixtures (conftest.py)
"""

import os
import pytest
from pathlib import Path

# Đảm bảo đường dẫn import được nhận diện
BASE_DIR = Path(__file__).resolve().parent.parent.parent
os.environ["VIETLAW_DB_PATH"] = str(BASE_DIR / "engine" / "data" / "db" / "law_corpus.db")
