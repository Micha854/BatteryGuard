import json
from pathlib import Path
import tempfile
import unittest
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from batteryguard_vrm import (evaluate, validate_instance, create_device,
                              write_status, read_source, SERVICE, INSTANCE)
from unittest.mock import patch

class TestSignal(unittest.TestCase):
    def setUp(self):
        self.data={"schema":1,"pid":123,"monotonic":100.0,"interval":5,
                   "guard_active":False,"status":"NORMAL","simulated":False}
    def state(self, hold=False, limit=None, now=104, alive=True):
        return evaluate(self.data,now,lambda pid:alive,hold,limit)[0]
    def test_user_limit_zero_not_guard(self):
        self.assertEqual(self.state(limit=0),0)
    def test_real_hold(self):
        self.data.update(guard_active=True,status="PROTECTION ACTIVE")
        self.assertEqual(self.state(True,0),1)
    def test_active_hold_not_confirmed(self):
        self.data.update(guard_active=True,status="ERROR: protection could not be confirmed")
        self.assertIsNone(self.state(True,1500))
        self.assertIsNone(self.state(True,None))
    def test_debug_simulation(self):
        self.data.update(simulated=True,status="SIMULATION: would limit ESS to 0 W")
        self.assertEqual(self.state(False,0),0)
    def test_real_hold_even_if_debug_toggled(self):
        self.data.update(simulated=False,guard_active=True,status="PROTECTION ACTIVE")
        self.assertEqual(self.state(True,0),1)
    def test_release_race_is_unknown(self):
        self.data.update(guard_active=True,status="PROTECTION ACTIVE")
        self.assertIsNone(self.state(False,0))
        self.data.update(guard_active=False,status="RELEASED")
        self.assertEqual(self.state(False,0),0)
        self.assertIsNone(self.state(True,0))
    def test_dead_or_stale(self):
        self.assertIsNone(self.state(alive=False))
        self.assertIsNone(self.state(now=130))
    def test_failure_is_not_false_clear(self):
        self.data["status"]="ERROR: configuration or D-Bus error"
        self.assertIsNone(self.state())
    def test_corrupt_record_boolean(self):
        self.data["guard_active"]=1
        self.assertIsNone(self.state(True,0))

class TestReadSource(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source=Path(self.temp.name)/"status.json"
        self.hold=Path(self.temp.name)/"state.json"
        self.source.write_text(json.dumps({"schema":1,"pid":123,"monotonic":100.0,
                            "interval":5,"guard_active":True,"status":"PROTECTION ACTIVE"}))
        self.hold.write_text(json.dumps({"schema":1,"guard_active":True}))
    def read(self,limit):
        with patch("batteryguard_vrm.time.monotonic",return_value=104), patch("batteryguard_vrm.process_alive",return_value=True):
            return read_source(lambda service,path:limit,self.source,self.hold)[0]
    def test_confirmed(self):
        self.assertEqual(self.read(0.0),1)
    def test_missing_state_while_heartbeat_active(self):
        self.hold.unlink()
        self.assertIsNone(self.read(0.0))
    def test_invalid_limit_not_confirmed(self):
        self.assertIsNone(self.read([]))
        self.assertIsNone(self.read(float("nan")))
    def test_corrupt_state_not_normal(self):
        self.hold.write_text("invalid")
        self.assertIsNone(self.read(0.0))

class TestInstance(unittest.TestCase):
    def test_distinct_classes_impossible_to_collide(self):
        validate_instance(["com.victronenergy.battery.foo","com.victronenergy.digitalinputs"],
                          lambda *args:INSTANCE)
    def test_collision(self):
        with self.assertRaises(RuntimeError):
            validate_instance(["com.victronenergy.digitalinput.input_1"],lambda *a:INSTANCE)
    def test_other_instance(self):
        validate_instance(["com.victronenergy.digitalinput.input_1"],lambda *a:1)
    def test_unknown_instance(self):
        with self.assertRaises(RuntimeError):
            validate_instance(["com.victronenergy.digitalinput.input_1"],lambda *a:None)
    def test_duplicate_service(self):
        with self.assertRaises(RuntimeError):
            validate_instance([SERVICE],lambda *a:INSTANCE)
        validate_instance([SERVICE],lambda *a:INSTANCE,True)

class FakeService:
    def __init__(self,name,bus,register):
        self.name=name
        self.fields={}
        self.registered=False
    def add_path(self,path,value,writeable):
        self.fields[path]=(value,writeable)
    def register(self):
        self.registered=True

class TestExports(unittest.TestCase):
    def test_virtual_and_read_only_no_local_alarm(self):
        svc=create_device(FakeService,None,1)
        self.assertTrue(svc.registered)
        self.assertEqual(svc.name,SERVICE)
        self.assertEqual(svc.fields["/State"],(1,False))
        self.assertEqual(svc.fields["/Alarm"],(0,False))
        self.assertEqual(svc.fields["/Settings/AlarmSetting"],(0,False))
        self.assertEqual(svc.fields["/Type"],(10,False))
        self.assertTrue(all(not v[1] for v in svc.fields.values()))
    def test_no_data_not_false_clear(self):
        svc=create_device(FakeService,None,None)
        self.assertEqual(svc.fields["/State"],(None,False))
        self.assertEqual(svc.fields["/Connected"],(0,False))
    def test_optional_status_json(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"vrm.json"
            write_status(True,1,"active",True,p)
            data=json.loads(p.read_text())
            self.assertEqual(data["state"],1)
            self.assertTrue(data["registered"])
if __name__=="__main__": unittest.main()
