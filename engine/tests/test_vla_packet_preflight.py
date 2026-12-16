import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from tools.vla_runs.packet_preflight import ChangedInputs, InvalidEvidence, check_matrix

REV = "1" * 40
STAGE = "2" * 64
CONTROLS = "3" * 64
DISPATCH = "4" * 64
REFERENCE = "5" * 64
CP = "6" * 64
TRAIN = "7" * 64
SCHEMA = "vla-colab-d80-packet/2"
LABELS = ("C2", "C3-84")
ADAPTER_NAMES = ("adapter/adapter_config.json", "adapter/adapter_model.safetensors")


def encode(obj):
    return json.dumps(obj, sort_keys=True).encode("utf-8")


def digest(value):
    return hashlib.sha256(value).hexdigest()


def put(path, content):
    path.write_bytes(encode(content))
    return digest(path.read_bytes())


def make_matrix(root, *, mixed=False, escape=False):
    sources = dict(code_commit=REV, stage_sha256=STAGE, dispatch_sha256=DISPATCH, reference_worker_sha256=REFERENCE)
    matrix = dict(revision=REV, stage_manifest_sha256=STAGE, controls_sha256=CONTROLS, packets={},
                  packet_indexes={}, byte_verified_common_members=1, acceptance_evidence=False)
    for position, label in enumerate(LABELS):
        directory = root / "approved-1111111" / ("c2-first" if not position else "step-84")
        directory.mkdir(parents=True)
        members = {"runner.py": b"same" if not mixed or not position else b"different"}
        adapter = None
        if position:
            members.update(dict(zip(ADAPTER_NAMES, [b"config", b"tiny weights"])))
            adapter = dict(label=label, step=84, checkpoint_sha256=CP, training_receipt_sha256=TRAIN,
                           identity=dict(adapter_config_sha256=digest(b"config"), adapter_sha256=digest(b"tiny weights")))
        manifest = dict(schema=SCHEMA, label=label, adapter=adapter, sources=sources, controls_sha256=CONTROLS,
                        dependency_lock_sha256={"gateway-lock.txt": "8"*64}, dispatch_projection_sha256="9"*64,
                        acceptance_evidence=False,
                        files={name: dict(sha256=digest(data),size=len(data)) for name,data in members.items()})
        raw = encode(manifest)
        filename = f"vla-d80-p4-1111111-{label}.zip"
        archive = directory / filename
        with ZipFile(archive, "x") as out:
            for name,data in sorted({"packet.json": raw, **members}.items()):
                out.writestr(name, data)
            expanded = sum(i.file_size for i in out.infolist())
        row = dict(adapter=adapter, archive=filename, archive_sha256=digest(archive.read_bytes()),
                   packet_sha256=digest(raw), files=len(members), bytes=archive.stat().st_size)
        index = directory / "build.json"
        matrix["packet_indexes"][directory.name] = put(index, dict(sources=sources, controls_sha256=CONTROLS,
                                                  acceptance_evidence=False, packets={label: row}))
        matrix["packets"][label] = dict(row, archive_relative_path=archive.relative_to(root).as_posix(),
                                        index_relative_path=index.relative_to(root).as_posix(),
                                        shared_members=1, expanded_bytes=expanded)
    if escape:
        matrix["packets"]["C2"]["archive_relative_path"] = "../outside.zip"
    first = "print('fixture')"
    notebook = root / "notebook.ipynb"
    matrix["notebook"] = dict(file=notebook.name, first_cell_sha256=digest(first.encode("utf8")),
                              sha256=put(notebook, dict(cells=[dict(cell_type="code", source=[first])])))
    selected = root / "matrix-ready.json"
    return selected, put(selected, matrix)


class PacketPreflightTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name)

    def verify(self, catalog, **opts):
        args = dict(revision=REV, stage=STAGE, controls=CONTROLS, labels=LABELS)
        args.update(opts)
        return check_matrix(*catalog, **args)

    def test_verified_in_place(self):
        catalog = make_matrix(self.root)
        out = self.verify(catalog, expected_checkpoints={"C3-84":CP}, expected_members={"runner.py":digest(b"same")})
        self.assertEqual(out["status"], "reuse")
        self.assertEqual(len(out["packets"]), 2)
        self.assertEqual(out["new_archive_bytes"], 0)
        self.assertGreater(out["rebuild_copy_bytes"], 0)
        self.assertEqual(len(list(self.root.rglob("*.zip"))), 2)

    def test_intended_changes_are_explicit(self):
        catalog = make_matrix(self.root)
        for change in ({"revision":"a"*40}, {"stage":"a"*64}, {"controls":"a"*64},
                       {"expected_checkpoints":{"C3-84":"a"*64}}, {"expected_members":{"runner.py":"b"*64}},
                       {"labels":("C4-112",)}):
            with self.subTest(change=change), self.assertRaises(ChangedInputs):
                self.verify(catalog, **change)

    def test_observed_tampering_has_separate_result(self):
        catalog = make_matrix(self.root)
        p = self.root / "approved-1111111/step-84/vla-d80-p4-1111111-C3-84.zip"
        p.write_bytes(p.read_bytes() + b"changed")
        with self.assertRaises(InvalidEvidence):
            self.verify(catalog)

    def test_index_bytes_are_pinned(self):
        catalog = make_matrix(self.root)
        p = self.root / "approved-1111111/step-84/build.json"
        p.write_bytes(p.read_bytes() + b" ")
        with self.assertRaises(InvalidEvidence):
            self.verify(catalog)

    def test_notebook_bytes_are_pinned(self):
        catalog = make_matrix(self.root)
        p = self.root / "notebook.ipynb"
        p.write_bytes(p.read_bytes() + b" ")
        with self.assertRaises(InvalidEvidence):
            self.verify(catalog)

    def test_bad_path(self):
        catalog = make_matrix(self.root, escape=True)
        with self.assertRaises(InvalidEvidence):
            self.verify(catalog)

    def test_controlled_experiment_requires_common_members(self):
        catalog = make_matrix(self.root, mixed=True)
        with self.assertRaises(InvalidEvidence):
            self.verify(catalog)

    def test_authoritative_catalog_itself_is_pinned(self):
        p, _ = make_matrix(self.root)
        with self.assertRaises(InvalidEvidence):
            self.verify((p,"e"*64))

    def test_unchanged_catalog_with_duplicate_key_is_rejected(self):
        p, _ = make_matrix(self.root)
        raw = p.read_bytes()
        tampered = raw[:-1] + b', "revision": "dup"}'
        p.write_bytes(tampered)
        with self.assertRaises(InvalidEvidence):
            self.verify((p,digest(tampered)))


if __name__ == "__main__":
    unittest.main()
