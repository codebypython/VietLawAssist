from datetime import date

import pytest

from research.v3.knowledge.families import validate_history
from research.v3.knowledge.inventory import authorize
from research.v3.knowledge.recovery import load_json
from research.v3.knowledge.tokens import MaskedExample, pad_example


@pytest.mark.parametrize("key", ["graph", "source_group", "variant_root"])
def test_history_normalization_after_append(key):
    previous = dict(family_id="f1", source_group="s1", graph="tình huống",
                    variant_root="q1", split="development")
    new = dict(family_id="f2", source_group="s2", graph="khác",
               variant_root="q2", split="train")
    new[key] = previous[key].upper() + "!"
    with pytest.raises(ValueError):
        validate_history([previous], [previous, new])


def test_padding_keeps_loss_slice():
    item = MaskedExample((100, 1, 2, 3), (-100, -100, 2, 3), (1,)*4, 2, 3, 2, ())
    for side in ("left", "right"):
        padded = pad_example(item, pad_token=0, size=9, side=side)
        assert padded.labels[padded.prefix_tokens:padded.eos_index + 1] == (2, 3)


def test_exponent_overflow_is_invalid_json_number(tmp_path):
    f = tmp_path / "data.json"
    f.write_bytes(b'{"cost":1e999}')
    with pytest.raises(ValueError):
        load_json(f)


@pytest.mark.parametrize("bad", [False, 0, "", "20261215", [], {}])
def test_grant_malformed_boundary(bad):
    rights = {"read": {"scope": ["meta"], "status": "ALLOWED",
                       "evidence_ids": ["a"], "valid_until_exclusive": bad}}
    assert not authorize(rights, ("read",), "meta", on_date=date(2026, 12, 14))

def test_resume_checks_owner_changes_and_all_locked_wheels(tmp_path):
    from research.v3.knowledge.recovery import check_git_paths, check_environment, digest, publish
    check_git_paths(["research/v3/knowledge/internal.py", "engine/tests/v3_knowledge/test_x.py"])
    for p in ["engine/app/other.py", "research/v3/knowledge/../other", "engine/tests/v3_knowledgeX/a"]:
        with pytest.raises(ValueError):
            check_git_paths([p])
    folder = tmp_path / "wheels"
    folder.mkdir()
    wheel = folder / "trial.whl"
    wheel.write_bytes(b"abc")
    req = tmp_path / "requirements.txt"
    req.write_bytes(f"demo==1 --hash=sha256:{digest(wheel)}\n".encode())
    manifest = {"wheels": [{"name": "demo", "version": "1", "filename": "trial.whl",
                            "bytes": 3, "sha256": digest(wheel)}],
                "requirements_sha256": digest(req)}
    publish(tmp_path / "environment.json", manifest)
    check_environment(tmp_path)
    wheel.write_bytes(b"abd")
    with pytest.raises(ValueError):
        check_environment(tmp_path)
    wheel.write_bytes(b"abc")
    req.write_bytes(req.read_bytes().replace(b"==1", b"==2"))
    with pytest.raises(ValueError):
        check_environment(tmp_path)
