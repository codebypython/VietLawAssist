import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from research.v3.unified.modal_t4 import controller as ctl


class TestController(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.tag = 'a'*32
        self.job = ctl.make_job("vla-modal-20261214203500", "C4", "probe", 1800, self.tag, 1797255300)
        self.runner = self.root / 'runner.py'
        self.runner.write_bytes(b"testing")
        self.result = self.root / 'result'

    def test_probe_budget_and_device(self):
        self.assertEqual(self.job['deadline_unix'], 1797257100)
        self.assertEqual(self.job['source_sha256'], ctl.source_pin())
        self.assertEqual(self.job['bundle_sha256'], ctl.BUNDLE_PIN)
        self.assertEqual(self.job['lock_sha256'], ctl.LOCK_PIN)
        self.assertEqual(ctl.file_sha(ctl.RUNNER), ctl.RUNNER_PIN)
        for a,b,c,d in [
            ('/bad','C4','probe',1800),('vla-modal-20261214','C3','probe',1800),
            ('vla-modal-20261214','C4','probe',18000),('vla-modal-20261214','C2','train',7200),
            ('vla-modal-20261214','C4','train',99999),('vla-modal-20261214','C3','train',-1)]:
            with self.subTest(case=a), self.assertRaises(ValueError):
                ctl.make_job(a,b,c,d,self.tag,1797255300)

    def test_rpc_identity(self):
        meta = dict(job_sha256=ctl.digest(ctl.canonical_json(self.job)),app_id='ap-xx',
                    task_id='ta-xxxx', owner_tag=self.tag,runner_sha256=ctl.file_sha(self.runner),
                    success=True,files={'gpu-probe.json':ctl.file_sha(self.runner)})
        ctl.verify_rpc(meta,self.job,'ap-xx',ctl.file_sha(self.runner))
        for field,bad in [('app_id','ap-diff'),('job_sha256','f'*64),('task_id','none'),
                 ('runner_sha256','f'*64),('owner_tag','bad'),('success',False),
                 ('files',{}),('files',{'gpu-probe.json':'x'}),('files',{'../gpu-probe.json':'a'*64})]:
            with self.subTest(case=field), self.assertRaises(ValueError):
                ctl.verify_rpc(dict(meta,**{field:bad}),self.job,'ap-xx',ctl.file_sha(self.runner))

    def test_immutable_download_including_retry(self):
        fake=Mock()
        fake.read_file_into_fileobj.side_effect=lambda p,f: f.write(b'test')
        files={'gpu-probe.json':ctl.digest(b'test'),'step-000001/metadata.json':ctl.digest(b'test')}
        for i in range(2):
            ctl.download(fake,"job-x",self.result,files)
        self.assertEqual(fake.read_file_into_fileobj.call_count,2)
        self.assertEqual((self.result / "gpu-probe.json").read_bytes(),b'test')
        with self.assertRaises(ValueError):
            ctl.download(fake,'job-x',self.result,{'gpu-probe.json':ctl.digest(b'fake')})
        for name in ('../path','step-000001/../bad','\\win','x:y','/absolute','step-1/x//y','step-000002/foo!', 'NUL.json', 'state.json.'):
            with self.assertRaises(ValueError):
                ctl.download(fake, "job-x", self.result,{name:'a'*64})
        with self.assertRaises(ValueError):
            ctl.download(fake,'job-x', self.result, {'bad.json':'b'*64})
        self.assertFalse((self.result/'bad.json').exists())

    def test_stale_or_wrong_provider_refused(self):
        ctl.check_profile(ctl.WORKSPACE,ctl.ENVIRONMENT)
        for name,env in [('kien1152005','main'),(ctl.WORKSPACE,'main'),('else',ctl.ENVIRONMENT)]:
            with self.assertRaises(ValueError):
                ctl.check_profile(name,env)
        with self.assertRaises(ValueError):
            ctl.verify_job(self.job,1797257200)
        with self.assertRaises(ValueError):
            ctl.verify_job(dict(self.job, seed=42),1797255301)
        with self.assertRaises(ValueError):
            ctl.verify_job(dict(self.job, deadline_unix=1797257701),1797255301)

    def test_enforce_d80_and_probe_gates(self):
        job=ctl.make_job('vla-modal-20261214203500','C3','train',7200,self.tag,1797255300)
        with self.assertRaises(ValueError):
            ctl.verify_gates(job, None, None, bundle=None, wheel_lock=None)
        with self.assertRaises(ValueError):
            ctl.verify_gates(self.job, None, None, bundle=None, wheel_lock=None)
        with self.assertRaises(FileExistsError):
            ctl.save(self.runner,{"data":True})

    def test_sdk_offline(self):
        modal = pytest.importorskip("modal")
        app, fn, volume = ctl.resources(modal, self.tag, 1800, bundle=self.runner, wheel_lock=self.runner)
        self.assertIn('train_one',app.registered_functions)
        self.assertEqual(app.name,'vla-train-'+self.tag)
