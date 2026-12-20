# BatteryGuard v0.40 – Testversion mit dynamischer Batterieerkennung

Zusätzlicher ESS-SOC-Schutz für Venus OS. Unabhängig von BatteryGuardGui.
Kann keine Hardware-/BMS-Schutzfunktionen ersetzen. Die Begrenzung auf
0 W wirkt im getesteten ESS-Netzbetrieb, nicht beim Netzausfall und nicht
gegen direkte Ausgleichsströme oder alle DC-Lasten. Keine neue
Zellspannungsregelung oder Erkennung eingefrorener plausibler BMS-Werte
in dieser Version.

## Neu

- D-Bus-Services unter com.victronenergy.battery.* werden automatisch entdeckt.
- Keine fest codierten Servicenamen/USB-Ports in der Schutzlogik.
- Name direkt aus CustomName, ProductName oder D-Bus-Service.
- Persistente Gerätekennung aus ProductId, DeviceInstance, Treiber und
  Serial/UniqueIdentifier (falls vorhanden). Ein USB-Portwechsel funktioniert,
  wenn diese Eigenschaften unverändert bleiben. Eine reine Seriennummer
  ist nicht zwingend eindeutig. Doppelte IDs werden nicht automatisch gebunden.
  Anderer DeviceInstance/Serial/Treiber bedeutet eine neue, nicht überwachte
  Identität; die alte überwachte Identität bleibt gespeichert.
- Produkt-ID 0, D-Bus-Wrapper, virtuelle oder nicht zuverlässig identifizierbare
  Dienste sind sichtbar, aber nicht auswählbar. Kein automatisches Doppelzählen.
- Neue Geräte werden standardmäßig NICHT überwacht. Erst explizit auswählen.
- Berechnete SOC-Abweichung ist Max-Min der gültigen überwachten SOCs.
- Bis zu 64 registrierte physisch identifizierte Batterien, kein festes Zweierlimit.
  Offline registrierte Geräte behalten Name und Einstellungen. Keine
  automatische Löschung. Ein hardwarebedingter Identitätswechsel benötigt
  bewusst geprüfte Neuzuordnung; eine laufende Schutzsperre wird dadurch
  nicht automatisch freigegeben.
- Bei aktivem Schutz sind die beim Auslösen ausgewählten Identitäten
  gespeichert; neu hinzugewählte werden hinzugenommen. Abwahl darf eine
  nötige Wiederfreigabebedingung nicht umgehen.

## Paketupdate von v0.30

Erst installieren, wenn beide Batterie-SOCs mit ausreichender Reserve über
ihren Wiederfreigabegrenzen liegen, das öffentliche Netz vorhanden ist
und KEIN offener Schutzstatus in /data/conf/BatteryGuard/state.json vorliegt.
Den Debug-Modus vor dem kontrollierten Update einschalten.
Kein automatisches Freigeben oder Löschen von state.json.

Legacy-Einstellungen werden exakt einmal migriert:
- vorhandene Pylontech- und Daly-Einstellungswerte werden jeweils auf die
  genau eine passende, erkannte physische Produktidentität übertragen.
- alte D-Bus-Pfade bleiben für mögliche Rückkehr zu v0.30 erhalten, werden
  vom neuen Guard danach aber nicht mehr benutzt.
- Ein aktiver schema-1-Zustand bleibt lesbar; bei Migration werden beide
  bisherigen Geräte als Wiederfreigabebedingung erhalten.
- Wenn die alte Gerätezuordnung nicht eindeutig ist, wird keine falsche
  Migration vorgenommen. Logs prüfen, nicht den Zustand löschen.

Old BatteryGuardGui v0.11 hat feste Konfigurationspfade, deshalb vor dem
Kernupdate ausschließlich BatteryGuardGui deinstallieren, oder zuerst auf
BatteryGuardGui v0.20 aktualisieren und die Meldung 'Core-Update erforderlich'
beachten. Den alten Schutzdienst nicht deinstallieren. Neue GUI v0.20 und
Core v0.40 zusammen verwenden.

## Repository

Inhalt dieses Ordners in das vorhandene Repository Micha854/BatteryGuard
übernehmen; setup und beide service/run Dateien ausführbar im Git-Index
halten. Package Manager Download und Install von v0.40. Keine automatische
Installation während Testphase.

## Kontrollen

    svstat /service/BatteryGuard
    tail -n 40 /var/log/BatteryGuard/current
    cat /data/conf/BatteryGuard/batteries.json
    python3 /data/BatteryGuard/battery_guard.py --status
    python3 /data/BatteryGuard/battery_guard.py --discover
    dbus -y com.victronenergy.settings /Settings/BatteryGuard/DebugMode GetValue
    dbus -y com.victronenergy.settings /Settings/CGwacs/MaxDischargePower GetValue

--status liest die volatile Statusdatei, keinen unabhängig überprüften
Live-Snapshot. Den Zeitstempel und den Dienststatus beachten. --discover
liest Geräte-Metadaten, schreibt keine Einstellungen. Der GUI-Statusdienst
prüft Zeitstempel und Prozess, bevor Live-Daten angezeigt werden.

Pro Gerät: /Settings/BatteryGuard/Batteries/<Geräte-ID>/Enabled, /MinSoc,
 /ResumeSoc. Alle globalen Einstellungen bleiben wie bisher.

Bei der ersten Migration überprüfen, dass genau die zwei bisherigen
physischen Speicher aktiv sind und ihre individuellen Schwellen stimmen.
Aggregator und virtuelle Better-Pylon-Batterie dürfen nicht überwacht sein.
Grenzwerttest nur im Debug-Modus mit ausreichend geladenem Speicher.
Vor produktiver Nutzung anschließend EIN kontrollierter aktiver Test bei
verfügbarem Netz sowie Dienstneustart und sichere Wiederfreigabe.

Dauerhafte Zustände:
- /data/conf/BatteryGuard/batteries.json (Identitäten und Anzeigenamen)
- /data/conf/BatteryGuard/state.json (nur während echter Schutzaktion)
- Victron localsettings (Grenzwerte, Schalter)
- /run/BatteryGuard/status.json (flüchtiger GUI-Status)

Der bisherige Bewachungsmechanismus bleibt erhalten. Dynamische Erkennung
und Migration wurden mit simulierten D-Bus-Objekten geprüft. 24 Python-
Tests bestanden. Installation und D-Bus-Laufzeit auf dem echten Gerät
stehen noch aus. Firmwareupdate erst nach separater Prüfung.
