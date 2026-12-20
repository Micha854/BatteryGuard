#!/usr/bin/env python3
"""BatteryGuard: additional ESS grid-connected discharge limiter.
The BMS remains the primary protection. No cell-voltage control in this version.
"""
import argparse
import fcntl
import json
import logging
import math
import os
from pathlib import Path
import subprocess
import time
from dataclasses import dataclass, field, replace
from battery_registry import Registry, discover, global_definitions
from grid_status import observe
from guard_events import Journal

try:
    from guard_status import publish_status
except Exception:
    # The optional GUI publisher must never prevent startup of the guard.
    def publish_status(*args, **kwargs):
        pass

ROOT = Path(__file__).resolve().parent
try:
    VERSION = (ROOT / "version").read_text().strip()
except OSError:
    VERSION = "unknown"
DATA = Path("/data/conf/BatteryGuard")
SETTINGS = "com.victronenergy.settings"
PREFIX = "/Settings/BatteryGuard"
LIMIT_PATH = "/Settings/CGwacs/MaxDischargePower"
SOC_PATH = "/Settings/CGwacs/BatteryLife/MinimumSocLimit"
RELEASE_REQUEST = PREFIX + "/ManualReleaseRequest"
ENABLED_PATH = PREFIX + "/Enabled"
LOG = logging.getLogger("BatteryGuard")

def number(value):
    n = float(value)
    if not math.isfinite(n):
        raise ValueError("Non-finite D-Bus value")
    return n

def valid_limit(value):
    n = number(value)
    if n != -1 and not 0 <= n <= 300000:
        raise ValueError(f"Invalid ESS limit: {n}")
    return n

def read_definitions():
    return [json.loads(line) for line in
            (ROOT / "DbusSettingsList").read_text().splitlines() if line.strip()]

@dataclass(frozen=True)
class BatteryPolicy:
    enabled: bool
    minimum: int
    resume: int
    virtual: bool = False
    authorized: bool = True

@dataclass(frozen=True)
class Config:
    enabled: bool
    debug: bool
    policies: dict
    interval: int
    delay: int
    comm_protect: bool
    warning: int
    labels: dict = field(default_factory=dict)
    legacy_ids: tuple = ()

    @classmethod
    def from_values(cls, vals, records=None):
        def read(name):
            return vals[PREFIX + "/" + name]
        records = records or {}
        policies = {}
        for key in sorted(records):
            path = "Batteries/" + key
            policies[key] = BatteryPolicy(bool(read(path + "/Enabled")),
                                         read(path + "/MinSoc"),
                                         read(path + "/ResumeSoc"),
                                         bool(records[key].get("virtual",False)),
                                         bool(read(path + "/AllowVirtual")) if records[key].get("virtual",False) else True)
        return cls(bool(read("Enabled")), bool(read("DebugMode")), policies,
                   read("CheckInterval"), read("ResumeDelay"),
                   bool(read("ProtectOnCommunicationError")),
                   read("SocDifferenceWarning"),
                   {k:r["name"] for k,r in records.items()},
                   tuple(k for k,r in records.items() if r.get("legacy")))

    def validate(self):
        for name, p in self.policies.items():
            if p.resume <= p.minimum:
                raise ValueError(f"{name}: ResumeSoc must be greater than MinSoc")
        enabled = [p for p in self.policies.values() if p.enabled]
        if not enabled:
            raise ValueError("No batteries selected")
        if any(p.virtual and not p.authorized for p in enabled):
            raise ValueError("Virtual battery selected without explicit authorization")
        if not any(not p.virtual for p in enabled):
            raise ValueError("At least one physical battery must be monitored")

class Dbus:
    def __init__(self):
        import dbus
        self.dbus = dbus
        self.bus = dbus.SystemBus()

    def obj(self, service, path):
        return self.bus.get_object(service, path, introspect=False)

    def get(self, service, path, timeout=2):
        return self.obj(service, path).GetValue(
            dbus_interface="com.victronenergy.BusItem", timeout=timeout)

    def num(self, service, path):
        return number(self.get(service, path))

    def limit(self):
        return valid_limit(self.get(SETTINGS, LIMIT_PATH))

    def set_limit(self, value):
        value = valid_limit(value)
        result = self.obj(SETTINGS, LIMIT_PATH).SetValue(
            self.dbus.Double(value, variant_level=1),
            dbus_interface="com.victronenergy.BusItem", timeout=3)
        if int(result) != 0:
            raise RuntimeError(f"SetValue failed: {result}")
        actual = self.limit()
        if abs(actual - value) > 0.001:
            raise RuntimeError(f"ESS readback mismatch: wanted {value}, got {actual}")
        LOG.info("ESS limit confirmed: %g W", actual)

    def clear_release_request(self):
        result = self.obj(SETTINGS, RELEASE_REQUEST).SetValue(
            self.dbus.Int32(0, variant_level=1),
            dbus_interface="com.victronenergy.BusItem", timeout=3)
        if int(result) != 0 or self.num(SETTINGS, RELEASE_REQUEST) != 0:
            raise RuntimeError("Manual release request could not be acknowledged")

    def names(self):
        return list(self.bus.list_names())

    def owner(self,service):
        return str(self.bus.get_name_owner(service))

    def setting_exists(self,path):
        try:
            self.get(SETTINGS,path)
            return True
        except self.dbus.DBusException as exc:
            if exc.get_dbus_name() in ("org.freedesktop.DBus.Error.UnknownObject",
                                       "org.freedesktop.DBus.Error.UnknownMethod"):
                return False
            raise

    def ensure_settings(self, definitions):
        self.limit()
        missing=[d for d in definitions if not self.setting_exists(d["path"])]
        if missing:
            subprocess.run(
                ["dbus", "-y", SETTINGS, "/", "AddSettings",
                 "%" + json.dumps(missing, separators=(",", ":"))],
                check=True, timeout=15, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True)
            LOG.info("Created %d BatteryGuard settings",len(missing))
        self.read_values(definitions)

    def metadata(self, service, path):
        try:
            return self.get(service,path)
        except self.dbus.DBusException as exc:
            if exc.get_dbus_name() in ("org.freedesktop.DBus.Error.UnknownObject",
                                       "org.freedesktop.DBus.Error.UnknownMethod"):
                return None
            raise

    def read_values(self, definitions):
        vals={}
        for d in definitions:
            n=self.num(SETTINGS,d["path"])
            if n!=int(n) or not d["min"]<=n<=d["max"]:
                raise ValueError(f"Invalid setting {d['path']}: {n}")
            vals[d["path"]]=int(n)
        return vals

    def soc(self, device):
        service=device["service"]
        if self.owner(service)!=device["owner"]:
            raise RuntimeError(f"{service} changed owner")
        if self.num(service,"/Connected")!=1:
            raise RuntimeError(f"{service} disconnected")
        soc=self.num(service,"/Soc")
        if not 0<=soc<=100 or self.owner(service)!=device["owner"]:
            raise ValueError(f"{service} invalid SOC or changed owner")
        return soc

    def optional(self, service, path):
        try:
            return self.num(service, path)
        except Exception:
            return None

class State:
    """A state file exists only while a real intervention is outstanding."""
    def __init__(self, path):
        self.path = Path(path)

    def load(self):
        if not self.path.exists():
            return None
        obj = json.loads(self.path.read_text())
        if obj.get("schema") != 1 or obj.get("guard_active") is not True:
            raise ValueError("Unknown or damaged BatteryGuard state")
        obj["previous_discharge_limit"] = valid_limit(obj["previous_discharge_limit"])
        if "required_ids" in obj and (not isinstance(obj["required_ids"],list)
                or not all(isinstance(k,str) for k in obj["required_ids"])):
            raise ValueError("Invalid required battery identities")
        if not isinstance(obj.get("reason"), str):
            raise ValueError("Missing state reason")
        return obj

    def _sync_directory(self):
        fd = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def save(self, data):
        # Atomic replacement on same filesystem; save before SetValue(0).
        temp = self.path.with_suffix(".tmp")
        with open(temp, "w", encoding="utf-8") as f:
            os.fchmod(f.fileno(), 0o600)
            json.dump(data, f, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, self.path)
        self._sync_directory()

    def clear(self):
        self.path.unlink(missing_ok=True)
        self._sync_directory()

class Guard:
    def __init__(self, db, state):
        self.db, self.state = db, state
        self.active = state.load()
        self.simulated = False
        self.safe_since = None
        self.signature = None
        self.status = "START"
        self.manual_result = ""
        self.manual_ready = False
        self.last_report = float("-inf")
        if self.active:
            LOG.warning("Recovered active protection: %s", self.active)

    def start_hold(self, reason, required_ids=()):
        if self.active is None:
            old = self.db.limit()
            record = {"schema": 1, "guard_active": True,
                      "previous_discharge_limit": old, "reason": reason,
                      "required_ids": sorted(set(required_ids))}
            self.state.save(record)
            self.active = record
            LOG.warning("PROTECTION: %s; saved ESS limit %g W", reason, old)
        self.enforce_hold()

    def enforce_hold(self):
        current = self.db.limit()
        if current != 0:
            LOG.warning("Applying 0 W (current %g W)", current)
            self.db.set_limit(0.0)

    def release(self):
        old = self.active["previous_discharge_limit"]
        current = self.db.limit()
        if current == 0:
            if old != 0:
                self.db.set_limit(old)
        else:
            # Do not overwrite a concurrent external change at release.
            LOG.warning("ESS limit changed externally (%g W); leaving it in place", current)
        self.state.clear()
        self.active = None
        self.safe_since = None
        LOG.info("PROTECTION RELEASED; current ESS limit %g W", self.db.limit())

    def discard_stale_release_request(self):
        if self.db.num(SETTINGS,RELEASE_REQUEST) != 0:
            self.db.clear_release_request()
            LOG.warning("Discarded stale manual release request")
            self.manual_result = "Alte Freigabeanforderung verworfen"

    def manual_release(self, request):
        """One-shot operator command. Never changes the BMS or its limits."""
        if request != 1:
            return False
        # Consume BEFORE any change to the ESS limit. Do not retry a command
        # after an error, restart, or a later protection activation.
        self.manual_ready = False
        self.manual_result = "Freigabe nicht bestätigt. Schutzstatus prüfen."
        self.db.clear_release_request()
        if self.db.num(SETTINGS, ENABLED_PATH) != 0:
            self.manual_result = "Abgelehnt: BatteryGuard zuerst deaktivieren"
            LOG.warning("MANUAL RELEASE REJECTED: guard is enabled")
            return False
        if self.active is None:
            self.manual_result = "Keine aktive BatteryGuard-Sperre"
            LOG.warning("MANUAL RELEASE REJECTED: no owned hold")
            return False
        old = self.active["previous_discharge_limit"]
        record = dict(self.active)
        try:
            # Unexpected concurrent ESS changes must not be blindly
            # overwritten by this action. The existing hold stays owned.
            if self.db.limit() != 0:
                raise RuntimeError("ESS limit changed before manual release")
            if self.db.num(SETTINGS, ENABLED_PATH) != 0:
                raise RuntimeError("BatteryGuard re-enabled during confirmation")
            if old != 0:
                self.db.set_limit(old)
            if abs(self.db.limit() - old) > 0.001:
                raise RuntimeError("Manual release readback mismatch")
            self.state.clear()
        except Exception:
            self.manual_result = "Fehler: Freigabe nicht bestätigt. Schutzstatus prüfen."
            LOG.exception("MANUAL RELEASE FAILED")
            # In case clear() unlinked the file before a failed fsync,
            # recover the record before the normal fault path reasserts 0.
            try:
                if not self.state.path.exists():
                    self.state.save(record)
            except Exception:
                LOG.exception("Could not recover persistent hold record")
            try:
                self.enforce_hold()
            except Exception:
                LOG.exception("Could not confirm 0 W after failed manual release")
            raise
        self.active = None
        self.safe_since = None
        self.simulated = False
        self.manual_result = "Manuell beendet; vorheriges ESS-Limit: %g W" % old
        self.status = "MANUAL RELEASED"
        LOG.warning("MANUAL RELEASED: restored %g W; guard disabled",old)
        return True

    def fault(self, reason, cfg=None):
        self.safe_since = None
        self.simulated = False
        self.status = "ERROR: " + reason
        if self.active:
            self.enforce_hold()
            self.status += " | HOLD ACTIVE"
        elif cfg is not None and cfg.enabled and not cfg.debug and cfg.comm_protect:
            self.start_hold(reason, (k for k,p in cfg.policies.items() if p.enabled))
            self.status += " | HOLD ACTIVE"

    def step(self, cfg, socs, now):
        # Do not release an outstanding hold by toggling Enabled/Debug or
        # deselecting a battery. Only a separate, consumed manual command may
        # end the hold early. While active, retain all required identities.
        # A change in the settings restarts the release timer.
        sig = (cfg.enabled, cfg.debug, cfg.delay,
               tuple(cfg.policies.items()), cfg.comm_protect)
        if sig != self.signature:
            self.safe_since = None
            self.simulated = False
            self.signature = sig
        try:
            cfg.validate()
        except ValueError as exc:
            self.fault(str(exc), cfg)
            return
        enabled = {k for k,p in cfg.policies.items() if p.enabled}
        names = sorted(enabled)
        if self.active:
            # An old v0.30 hold required both legacy batteries, even if a
            # battery was disabled. Preserve that requirement on migration.
            required = set(self.active.get("required_ids", cfg.legacy_ids or tuple(enabled)))
            required.update(enabled)
            if set(self.active.get("required_ids", [])) != required or "required_ids" not in self.active:
                record = dict(self.active, required_ids=sorted(required))
                self.state.save(record)
                self.active = record
                self.safe_since = None
            if not required or not required.issubset(cfg.policies):
                self.fault("required battery configuration missing",None)
                return
            if any(cfg.policies[k].virtual and not cfg.policies[k].authorized for k in required):
                self.fault("Required virtual battery authorization removed",cfg)
                return
            names = sorted(required)
        missing = [name for name in names if socs.get(name) is None]
        low = [name for name in names if socs.get(name) is not None
               and socs[name] <= cfg.policies[name].minimum]
        reasons = [f"{cfg.labels.get(name,name)} SOC {socs[name]:g}% <= {cfg.policies[name].minimum}%"
                   for name in low]
        if missing and cfg.comm_protect:
            reasons.append("Missing SOC: " + ", ".join(cfg.labels.get(k,k) for k in missing))
        reason = "; ".join(reasons)
        recovered = not missing and all(socs[n] >= cfg.policies[n].resume for n in names)
        if self.active:
            # Hold even when toggled off/debug; only release after safe SOCs.
            if not recovered:
                self.safe_since = None
                self.enforce_hold()
                self.status = "PROTECTION ACTIVE: " + (reason or "waiting for resume SOC")
            else:
                if self.safe_since is None:
                    self.safe_since = now
                if now - self.safe_since >= cfg.delay:
                    self.enforce_hold()
                    self.release()
                    self.status = "RELEASED"
                else:
                    self.enforce_hold()
                    self.status = f"PROTECTION ACTIVE: recovery {int(now-self.safe_since)}/{cfg.delay}s"
            return
        if not cfg.enabled:
            self.simulated = False
            self.safe_since = None
            self.status = "DISABLED"
        elif reason:
            self.safe_since = None
            if cfg.debug:
                self.simulated = True
                self.status = "SIMULATION: would limit ESS to 0 W: " + reason
            else:
                self.start_hold(reason, names)
                self.status = "PROTECTION ACTIVE: " + reason
        elif cfg.debug and self.simulated:
            if not recovered:
                self.safe_since = None
                self.status = "SIMULATION: holding, waiting for resume SOC"
            else:
                if self.safe_since is None:
                    self.safe_since = now
                if now - self.safe_since >= cfg.delay:
                    self.simulated = False
                    self.safe_since = None
                    self.status = "SIMULATION: would release"
                else:
                    self.status = f"SIMULATION: recovery {int(now-self.safe_since)}/{cfg.delay}s"
        elif missing:
            self.status = "WARNING: missing SOC (communication protection off)"
        else:
            self.status = "DEBUG: NORMAL" if cfg.debug else "NORMAL"

def collect(db,registry):
    result={k:None for k in registry.records}
    for key,device in registry.bindings.items():
        try:
            result[key]=db.soc(device)
        except Exception as exc:
            LOG.debug("%s SOC unavailable: %s", device["name"],exc)
    return result

def status_report(db,cfg,socs,status,registry):
    vals=[f"{cfg.labels.get(k,k)}={v:g}%" if v is not None else
          f"{cfg.labels.get(k,k)}=N/A" for k,v in socs.items()]
    LOG.info("%s | %s",status," | ".join(vals))
    valid=[v for k,v in socs.items() if v is not None and cfg.policies[k].enabled]
    if len(valid)>=2 and max(valid)-min(valid)>=cfg.warning:
        LOG.warning("SOC difference: %.1f percentage points",max(valid)-min(valid))
    for key,device in registry.bindings.items():
        if not cfg.policies[key].enabled:
            continue
        service=device["service"]
        fields={}
        for label,path in (("V","/Dc/0/Voltage"),("A","/Dc/0/Current"),
                           ("MinCell","/System/MinCellVoltage"),
                           ("MaxCell","/System/MaxCellVoltage")):
            v=db.optional(service,path)
            fields[label]="N/A" if v is None else f"{v:.3f}"
        LOG.info("%s telemetry: %s",device["name"],fields)
    LOG.info("ESS min SOC=%s | ESS limit W=%s",
             db.optional(SETTINGS,SOC_PATH),db.optional(SETTINGS,LIMIT_PATH))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status",action="store_true",help="read-only status snapshot")
    parser.add_argument("--discover",action="store_true",help="read-only discovery")
    args=parser.parse_args()
    logging.basicConfig(level=logging.INFO,format="%(levelname)s %(message)s")
    if args.status:
        print(Path("/run/BatteryGuard/status.json").read_text())
        LOG.info("Persistent state: %s",State(DATA/"state.json").load())
        return
    db=Dbus()
    if args.discover:
        print(json.dumps(discover(db),indent=2,default=str))
        return
    defs=read_definitions()
    globals_=global_definitions(defs)
    DATA.mkdir(mode=0o700,parents=True,exist_ok=True)
    with open(DATA/"guard.lock","a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Another BatteryGuard instance is running")
        LOG.info("BatteryGuard %s starting",VERSION)
        guard=Guard(db,State(DATA/"state.json"))
        journal=Journal(DATA/"events.json")
        registry=None
        initialized=False
        cfg=None
        last_status=None
        last_report=float("-inf")
        while True:
            rows=[]
            socs={}
            manual_done=False
            globals_ok=False
            guard.manual_ready=False
            try:
                if guard.active:
                    guard.enforce_hold()
                if not initialized:
                    db.ensure_settings(globals_)
                    # A queued command from a stopped/failed core must NEVER
                    # become an automatic release on the next startup.
                    guard.discard_stale_release_request()
                    initialized=True
                globalvals=db.read_values(globals_)
                # Validate known global state even on a failed cold-start
                # migration. In active mode a configured communication
                # protection must not silently become normal operation.
                new_global=Config.from_values(globalvals)
                if cfg is None:
                    cfg=new_global
                else:
                    cfg=replace(new_global,policies=cfg.policies,labels=cfg.labels,
                                legacy_ids=cfg.legacy_ids)
                if globalvals[RELEASE_REQUEST] == 1:
                    manual_done=guard.manual_release(1)
                    if manual_done:
                        # Record the operator action before potentially
                        # failing battery discovery; preserve it in the journal.
                        journal.update(guard,observe(db))
                globals_ok=True
                guard.manual_ready=guard.active is not None and not cfg.enabled
                if registry is None:
                    registry=Registry(DATA/"batteries.json")
                candidates=discover(db)
                registry.initialize(db,defs,candidates)
                registry.reconcile(db,candidates)
                allvals=dict(globalvals)
                allvals.update(db.read_values(registry.definitions()))
                cfg=Config.from_values(allvals,registry.records)
                socs=collect(db,registry)
                if not manual_done:
                    guard.step(cfg,socs,time.monotonic())
                guard.manual_ready=guard.active is not None and not cfg.enabled
                rows=registry.rows(cfg,socs)
                now=time.monotonic()
                if now-last_report>=60:
                    status_report(db,cfg,socs,guard.status,registry)
                    last_report=now
                elif guard.status!=last_status and not (last_status and "recovery " in last_status and "recovery " in guard.status):
                    LOG.info("%s",guard.status)
                last_status=guard.status
            except Exception as exc:
                LOG.error("Loop failure: %s",exc)
                # A discovery failure does not invalidate a successfully
                # checked localsettings command interface. A settings or
                # command failure does: discard pending commands on retry.
                if not globals_ok:
                    initialized=False
                    guard.manual_ready=False
                try:
                    guard.fault("configuration or D-Bus error",cfg)
                except Exception as hold_exc:
                    LOG.error("Could not confirm protection: %s",hold_exc)
                    guard.status="ERROR: protection could not be confirmed"
                rows=[]
                socs={}
            # Observer is non-critical, and never modifies a discharge limit.
            try:
                grid=observe(db)
                journal.update(guard,grid)
                publish_status(guard,cfg,socs,VERSION,rows=rows,grid=grid,
                               last_protection=journal.data["last_protection"])
            except Exception:
                LOG.exception("Optional status/journal failed")
            time.sleep(cfg.interval if cfg else 5)

if __name__=="__main__":
    main()
