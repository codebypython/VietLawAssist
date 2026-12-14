import tempfile
import unittest
from pathlib import Path

from research.v3.unified.modal_t4 import checkpoint_mirror as mirror
from research.v3.unified.modal_t4.controller import digest
class StorageTests(unittest.TestCase):
    def test_mirror_sealed_checkpoint(self):
        with tempfile.TemporaryDirectory() as name:
            temp=Path(name); src=temp/"training"; target=temp/"persistent"
            step=src/"step-000001"; step.mkdir(parents=True)
            (step/"manifest.json").write_bytes(b"record")
            (src/".step-000002.partial").mkdir()
            (src/".step-000002.partial/state.json").write_bytes(b"pending")
            saved=mirror.publish(src,target)
            self.assertEqual(saved,{'step-000001/manifest.json':digest(b'record')})
            self.assertFalse((target/'.step-000002.partial').exists())
            (src/"gpu-probe.json").write_bytes(b'final')
            self.assertEqual(len(mirror.publish(src,target)),2)
            (target/"step-000001/manifest.json").write_bytes(b'changed')
            with self.assertRaises(ValueError):
                mirror.publish(src,target)
