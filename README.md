# BatteryGuard v0.30 (Testversion)

Zusätzliche Überwachung für Victron Venus OS mit zwei parallel geschalteten
Batteriesystemen. Zielsystem: Raspberry Pi, Venus OS v3.67, SetupHelper v9.4.
Die ursprünglichen BMS, SerialBattery, Better Pylontech und Battery Aggregator
bleiben unverändert.

**Wichtig:** Das ist kein vollwertiger Batterieschutz. Im Netzbetrieb wurde
das verwendete ESS-Entladelimit manuell getestet. V0.21 wurde auf dem Raspberry Pi mit aktiver Sperre und Dienstneustart getestet. V0.30 muss nach dem Update erneut geprüft werden. Bei Netzausfall ist das
Wechselrichterlimit nicht wirksam. Es verhindert weder direkte Ausgleichsströme
noch alle DC-Verbraucher. Hardware-/BMS-Schutz bleibt erforderlich.
Die SOC- und Zellspannungswerte können falsch oder veraltet sein. BatteryGuard
prüft SOC-Bereich und /Connected, erkennt aber keine eingefrorenen plausiblen
Messwerte. Zellspannungen werden nur protokolliert.
Nicht auf automatische Aktivierung verlassen, bevor die Tests am realen
System mit vorhandenem Stromnetz durchgeführt wurden.

## GitHub und Installation

1. Ein öffentliches GitHub-Repository **BatteryGuard** erstellen (Branch main).
2. Den Inhalt dieses Ordners (nicht den übergeordneten Ordner) in den
   Repository-Stamm hochladen. `gitHubInfo` ist für Micha854:main vorkonfiguriert. Keine Zugangsdaten eintragen.
   Die drei ausführbaren Shellskripte müssen ausführbar bleiben. Bei einem
   Git-Upload aus Windows gegebenenfalls im Git-Index:
   `git update-index --chmod=+x setup services/BatteryGuard/run services/BatteryGuard/log/run`.
3. Package Manager: Paket BatteryGuard, GitHub-Benutzername, Branch main.
   Für die erste Installation automatische Downloads/Installation möglichst
   nicht aktivieren, sondern nach Kontrolle manuell installieren.
4. Ein eventuell noch im Vordergrund laufendes Script v0.1 vorher beenden.

Alternativ diesen Ordner auf dem Pi unter /data/BatteryGuard ablegen,
nachdem ein eigenes Backup der bisherigen Version v0.1 erstellt wurde.
Dann:

    cd /data/BatteryGuard
    chmod +x setup battery_guard.py services/BatteryGuard/run services/BatteryGuard/log/run
    ./setup

Bei der Abfrage Installation wählen. SetupHelper installiert den überwachten
Dienst gemäß seiner Paketkonvention. Kein Eingriff in rc.local, rcS.local,
den BMS-Watchdog oder die bestehende GUI.

## Erste Kontrolle (Simulation, keine Änderung des ESS-Limits)

    ls -ld /service/BatteryGuard
    svstat /service/BatteryGuard
    tail -n 40 /var/log/BatteryGuard/current
    python3 /data/BatteryGuard/battery_guard.py --status
    dbus -y com.victronenergy.settings /Settings/BatteryGuard/DebugMode GetValue
    dbus -y com.victronenergy.settings /Settings/CGwacs/MaxDischargePower GetValue

Die normale Erstinstallation verwendet DebugMode=1. Bei einer erneuten
Installation bleiben bestehende Einstellungen erhalten. Bei laufendem
realen Schutz wird DebugMode=1 nicht dazu benutzt, die Entladebegrenzung
vorzeitig aufzuheben. Die noch ausstehende Schutzaktion wird beendet,
wenn die Wiederfreigabebedingungen erfüllt sind.

## Einstellungen (per D-Bus oder optionalem BatteryGuardGui)

Alle Einstellungen stehen dauerhaft unter /Settings/BatteryGuard und
werden in jedem Durchlauf eingelesen. Die Werte sind Vorschläge, keine
herstellerseitig abgesicherten Grenzwerte.

| Pfad relativ zu /Settings/BatteryGuard | Default |
| --- | ---: |
| Enabled | 1 |
| DebugMode | 1 |
| Pylontech/Enabled | 1 |
| Pylontech/MinSoc | 20 |
| Pylontech/ResumeSoc | 25 |
| Daly/Enabled | 1 |
| Daly/MinSoc | 20 |
| Daly/ResumeSoc | 25 |
| CheckInterval | 5 |
| ResumeDelay | 60 |
| ProtectOnCommunicationError | 1 |
| SocDifferenceWarning | 15 |

Beispiel für das Ändern der SOC-Grenze (nur nach eigener Prüfung):

    dbus -y com.victronenergy.settings /Settings/BatteryGuard/Pylontech/MinSoc SetValue 20

ResumeSoc muss größer als MinSoc sein. CheckInterval ist die Pausenzeit
zwischen Durchläufen; bei D-Bus-Timeouts kann der echte Abstand größer sein.

Debug-Test: DebugMode auf 1 lassen; bei SOC unter 95 kann man testweise
eine Mindestgrenze oberhalb des aktuellen SOC einstellen und die
Wiederfreigabegrenze entsprechend höher setzen. Die Logausgabe muss
SIMULATION enthalten und MaxDischargePower darf sich nicht ändern.
Danach Grenzwerte unbedingt wieder auf die vorgesehenen Werte zurückstellen.
Keine Batterie nur für den Test tief entladen.

Aktivierung *erst nach erfolgreichem Test* der Dienstinstallation, der
D-Bus-Einstellungen, des normalen und simulierten Schutzmodus, bei
verfügbarem Netz und mit ausreichend geladenen Batterien. Das Aktivieren
erfolgt durch DebugMode=0. Ein kontrollierter aktiver Test und ein
Neustarttest im Schutzmodus sind dann noch erforderlich.

## Verhalten bei aktivem Schutz

- Bei einem überwachten SOC <= MinSoc oder fehlenden erforderlichen
  SOC-Daten (wenn Kommunikationsschutz aktiv) wird eine Sperre ausgelöst.
- Vor der ersten Änderung wird der aktuelle ESS-Wert atomar in
  /data/conf/BatteryGuard/state.json gespeichert.
- Danach wird /Settings/CGwacs/MaxDischargePower auf 0 gesetzt und per
  GetValue kontrolliert. MinimumSocLimit bleibt unangetastet.
- Bei aktivem Schutz wird eine externe Änderung des ESS-Limits auf
  einen Nichtnullwert erneut mit 0 W überschrieben; keine parallelen
  Automationen zulassen, die denselben Wert verwalten.
- Die Sperre wird erst aufgehoben, wenn die SOC-Werte BEIDER Batterien
  mindestens ResumeSoc erreichen und dies bei allen aufeinanderfolgenden
  Prüfungen für ResumeDelay Sekunden gilt. Bei einem Neustart startet der
  Freigabetimer neu.
- War das bisherige Limit 0, bleibt es bei 0. Ein anderer vorheriger Wert
  (z.B. -1 oder 1500) wird nach Freigabe zurückgeschrieben.
- Die Schalter Enabled und DebugMode können eine bereits ausgelöste
  Sperre nicht unmittelbar abbrechen. Sie betreffen neue Interventionen.
- Bei unlesbarem state.json startet der Dienst nicht normal, statt
  einen möglicherweise falschen Wert wiederherzustellen. Supervisor
  und Log melden den Fehler; das bestehende ESS-Limit bleibt unangetastet.
  Manuelle Klärung erforderlich. Keine state.json bei laufendem Dienst löschen.

## Neustart und Firmwareupdate

Paket: /data/BatteryGuard
Zustand: /data/conf/BatteryGuard/state.json
Einstellungen: Victron localsettings, außerhalb des Paketordners.
Dienst: /service/BatteryGuard (SetupHelper-managed)
Logs: /var/log/BatteryGuard/current (multilog: maximal 4 alte Segmente zu
ca. 1 MB plus aktuelles Segment; keine Zusage über Erhalt nach Firmwareupdate).

Bei einem gewöhnlichen Firmwareupdate stellt SetupHelper seine verwalteten
Dienste wieder her. Version v0.2 ist auf v3.67 ausgerichtet; spätere
Firmwareversionen müssen wegen möglicher API-Änderungen erneut geprüft
werden. Vor dem Update einen Backup erstellen. Nach dem Update Dienst,
Logs, Settings und Zustand kontrollieren. Während Paket-/Firmwareupdate,
Dienststart oder Ausfall des GX besteht unter Umständen keine Überwachung.

## Deinstallation

Im Package Manager deinstallieren. Gespeicherte Einstellungen sowie ein
eventuell offener Schutzstatus bleiben absichtlich erhalten.
Ist noch eine Sperre aktiv, wird durch Deinstallation keine Entladung
freigegeben. Vorher möglichst normale Wiederfreigabe abwarten. Andernfalls
muss der Betreiber anhand der Batteriewerte und des gespeicherten
ursprünglichen Entladelimits den Zustand manuell prüfen und verantwortet
die Freigabe. Zustand nicht unüberlegt löschen oder ESS-Limit auf -1 setzen.

## Entwicklungsstand

V0.2: Service, D-Bus-Konfiguration, Schutzlogik, persistente Sperre,
periodische Telemetrie, rotierende Logs. 12 lokale Tests mit simuliertem
D-Bus bestanden. Die eigentliche Paketinstallation und die Echtzeit-
D-Bus-Schreibvorgänge sind noch auf dem Zielgerät zu testen.

Die GUI-v1-Seite wird separat über das optionale Paket BatteryGuardGui installiert.

## v0.30

Die Schutzentscheidungen von v0.21 bleiben unverändert. Neu: optionale
Statusdatei /run/BatteryGuard/status.json, ausschließlich im flüchtigen
Dateisystem zur Verwendung durch BatteryGuardGui. Ein Fehler der
Statusanzeige darf den Schutzdienst nicht beenden. Versionsanzeige aus
der Paketdatei version, korrigierter SetupHelper-Parameter INSTALL_SERVICES.

Die GUI ist in einem eigenen, optionalen Paket BatteryGuardGui
untergebracht. Ein inkompatibler QML-Patch nach einem Firmwareupdate
soll die Wiederinstallation des Kerns nicht blockieren.
