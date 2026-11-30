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

**Verifizierter Stand 30.11.2026**
- BeeKeeper3000-Main: `255cf16551692fc2052b6235d4a654e262eefdc3`.
- Beekeeper-Monitor-Main: `0e6f2bc3f8a3a0e060b6911f31f60ad2e877fcd2` (Dokumentations-Merge nach dem zuvor getesteten Softwarestand).
- Der Monitor-Integrationslauf [#46366149252](https://github.com/simonthomas-ai/Beekeeper-Monitor/actions/runs/46366149252) hat BeeKeeper-Main `255cf165` ausgecheckt und 205 **synthetische** Ereignisse über SQLite-Outbox/Source-API/Bridge/Monitor verarbeitet. Das belegt den lokalen Softwarevertrag, nicht eine reale Kamera oder KI-Inferenz.

### Herkunft von Source-API-Ereignissen

Die aktuelle Main-Version normalisiert ein fehlendes `origin` **nicht** mehr zu `camera`:
- `network/source_events.py` akzeptiert für Übergangsclients die sechs Pflichtfelder sowie optional `origin`.
- Fehlt `origin`, wird `legacy_unverified` gespeichert.
- `network/source_event_store.py` ergänzt an der API-Speichergrenze das servergenerierte boolesche Feld `origin_explicit`. Es dokumentiert nur, ob der POST das Feld ausdrücklich enthielt; es ist keine Authentifizierung.
- Die Bridge leitet nur Ereignisse mit `origin_explicit: true` weiter. Alte gespeicherte Zeilen ohne diesen Marker bleiben quarantänisiert.
- Neue Kamera-Producer müssen ausdrücklich `origin: camera` senden; manuelle Meldungen verwenden `origin: manual_observation`. Beide Werte bleiben clientgelieferte Routing-Metadaten und beweisen keine physische Quelle oder fachliche Artbestimmung.

Die kameraeigene Main-Outbox `camera/outbox.py` verlangt bereits das strikte Sieben-Felder-Schema einschließlich `origin=camera`. Der Kamera-/ONNX-Pfad bleibt dennoch Shadow-only; Vorhersagen werden verworfen. Ein echtes Kamera-/Modell-Producer-Programm, das automatisch die Source API befüllt, ist nicht nachgewiesen.

### Offene Herkunfts- und Pfadsicherheitsarbeiten

- [BeeKeeper PR #165](https://github.com/simonthomas-ai/BeeKeeper3000/pull/165): Head `19516f0734c8708ee0c7a69a99f531222775e958`, 22 Commits voraus / 1 zurück, Vergleich divergent. Fünf sichtbare CI-Gruppen auf diesem exakten Head waren erfolgreich: Network [#46357060383](https://github.com/simonthomas-ai/BeeKeeper3000/actions/runs/46357060383), Supply Chain [#46357060399](https://github.com/simonthomas-ai/BeeKeeper3000/actions/runs/46357060399), Windows Launcher [#46357060351](https://github.com/simonthomas-ai/BeeKeeper3000/actions/runs/46357060351), Quality Gates [#46357060395](https://github.com/simonthomas-ai/BeeKeeper3000/actions/runs/46357060395) und CodeQL [#46357060424](https://github.com/simonthomas-ai/BeeKeeper3000/actions/runs/46357060424). Der PR bleibt Draft; vor Merge sind eine konsistente Stationssicherung und die Altclientprüfung erforderlich.
- [BeeKeeper PR #181](https://github.com/simonthomas-ai/BeeKeeper3000/pull/181) härtet das Source-Journal gegen Symlink-/Junction-, Hardlink-, Sonderdatei- und `..`-Pfadumgehungen. Aktueller Head `4bbf0785afeea03854311f6d4051ba52013bf5c4`; Network, Quality Gates und CodeQL [#46414340700](https://github.com/simonthomas-ai/BeeKeeper3000/actions/runs/46414340700), [#46414340746](https://github.com/simonthomas-ai/BeeKeeper3000/actions/runs/46414340746), [#46414340816](https://github.com/simonthomas-ai/BeeKeeper3000/actions/runs/46414340816) erfolgreich.
- [BeeKeeper PR #182](https://github.com/simonthomas-ai/BeeKeeper3000/pull/182) härtet die Kamera-Outbox gegen dieselben `..`-Normalisierungsumgehungen sowie Hardlinks und Sonderdateien. Aktueller Head `0594ea68657bdccb26650cb576e304b63b0dec8e`; Quality Gates, Network, Supply Chain und CodeQL [#46414346557](https://github.com/simonthomas-ai/BeeKeeper3000/actions/runs/46414346557), [#46414346590](https://github.com/simonthomas-ai/BeeKeeper3000/actions/runs/46414346590), [#46414346514](https://github.com/simonthomas-ai/BeeKeeper3000/actions/runs/46414346514), [#46414346477](https://github.com/simonthomas-ai/BeeKeeper3000/actions/runs/46414346477) erfolgreich.

PR #181 und #182 sind **nicht** in Main gemergt. Die Pfadprüfungen sind keine vollständige race-freie `openat/O_NOFOLLOW`-Garantie. Vor einer Stationsmigration müssen tatsächliche Datenbankpfade, private POSIX-Verzeichnisrechte und Windows-NTFS-ACLs geprüft werden. Keine laufende Produktionsdatenbank für diese Prüfung öffnen.

**Upgrade-Risiko:** Ältere lokale Medienimporte konnten unmarkierte Metadaten in dieselbe SQLite-Outbox schreiben. Ein alter Datensatz ohne explizite Herkunft lässt sich deshalb nicht sicher als Kamera- oder Medienereignis zuordnen. Fehlende Herkunft niemals automatisch mit `origin=camera` ergänzen. Station geordnet stoppen, konsistente Sicherung einschließlich WAL-/Checkpoint-Prüfung erstellen und ausschließlich die Kopie read-only prüfen:

```powershell
python -m camera.audit_outbox_origins --database "<pfad-zur-gestoppten-sicherung>"
```

Der Preflight gibt nur aggregierte Zähler aus und migriert, repariert oder klassifiziert keine Ereignisse. Exitcode `2` (`BLOCKED_REQUIRES_MANUAL_REVIEW`) oder `3` (`ERROR`) bedeutet: Upgrade stoppen. Exitcode `0` bedeutet nur `EMPTY_OUTBOX` oder `STRUCTURALLY_COMPATIBLE_NOT_AUTHENTICATED`; er ist weder Herkunftsnachweis noch Upgrade-/KI-Freigabe. Bereits gespeicherte Ereignisse werden nicht nachträglich umgeschrieben.

Die Mobile-PWA exportiert v2 mit explizitem `origin: manual_observation`; der Importer weist alte v1-Exporte und andere Ursprünge ab. Die Bridge bildet manuelle Sichtungen als eigenen Monitor-Typ `manual_observation` mit `observer_report`-Kennzeichnung ab. Das ist eine menschlich eingegebene Beobachtung, **keine** Kameraerkennung, Modellkonfidenz oder Expertenbestätigung. Der Monitor-Warnpfad schließt diesen Typ aus.

Zusätzliche Integrationsgrenze: Der vollständige geerbte Hornet3000-1.6.0-C++-Quellbaum fehlt weiterhin im veröffentlichten BeeKeeper-Repository. Die Bridge ist ein getesteter Referenzadapter, aber kein nachgewiesener Retrofit des ursprünglichen Daemons. Vor realen Detektionen muss ein vertrauenswürdiger lokaler Producer eingerichtet und auf der Station Ende-zu-Ende abgenommen werden. Synthetische Bridge-Tests und ein einzelner Kamera-Frame belegen diesen Datenpfad nicht.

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

Auf diesem Gerät `http://127.0.0.1:8000/` öffnen und ausschließlich tatsächlich beobachtete Fälle manuell erfassen. Die Beobachterangabe ist weder Modellkonfidenz noch Expertenbestätigung. PWA-Datensätze bleiben in der lokalen Browser-IndexedDB; es gibt keine automatische Synchronisierung. Fotos, GPS und Notizen für diesen ersten Versuch ausgeschaltet lassen. Ein Export enthält nur die begrenzten Metadaten plus `origin=manual_observation`. Der Betreiber kann den v2-Export bewusst mit `scripts/Import-BeeKeeperMobileExport.ps1` an die fest codierte Loopback-Source-API übergeben, wenn beide lokalen Checkouts zueinander passen, die lokalen Dienste laufen und `python3 scripts/station_doctor.py --monitor-repo "../Beekeeper-Monitor" --no-model --json` die Basisprüfungen besteht. Die früher genannten festen Mindest-Commit-IDs sind veraltet; der Importer selbst erzwingt keine solche Commit-Untergrenze. Vor dem Import die tatsächlichen Checkout- und Schnittstellenstände prüfen. Der Importer weist alte v1-Exporte und jeden anderen Ursprung ab; die Bridge legt den Eintrag als `manual_observation` ab. Es werden nur die begrenzten Metadaten übertragen, niemals Fotos, GPS, Kompasswerte oder Notizen. Zugangsdaten nicht in die Shell-Historie schreiben. Server mit `Ctrl+C` beenden.

## Protokoll und Abbruch

Für den Feldbericht Gerät/Revision, Betriebssystem, Kamera/Firmware, Verbindung, Start-/Endzeit, Doctor-Ergebnis, erfolgreiche Frameaufnahme sowie Abbrüche notieren. Keine Passwörter, Kamera-URLs, Privatkoordinaten, Medien oder Personenangaben aufnehmen. Tests sofort abbrechen, wenn Daten unerwartet außerhalb des Geräts erscheinen, eine URL oder ein Schlüssel protokolliert wird oder eine manuelle Sichtung als Kameraereignis gespeichert wird.

Den Kameratest nach einem Frame beenden; den lokalen PWA-Webserver mit `Ctrl+C` stoppen. Basisdienste können ohne Datenlöschung angehalten werden:

```sh
sudo systemctl stop beekeeper-bridge beekeeper-source-api beekeeper-monitor
```

## Read-only SQLite-Pfadvorprüfung (Änderung in PR #184, noch nicht in Main)

Der Draft PR #184 erweitert `scripts/station_doctor.py` um eine rein lesende Metadatenprüfung für die konfigurierten Datenbankpfade:

- `HORNET3000_EVENT_DB`: Source-Journal.
- `BEEKEEPER_CAMERA_OUTBOX`: Kamera-Outbox.
- Vorhandene `-wal`, `-shm` und `-journal`-Dateien werden mitgeprüft.
- Parent-Traversal, Symlinks/Junctions, Sonderdateien und Hardlinks werden abgewiesen.
- POSIX: Das direkte Datenverzeichnis muss dem aktuellen Dienstkonto gehören und Modus 0700 haben; kein übergeordnetes Verzeichnis darf gruppen- oder weltbeschreibbar sein.
- Windows: Der Check endet absichtlich mit FAIL, solange die NTFS-ACL nicht separat als Dienstkonto geprüft wurde. Die ACL wird nicht automatisch geändert.
- Nicht gesetzte Umgebungsvariablen ergeben WARN; es wird kein Standardpfad geraten.
- Der Doctor öffnet keine SQLite-Verbindung, liest keine Ereignisse und ändert weder Datenbank noch Berechtigungen. Die Ausgabe enthält keine konkreten Pfade.

Aufruf nach Setzen beider Pfadvariablen in der lokalen Dienstkonto-Umgebung:

```sh
python3 scripts/station_doctor.py --no-model --json
```

Der Check ist keine WAL-/Checkpoint-Konsistenzprüfung, keine Backupprüfung und keine race-freie `openat/O_NOFOLLOW`-Garantie. Er ersetzt weder die geordnete Stationssicherung noch die manuelle Windows-ACL-Prüfung. Solange PR #184 nicht gemergt ist, steht diese Erweiterung nicht in BeeKeeper3000-Main zur Verfügung.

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
