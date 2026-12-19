import logging
from pathlib import Path
import tempfile
import unittest
from dataclasses import replace
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from battery_guard import BatteryPolicy, Config, Guard, State

logging.disable(logging.CRITICAL)

class FakeBus:
    def __init__(self, value=-1):
        self.value = value
        self.writes = []
        self.fail_write = False
    def limit(self):
        return self.value
    def set_limit(self, value):
        self.writes.append(value)
        if self.fail_write:
            raise OSError("fake failure")
        self.value = value

class TestGuard(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = State(Path(self.temp.name) / "state.json")
        self.db = FakeBus()
        self.g = Guard(self.db, self.store)
        self.cfg = Config(True, False,
            {"Pylontech": BatteryPolicy(True,20,25),
             "Daly": BatteryPolicy(True,20,25)}, 5,60,True,15)
    def step(self, p, d, now=0, cfg=None):
        self.g.step(cfg or self.cfg, {"Pylontech":p,"Daly":d}, now)
    def test_normal(self):
        self.step(88,99.2)
        self.assertEqual(self.db.writes,[])
        self.assertIsNone(self.store.load())
    def test_trigger_and_recover_with_hysteresis(self):
        self.step(20,80)
        self.assertEqual(self.db.writes,[0])
        self.assertEqual(self.store.load()["previous_discharge_limit"],-1)
        self.step(24,80,10)
        self.step(25,80,20)
        self.step(25,80,79)
        self.assertEqual(self.db.value,0)
        self.step(25,80,80)
        self.assertEqual(self.db.writes,[0,-1])
        self.assertIsNone(self.store.load())
    def test_debug_no_writes(self):
        debug = replace(self.cfg,debug=True)
        self.step(5,80,0,debug)
        self.assertTrue(self.g.simulated)
        self.step(30,80,5,debug)
        self.step(30,80,65,debug)
        self.assertFalse(self.g.simulated)
        self.assertEqual(self.db.writes,[])
        self.assertIsNone(self.store.load())
    def test_restart_recovers_saved_previous_value(self):
        self.db.value = 1400
        self.step(15,80)
        self.g = Guard(self.db,self.store)
        self.step(35,80,0)
        self.step(35,80,59)
        self.assertEqual(self.db.value,0)
        self.step(35,80,60)
        self.assertEqual(self.db.value,1400)
    def test_communication_fault(self):
        self.step(None,80)
        self.assertEqual(self.db.value,0)
        self.step(None,80,60)
        self.assertIsNotNone(self.store.load())
    def test_aborted_recovery(self):
        self.step(10,80)
        self.step(25,80,5)
        self.step(24,80,60)
        self.step(25,80,65)
        self.step(25,80,100)
        self.assertEqual(self.db.value,0)
        self.step(25,80,125)
        self.assertEqual(self.db.value,-1)
    def test_disable_while_active_keeps_hold(self):
        self.step(10,80)
        self.step(10,80,5,replace(self.cfg,enabled=False,debug=True))
        self.assertEqual(self.db.value,0)
        self.assertIsNotNone(self.store.load())
    def test_saved_zero_stays_zero(self):
        self.db.value = 0
        self.step(10,80)
        self.step(25,80,5)
        self.step(25,80,65)
        self.assertEqual(self.db.value,0)
        self.assertIsNone(self.store.load())
    def test_write_failure_preserves_state(self):
        self.db.fail_write = True
        with self.assertRaises(OSError):
            self.step(10,80)
        self.assertEqual(self.store.load()["previous_discharge_limit"],-1)
        self.db.fail_write = False
        self.g = Guard(self.db,self.store)
        self.step(10,80,5)
        self.assertEqual(self.db.value,0)
    def test_external_change_during_hold_is_reasserted(self):
        self.step(10,80)
        self.db.value = 1000
        self.step(11,80,5)
        self.assertEqual(self.db.value,0)
    def test_invalid_thresholds_do_not_release(self):
        self.step(10,80)
        bad = replace(self.cfg,policies={"Pylontech":BatteryPolicy(True,30,20),
                                     "Daly":BatteryPolicy(True,20,25)})
        self.step(80,80,100,bad)
        self.assertEqual(self.db.value,0)
    def test_bad_state_rejected(self):
        self.store.path.write_text("invalid json")
        with self.assertRaises(ValueError):
            Guard(self.db,self.store)
        self.assertEqual(self.db.writes,[])

if __name__ == "__main__":
    unittest.main()
