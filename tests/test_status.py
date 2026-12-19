import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from guard_status import publish_status

class TestSnapshot(unittest.TestCase):
    def test_write_and_replace(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'status.json'
            g = SimpleNamespace(status='NORMAL',active=None,simulated=False)
            c = SimpleNamespace(interval=5)
            publish_status(g,c,{'Pylontech':88.0,'Daly':99.1},'v0.30',p)
            self.assertEqual(json.loads(p.read_text())['socs']['Pylontech'],88.0)
            g.active = {'reason':'low'}
            g.status = 'PROTECTION ACTIVE'
            publish_status(g,c,{},'v0.30',p)
            self.assertTrue(json.loads(p.read_text())['guard_active'])
    def test_status_io_failure_does_not_raise(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'file'
            p.write_text('file not directory')
            g = SimpleNamespace(status='NORMAL',active=None,simulated=False)
            publish_status(g,None,{},'v0.30',p/'status.json')
