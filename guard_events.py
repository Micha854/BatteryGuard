"""Bounded persistent transition journal; no writes to Victron settings."""
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from battery_registry import atomic_write
from grid_status import LABELS

LOG = logging.getLogger("BatteryGuard")
MAX_EVENTS = 200

def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

class Journal:
    def __init__(self,path):
        self.path=Path(path)
        self.data={"schema":1,"events":[],"last_protection":"","active":None,
                   "mode":None,"grid":None,"reason":""}
        self.failed=False
        if self.path.exists():
            try:
                if self.path.stat().st_size>512*1024:
                    raise ValueError("Journal too large")
                data=json.loads(self.path.read_text())
                if (data.get("schema")!=1 or not isinstance(data["events"],list)
                        or not all(isinstance(e,dict) and isinstance(e.get("id"),int)
                                   and e["id"]>=0 for e in data["events"])):
                    raise ValueError("Invalid journal")
                self.data.update(data)
                self.data["events"]=self.data["events"][-MAX_EVENTS:]
            except Exception as exc:
                # Don't destroy an existing damaged journal.
                self.failed=True
                LOG.warning("Event journal unavailable: %s",exc)

    def update(self,guard,grid):
        if self.failed:
            return
        try:
            active=guard.active is not None
            raw=guard.status
            failed=raw.startswith("ERROR")
            mode=("manual" if raw=="MANUAL RELEASED" else "error" if failed else "warning" if raw.startswith("WARNING")
                  else "hold" if active else "simulation" if guard.simulated or raw.startswith("SIMULATION") and "would release" not in raw
                  else "disabled" if raw=="DISABLED" else "normal")
            reason=str(guard.active.get("reason",""))[:500] if active else ""
            old=self.data
            next_data=dict(old,events=list(old["events"]))
            changed=False
            def add(level,short,message):
                nonlocal changed
                events=next_data["events"]
                seq=events[-1]["id"]+1 if events else 1
                events.append({"id":seq,"time":timestamp(),"level":level,
                               "title":short,"message":str(message)[:600]})
                del events[:-MAX_EVENTS]
                changed=True
            if active and not old["active"]:
                next_data["last_protection"]=timestamp()
                add("WARN","Schutz angefordert",reason + (" (Bestätigung fehlt, Fehlermeldung beachten)" if failed else ""))
            elif old["active"] is True and not active and mode!="manual":
                add("INFO","Schutz beendet","Schutzstatus ist nicht mehr aktiv. Aktuelles ESS-Limit anhand des Status prüfen.")
            if mode != old["mode"]:
                if mode=="manual":
                    add("WARN","Manuelle Freigabe",getattr(guard,"manual_result","Schutz wurde manuell aufgehoben"))
                elif mode=="error":
                    add("ERROR","Fehler",raw)
                elif mode=="warning":
                    add("WARN","Warnung",raw)
                elif mode=="simulation":
                    add("INFO","Simulation",raw)
                elif mode=="disabled":
                    add("INFO","Deaktiviert",raw)
                elif mode=="normal" and not (old["active"] is True and not active):
                    add("INFO","Normalbetrieb",raw)
                elif mode=="hold" and old["active"] is True:
                    add("INFO","Schutz aktiv",raw)
            if grid!=old["grid"]:
                add("WARN" if grid in ("island","lost","unknown") else "INFO",
                    "AC-Status",LABELS.get(grid,LABELS["unknown"]))
            next_data.update(active=active,mode=mode,grid=grid,reason=reason)
            if changed:
                atomic_write(self.path,next_data)
                self.data=next_data
        except Exception as exc:
            self.failed=True
            LOG.warning("Event journal stopped: %s",exc)
