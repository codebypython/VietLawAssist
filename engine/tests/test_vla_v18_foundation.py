"""Offline production packaging invariants, independent of local artifacts."""
import hashlib
import pytest
from tools import vla_v18 as pack


def test_release_lock():
    data = pack.lock()
    assert data["sha"] == "4a366391c89bfc61ef4bcbc5906dac3357c23413"
    assert len(data["files"]) == 309
    assert len(pack.static_sets(data)[0]) == 152
    assert len(pack.static_sets(data)[1]) == 78
    assert data["schema"] == 1 and not data["admin"] and not data["book_rag"]


def test_release_newlines():
    raw = b"a\nb\n"
    win = b"a\r\nb\r\n"
    assert pack.checked(raw, hashlib.sha256(win).hexdigest()) == win
    assert pack.checked(win, hashlib.sha256(win).hexdigest()) == win
    with pytest.raises(ValueError):
        pack.checked(raw, "f" * 64)
    with pytest.raises(ValueError):
        pack.checked(raw, hashlib.sha256(win).hexdigest(), text=False)


def test_release_refuses_existing_output(tmp_path):
    with pytest.raises(FileExistsError):
        pack.stage(tmp_path, tmp_path, None)
