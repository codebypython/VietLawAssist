import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
MANAGED = HERE.parents[1] / "tools" / "vla_runs" / "managed_pytest.py"
FAKE = '''
import os, pathlib, sys
args = sys.argv[1:]
temp = pathlib.Path(args[args.index("--basetemp") + 1])
temp.mkdir()
(temp / "fixture.db").write_bytes(b"scratch")
proc = pathlib.Path(os.environ["TMP"])
assert proc == pathlib.Path(os.environ["TEMP"]) == pathlib.Path(os.environ["TMPDIR"])
(proc / "fixture.db").write_bytes(b"process scratch")
evidence = pathlib.Path(os.environ["VLA_QA_EVIDENCE_DIR"])
(evidence / "retained.txt").write_text("important")
if "junction" in args:
    import subprocess
    outside = evidence / "outside"
    outside.mkdir()
    (outside / "retained.txt").write_text("keep")
    if os.name == "nt":
        subprocess.run(["cmd.exe", "/c", "mklink", "/J", str(temp / "link"), str(outside)], check=True)
    else:
        (temp / "link").symlink_to(outside, target_is_directory=True)
if "checkpoint" in args:
    (temp / "adapter_model.safetensors").write_bytes(b"checkpoint")
if "xcrash" in args:
    sys.exit(3)
xml = pathlib.Path(args[args.index("--junitxml") + 1])
if "junk" in args:
    xml.write_text("<testsuite")
elif "not-run" in args:
    xml.write_text('<testsuite tests="0"/>')
else:
    xml.write_text('<testsuites><testsuite tests="1"><testcase name="test_a"/></testsuite></testsuites>')
print("test worker finished cleanly")
sys.exit(1 if "test-fail" in args else 0)
'''

class LifecycleTest(unittest.TestCase):
    def setUp(self):
        self.fixture = tempfile.TemporaryDirectory(prefix="vla-lifecycle-test-")
        self.addCleanup(self.fixture.cleanup)
        self.root = Path(self.fixture.name)
        self.run_dir = self.root / "output"
        self.run_dir.mkdir()
        self.fixture_script = self.root / "fake.py"
        self.fixture_script.write_text(FAKE)
        (self.run_dir / "source.tar").write_bytes(b"original source")
        (self.run_dir / "temp").mkdir()
        (self.run_dir / "temp" / "previous.db").write_bytes(b"previous fixture")

    def managed(self, *args, output=None):
        return subprocess.run(
            [sys.executable, "-B", str(MANAGED), "--output", str(output or self.run_dir),
             "--", "-B", str(self.fixture_script), *args],
            capture_output=True, text=True,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        )

    def receipt(self):
        return json.loads((self.run_dir / "pytest-lifecycle.json").read_text())

    def check_regular(self, result, expected):
        self.assertEqual(result.returncode, expected, result.stderr)
        data = self.receipt()
        self.assertEqual(data["test_exit_code"], expected)
        self.assertEqual(data["scratch_cleanup"], "removed")
        self.assertFalse(Path(data["scratch"]).exists())
        self.assertTrue((self.run_dir / "junit.xml").is_file())
        self.assertIn("finished cleanly", (self.run_dir / "pytest.log").read_text())
        self.assertEqual((self.run_dir / "retained.txt").read_text(), "important")
        self.assertEqual((self.run_dir / "temp" / "previous.db").read_bytes(), b"previous fixture")
        self.assertEqual((self.run_dir / "source.tar").read_bytes(), b"original source")

    def test_protect_training_outputs_and_logs(self):
        from tools.vla_runs.managed_pytest import inspect_scratch

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            for name in ("adapter_model.bin", "runs.log", "trainer_state.json", "weights.gguf"):
                (p / name).touch()
            _, protected = inspect_scratch(p, p.stat())
            self.assertEqual(protected, {"adapter_model.bin", "runs.log", "trainer_state.json", "weights.gguf"})

    def test_pass_cleanup(self):
        self.check_regular(self.managed(), 0)

    def test_failure_keeps_evidence_and_exit_code(self):
        self.check_regular(self.managed("test-fail"), 1)

    def test_missing_junit_retains_scratch(self):
        result = self.managed("xcrash")
        self.assertEqual(result.returncode, 3, result.stderr)
        data = self.receipt()
        self.assertEqual(data["scratch_cleanup"], "retained_incomplete")
        self.assertTrue((Path(data["scratch"]) / "fixtures" / "fixture.db").is_file())
        self.assertEqual((self.run_dir / "retained.txt").read_text(), "important")

    def test_unsafe_junction_retains_scratch_and_target(self):
        result = self.managed("junction")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(self.receipt()["scratch_cleanup"], "retained_unsafe")
        self.assertEqual((self.run_dir / "outside" / "retained.txt").read_text(), "keep")

    def test_checkpoint_retains_scratch(self):
        result = self.managed("checkpoint")
        self.assertEqual(result.returncode, 2, result.stderr)
        data = self.receipt()
        self.assertEqual(data["scratch_cleanup"], "retained_evidence")
        self.assertTrue((Path(data["scratch"]) / "fixtures" / "adapter_model.safetensors").is_file())

    def test_invalid_junit_retains_scratch(self):
        result = self.managed("junk")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(self.receipt()["scratch_cleanup"], "retained_incomplete")

    def test_no_tests_retain_scratch(self):
        result = self.managed("not-run")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(self.receipt()["scratch_cleanup"], "retained_incomplete")

    def test_reserved_argument_rejected_before_scratch(self):
        with tempfile.TemporaryDirectory(dir=self.root) as external:
            keep = Path(external) / "pointer.txt"
            keep.write_text("stays")
            result = self.managed("--basetemp=" + external)
            self.assertEqual(result.returncode, 2)
            self.assertFalse((self.run_dir / "pytest.log").exists())
            self.assertEqual(keep.read_text(), "stays")

    def test_existing_log_rejected_without_overwriting(self):
        log = self.run_dir / "pytest.log"
        log.write_text("original")
        result = self.managed()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(log.read_text(), "original")

    def test_concurrent_use_of_output_rejected(self):
        args = [sys.executable, "-B", str(MANAGED), "--output", str(self.run_dir),
                "--", "-B", str(self.fixture_script)]
        jobs = [subprocess.Popen(args) for _ in range(2)]
        self.assertEqual(sorted(p.wait(timeout=12) for p in jobs), [0, 2])
        self.assertEqual(self.receipt()["scratch_cleanup"], "removed")

    def test_output_ancestor_junction_rejected(self):
        path = self.root / "outside"
        path.mkdir()
        (path / "protected.txt").write_text("untouched")
        linked = self.root / "alias"
        if os.name == "nt":
            subprocess.run(["cmd.exe", "/c", "mklink", "/J", str(linked), str(path)],
                           capture_output=True, check=True)
        else:
            linked.symlink_to(path, target_is_directory=True)
        result = self.managed(output=linked / "new")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse((path / "new").exists())
        self.assertEqual((path / "protected.txt").read_text(), "untouched")

if __name__ == "__main__":
    unittest.main()
