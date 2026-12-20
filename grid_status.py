"""Read-only indication of the active VE.Bus AC source (not a control input)."""
SYSTEM = "com.victronenergy.system"
LABELS = {
    "unknown": "Unbekannt",
    "grid": "Netz verbunden",
    "generator": "Generator verbunden",
    "shore": "Landstrom verbunden",
    "ac": "AC-Eingang verbunden",
    "island": "AC getrennt / Inselbetrieb",
    "lost": "Netzverlust gemeldet / AC getrennt",
}

def enum(value, valid):
    if isinstance(value, (str, list, tuple, dict)) or value is None:
        return None
    return int(value) if value in valid else None

def observe(db):
    try:
        # Use the system-selected VE.Bus service, never a hard-coded USB port.
        def get(service, path):
            try:
                return db.get(service, path, timeout=0.25)
            except Exception:
                return None
        service = get(SYSTEM, "/VebusService")
        if not isinstance(service,str) or not service.startswith("com.victronenergy.vebus."):
            return "unknown"
        source = enum(get(SYSTEM,"/Ac/ActiveIn/Source"), (1,2,3,240))
        connected = enum(get(service,"/Ac/ActiveIn/Connected"), (0,1))
        alarm = enum(get(service,"/Alarms/GridLost"), (0,1,2))
        # Avoid mixing two services if the system-selected service changed.
        if get(SYSTEM,"/VebusService") != service:
            return "unknown"
        if connected == 0:
            return "lost" if alarm in (1,2) else "island"
        if connected == 1:
            return {1:"grid",2:"generator",3:"shore"}.get(source,"ac")
    except Exception:
        pass
    return "unknown"
