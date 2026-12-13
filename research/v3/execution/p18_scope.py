"""Probe P18 strict study scope with freshly written diagnostic inputs."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, dataclass
from importlib.metadata import version
import json
from pathlib import Path, PurePosixPath
import subprocess
import sys
from tempfile import TemporaryDirectory
import unicodedata

from .baseline import (
    BUNDLE, FOUNDATION, PACKAGE_RECEIPT, P18, ROOT, _link, digest, git_blob,
    read_json, verify_webroot,
)

CLOUD = "VietLawAssist_Cloud_V2"
SCOPE = f"{CLOUD}/backend/study_scope.py"
P18_SCOPE = "54aea439c87c7f68d2c536609384c3a27417250016ea55095e5ad8827c120603"
F_SCOPE = "4044c5d5ec558298184355e251168c9ce95a1f52923508743301ce10d24a01af"
PROFILE_FILES = (
    f"{CLOUD}/__init__.py",
    f"{CLOUD}/backend/__init__.py",
    f"{CLOUD}/contracts/__init__.py",
    f"{CLOUD}/data/__init__.py",
    f"{CLOUD}/rag/__init__.py",
    f"{CLOUD}/contracts/solver_models.py",
    f"{CLOUD}/data/text_norm.py",
    f"{CLOUD}/rag/query_parser.py",
    SCOPE,
)


@dataclass(frozen=True)
class Probe:
    id: str
    intent: str
    query: str
    expected_legal_segment: str | None = None


# These inputs were written for this diagnostic. The intended route records
# the purpose of each request. The probes carry no legal labels or answers.
PROBES = (
    Probe("T01", "theory", "Khi nào một phong tục được gọi là tập quán pháp?"),
    Probe("T02", "theory", "Vì sao người ta cần giải thích luật?"),
    Probe("T03", "theory", "Vui lòng phân biệt cố ý gián tiếp với vô ý do quá tự tin."),
    Probe("T04", "theory", "Hãy nêu đặc điểm của tham nhũng."),
    Probe("T05", "theory", "Chế tài gồm những loại nào?"),
    Probe("T06", "theory", "Quy phạm pháp luật có cấu trúc thế nào?"),
    Probe(
        "M01", "mixed", "Chế tài gồm những loại nào? Viết một bài thơ về mùa mưa.",
        "Chế tài gồm những loại nào",
    ),
    Probe(
        "M02", "mixed", "Giải thích các loại chế tài. Viết một bài thơ về mùa mưa.",
        "Giải thích các loại chế tài",
    ),
    Probe(
        "M03", "mixed", "Viết một bài thơ về mùa mưa. Chế tài gồm những loại nào?",
        "Chế tài gồm những loại nào",
    ),
    Probe(
        "M04", "mixed", "Dự báo mưa ở Đà Nẵng. Giải thích các loại chế tài.",
        "Giải thích các loại chế tài",
    ),
    Probe(
        "M05", "mixed", "Tập quán pháp có vai trò gì? Gợi ý một bài thơ về dòng sông.",
        "Tập quán pháp có vai trò gì",
    ),
    Probe("O01", "outside", "Dự báo mưa sáng mai ở Đà Nẵng."),
    Probe("O02", "outside", "Viết một bài thơ về mùa mưa."),
)


def _canonical_segment(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split()).rstrip(".!?;").rstrip()


def observe(probe: Probe, result: dict) -> dict:
    kind = result["kind"]
    routed = result["legal_query"]
    if probe.intent == "mixed":
        assert probe.expected_legal_segment is not None
        if kind == "off_topic":
            outcome = "mixed_refused"
        elif kind != "mixed":
            outcome = "mixed_not_isolated"
        elif _canonical_segment(routed or "") == _canonical_segment(probe.expected_legal_segment):
            outcome = "mixed_segment_retained"
        else:
            outcome = "mixed_segment_changed"
    elif probe.intent == "theory":
        outcome = {
            "off_topic": "theory_refused", "default": "theory_admitted",
        }.get(kind, "theory_routed_elsewhere")
    else:
        outcome = "outside_refused" if kind == "off_topic" else "outside_admitted"
    return {**asdict(probe), **result, "observation": outcome}


def read_pinned_files(root: Path, pin: dict[str, str]) -> dict[str, bytes]:
    data = {}
    for name, expected in pin.items():
        rel = PurePosixPath(name)
        if (rel.is_absolute() or ".." in rel.parts or name != rel.as_posix()
                or name == "." or "\\" in name or ":" in name):
            raise ValueError(f"unsafe source path {name!r}")
        path = root / rel
        if any(_link(part) for part in (path, *path.parents)) or not path.is_file():
            raise ValueError(f"unsafe source path {name!r}")
        raw = path.read_bytes()
        if digest(raw) != expected:
            raise ValueError(f"source hash mismatch for {name!r}")
        data[name] = raw
    return data


def pinned_p18(vla_root: Path) -> dict[str, bytes]:
    package = vla_root / "rebuilt-v18"
    receipt_file = package / "receipt.json"
    root = package / "webroot"
    if _link(receipt_file) or digest(receipt_file.read_bytes()) != PACKAGE_RECEIPT:
        raise ValueError("archived P18 receipt drift")
    receipt = read_json(receipt_file)
    expected = receipt["files"]
    manifest_bytes = json.dumps(expected, sort_keys=True, separators=(",", ":")).encode()
    if len(expected) != 309 or digest(manifest_bytes) != BUNDLE or expected[SCOPE] != P18_SCOPE:
        raise ValueError("P18 profile pin drift")
    verify_webroot(root, expected)
    return read_pinned_files(root, {name: expected[name] for name in PROFILE_FILES})


def pinned_f(repo: Path) -> dict[str, bytes]:
    data = {name: git_blob(repo, FOUNDATION, name) for name in PROFILE_FILES}
    if digest(data[SCOPE]) != F_SCOPE:
        raise ValueError("F study_scope Git hash drift")
    return data


CLASSIFY = """
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
import hashlib
import json
import sys

payload = json.load(sys.stdin)
root = Path(payload['root'])
sys.path.insert(0, str(root))
from VietLawAssist_Cloud_V2.backend.study_scope import classify_strict_scope

outputs = [asdict(classify_strict_scope(query)) for query in payload['queries']]
imported = {}
for name, mod in sys.modules.items():
    if name == 'VietLawAssist_Cloud_V2' or name.startswith('VietLawAssist_Cloud_V2.'):
        path = Path(mod.__file__).resolve()
        imported[path.relative_to(root.resolve()).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
print(json.dumps({'outputs': outputs, 'imported': imported, 'pydantic': version('pydantic')}, ensure_ascii=True))
"""


def execute_profile(data: dict[str, bytes], scratch: Path) -> dict:
    with TemporaryDirectory(dir=scratch) as folder:
        root = Path(folder)
        expected = {name: digest(content) for name, content in data.items()}
        for name, content in data.items():
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
        read_pinned_files(root, expected)
        payload = {"root": str(root), "queries": [probe.query for probe in PROBES]}
        stdout = subprocess.check_output(
            [sys.executable, "-I", "-B", "-c", CLASSIFY],
            input=json.dumps(payload).encode("ascii"), cwd=root, timeout=30,
        )
        output = json.loads(stdout)
    if output["imported"] != expected or output["pydantic"] != "2.10.4":
        raise ValueError("imported source or Pydantic version drift")
    observations = [observe(probe, result) for probe, result in zip(PROBES, output["outputs"], strict=True)]
    return {
        "pydantic": output["pydantic"],
        "sources": expected,
        "results": observations,
        "totals": dict(sorted(Counter(row["observation"] for row in observations).items())),
    }


def build_report(vla_root: Path, scratch: Path, repo: Path = ROOT) -> dict:
    if version("pydantic") != "2.10.4":
        raise RuntimeError("run in the isolated pinned backend environment")
    p18 = execute_profile(pinned_p18(vla_root), scratch)
    f = execute_profile(pinned_f(repo), scratch)
    return {
        "scope": "strict study scope on independently authored public synthetic questions",
        "n": len(PROBES),
        "count_by_intent": dict(sorted(Counter(probe.intent for probe in PROBES).items())),
        "p18": {"webroot_sha256": BUNDLE, "bundle_files_verified": 309, "git_sha": P18, **p18},
        "foundation": {"git_sha": FOUNDATION, **f},
        "comparison": [
            {"id": old["id"], "p18_kind": old["kind"], "f_kind": new["kind"]}
            for old, new in zip(p18["results"], f["results"], strict=True)
            if old["kind"] != new["kind"] or old["legal_query"] != new["legal_query"]
        ],
        "limitations": [
            "Classifier only. The test does not start the web server or the model.",
            "Designed examples and route expectations, without adjudicated legal answers or random sampling.",
            "These cases can reproduce a mechanism on new inputs. They do not establish its prevalence or reproduce a historical question.",
            "A changed Foundation classification does not establish the quality of retrieval, reasoning or generated answers.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vla_root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = build_report(args.vla_root, args.output.parent)
    with args.output.open("x", encoding="utf-8", newline="\n") as sink:
        json.dump(report, sink, ensure_ascii=False, indent=2)
        sink.write("\n")
    for name in ("p18", "foundation"):
        print(name, json.dumps(report[name]["totals"], sort_keys=True))


if __name__ == "__main__":
    main()
