#!/usr/bin/env python3
"""Optional VRM status bridge, independent of BatteryGuard control.

Publishes one virtual generic digital input, never a battery, relay or
hardware alarm. VRM's own user-configured rule monitors /State. All
published paths are read-only to D-Bus clients.
"""
import argparse
import json
import logging
import math
import os
from pathlib import Path
import subprocess
import tempfile
import time

LOG = logging.getLogger("BatteryGuardVrm")
SETTINGS = "com.victronenergy.settings"
FLAG = "/Settings/BatteryGuard/Vrm/Enabled"
LIMIT = "/Settings/CGwacs/MaxDischargePower"
SERVICE = "com.victronenergy.digitalinput.batteryguard"
INSTANCE = 230
NAME = "BatteryGuard Protect"
SOURCE = Path("/run/BatteryGuard/status.json")
HOLD = Path("/data/conf/BatteryGuard/state.json")
STATUS = Path("/run/BatteryGuard/vrm.json")
VELIB = "/opt/victronenergy/dbus-systemcalc-py/ext/velib_python"
CORE_COMMAND = b"/data/BatteryGuard/battery_guard.py"

def process_alive(pid, command=CORE_COMMAND):
    try:
        if type(pid) is not int or pid < 1:
            return False
        return command in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return False

def evaluate(data, now, pid_alive, hold, limit):
    """1 = independently confirmed owned 0 W hold; 0 = no owned hold;
    None = status unknown/inconsistent. Pure function for testing.
    A manually imposed 0 W setting is never treated as BatteryGuard.
    """
    if not isinstance(data, dict) or data.get("schema") != 1:
        return None, "Schutzstatus nicht verfügbar"
    try:
        if not pid_alive(data["pid"]):
            return None, "Schutzdienst nicht verfügbar"
        age = now - float(data["monotonic"])
        interval = int(data["interval"])
        if not math.isfinite(age) or age < 0 or not 2 <= interval <= 60 or age > max(20,interval+15):
            return None, "Schutzstatus veraltet"
        active = data["guard_active"]
        if type(active) is not bool or not isinstance(data["status"],str):
            return None, "Ungültiger Schutzstatus"
        if active is not hold:
            return None, "Sperrstatus wird aktualisiert"
        if active:
            if limit is None or not math.isfinite(limit) or limit != 0:
                return None, "0-W-Limit nicht bestätigt"
            return 1, "BatteryGuard-Sperre aktiv (0 W bestätigt)"
        raw = data["status"]
        if raw.startswith("ERROR") or raw.startswith("WARNING"):
            return None, "Schutzdienst meldet einen Fehler / Warnung"
        if raw in ("NORMAL","DEBUG: NORMAL","DISABLED","RELEASED","MANUAL RELEASED") or raw.startswith("SIMULATION"):
            return 0, "Keine aktive BatteryGuard-Sperre"
        return None, "Schutzstatus unbekannt"
    except (KeyError,ValueError,TypeError,OverflowError):
        return None, "Ungültiger Schutzstatus"

def read_source(get, source=SOURCE, hold_path=HOLD):
    try:
        data=json.loads(Path(source).read_text())
        # Cross-check the core's published status against the persistent
        # ownership marker. If the core changes state mid-read, report
        # unknown until the next sample. Never infer active from 0 W alone.
        try:
            record=json.loads(Path(hold_path).read_text())
            if record.get("schema")!=1 or record.get("guard_active") is not True:
                return None,"Ungültige Sperrstatusdatei"
            held=True
        except FileNotFoundError:
            held=False
        except (ValueError,TypeError,AttributeError,OSError):
            return None,"Sperrstatusdatei nicht lesbar"
        limit=None
        if data.get("guard_active") is True and held:
            try:
                raw=get(SETTINGS,LIMIT)
                if isinstance(raw,(str,list,tuple,dict)) or raw is None:
                    raise ValueError("Non-numeric limit")
                limit=float(raw)
            except Exception:
                pass
        return evaluate(data,time.monotonic(),process_alive,held,limit)
    except (ValueError,TypeError,AttributeError,OSError):
        return None,"Schutzstatus nicht verfügbar"

def validate_instance(names,get,own_registered=False):
    for name in sorted(names):
        if not name.startswith("com.victronenergy.digitalinput."):
            continue
        if name==SERVICE:
            if own_registered:
                continue
            raise RuntimeError("BatteryGuard VRM service already registered; stop probe or other process")
        try:
            raw=get(name,"/DeviceInstance")
            if isinstance(raw,(str,list,tuple,dict)) or raw is None:
                raise ValueError("Invalid instance")
            value=int(raw)
            if value!=raw or value<0:
                raise ValueError("Invalid instance")
        except Exception as exc:
            raise RuntimeError(f"Cannot verify instance of {name}") from exc
        if value==INSTANCE:
            raise RuntimeError(f"Digital input instance {INSTANCE} already used by {name}")

def write_status(enabled,state,detail,registered=False,path=STATUS):
    """Local UI only, never persisted to flash."""
    try:
        path=Path(path)
        path.parent.mkdir(parents=True,exist_ok=True)
        temp=None
        try:
            with tempfile.NamedTemporaryFile("w",dir=path.parent,delete=False) as f:
                temp=Path(f.name)
                json.dump({"schema":1,"pid":os.getpid(),"monotonic":time.monotonic(),
                           "enabled":enabled,"registered":registered,
                           "state":state,"detail":detail},f,ensure_ascii=False)
            os.replace(temp,path)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
    except Exception as exc:
        LOG.warning("Optional local status could not be written: %s",exc)

class Reader:
    def __init__(self,bus,dbus):
        self.bus=bus
        self.dbus=dbus
    def get(self,service,path):
        return self.bus.get_object(service,path,introspect=False).GetValue(
            dbus_interface="com.victronenergy.BusItem",timeout=1)
    def ensure_flag(self):
        try:
            self.get(SETTINGS,FLAG)
        except self.dbus.DBusException as exc:
            if exc.get_dbus_name() not in ("org.freedesktop.DBus.Error.UnknownMethod",
                                          "org.freedesktop.DBus.Error.UnknownObject"):
                raise
            definitions=[{"path":FLAG,"default":0,"min":0,"max":1}]
            subprocess.run(["dbus","-y",SETTINGS,"/","AddSettings",
                            "%"+json.dumps(definitions,separators=(",",":"))],
                           check=True,timeout=10,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        return self.enabled()
    def enabled(self):
        value=self.get(SETTINGS,FLAG)
        if isinstance(value,(str,list,dict,tuple)) or value not in (0,1):
            raise ValueError("Invalid VRM enable setting")
        return value==1

def create_device(VeDbusService,bus,state):
    svc=VeDbusService(SERVICE,bus=bus,register=False)
    # Generic digital input product class as defined by Victron. Name &
    # connection expressly identify this as software-only, not hardware.
    fields={
        "/Mgmt/ProcessName":__file__,
        "/Mgmt/ProcessVersion":"v0.43",
        "/Mgmt/Connection":"Virtual BatteryGuard status (read-only)",
        "/DeviceInstance":INSTANCE,
        "/ProductId":0xA166,
        "/ProductName":NAME,
        "/CustomName":NAME,
        "/Connected":int(state is not None),
        "/Type":10,
        "/State":state,
        "/InputState":state,
        "/Alarm":0,
        "/Count":0,
        "/Settings/AlarmSetting":0,
        "/Settings/InvertTranslation":0,
        "/Settings/InvertAlarm":0,
    }
    for path,value in fields.items():
        svc.add_path(path,value,writeable=False)
    svc.register()
    return svc

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe",action="store_true",help="temporary live status only; ignores opt-in without changing settings")
    parser.add_argument("--check",action="store_true",help="read-only preflight; registers no service")
    args=parser.parse_args()
    logging.basicConfig(level=logging.INFO,format="%(levelname)s %(message)s")
    import dbus
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib
    import sys
    sys.path.insert(0,VELIB)
    from vedbus import VeDbusService
    DBusGMainLoop(set_as_default=True)
    bus=dbus.SystemBus()
    reader=Reader(bus,dbus)
    if args.check:
        validate_instance(bus.list_names(),reader.get)
        print(read_source(reader.get))
        return
    if args.probe:
        LOG.warning("Foreground probe: no settings changed, Ctrl-C to stop. VRM may retain device history.")
    loop=GLib.MainLoop()
    svc=None
    last_message=None
    last_check=float("-inf")
    flag_created=args.probe
    enabled=False
    def update():
        nonlocal svc,last_message,last_check,flag_created,enabled
        try:
            if not flag_created:
                enabled=reader.ensure_flag()
                flag_created=True
            else:
                enabled=args.probe or reader.enabled()
            if not enabled:
                if not args.probe:
                    write_status(False,None,"VRM-Status deaktiviert")
                if svc is not None:
                    # Exiting releases only OUR virtual service. Do not send
                    # a false 0 just to clear a VRM alarm on disable.
                    loop.quit()
                    return False
                return True
            now=time.monotonic()
            if svc is None or now-last_check>=30:
                validate_instance(bus.list_names(),reader.get,svc is not None)
                last_check=now
            state,detail=read_source(reader.get)
            if svc is None:
                svc=create_device(VeDbusService,bus,state)
                LOG.info("Registered %s, instance %d (virtual, read-only)",SERVICE,INSTANCE)
            else:
                with svc as batch:
                    batch["/State"]=state
                    batch["/InputState"]=state
                    batch["/Connected"]=int(state is not None)
            if not args.probe:
                write_status(True,state,detail,True)
            if (state,detail)!=last_message:
                LOG.info("Virtual state %s: %s",state,detail)
                last_message=(state,detail)
        except Exception as exc:
            detail="VRM-Statusdienst: "+str(exc)[:240]
            LOG.error("%s",detail)
            if not args.probe:
                write_status(enabled,None,detail,False)
            if svc is not None or args.probe:
                # On uncertain instance or settings state, disconnect rather
                # than keep announcing an old value as live.
                if svc is not None:
                    try:
                        with svc as batch:
                            batch["/State"]=None
                            batch["/InputState"]=None
                            batch["/Connected"]=0
                    except Exception:
                        pass
                loop.quit()
                return False
            flag_created=False
        return True
    GLib.timeout_add_seconds(3, update)
    # Run inside GLib so loop.quit() works even for the first iteration.
    GLib.idle_add(lambda: (update(),False)[1])
    try:
        loop.run()
    except KeyboardInterrupt:
        pass

if __name__=="__main__":
    main()
