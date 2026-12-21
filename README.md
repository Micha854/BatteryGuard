# BatteryGuard v0.43 (Venus OS)

Zusätzlicher softwarebasierter ESS-SOC-Schutz, unabhängig von BatteryGuardGui.
Ersetzt kein BMS und keinen Hardware-Schutz. 0 W begrenzt die ESS-Entladung
bei Netzbetrieb, nicht direkte Ausgleichsströme zwischen parallelen Akkus,
alle DC-Verbraucher oder Ersatzstrom im Inselbetrieb.

## Neu in v0.43
Optionaler, unabhängiger VRM-Statusdienst für einen virtuellen digitalen
Eingang „BatteryGuard Protect“ (Instanz 230). Standardmäßig deaktiviert.
Über eine einmalige VRM-Alarmregel auf HIGH wird eine echte aktive
BatteryGuard-Sperre im Portal sichtbar; Wiederfreigabe = LOW.
Siehe VRM.txt für den sicheren Test und die Einrichtung. Die eigentliche
Schutzlogik wurde nicht geändert. Die neue Funktion benötigt keine
API-Token und keine neuere Firmware. VRM-Anzeige und Zustellung müssen
auf dem Zielsystem verifiziert werden.

## Neu in v0.42

- Ausschalten oder Debug-Modus allein beendet eine aktive Sperre weiterhin NICHT.
- Separater Menüpunkt „Schutzsperre manuell aufheben“ (GUI v0.22).
  Zuerst BatteryGuard im Hauptmenü ausschalten. Dann die Warnung lesen und
  „Freigabe verbindlich bestätigen“ wählen. Diese Aktion ist ausdrücklich
  eine reale ESS-Freigabe, auch im Debug-Modus. Nur bei sicherem Ladezustand
  ausführen; die individuelle SOC-Sperre steht danach nicht mehr zur Verfügung.
- Der Core verarbeitet die einmalige Anforderung nur, wenn Enabled tatsächlich
  0 ist und ein eigener, gültiger gespeicherter Schutzstatus existiert.
  Der vorherige Wert von /Settings/CGwacs/MaxDischargePower wird wiederhergestellt
  und rückgelesen. Erst danach wird der persistente Sperrstatus entfernt.
  Ein vorheriges Limit von 0 W bleibt 0 W; BMS-, DVCC- und ESS-Min-SOC-
  Einstellungen werden nicht geändert. BatteryGuard bleibt ausgeschaltet.
- Überholte Anforderungen werden beim Start und nach Fehlern beim
  Einstellungszugriff verworfen. Bei fehlgeschlagener Bestätigung bleibt die
  Sperre soweit technisch möglich bestehen; der Dienst versucht 0 W
  erneut zu bestätigen. Keine automatische Wiederholung der Freigabe.
- Das Ereignisprotokoll unterscheidet manuelle von automatischer Freigabe.
- GUI v0.22 formatiert alle Logzeiten und den letzten Schutzzeitpunkt anhand
  von /Settings/System/TimeZone (z. B. Europe/Berlin), inklusive DST. UTC
  wird intern gespeichert. Die Linux-Systemzeitzone bleibt unverändert.

## Weiterhin enthalten (v0.41)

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

## Update von v0.42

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

67 lokale Python-Tests erfolgreich, einschließlich VRM-Status und manueller Freigabe,
Startschutz gegen alte Anfragen, v0.40-Migration, virtueller Quellen,
VE.Bus-Simulation und Ereignisjournal. Reale D-Bus-/QML-Tests sowie
Firmwareupdate für v0.43 stehen aus.
