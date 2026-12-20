# BatteryGuard v0.41 (Venus OS)

Zusätzlicher softwarebasierter ESS-SOC-Schutz, unabhängig von BatteryGuardGui.
Ersetzt kein BMS und keinen Hardware-Schutz. 0 W begrenzt die ESS-Entladung
bei Netzbetrieb, nicht direkte Ausgleichsströme zwischen parallelen Akkus,
alle DC-Verbraucher oder Ersatzstrom im Inselbetrieb.

## Neu in v0.41

- Alle eindeutig registrierbaren D-Bus-Batteriequellen werden angezeigt.
- Pro Batterie weiterhin eigene Grenzwerte und Schalter „Batterie überwachen“.
- Virtuelle Quellen (z. B. Aggregator/Wrapper, ProductId 0) erhalten standardmäßig
  keine Freigabe und sind nicht überwacht. Erst „Virtuelle Quelle erlauben“,
  dann separat „Batterie überwachen“ ermöglicht eine manuelle Überwachung.
  Mindestens eine vom Filter als physisch erkannte Batterie muss ausgewählt
  bleiben. Dies ist eine Metadaten-Heuristik, kein Hardware-Nachweis.
  Bei einer mehrdeutigen Kennung wird kein Service gebunden.
  Für die Anlage mit Pylontech + Daly: beide virtuellen Quellen ausgeschaltet lassen.
- Physische Gerätekennungen aus v0.40 und deren Einstellungen bleiben erhalten.
  Bei anderer Seriennummer/Treiberkennung/DeviceInstance wird die Identität nicht
  ungeprüft übernommen. USB-Wechsel allein ändert die Identität nicht.
- Netzstatus wird rein lesend aus dem aktiven VE.Bus-Dienst ermittelt (kein USB-Port
  fest codiert). „AC getrennt“ bedeutet nicht zwingend öffentlicher Netzausfall.
  „Netzverlust“ setzt die entsprechende VE.Bus-Alarmmeldung voraus.
  Das ESS-Leistungslimit wird bei AC-Trennung NICHT freigegeben oder überschrieben.
  Laut Victron gilt das ESS-Wechselrichterlimit bei Netzausfall ohnehin nicht;
  das vorhandene Limit bleibt für die Netzrückkehr erhalten. BMS/DVCC, Verkabelung
  und tatsächliche Ersatzstromfähigkeit der Anlage bleiben maßgeblich.
- Persistentes Ereignisprotokoll für Schutzanforderungen, Freigaben, Simulation,
  Fehler und AC-Statuswechsel: /data/conf/BatteryGuard/events.json (max. 200).
  Der Zeitpunkt ist der Zeitpunkt der beobachteten Schutzanforderung, nicht
  zwingend einer bestätigten SetValue-Operation. Erst v0.41 erzeugt Historie.
- Das technische runit-Log bleibt /var/log/BatteryGuard/current.
  GUI v0.21 zeigt die letzten 100 Zeilen der aktuellen Datei (keine Archive).

## Update von v0.40

Nicht bei niedrigem SOC, Netzausfall oder aktiver Schutzsperre aktualisieren.
Erst wenn alle überwachten Batterien ausreichend geladen sind, Netz vorhanden,
und /data/conf/BatteryGuard/state.json NICHT existiert, den Debug-Modus
einschalten und kontrolliert aktualisieren. Nicht state.json löschen und
nicht blind das ESS-Limit freigeben. Die dynamische Registry wird beibehalten;
neue virtuelle Quellen erzeugen zusätzliche Einstellungen, standardmäßig aus.

Dateien in das bestehende Repo BatteryGuard kopieren.
setup, services/BatteryGuard/run sowie services/BatteryGuard/log/run müssen
im Git-Index ausführbar bleiben. GUI-Update separat (keine Patch-Ersetzung).
Bei Rückkehr zu v0.40 vorher virtuelle Quellen deaktivieren, niemals bei
laufendem Schutz downgraden. Der alte Code kennt die zusätzliche Freigabe nicht.

## Prüfen

    svstat /service/BatteryGuard
    python3 /data/BatteryGuard/battery_guard.py --status
    tail -n 40 /var/log/BatteryGuard/current
    cat /data/conf/BatteryGuard/events.json
    test ! -f /data/conf/BatteryGuard/state.json && echo "Kein offener Schutzstatus"

Die flüchtige Statusdatei ist /run/BatteryGuard/status.json.
Persistente Einstellungen bleiben im Victron localsettings, Identitäten in
/data/conf/BatteryGuard/batteries.json und echte aktive Sperren in state.json.
Der GUI-Status ist nur eine Anzeige, die auch ausfallen kann.
Bei absichtlichem Debug-Test keine echte ESS-Schreibaktion erwarten.
Bei produktivem Test mit ausreichend Reserve zunächst Simulation prüfen und
anschließend den kontrollierten echten ESS-Schutztest bei Netzbetrieb wiederholen.
Ersatzstrom-Verhalten am echten System nur im vorgesehenen, sicheren
Testverfahren prüfen, nicht an spannungsführender Installation arbeiten.

36 lokale Python-Tests erfolgreich, einschließlich v0.40-Migration, virtueller
Quellen, bestehender Schutzlogik, VE.Bus-Simulation und Ereignisjournal.
Realer D-Bus-/QML-Test sowie Firmwareupdate für v0.41 stehen aus.
