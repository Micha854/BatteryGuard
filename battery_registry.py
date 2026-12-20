"""Discover D-Bus batteries and persist explicit identity-based enrollment."""
import hashlib
import json
import logging
import os
from pathlib import Path
import tempfile

PREFIX = "/Settings/BatteryGuard"
BATTERY_PREFIX = "com.victronenergy.battery."
LOG = logging.getLogger("BatteryGuard")
MAX_DEVICES = 64
FIELDS = {
    "product_name": "/ProductName", "custom_name": "/CustomName",
    "product_id": "/ProductId", "instance": "/DeviceInstance",
    "serial": "/Serial", "unique": "/UniqueIdentifier",
    "connection": "/Mgmt/Connection", "driver": "/Mgmt/ProcessName",
}
# Legacy aliases exist only in the one-time migration path.
LEGACY = {"Pylontech": (45065, "Pylontech battery"),
          "Daly": (47735, "SerialBattery(Daly)")}

def string(value):
    if isinstance(value, str):
        s = value.strip()
        if s and s.lower() not in ("unknown","n/a","none","null","0","[]"):
            return s
    return ""

def integer(value):
    if isinstance(value, (str, list, dict, tuple)) or value is None:
        return None
    try:
        n = int(value)
        return n if n == value and n >= 0 else None
    except (TypeError, ValueError, OverflowError):
        return None

def is_virtual(meta):
    pid = integer(meta.get("product_id"))
    driver = os.path.basename(string(meta.get("driver"))).lower()
    product = string(meta.get("product_name")).lower()
    connection = string(meta.get("connection")).lower()
    return (pid == 0 or connection == "dbus" or "aggregator" in driver
            or "aggregator" in product or "virtual" in product)

def identity(meta):
    pid, inst = integer(meta.get("product_id")), integer(meta.get("instance"))
    driver = os.path.basename(string(meta.get("driver")))
    serial = string(meta.get("unique")) or string(meta.get("serial"))
    # Virtual sources may be registered, but require separate authorization.
    # Preserve the identical key calculation used for physical v0.40 devices.
    if pid is None or inst is None or not driver:
        return None
    # Serial strings can be duplicated (e.g. manufacture date).
    # Instance is also part of the key. If Venus reassigns it, do not
    # silently assume the new device is identical.
    return {"product_id": pid, "instance": inst, "driver": driver, "serial": serial}

def key_for(ident):
    return "b" + hashlib.sha256(json.dumps(ident, sort_keys=True,
                      separators=(",",":")).encode()).hexdigest()[:24]

def candidate(db, service):
    owner = db.owner(service)
    meta = {}
    for key, path in FIELDS.items():
        meta[key] = db.metadata(service, path)
    if db.owner(service) != owner:
        raise RuntimeError("Battery service owner changed during discovery")
    ident = identity(meta)
    return {
        "id": key_for(ident) if ident else None,
        "identity": ident,
        "name": string(meta.get("custom_name")) or string(meta.get("product_name")) or service,
        "product": string(meta.get("product_name")),
        "service": service,
        "owner": owner,
        "eligible": ident is not None,
        "virtual": is_virtual(meta),
    }

def discover(db):
    services = sorted(n for n in db.names() if n.startswith(BATTERY_PREFIX))
    if len(services) > MAX_DEVICES:
        raise RuntimeError("Too many battery services to verify safely")
    candidates = []
    for service in services:
        try:
            candidates.append(candidate(db, service))
        except Exception as exc:
            # Do not silently drop an unresolved service that might be a
            # duplicate of an enrolled identity. Retry and protect on error.
            raise RuntimeError(f"Discovery incomplete for {service}: {exc}") from exc
    return candidates

def groups(candidates):
    result = {}
    for device in candidates:
        if device["eligible"]:
            result.setdefault(device["id"],[]).append(device)
    return result

def definitions_for(key, defaults=(0,20,25), virtual=False):
    if not key.startswith("b") or len(key) != 25 or any(c not in "0123456789abcdef" for c in key[1:]):
        raise ValueError("Invalid registry key")
    base = PREFIX + "/Batteries/" + key
    defs = [{"path":base+"/Enabled","default":defaults[0],"min":0,"max":1},
            {"path":base+"/MinSoc","default":defaults[1],"min":0,"max":95},
            {"path":base+"/ResumeSoc","default":defaults[2],"min":1,"max":100}]
    if virtual:
        defs.append({"path":base+"/AllowVirtual","default":0,"min":0,"max":1})
    return defs

def global_definitions(defs):
    return [d for d in defs if d["path"].count("/") == 3]

def legacy_definitions(defs):
    return [d for d in defs if d["path"].count("/") == 4]

def atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8",delete=False) as f:
            name = Path(f.name)
            json.dump(data,f,indent=2,allow_nan=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(name,path)
        fd = os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if name is not None:
            name.unlink(missing_ok=True)

class Registry:
    def __init__(self,path):
        self.path = Path(path)
        self.records = None
        self.bindings = {}
        self.candidates = []
        if self.path.exists():
            data = json.loads(self.path.read_text())
            if data.get("schema") != 1 or not isinstance(data.get("records"),dict):
                raise ValueError("Invalid battery registry schema")
            self.records = data["records"]
            if len(self.records) > MAX_DEVICES:
                raise ValueError("Battery registry capacity exceeded")
            for key, record in self.records.items():
                if key != key_for(record["identity"]):
                    raise ValueError("Invalid battery registry identity")
                definitions_for(key)

    def save(self,records):
        atomic_write(self.path,{"schema":1,"records":records})
        self.records = records

    def initialize(self, db, defs, candidates):
        if self.records is not None:
            return
        old_defs = legacy_definitions(defs)
        existing = [db.setting_exists(d["path"]) for d in old_defs]
        records = {}
        if any(existing):
            if not all(existing):
                raise RuntimeError("Incomplete legacy BatteryGuard settings; migration blocked")
            old = db.read_values(old_defs)
            found = groups(candidates)
            pending = []
            for alias, (product_id, product_name) in LEGACY.items():
                # Legacy service name/USB port is deliberately not used.
                options = [v[0] for v in found.values() if len(v)==1
                           and v[0]["identity"]["product_id"]==product_id
                           and v[0]["product"]==product_name and not v[0]["virtual"]]
                if len(options)!=1:
                    raise RuntimeError(f"Cannot uniquely migrate legacy {alias}; keep old protection or inspect devices")
                device=options[0]
                key=device["id"]
                vals=tuple(old[PREFIX+"/"+alias+"/"+field]
                           for field in ("Enabled","MinSoc","ResumeSoc"))
                if vals[2]<=vals[1]:
                    raise RuntimeError(f"Invalid legacy thresholds for {alias}")
                pending.extend(definitions_for(key,vals))
                records[key]=self.record(device,legacy=alias)
            db.ensure_settings(pending)
            # Check migrated settings before committing the registry.
            actual=db.read_values(pending)
            if any(actual[d["path"]]!=d["default"] for d in pending):
                raise RuntimeError("Existing dynamic settings differ from legacy values; migration blocked")
            LOG.info("Migrated %d legacy battery settings",len(records))
        self.save(records)

    @staticmethod
    def record(device,legacy=None):
        out = {"identity":device["identity"],"name":device["name"],
               "product":device["product"],"virtual":device["virtual"]}
        if legacy:
            out["legacy"]=legacy
        return out

    def reconcile(self,db,candidates):
        if self.records is None:
            raise RuntimeError("Registry not initialized")
        records = {k:dict(v) for k,v in self.records.items()}
        found = groups(candidates)
        fresh_defs=[]
        for key, entries in found.items():
            if len(entries)!=1:
                LOG.debug("Ambiguous battery identity %s",key)
                continue
            device=entries[0]
            if key not in records:
                if len(records)>=MAX_DEVICES:
                    raise RuntimeError("Battery registry capacity exceeded")
                records[key]=self.record(device)
                fresh_defs.extend(definitions_for(key,virtual=device["virtual"]))
                LOG.info("Discovered battery (not automatically enabled): %s (%s)",device["name"],key)
            else:
                records[key]["name"]=device["name"]
                records[key]["product"]=device["product"]
                # Classification is sticky; a wrapper cannot lose its extra
                # authorization requirement by changing a name/connection.
                if device["virtual"] and not records[key].get("virtual",False):
                    records[key]["virtual"]=True
                    fresh_defs.append(definitions_for(key,virtual=True)[-1])
        if fresh_defs:
            db.ensure_settings(fresh_defs)
        if records != self.records:
            self.save(records)
        self.candidates=candidates
        self.bindings={key:entries[0] for key,entries in found.items()
                       if len(entries)==1 and key in self.records}
        return self.bindings

    def definitions(self):
        return [d for key in self.records for d in definitions_for(key,virtual=self.records[key].get("virtual",False))]

    def rows(self,cfg,socs):
        """Include persistent offline records and untrusted/virtual candidates."""
        rows=[]
        found=groups(self.candidates)
        for key,record in sorted(self.records.items(),key=lambda kv:(kv[1]["name"],kv[0])):
            p=cfg.policies.get(key) if cfg else None
            device=self.bindings.get(key)
            rows.append({"id":key,"name":record["name"],"product":record["product"],
                         "service":device["service"] if device else "",
                         "eligible":True,"enabled":bool(p.enabled) if p else None,
                         "virtual":record.get("virtual",False),
                         "authorized":bool(p.authorized) if p else None,
                         "soc":socs.get(key),
                         "state":"available" if device and socs.get(key) is not None else
                                 ("ambiguous" if len(found.get(key,[]))>1 else "missing"),
                         "legacy":record.get("legacy")})
        for i,device in enumerate(self.candidates):
            if not device["eligible"] or len(found.get(device["id"],[]))>1 and device["id"] not in self.records:
                rows.append({"id":"candidate"+str(i),"name":device["name"],"product":device["product"],
                             "service":device["service"],"eligible":False,"enabled":False,
                             "virtual":device["virtual"],"authorized":False,
                             "soc":None,"state":"ambiguous" if device["eligible"] else "excluded"})
        return rows
