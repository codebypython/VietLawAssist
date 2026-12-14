"""Extend the pinned local 029 client with source bindings for two additional answers."""
from hashlib import sha256
import json

from . import course_holidays, evidence_web, labor_history, labor_web
from .recovery import checked_path, check_files, digest, load_json, no_links, require, verify

BASE = "4a502bffbde428acb01e2d90be842a3b5263381d78fea83ee74f9abad1f8389f"
DIST_PIN = "c5c1a0fac6c3e242fe571818691dd5692deea075057027de1c0d6ddfd7a5a091"
EXAMPLES = (
    "Mức lương làm thêm giờ theo khoản 2 Điều 98 BLLĐ 2019 là bao nhiêu?",
    "Nếu ngày nghỉ lễ trùng với Chủ nhật thì người lao động luôn được nghỉ bù vào ngày làm việc kế tiếp. Đúng hay sai?",
)


def runtime(home):
    dist = checked_path(home, "runtime-030/dist/index.html").parent
    require(evidence_web.fingerprint(evidence_web.inventory(dist)) == DIST_PIN, "React 030 changed")
    return dist


def extended_catalog():
    sources = labor_web._make_catalog()
    existing = json.loads(sources.splitlines()[1].split(" = ", 1)[1][:-1])
    for query in EXAMPLES:
        proof = course_holidays.parse(query)
        require(course_holidays.valid(proof) and proof.body not in existing, "invalid rule extension")
        label = proof.label
        answer = (label + "\n\n" + proof.body).strip()
        hashes = {"standalone:" + label: sha256(answer.encode()).hexdigest()}
        if label:
            for i in range(1, 21):
                section = f"### Câu {i} — {label}\n\n{proof.body}"
                hashes[f"sheet:{i}:{label}"] = sha256(section.encode()).hexdigest()
        existing[proof.body] = dict(units=list(proof.units), hashes=hashes)
    return existing


def catalog_source():
    prefix = labor_web._make_catalog().split(" = {", 1)[0]
    return prefix + " = " + json.dumps(extended_catalog(), ensure_ascii=False, sort_keys=True,
                                       separators=(",", ":")) + ";\n"


def prepare(home, workspace):
    verify(workspace, home.parent)
    prior = checked_path(home, labor_web.MANIFEST)
    require(digest(prior) == BASE and labor_history.verified(home), "029 input mismatch")
    labor_web.runtime(home)
    manifest = load_json(prior)
    check_files(home.parent, manifest["files"])
    target = home / "runtime-030/source"
    no_links(target)
    require(not target.exists(), "030 source exists")
    start = "03-knowledge/runtime-029/source/"
    for row in manifest["files"]:
        if not row["path"].startswith(start):
            continue
        rel = row["path"][len(start):]
        original = checked_path(home.parent, row["path"])
        data = original.read_bytes()
        require(sha256(data).hexdigest() == row["sha256"], "changed source")
        if rel == "src/context/labor-catalog.ts":
            require(data == labor_web._make_catalog().encode(), "unexpected prior catalog")
            data = catalog_source().encode()
        path = target / rel
        no_links(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(data)
    return target
