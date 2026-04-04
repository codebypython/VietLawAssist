"""
VietLawAssist Unified — Database Connection & Pool (database.py)
================================================================
Quản lý kết nối an toàn tới CSDL SQLite law_corpus.db với chế độ WAL (Write-Ahead Logging).
"""

import sqlite3
import os
from pathlib import Path
from contextlib import contextmanager

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "db" / "law_corpus.db"


def get_database_path() -> str:
    """Lấy đường dẫn tệp SQLite law_corpus.db."""
    custom_path = os.getenv("VIETLAW_DB_PATH")
    if custom_path and os.path.exists(custom_path):
        return custom_path
    return str(DEFAULT_DB_PATH)


@contextmanager
def get_db_connection(db_path: str = None):
    """
    Context manager cung cấp kết nối SQLite tối ưu:
    - WAL Mode (Write-Ahead Logging) cho phép đọc đồng thời không khóa.
    - Row factory sqlite3.Row cho phép truy xuất dạng key-value.
    - Tự động đóng kết nối khi hoàn tất.
    """
    path = db_path or get_database_path()
    conn = sqlite3.connect(path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        # Bật WAL Mode và tối ưu hiệu năng
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA foreign_keys = ON;")
        yield conn
    finally:
        conn.close()
