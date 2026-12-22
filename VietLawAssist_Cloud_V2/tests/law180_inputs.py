"""Inputs for the historical LAW-180 release with AGE-C2 verification metadata.

These are the exact Git blobs at 655c109a3c9af8e77e0ea0b9851545dfa2434a6f,
under data/canonical_2026. See AGE_C2_HANDOFF.md for the independent hashes.
Keep them in tests so reproducing the gate requires neither Git history nor
access to the original workstation. Never substitute a current corpus here.
"""
from hashlib import sha256
from pathlib import Path

_SEEDS = Path(__file__).parent / "fixtures" / "law180_age_c2"
_DIGESTS = {
    "statutes": "f691bca007ba55eb2cd1afa391121af6acae9849128bd5902945b2a853d322df",
    "curriculum": "46ee129e7296fb30a9aaabb836327fbfd676baf0a8369705bc6a4d655b92ebef",
}


def law180_sources(directory: Path = _SEEDS) -> dict[str, Path]:
    """Validate both files before the builder can fall back to a different input."""
    paths = {}
    for kind, expected in _DIGESTS.items():
        path = directory / f"canonical_{kind}_2026.json"
        if sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Unexpected LAW-180 seed bytes in {path.name}")
        paths[f"canonical_{kind}_path"] = path
    return paths
