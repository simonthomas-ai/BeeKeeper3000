# Live-Prüfstand – 30.11.2026, 02:38 CET

> Dieser Abschnitt ist der aktuelle Status für den untenstehenden Feldtest-Leitfaden. Ältere datierte Prüfstände weiter unten sind Historie und dürfen nicht als aktueller Main-/PR-Stand verwendet werden.

## Verifizierte Repository- und CI-Stände

- BeeKeeper3000 main: `04dd0e531acc3bd63d6fa0b2ea193ad997bae8cf`.
- Beekeeper-Monitor main: `71bbf25a36fc1eec2f54d7594f50ef95c9af6f94`; der Monitor-Pin wurde mit diesem Commit auf den aktuellen BeeKeeper-Main gesetzt.
- BeeKeeper-Main: Quality Gates [#46330882243](https://github.com/simonthomas-ai/BeeKeeper3000/actions/runs/46330882243), Network Tests [#46330882218](https://github.com/simonthomas-ai/BeeKeeper3000/actions/runs/46330882218), CodeQL [#46330882222](https://github.com/simonthomas-ai/BeeKeeper3000/actions/runs/46330882222) und Supply Chain/SBOM [#46330882262](https://github.com/simonthomas-ai/BeeKeeper3000/actions/runs/46330882262) sind auf exakt diesem Main-Commit erfolgreich.
- Monitor-Main: Gesamttest [#46331593871](https://github.com/simonthomas-ai/Beekeeper-Monitor/actions/runs/46331593871), Repository-Integration [#46331593858](https://github.com/simonthomas-ai/Beekeeper-Monitor/actions/runs/46331593858) und CodeQL [#46331593857](https://github.com/simonthomas-ai/Beekeeper-Monitor/actions/runs/46331593857) sind auf exakt diesem Main-Commit erfolgreich. Der Cross-Repository-Lauf hat den BeeKeeper-Commit `04dd0e531acc3bd63d6fa0b2ea193ad997bae8cf` ausgecheckt.

## Weiterhin kritische Herkunftslücke

Der aktuelle Main-Code in `network/source_events.py` setzt bei fehlendem `origin` weiterhin `camera` als Standard. Auch `monitor-bridge/bridge.mjs` behandelt ein fehlendes Feld weiterhin als `camera`. Das ist keine Herkunftsbestätigung: alte lokale Medienimporte konnten dasselbe unmarkierte Outbox-Schema verwenden.

Der Draft [BeeKeeper PR #165](https://github.com/simonthomas-ai/BeeKeeper3000/pull/165) enthält die fail-closed-Quarantäne (`legacy_unverified`) und die dazugehörigen Outbox-/Bridge-Änderungen. Aktueller PR-Head: `2f6ee4e07b96c724529cfba2ae58b02dc28bce03`; Compare gegen Main: 11 Commits voraus / 2 zurück; GitHub meldet `mergeable=false`. Die sechs CI-Gruppen waren auf diesem PR-Head erfolgreich, aber die Läufe stammen vor den beiden jüngsten Main-Commits. Nach Synchronisierung müssen sie erneut ausgeführt werden.

**PR #165 bleibt Draft.** Eine geordnet gestoppte, konsistente Stationssicherung und die kontrollierte Altclientprüfung liegen nicht vor. Keine automatische Migration, kein Merge und keine Umklassifizierung alter Ereignisse.

## Backup-Audit: verbesserte Prüfungen, aber kein Stationsnachweis

Main enthält inzwischen:
- Prüfung auf Symlinks/Junctions, Hardlinks und unsichere bzw. nicht leere SQLite-Sidecars;
- SQLite `PRAGMA integrity_check(1)` vor dem Auslesen;
- read-only/immutable Verbindung und reine aggregierte Zählerausgabe.

Das Tool wurde nur mit synthetischen CI-Fixtures geprüft. Es wurde keine reale Stationsdatenbank gelesen. Zwischen Pfadprüfung und SQLite-Öffnung bleibt ein möglicher TOCTOU-Rest; das Tool nur auf einer geschützten, geordnet gestoppten und konsistenten Kopie ausführen. Exitcode 0 ist keine Herkunftsattestierung.

## KI-, Daten- und Hardwarefreigabe

Der aktuelle Monitor-Gesamttest [#46331593871](https://github.com/simonthomas-ai/Beekeeper-Monitor/actions/runs/46331593871) ist als Software-CI erfolgreich, weist im Freigabebericht aber weiterhin `MODEL_STATUS=failure`, `TRAINING_STATUS=failure` und `ANNOTATIONS_STATUS=failure` aus. Die Logs melden 0 Bilder/0 Labels in Train/Val/Test, fehlendes Provenienzmanifest und fehlende `training/reviewed-annotations.json`. Der Trainings-Validator scheitert erwartungsgemäß an dem nicht vorhandenen `datasets/beekeeper/`-Verzeichnis. Das sind Readiness-Blockaden, keine durch grüne CI aufgehobenen Fehler.

Der vollständige geerbte Hornet3000-C++-Quellbaum und ein realer Kamera-/Modell-Producer sind weiterhin nicht integriert; die Referenz-Source-API allein ist keine Kameraanbindung. Keine Gewichte oder Datensätze sind für Runtime/Training freigegeben; alle Modellkandidaten bleiben gesperrt. Keine 99-%-Erkennungsqualität, reale Kamera-Inferenz oder Alarmzustellung nachgewiesen.

## Sicherheits- und Betriebsgrenzen

- Beide öffentlichen Repositories melden für `main` `protected=false`; Branch-Protection/Rulesets sind nicht eingerichtet.
- Monitor meldet `has_pages=true`, während `pages.yml` nur lokale Prüfung/Staging ohne Upload/Deploy enthält. Die tatsächliche Pages-Quelle ist nicht verifiziert; keine Veröffentlichung aus diesem Audit ausgelöst.
- Impressum und Datenschutzhinweise enthalten noch Betreiber-/Kontakt-/Rechtsgrundlagen-Platzhalter.
- Root-Lizenzen und vollständige Rechteketten für geerbten Quellcode, Gewichte und Bilddatensätze fehlen bzw. sind nicht freigegeben. Repository-Lizenzhinweise allein geben keine Gewichts- oder Trainingsbildrechte.

**Zulässig bleibt nur ein beaufsichtigter lokaler No-AI-Test.** Keine Dauer-Inferenz, automatischen Hornissenalarme, öffentliche Ports oder automatische Foto-/GPS-Übertragung.

---

# Feldtest ohne KI-Erkennung

**Zweck:** Einen begrenzten, nicht-inferierenden Stations- und Bedienungs-Feldtest starten, obwohl im BeeKeeper3000-Checkout kein rechtlich und technisch freigegebenes Modell vorliegt. Das ist **keine** Abnahme der automatischen Erkennung und erzeugt keine Kamera-Erkennungsereignisse.

## Implementierungsstatus

Der ZIP/JSONL-Validator, der gruppierte Splitter und der reproduzierbare Siebenklassen-Trainer samt optionalem binärem `vespa_velutina`-Task sind inzwischen in `main` vorhanden. Der Monitor-ZIP-Export wurde gegen den gepinnten BeeKeeper3000-Validator und per Fixture-Roundtrip geprüft; das bestätigt nur die Import-/Vertragskompatibilität, nicht Bildqualität, Modelltraining oder Erkennungsleistung. Für ein echtes Training fehlen weiterhin `datasets/beekeeper/` mit vollständig geprüften Bild-/Label-/Provenienzdaten und `training/reviewed-annotations.json`. Es gibt weiterhin keinen freigegebenen Realbild-Datensatz, kein trainiertes oder integriertes Modell, keinen unabhängigen Feld-Holdout und keine Alarmfreigabe. Der Kamera-/KI-Pfad bleibt deaktiviert.

## Modellbestand: lokaler Checkout und externer Kandidat

Im BeeKeeper3000-Checkout und in den hier verfügbaren Archivdateien wurde keine ONNX-/PT-Gewichtsdatei gefunden. Das Beispielmanifest ist weiterhin absichtlich ungültig.

Eine gleichnamige Datei ist tatsächlich **extern** im öffentlichen, archivierten Repository [vespCV/hornet3000](https://github.com/vespCV/hornet3000) vorhanden: `yolov8sModel/best.onnx`, 44.737.849 Byte (Git-Blob `97fb748affc642238c1135768a53098f594de0d1`) bei Upstream-Commit [`78f51980ee99e45748e78e54dd1312cff846a5ac`](https://github.com/vespCV/hornet3000/commit/78f51980ee99e45748e78e54dd1312cff846a5ac). `best8.onnx` und `best_default.onnx` verweisen dort auf denselben Git-Blob; `best9.onnx` hat bei gleicher Dateigröße einen anderen Blob. Diese Git-Objekt-IDs sind **keine SHA-256-Prüfsummen der Modelldatei**. Die Datei wurde für diese Arbeit nicht heruntergeladen oder in dieses Projekt übernommen.

Das gepinnte Upstream-Commit enthält eine Repository-`LICENSE` unter GPL-3.0. Das belegt für sich allein weder die Lizenz oder Weitergabefähigkeit des konkreten Gewichts, noch die Rechte der Trainingsbilder oder die Einwilligung zur Weiterverarbeitung. Das README nennt das Kaggle-Training- und Validierungsdataset `vespa-velutina-v-crabro-vespulina-vulgaris` und sagt, Bilder seien überwiegend aus waarnemingen.nl/Observation.org mit „alle teilbaren Lizenzen“ zusammengestellt. Es enthält weder eine maschinenlesbare Dataset-Lizenzakte noch individuelle Bildrechte, Attributionen, Datensatz-Revision, Bild-/Label-Hashes oder eine überprüfbare Zuordnung zu Train/Val/Test. Das ist daher ein **Prüfkandidat**, kein freigegebenes BeeKeeper3000-Modell.

Technisch ist die Integration ebenfalls nicht nachgewiesen: `yolov8sModel/args.yaml` dokumentiert `task: detect`, YOLOv8s, `imgsz: 640`, `pretrained: true` und Determinismus-Seed 0. Eine gepinnte Dataset-Konfiguration in `colab/config.yaml` listet drei Ausgabeklassen in dieser Reihenfolge: `0: Vespa_velutina`, `1: Vespa_crabro`, `2: Vespula_vulgaris`. Diese YAML-Reihenfolge ist eine starke Upstream-Quellenangabe, aber sie beweist nicht die tatsächliche ONNX-Graph-Reihenfolge oder Klassensemantik jeder Exportvariante. Ohne lokale Datei kann auch die echte Ein-/Ausgabeschnittstelle nicht gemessen werden. BeeKeeper3000 akzeptiert derzeit nur explizite Post-NMS-`xyxy`-/Scores-/Klassen-Ausgaben beziehungsweise `matrix6`; ein bestätigtes Roh-ONNX-I/O- und NMS-Ergebnis für diese Datei liegt nicht vor. Die verfügbaren drei Klassen decken weder `other_vespidae`, Honigbiene, Hummel, Schwebfliege noch sonstige Insekten des Monitor-Siebenklassen-Katalogs ab. Ohne konkrete Datei-/SHA-256, Rechtsfreigabe, Graph-I/O, tatsächliche NMS-Ausgabe und unabhängige Holdout-Evaluation darf der Kandidat nicht aktiviert werden.

## Was dieser Test abdeckt

- Basisdienste, Loopback-APIs und Monitor-Verbindung auf dem tatsächlichen Stationsgerät.
- Optionale Verbindung zu einer echten Kamera durch genau einen gelesenen Frame; das Bild wird nicht gespeichert.
- Manuelle, vom Beobachter eingegebene Sichtungen in der lokalen Mobile-PWA. Diese bleiben in der Browser-IndexedDB.

Er startet ausdrücklich **nicht** `camera.runtime`, führt keine Inferenz aus, sendet keine Test-Sichtungen und erzeugt keine produktiven Alarme. Ein nicht gesetztes/lokales Modellmanifest und der Status `WARN: no model configured` sind in diesem Ablauf erwartet. Der ONNX-Nullbild-Smoke-Test im Stationsdoctor prüft nur Software-Ausführbarkeit und ist kein Feldtest.

## Datenfluss- und Sicherheitsgrenzen

Prüfstand 29.11.2026: BeeKeeper3000-Main steht auf `08000fabcb3ba1687764a7dd95c1d28b3d054533`. Main akzeptiert die sechs bisherigen Pflichtfelder sowie optional `origin`; fehlt das Feld, normalisiert die Source API es aus Legacy-Kompatibilitätsgründen weiterhin zu `camera`. Auch der Kamera-Event-Builder und die kameraeigene Outbox verwenden in Main noch das Sechs-Felder-Schema. Das ist eine bekannte Herkunftsmehrdeutigkeit: `origin` ist ein vom Client geliefertes Routing-Merkmal und **keine kryptografische Bestätigung**, dass tatsächlich eine Kamera das Ereignis erzeugt hat. Loopback-Bindung und API-Schlüssel begrenzen den Zugriff, beweisen aber nicht den physischen Ursprung.

Der offene Draft [BeeKeeper3000 PR #165](https://github.com/simonthomas-ai/BeeKeeper3000/pull/165) hat den aktuellen Head `be21c4f64e32be266d81414b94e908e00872faf6` und basiert auf BeeKeeper3000-Main `08000fabcb3ba1687764a7dd95c1d28b3d054533`. Auf exakt diesem PR-Head waren am 29.11.2026 alle sechs CI-Gruppen erfolgreich (Quality Gates, Network Tests, Bridge Security, Windows Station Launcher, Supply Chain und CodeQL). Der gestufte Fix verlangt bei neuen Producer-Ereignissen `origin=camera` oder `origin=manual_observation`; ältere Source-API-POSTs ohne `origin` bleiben zunächst schreibkompatibel, werden aber als `legacy_unverified` gespeichert und von der Bridge nicht weitergeleitet. Schema-valide Legacy-Ereignisse werden aggregiert quarantänisiert; ungültige Ereignisse stoppen weiterhin fail-closed. Die Änderung ist **noch nicht in Main gemergt**; CI verwendet synthetische/Loopback-Tests und ersetzt keine Stationsabnahme.

**Upgrade-Risiko:** Vor der Shadow-only-Sperre für lokale Medien am 27.11.2026 konnten ältere lokale Medienimporte unmarkierte Metadaten in dieselbe SQLite-Outbox schreiben. Ein alter Datensatz ohne `origin` lässt sich deshalb nicht sicher als Kamera- oder Medienereignis zuordnen. Die in PR #165 vorgeschlagene Outbox-Migration weist solche Zeilen zurück, ändert die Payload nicht und startet fail-closed. Vor einem Upgrade die Station geordnet stoppen, eine konsistente Sicherung erstellen und ausschließlich diese Kopie read-only prüfen:

```powershell
python -m camera.audit_outbox_origins --database "<pfad-zur-gestoppten-sicherung>"
```

Der Preflight gibt nur aggregierte Zähler aus und migriert, repariert oder klassifiziert keine Ereignisse. Exitcode `2` (`BLOCKED_REQUIRES_MANUAL_REVIEW`) oder `3` (`ERROR`) bedeutet: Upgrade stoppen und Ursache außerhalb der Produktionsdatenbank klären. Exitcode `0` bedeutet nur `EMPTY_OUTBOX` oder `STRUCTURALLY_COMPATIBLE_NOT_AUTHENTICATED`; er ist weder Herkunftsnachweis noch Upgrade-/KI-Freigabe. Keine automatische Ergänzung von `origin=camera` und keine manuelle Änderung an der Produktionsdatenbank. `origin` bleibt clientgeliefertes Routing-Metadatum, keine kryptografische Producer-Attestierung. Bereits in Main gespeicherte Legacy-Ereignisse mit früher automatisch ergänztem Wert `camera` sind nicht rückwirkend verifizierbar.

Die Mobile-PWA exportiert v2 mit explizitem `origin: manual_observation`; der Importer weist Kamera- und unbekannte Ursprünge ab. Die Bridge bildet manuelle Sichtungen als eigenen Monitor-Typ `manual_observation` mit `observer_report`-Kennzeichnung ab. Das ist eine menschlich eingegebene Beobachtung, **keine** Kameraerkennung, Modellkonfidenz oder Expertenbestätigung. Der Monitor-Warnpfad schließt diesen Typ aus. Beekeeper-Monitor-Main steht auf `8889e8abf9970ee71120480950dd2ed28ed2794d`; PR #399 hat den Main-Pin auf BeeKeeper3000-Main `08000fabcb3ba1687764a7dd95c1d28b3d054533` aktualisiert. Der offene Monitor-Draft [PR #397](https://github.com/simonthomas-ai/Beekeeper-Monitor/pull/397) hat Head `9cd4dae592233bfa6b234b942779fc4cd1a99840` und prüft zusätzlich BeeKeeper PR #165 Head `be21c4f64e32be266d81414b94e908e00872faf6`. Nach dem Monitor-Main-Merge von PR #399 ist PR #397 nicht mehr mergebar (`mergeable=false`); er muss nach der endgültigen BeeKeeper-#165-Integration auf den dann aktuellen Main-Stand neu aufgebaut und erneut getestet werden.

Zusätzliche Integrationsgrenze: `monitor-bridge/README.md` dokumentiert, dass der vollständige geerbte Hornet3000-1.6.0-C++-Quellbaum in diesem Repository weiterhin fehlt und kein Kamera-/Modell-Producer automatisch POST-Ereignisse an die eigenständige Source API sendet. Die Bridge ist damit ein getesteter Referenzadapter, aber noch kein nachgewiesener Retrofit des ursprünglichen C++-Daemons. Vor realen Detektionen muss ein vertrauenswürdiger lokaler Producer eingerichtet und auf der Station Ende-zu-Ende abgenommen werden. Synthetische Bridge-Tests und ein einzelner Kamera-Frame belegen diesen Datenpfad nicht.

Manuelle Sichtungen verbleiben zunächst im Browser. Ein Betreiber kann einen v2-Export nach eigener Prüfung bewusst in die lokale Source API importieren. Die Bridge überträgt ihn als `manual_observation`; er wird nicht als Kameraerkennung behandelt und löst keine KI-Warnung aus. Der Import ist eine einzelne lokale Betreiberaktion, keine automatische Synchronisierung. Keine künstlichen Ereignisse in eine Feldstation oder Produktionsdatenbank einspeisen.

## Voraussetzungen

- Raspberry Pi OS / Debian Bookworm oder neuer mit systemd, Python 3.11+ und Node.js 20+; konkrete Pi-Platine, Kamera, Firmware und Treiber vor Ort erfassen. Windows 10/11 kann denselben Ablauf für die Basisstation nutzen.
- Lokale BeeKeeper3000- und Beekeeper-Monitor-Checkouts. Monitor- und Quell-API-Schlüssel müssen vor dem Start lokal eingerichtet sein; niemals in Befehle, Logs oder dieses Protokoll kopieren.
- Für den optionalen Kameraverbindungstest: OpenCV aus `camera/requirements.txt` (`opencv-python-headless==4.14.0.94`, Apache-2.0). Die ONNX-Abhängigkeit (`onnxruntime==1.32.0`, MIT) und ein Modell werden für diesen No-AI-Test nicht benötigt.
- Kein zusätzliches Modell, Datensatz, Anbieter oder Paket wird heruntergeladen. Die im Upstream-Repository vorhandene ONNX-Datei ist noch nicht geprüft oder integriert und darf nicht als lokales Modell behandelt werden.

## Startsequenz für Linux / Raspberry Pi

Im BeeKeeper3000-Checkout zunächst nur die Voraussetzungen prüfen, dann die drei Basisdienste installieren und starten:

```sh
sudo bash scripts/install-linux.sh \
  --beekeeper-repo "$PWD" \
  --monitor-repo "../Beekeeper-Monitor" \
  --validate-only

sudo bash scripts/install-linux.sh \
  --beekeeper-repo "$PWD" \
  --monitor-repo "../Beekeeper-Monitor"

systemctl is-active beekeeper-monitor beekeeper-source-api beekeeper-bridge
python3 scripts/station_doctor.py --monitor-repo "../Beekeeper-Monitor" --no-model --json
```

Der Doctor muss die Repository- und Laufzeitprüfungen bestehen; nach gestarteten Diensten muss er die lokalen APIs erreichen. Authentifizierung wird nur geprüft, wenn die jeweiligen Schlüssel bereits in der Prozessumgebung vorhanden sind. Kein API-Port darf öffentlich freigegeben sein. Die Basisinstallation startet keine Kamera und aktiviert keine KI.

## Optionale echte Kameraverbindungsprüfung

Dieser Test öffnet die angegebene Kamera explizit, liest einen Frame und gibt die Kamera danach frei. Er speichert oder überträgt den Frame nicht und erstellt keine Kandidatenmeldung. Auch ein eventuell im Elternprozess gesetztes `BEEKEEPER_MODEL_MANIFEST` wird während dieses Tests unterdrückt und danach wiederhergestellt; es wird keine ONNX-Inferenz ausgeführt. Für Windows die verdeckte Eingabe verwenden:

```powershell
.\scripts\Test-BeeKeeperCamera.ps1 -PythonExe ".\.venv-camera\Scripts\python.exe"
```

Unter Linux Modellkonfiguration in einer Subshell ausblenden, Quelle interaktiv und ohne Echo setzen, prüfen und mit Ende der Subshell entfernen:

```sh
(
  unset BEEKEEPER_MODEL_MANIFEST
  read -r -s -p "Kameraindex, lokaler Pfad oder RTSP(S)-URL: " BEEKEEPER_CAMERA_SOURCE
  printf '\n'
  export BEEKEEPER_CAMERA_SOURCE
  python3 scripts/station_doctor.py \
    --monitor-repo "../Beekeeper-Monitor" \
    --no-model \
    --test-camera \
    --json
)
```

RTSP-Zugangsdaten weder in die Shell-Historie noch in Logs oder Testnotizen schreiben. Eine erfolgreiche Zeile `Live camera test` belegt nur, dass die Kamera geöffnet und ein Frame gelesen wurde. Bei einem nicht-null Exitcode die einzelnen Prüfzeilen auswerten: Der Doctor kann unabhängig vom Kameratest an nicht laufenden Diensten scheitern.

## Manuelle Beobachtung und optionaler lokaler Import

Die Mobile-PWA kann zur Bedienungsprobe auf demselben Stationsgerät lokal bereitgestellt werden:

```sh
python3 -m http.server 8000 --bind 127.0.0.1 --directory mobile-pwa
```

Auf diesem Gerät `http://127.0.0.1:8000/` öffnen und ausschließlich tatsächlich beobachtete Fälle manuell erfassen. Die Beobachterangabe ist weder Modellkonfidenz noch Expertenbestätigung. PWA-Datensätze bleiben in der lokalen Browser-IndexedDB; es gibt keine automatische Synchronisierung. Fotos, GPS und Notizen für diesen ersten Versuch ausgeschaltet lassen. Ein Export enthält nur die begrenzten Metadaten plus `origin=manual_observation`. Der Betreiber kann den v2-Export jetzt bewusst mit `scripts/Import-BeeKeeperMobileExport.ps1` an die fest codierte Loopback-Source-API übergeben, wenn beide lokalen Checkouts mindestens BeeKeeper3000 `6adf0235` und Monitor `30d7d98b` enthalten und die lokalen Dienste laufen. Der Importer weist alte v1-Exporte und jeden anderen Ursprung ab; die Bridge legt den Eintrag als `manual_observation` ab. Es werden nur die begrenzten Metadaten übertragen, niemals Fotos, GPS, Kompasswerte oder Notizen. Zugangsdaten nicht in die Shell-Historie schreiben. Server mit `Ctrl+C` beenden.

## Protokoll und Abbruch

Für den Feldbericht Gerät/Revision, Betriebssystem, Kamera/Firmware, Verbindung, Start-/Endzeit, Doctor-Ergebnis, erfolgreiche Frameaufnahme sowie Abbrüche notieren. Keine Passwörter, Kamera-URLs, Privatkoordinaten, Medien oder Personenangaben aufnehmen. Tests sofort abbrechen, wenn Daten unerwartet außerhalb des Geräts erscheinen, eine URL oder ein Schlüssel protokolliert wird oder eine manuelle Sichtung als Kameraereignis gespeichert wird.

Den Kameratest nach einem Frame beenden; den lokalen PWA-Webserver mit `Ctrl+C` stoppen. Basisdienste können ohne Datenlöschung angehalten werden:

```sh
sudo systemctl stop beekeeper-bridge beekeeper-source-api beekeeper-monitor
```

## Was weiterhin blockiert ist

- Automatische Detektion und jede Qualitätsaussage bleiben blockiert: kein lokales, freigegebenes und kompatibilitätsgeprüftes ONNX-Modell, keine belegte vollständige Rechtekette/fachliche Freigabe des externen Kandidaten, kein unabhängiger BeeKeeper-Holdoutbestand und keine gemessenen Kennzahlen.
- Ein einzelner Kamera-Frame ist keine Dauerbetriebs-, Wiederverbindungs-, Datenschutz- oder Feldleistungsprüfung.
- Das Feldprotokoll erzeugt keine automatischen Beobachtungen. Der optionale manuelle v2-Import ist über `manual_observation` integriert, bleibt aber eine bewusste lokale Betreiberaktion und aktiviert weder KI noch Warnungen.
- Der tatsächliche Raspberry-Pi-/Kameratest, Datenschutzfreigabe, Datenaufbewahrung und Betreiberrollen müssen vor Ort entschieden und nachgewiesen werden.


## Read-only Outbox-Vorprüfung vor einem Upgrade

Vor dem Wechsel auf einen Build, der fehlende Ereignis-Herkunft nicht mehr akzeptiert, zuerst die Station geordnet stoppen und eine konsistente, lokal geschützte SQLite-Sicherung erstellen. Nicht auf der laufenden Produktionsdatenbank testen.

Auf einer **Kopie** der gestoppten und vollständig checkpointeten Datenbank ausführen:

```sh
python -m camera.audit_outbox_origins --database /pfad/zur/sicherung/outbox.sqlite3
```

Der Prüfer öffnet die Datei ausschließlich mit SQLite `mode=ro&immutable=1`. Datenbank und vorhandene Sidecars müssen reguläre Dateien mit genau einem Hardlink sein; symbolische Links/Junctions werden abgewiesen. Nicht leere `-wal`-, `-shm`- oder `-journal`-Sidecars werden abgewiesen, damit kein unvollständiger oder noch geteilter Snapshot als vollständig ausgegeben wird. Die Ausgabe enthält ausschließlich aggregierte Zähler; keine Ereignis-IDs, Stationsnamen, Payloads oder Dateipfade. Die Datenbank wird weder migriert noch repariert oder verändert.

- Exitcode `0`: leer oder strukturell kompatible explizite Kameraeinträge; **keine** Herkunfts- oder Hardwarebestätigung.
- Exitcode `2`: fehlende Herkunft, Nicht-Kamera-Herkunft, ungültiges JSON oder ungültiges Schema; Upgrade anhalten und die Sicherung manuell prüfen.
- Exitcode `3`: Datenbank oder Snapshot nicht lesbar; keine Aussage zur Upgradefähigkeit.

`STRUCTURALLY_COMPATIBLE_NOT_AUTHENTICATED` bedeutet nur, dass die gespeicherten Zeilen dem aktuellen Kamera-Schema entsprechen. `origin=camera` bleibt clientgeliefertes Metadatum und beweist keine physische Kameraquelle. Der Prüfer gibt keine Upgradefreigabe und schreibt niemals `origin=camera` in alte Zeilen. Unklare Datensätze nicht löschen oder in der Produktionsdatenbank manuell umetikettieren.
