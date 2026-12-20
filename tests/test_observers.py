import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from grid_status import observe,SYSTEM
from guard_events import Journal,MAX_EVENTS

class Bus:
    service="com.victronenergy.vebus.ttyUSB7"
    def __init__(self):
        self.data={(SYSTEM,"/VebusService"):self.service,
                   (SYSTEM,"/Ac/ActiveIn/Source"):1,
                   (self.service,"/Ac/ActiveIn/Connected"):1,
                   (self.service,"/Alarms/GridLost"):0}
    def get(self,s,p,timeout): return self.data[(s,p)]

class TestGrid(unittest.TestCase):
    def test_grid(self):
        self.assertEqual(observe(Bus()),"grid")
    def test_grid_loss_vs_disconnected(self):
        b=Bus()
        b.data[b.service,"/Ac/ActiveIn/Connected"]=0
        self.assertEqual(observe(b),"island")
        b.data[b.service,"/Alarms/GridLost"]=2
        self.assertEqual(observe(b),"lost")
        b.data[b.service,"/Ac/ActiveIn/Connected"]=1
        self.assertEqual(observe(b),"grid")
    def test_generator(self):
        b=Bus()
        b.data[SYSTEM,"/Ac/ActiveIn/Source"]=2
        self.assertEqual(observe(b),"generator")
    def test_missing_dbus_is_unknown(self):
        b=Bus()
        del b.data[b.service,"/Ac/ActiveIn/Connected"]
        self.assertEqual(observe(b),"unknown")

class TestJournal(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.p=Path(self.temp.name)/"events.json"
        self.j=Journal(self.p)
        self.g=SimpleNamespace(status="NORMAL",active=None,simulated=False)
    def test_transitions_persist_and_no_repeat(self):
        self.j.update(self.g,"grid")
        initial=len(self.j.data["events"])
        self.g.active={"reason":"low SOC"}
        self.g.status="PROTECTION ACTIVE"
        self.j.update(self.g,"grid")
        stamp=self.j.data["last_protection"]
        self.assertTrue(stamp)
        self.j=Journal(self.p)
        self.j.update(self.g,"grid")
        self.assertEqual(len(self.j.data["events"]),initial+1)
        self.g.status="PROTECTION ACTIVE: recovery 10/60s"
        self.j.update(self.g,"grid")
        self.assertEqual(len(self.j.data["events"]),initial+1)
        self.j.update(self.g,"lost")
        self.g.active=None
        self.g.status="RELEASED"
        self.j.update(self.g,"grid")
        self.assertEqual(self.j.data["last_protection"],stamp)
        self.assertIn("Schutz beendet",[r["title"] for r in self.j.data["events"]])
    def test_manual_release_has_distinct_event(self):
        self.g.active={"reason":"low SOC"}
        self.g.status="PROTECTION ACTIVE"
        self.j.update(self.g,"grid")
        self.g.active=None
        self.g.status="MANUAL RELEASED"
        self.g.manual_result="restored -1 W"
        self.j.update(self.g,"grid")
        self.assertEqual(self.j.data["events"][-1]["title"],"Manuelle Freigabe")
        self.assertIn("-1 W",self.j.data["events"][-1]["message"])
        self.assertEqual(self.j.data["events"][-1]["level"],"WARN")
        count=len(self.j.data["events"])
        self.j.update(self.g,"grid")
        self.assertEqual(len(self.j.data["events"]),count)

    def test_bounded(self):
        for i in range(MAX_EVENTS+5):
            self.j.update(self.g,"grid" if i%2 else "island")
        self.assertEqual(len(json.loads(self.p.read_text())["events"]),MAX_EVENTS)
    def test_damaged_journal_not_overwritten(self):
        self.p.write_text("invalid")
        j=Journal(self.p)
        j.update(self.g,"grid")
        self.assertEqual(self.p.read_text(),"invalid")
    def test_simulation_no_real_protection_timestamp(self):
        self.g.simulated=True
        self.g.status="SIMULATION: would limit ESS to 0 W"
        self.j.update(self.g,"grid")
        self.assertEqual(self.j.data["last_protection"],"")

if __name__=="__main__": unittest.main()
