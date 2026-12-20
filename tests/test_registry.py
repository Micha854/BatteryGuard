import sys
import tempfile
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from battery_guard import Config, Guard, State, BatteryPolicy, read_definitions
from battery_registry import Registry, candidate, discover, identity, key_for, global_definitions, legacy_definitions

P="com.victronenergy.battery.socketcan_can8"
D="com.victronenergy.battery.ttyUSB0"
V="com.victronenergy.battery.aggregator"
B="com.victronenergy.battery.better_pylon"

def meta(name,prod,instance,serial,driver,connection,custom):
    return {"/ProductName":name,"/CustomName":custom,"/ProductId":prod,
            "/DeviceInstance":instance,"/Serial":serial,"/UniqueIdentifier":None,
            "/Mgmt/ProcessName":driver,"/Mgmt/Connection":connection}
class Fake:
    def __init__(self):
        self.devices={
          P:meta("Pylontech battery",45065,512,[],"can-bus-bms","CAN-bus","Pylon Speicher"),
          D:meta("SerialBattery(Daly)",47735,2,"20230329","/opt/victronenergy/dbus-serialbattery/dbushelper.py","Serial /dev/ttyUSB0","DIY Speicher"),
          V:meta("Battery Aggregator",0,1024,None,"/data/BatteryAggregator/battery_service.py","dbus",""),
          B:meta("Virtual Battery",0,1114,None,"/data/BatteryAggregator/battery_service.py","dbus",""),
        }
        self.settings={}
        self.value=-1.0
        self.writes=[]
    def names(self): return list(self.devices)
    def owner(self,s): return s+":owner"
    def metadata(self,s,p): return self.devices[s].get(p)
    def setting_exists(self,p): return p in self.settings
    def read_values(self,defs): return {d["path"]:self.settings[d["path"]] for d in defs}
    def ensure_settings(self,defs):
        for d in defs: self.settings.setdefault(d["path"],d["default"])
        self.read_values(defs)
    def limit(self): return self.value
    def set_limit(self,v):
        self.value=v
        self.writes.append(v)

class TestRegistry(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db=Fake()
        self.path=Path(self.temp.name)/"batteries.json"
        self.defs=read_definitions()

    def init(self,legacy=False):
        if legacy:
            self.db.ensure_settings(legacy_definitions(self.defs))
        self.db.ensure_settings(global_definitions(self.defs))
        r=Registry(self.path)
        c=discover(self.db)
        r.initialize(self.db,self.defs,c)
        r.reconcile(self.db,c)
        return r

    def config(self,r):
        return Config.from_values(self.db.read_values(global_definitions(self.defs)+r.definitions()),r.records)

    def test_virtual_disabled_by_default(self):
        r=self.init()
        self.assertEqual(len(r.records),4)
        self.assertEqual(len(r.rows(self.config(r),{})),4)
        self.assertFalse(any(p.enabled for p in self.config(r).policies.values()))
    def test_virtual_requires_two_explicit_settings(self):
        r=self.init(True)
        k=candidate(self.db,V)["id"]
        base="/Settings/BatteryGuard/Batteries/"+k
        c=self.config(r)
        self.assertTrue(c.policies[k].virtual)
        self.assertFalse(c.policies[k].authorized)
        c.validate()
        self.db.settings[base+"/Enabled"]=1
        with self.assertRaises(ValueError): self.config(r).validate()
        self.db.settings[base+"/AllowVirtual"]=1
        self.config(r).validate()
        for other,p in self.config(r).policies.items():
            if not p.virtual:
                self.db.settings["/Settings/BatteryGuard/Batteries/"+other+"/Enabled"]=0
        with self.assertRaises(ValueError): self.config(r).validate()

    def test_upgrade_v040_preserves_physical_configuration(self):
        r=self.init(True)
        old={k:{field:value for field,value in rec.items() if field!="virtual"}
             for k,rec in r.records.items() if not rec["virtual"]}
        for k,rec in r.records.items():
            if rec["virtual"]:
                for field in ("Enabled","MinSoc","ResumeSoc","AllowVirtual"):
                    self.db.settings.pop("/Settings/BatteryGuard/Batteries/"+k+"/"+field)
        r.save(old)
        p=candidate(self.db,P)["id"]
        self.db.settings["/Settings/BatteryGuard/Batteries/"+p+"/MinSoc"]=23
        r=Registry(self.path)
        r.reconcile(self.db,discover(self.db))
        self.assertEqual(self.config(r).policies[p],BatteryPolicy(True,23,25))
        self.assertEqual(len(r.records),4)
        self.assertFalse(self.config(r).policies[candidate(self.db,V)["id"]].enabled)

    def test_required_virtual_revoked_during_hold(self):
        from dataclasses import replace
        r=self.init(True)
        k=candidate(self.db,V)["id"]
        base="/Settings/BatteryGuard/Batteries/"+k
        self.db.settings[base+"/Enabled"]=1
        self.db.settings[base+"/AllowVirtual"]=1
        c=replace(self.config(r),debug=False,delay=0)
        g=Guard(self.db,State(Path(self.temp.name)/"state.json"))
        socs={key:80 for key in c.policies}
        socs[k]=10
        g.step(c,socs,0)
        self.assertEqual(self.db.value,0)
        self.db.settings[base+"/Enabled"]=0
        self.db.settings[base+"/AllowVirtual"]=0
        socs[k]=80
        g.step(replace(self.config(r),debug=False,delay=0),socs,10)
        self.assertEqual(self.db.value,0)

    def test_ambiguous_virtual_never_bound(self):
        r=self.init(True)
        self.db.devices[V+"_copy"]=dict(self.db.devices[V])
        r.reconcile(self.db,discover(self.db))
        self.assertNotIn(candidate(self.db,V)["id"],r.bindings)

    def test_migration_preserves_thresholds_and_names(self):
        self.db.ensure_settings(legacy_definitions(self.defs))
        self.db.settings["/Settings/BatteryGuard/Pylontech/MinSoc"]=22
        self.db.settings["/Settings/BatteryGuard/Pylontech/ResumeSoc"]=27
        r=self.init()
        cfg=self.config(r)
        k=next(k for k,v in r.records.items() if v["legacy"]=="Pylontech")
        self.assertEqual(cfg.policies[k],BatteryPolicy(True,22,27))
        self.assertEqual(cfg.labels[k],"Pylon Speicher")
    def test_usb_port_change(self):
        r=self.init(True)
        k=next(k for k,v in r.records.items() if v["legacy"]=="Daly")
        new=D.replace("USB0","USB1")
        self.db.devices[new]=self.db.devices.pop(D)
        self.db.devices[new]["/Mgmt/Connection"]="Serial /dev/ttyUSB1"
        r.reconcile(self.db,discover(self.db))
        self.assertEqual(r.bindings[k]["service"],new)
        self.assertTrue(self.config(r).policies[k].enabled)
    def test_disconnect_keeps_registry(self):
        r=self.init(True)
        k=next(k for k,v in r.records.items() if v["legacy"]=="Daly")
        self.db.devices.pop(D)
        r.reconcile(self.db,discover(self.db))
        self.assertNotIn(k,r.bindings)
        self.assertTrue(self.config(r).policies[k].enabled)
        self.assertEqual(len(Registry(self.path).records),4)
    def test_instance_change_does_not_transfer_policy(self):
        r=self.init(True)
        self.db.devices[D]["/DeviceInstance"]=3
        r.reconcile(self.db,discover(self.db))
        cfg=self.config(r)
        self.assertEqual(len(cfg.policies),5)
        new=candidate(self.db,D)["id"]
        self.assertFalse(cfg.policies[new].enabled)
    def test_duplicate_identity_is_not_bound(self):
        r=self.init(True)
        self.db.devices[D.replace("USB0","USB1")]=dict(self.db.devices[D])
        r.reconcile(self.db,discover(self.db))
        self.assertNotIn(candidate(self.db,D)["id"],r.bindings)
    def test_new_third_battery_is_not_enrolled(self):
        r=self.init(True)
        other="com.victronenergy.battery.new"
        self.db.devices[other]=meta("Other BMS",123,8,"newserial","newdriver","serial","Third")
        r.reconcile(self.db,discover(self.db))
        self.assertFalse(self.config(r).policies[candidate(self.db,other)["id"]].enabled)
    def test_incomplete_legacy_discovery_is_blocked(self):
        self.db.ensure_settings(legacy_definitions(self.defs))
        self.db.devices.pop(D)
        with self.assertRaises(RuntimeError): self.init()
        self.assertFalse(self.path.exists())
    def test_many_batteries_required_only_if_selected(self):
        r=self.init(True)
        c=self.config(r)
        keys=[k for k,p in c.policies.items() if p.enabled]
        c.policies["third"]=BatteryPolicy(False,20,25)
        from dataclasses import replace
        c=replace(c,delay=0,debug=False)
        g=Guard(self.db,State(Path(self.temp.name)/"state.json"))
        g.step(c,{keys[0]:10,keys[1]:80,"third":None},0)
        self.assertEqual(self.db.value,0)
        self.assertEqual(set(g.active["required_ids"]),set(keys))
        c.policies[keys[0]]=BatteryPolicy(False,20,25)
        g.step(c,{keys[0]:None,keys[1]:80,"third":None},1)
        self.assertEqual(self.db.value,0)
        g.step(c,{keys[0]:30,keys[1]:80,"third":None},2)
        self.assertEqual(self.db.value,-1)
    def test_legacy_active_hold_survives_migration(self):
        r=self.init(True)
        c=self.config(r)
        from dataclasses import replace
        c=replace(c,delay=0,debug=False)
        state=State(Path(self.temp.name)/"state.json")
        state.save({"schema":1,"guard_active":True,"previous_discharge_limit":-1.0,"reason":"old"})
        self.db.value=0.0
        g=Guard(self.db,state)
        keys=[k for k,p in c.policies.items() if p.enabled]
        g.step(c,{keys[0]:None,keys[1]:80},0)
        self.assertEqual(self.db.value,0)
        self.assertEqual(set(g.active["required_ids"]),set(keys))
        g.step(c,{keys[0]:30,keys[1]:80},1)
        self.assertEqual(self.db.value,-1)

if __name__=="__main__": unittest.main()
