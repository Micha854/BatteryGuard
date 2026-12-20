"""Non-critical, volatile heartbeat for the optional BatteryGuard GUI."""
import json
import logging
import os
from pathlib import Path
import tempfile
import time

STATUS_PATH = Path("/run/BatteryGuard/status.json")
LOG = logging.getLogger("BatteryGuard")

def publish_status(guard, cfg, socs, version, path=STATUS_PATH, rows=None, grid="unknown", last_protection=""):
    """Report only; failure never interrupts the ESS protection loop."""
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, mode=0o755, exist_ok=True)
        data = {
            "schema": 1,
            "pid": os.getpid(),
            "monotonic": time.monotonic(),
            "interval": cfg.interval if cfg else 5,
            "version": version,
            "status": guard.status,
            "guard_active": guard.active is not None,
            "simulated": bool(guard.simulated),
            "socs": socs,
            "batteries": rows or [],
            "grid": grid,
            "last_protection": last_protection,
            "reason": guard.active.get("reason","") if guard.active else "",
            "manual_ready": bool(getattr(guard,"manual_ready",False)),
            "manual_result": getattr(guard,"manual_result",""),
            "previous_limit": guard.active.get("previous_discharge_limit") if guard.active else None,
        }
        temp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", dir=path.parent,
                     prefix=".status-", encoding="utf-8", delete=False) as f:
                temp = Path(f.name)
                json.dump(data, f, allow_nan=False)
            os.replace(temp, path)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
    except Exception as exc:
        # Keep the protection loop operational even if the status filesystem
        # is unavailable. Rate-limit repeated errors to one per minute.
        now = time.monotonic()
        if now - getattr(publish_status, "_last_warning", float("-inf")) >= 60:
            LOG.warning("Optional GUI status unavailable: %s", exc)
            publish_status._last_warning = now
