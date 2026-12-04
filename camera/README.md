# Lokale Kamera und ONNX-Erkennung (experimentell)

Dieses optionale Modul ist ein experimenteller lokaler Kamera-Adapter. Es kann eine USB-Kamera, lokale Videodatei oder einen RTSP-/HTTP-Stream über OpenCV lesen und ein lokal bereitgestelltes ONNX-Modell auf der CPU prüfen. **Im aktuellen Repository-Stand ist ausschließlich expliziter Shadow-Modus zulässig:** Vorhersagen werden verworfen; sie werden weder in die Outbox geschrieben noch an die Source API oder den Monitor gesendet. Produktive Nicht-Shadow-Inferenz bleibt gesperrt, bis signierte Evaluator-Attestierung und Prüfung gegen einen vertrauenswürdigen Schlüssel implementiert und unabhängig geprüft sind. Modellgewichte und Trainingsdatensätze sind nicht enthalten. Einzelbilder, Vorschaubilder, Ton, Kameraadressen, GPS-Koordinaten und Modelltensoren werden weder hochgeladen noch dauerhaft gespeichert oder protokolliert.

## Sicherheit und Voraussetzungen
- Jede Kamera-Beobachtung wird im strengen Schema der Quell-API mit `origin: camera` ausgegeben; die Outbox akzeptiert nur diesen expliziten Ursprung. Lokale Medienkandidaten werden separat als `local_media_unverified` markiert und dürfen nicht in die Kamera-Outbox gelangen. Bestehende unmarkierte Outbox-Zeilen werden beim Start nicht automatisch umgeschrieben; die Source API speichert sie als `legacy_unverified` und die Bridge quarantänisiert sie. Der Monitor-Adapter kennzeichnet sie weiterhin als ungeprüft. Es gibt keine automatische Bestätigung einer Art, Nestlokalisierung oder Entscheidung zur Nestbekämpfung.
- Modellgewichte und Datensätze sind **nicht enthalten**. Das Beispielmanifest ist absichtlich ungültig (Platzhalter-Prüfsumme und ungeprüfte Lizenz) und kann keine Erkennung starten.
- ONNX-Dateien sind auf 128 MiB begrenzt. Der Laufzeitadapter liest einen begrenzten Byte-Snapshot, prüft dessen SHA-256 unmittelbar beim Laden erneut und übergibt genau diese Bytes an ONNX Runtime. Das schließt die Lücke zwischen früher Manifestprüfung und späterem Laden über einen Dateipfad. Die Größenbegrenzung ist **keine Sandbox** und keine vollständige CPU-/Speicherbegrenzung für den Graphparser; nicht vertrauenswürdige Graphen nur in einer zusätzlich isolierten Umgebung untersuchen.
- Ein Manifest mit `inference_status: "experimental"` darf nur mit dem ausdrücklichen Schalter `--shadow` (Windows-Starter: `-Shadow`) ausgeführt werden. Shadow-Inferenz bleibt lokal: Kandidaten werden verworfen und weder in die Outbox geschrieben noch an die Source API oder den Monitor gesendet. Das gilt auch für `scripts/import_local_media.py`: dort erfordert ein experimentelles Manifest `--shadow`; die Outbox wird in diesem Modus nicht erstellt oder verändert. **Produktive (nicht-Shadow-)Inferenz ist in diesem Stand gesperrt:** Der Validator weist `independently_validated` zurück, weil die Prüfung einer signierten Attestierung eines vertrauenswürdigen unabhängigen Evaluators noch nicht implementiert ist. Eine frei eingetragene HTTPS-Berichts-URL ist kein Validierungsnachweis.
- Vor dem Modellstart müssen Originaladresse, unveränderliche Version/Prüfsumme und tatsächliche SPDX-Lizenz des Modells dokumentiert werden. Manifest-Schema v2 verlangt mindestens eine explizit geprüfte Trainingsdatenquelle. Unterstützt werden derzeit nur CC0-1.0, CC-BY-4.0 und eine dokumentierte individuelle Erlaubnis (`LicenseRef-ExplicitPermission`). CC0-/CC-BY-Nachweise müssen auf die kanonische Lizenzseite zeigen; die Dataset-Revision muss ein vollständiger Git-Commit-SHA oder SHA-256-Archivdigest sein. Diese Angaben sind Betreiberangaben, keine unabhängige Rechtsprüfung.
- `provenance.jsonl` wird nicht nur gehasht, sondern vollständig als JSONL geprüft: eine nicht leere Zeile pro Trainingsbild, eindeutiger POSIX-Pfad unter `images/`, Bild-SHA-256, exakte Zuordnung zu `training_data_sources`, explizite Trainings-/Weitergaberechte, Reviewstatus, Prüfer und zeitzonenbewerteter Prüfzeitpunkt. CC-BY-Zeilen benötigen Attribution; individuelle Erlaubnisse benötigen `permission_ref`. Doppelte JSON-Schlüssel, Bildpfade oder Bildhashes, unbekannte Felder, nicht zugeordnete Quellen und ungültige Zeilen werden abgewiesen. Der Manifestvalidator prüft die dokumentierten Bildhashes nicht gegen externe Bildbytes; dafür bleibt die separate Dataset-Archivprüfung zuständig. Ein Hash beweist weder Bildrechte noch die Wahrheit einer Rechteangabe. Eigene Feldaufnahmen können als `local-capture://<opaque-id>` ausschließlich mit `LicenseRef-ExplicitPermission`, SHA-256-Archivrevision und opaker `permission_ref` referenziert werden; private Einwilligungsdokumente oder Personendaten gehören nicht in das Manifest. Diese Referenz ist eine Betreiberattestierung, kein unabhängiger Einwilligungsnachweis. Reviewer-Kennungen müssen `reviewer:<opaque-id>` verwenden; Namen, E-Mail-Adressen und URLs werden abgewiesen. Bei individueller Erlaubnis bleibt `license_evidence_url` leer; nur eine opake `permission_ref` darf referenziert werden. `public-domain` als Dataset-Prüfstatus ist ausschließlich für CC0-1.0 zulässig.
- Nur Modelle mit `license_review_status` = `approved` oder `public-domain` bestehen die technische Freigabeprüfung. Das Feld dokumentiert eine Betreiberprüfung; es ist weder Rechtsberatung noch automatischer Rechtebeweis.
- Das Modell muss entweder drei benannte Ausgaben erzeugen (normalisierte `xyxy`-Rechtecke nach modellinterner NMS, Konfidenzwerte von 0 bis 1 und ganzzahlige Klassen-IDs) oder den ausdrücklich unterstützten Ultralytics-Post-NMS-Vertrag `matrix6` (`output0`: `xyxy`-Pixelkoordinaten, Konfidenz, Klassen-ID). Die Vorverarbeitung verwendet RGB, NCHW, float32 von 0 bis 1 und den im Manifest gewählten Modus `stretch` oder `letterbox`. Andere Ausgabeformen benötigen einen gesonderten Adapter mit Tests; die Tensorreihenfolge darf nicht geraten werden.
- Experimentelle Ergebnisse bleiben ungeprüft. Nicht zur Nestzerstörung, zum Fang, zur Pestizidanwendung oder zu anderen unumkehrbaren Maßnahmen verwenden.

## Was zur Aktivierung eines konkreten Modells erforderlich ist

Es gibt hier keinen eingebauten oder automatisch ausgewählten Detektor, keine Modellgewichte und keinen Multi-Modell-Manager. Ein Laufzeitprozess akzeptiert genau ein lokal konfiguriertes Manifest. Die Aktivierung ist pro Modell ein separater Betreiberentscheid; „alle Modelle“ kann nicht eingeschaltet werden, wenn keine lokalen Modellartefakte vorliegen.

Für eine technische Prüfung muss der Betreiber lokal und rechtmäßig bereitstellen:

1. Die konkrete ONNX-Datei samt unveränderlicher Originalquelle/Revision und selbst berechneter SHA-256-Prüfsumme. Eine Git-Blob-ID oder Upstream-Dateigröße ersetzt die Prüfsumme nicht.
2. Dokumentierte Rechte an genau dieser Gewichtsdatei und am Training: tatsächliche SPDX-Lizenz, öffentlich erreichbarer Lizenz-/Rechtenachweis, verantwortliche prüfende Person und Prüfzeit mit Zeitzone sowie ausdrückliche Erlaubnis zur Inferenz. Weitergabe separat wahrheitsgemäß angeben. Unklare Rechte bleiben ein Stoppsignal.
3. Ein Ausführungsmanifest gemäß `camera/model-manifest.example.json`: Eingabename/-größe/-layout/-Farbe/-Skalierung/-Resize, alle Ausgaben samt Namen, Shape, Koordinatenformat und NMS-Status, vollständige Klassen-ID-zu-Label-Zuordnung, Konfidenzschwellen und Modellspezifikation/-version. Diese Angaben müssen aus genau diesem Graphen/Export stammen, nicht aus Vermutung oder bloß ähnlichen Modellversionen.
4. Die Entscheidung, ob das Modell das erklärte Ziel tatsächlich abdeckt. Der externe Kandidat `vespCV/hornet3000/yolov8sModel/best.onnx` am gepinnten Commit `78f51980ee99e45748e78e54dd1312cff846a5ac` ist nur ein Forschungsartefakt. Nachprüfung am 04.12.2026: Die in der gepinnten ONNX-Datei (SHA-256 `1df95cedd08426dc218f8aa9e02667e068c0bda218c29a44032638fab005276f`) eingebetteten Metadaten nennen fünf Klassen: `0: amel`, `1: vcra`, `2: vespsp`, `3: vvel`, `4: vzon`; Ausgabe `output0` `[1,9,8400]`; Lizenzangabe `AGPL-3.0`. Die Drei-Klassen-Liste in `colab/config.yaml` passt nicht zu dieser Datei und darf nicht als Klassenzuordnung verwendet werden. Die Metadaten sind kein Nachweis der Erkennungsgüte und keine Abbildung auf das Monitor-Siebenklassenziel. Repository-GPL-3.0, Dateigröße 44.737.849 Byte und ein Git-Blob-ID ersetzen weder Gewichts-SHA-256 noch Modell-/Datensatzrechte. Keine fehlenden Arten auf bestehende Klassen abbilden und keine Klassenreihenfolge erraten.
5. Für jede Feldleistungs- oder Alarmbewertung: unabhängige, rechtmäßig nutzbare und fachkundig annotierte Holdoutdaten aus anderen Standorten/Kameras, dokumentiertes Evaluationsverfahren und gemessene per-Klasse-Ergebnisse einschließlich Fehlalarmen und übersehenen Fällen. Erst eine gesonderte Abnahme auf Zielkamera und Zielrechner erlaubt eine Aussage zur konkreten Einsatzkonfiguration.

`camera/model_manifest.py` prüft Pflichtfelder, lokale Pfadbegrenzung, Modell-Hash und den dokumentierten Lizenzreview. Um eine lokal bereitgestellte ONNX-Datei technisch zu sichten, ohne ein Manifest oder eine Klassenabbildung zu erfinden:

~~~powershell
python -m camera.model_inspector "$env:LOCALAPPDATA\BeeKeeper3000\models\candidate.onnx"
~~~

Der Inspektor lädt den Graphen mit ONNX Runtime CPU und gibt Dateigröße, SHA-256 sowie tatsächliche Ein-/Ausgabenamen, Typen und Shapes aus. Er führt keine Inferenz aus und prüft weder Rechte noch Klassenbedeutung; sein Bericht ist kein Freigabemanifest. Danach kann `scripts/station_doctor.py --model-manifest <lokales-manifest>` die im Manifest beschriebene CPU-Ausführung mit einem synthetischen Eingabebild technisch prüfen. Das ist nur ein Graph-/Schnittstellen-Smoke-Test, keine Aussage zur Artenkenntnis, Modellgüte oder Feldtauglichkeit. Externe Kandidaten und der derzeitige Befund sind im [Provenienzregister](../docs/MODEL-PROVENANCE-REGISTER-2026-11-20.md) und im [Trainings-/Datenplan](../docs/MODEL-TRAINING-DATA-PLAN.md) dokumentiert.

**Datenfluss und Rückbau:** Der Inspektor liest nur die lokale Modelldatei und erzeugt JSON auf stdout; er schreibt keine Datei, öffnet keine Kamera und nutzt kein Netzwerk. ONNX-Dateien sind dennoch nicht vertrauenswürdig: nur geprüfte lokale Herkunft inspizieren, da der Runtime-Parser den Graphen lädt. Shadow-Erkennung hält Frames im RAM und verwirft alle Kandidaten vor Outbox/API; bereits vorhandene Outbox-Einträge werden dabei nicht versendet. Für den Rückbau Kamera stoppen und das lokale Manifest/Modell entfernen; es gibt keine Datenbankschema- oder Serviceänderung. Es wurden keine Abhängigkeiten ergänzt: ONNX Runtime `1.32.0` (MIT) und OpenCV `4.14.0.94` (Apache-2.0) sind die vorhandenen optionalen Pins aus `camera/requirements.txt`.

### Rohe YOLOv8-Ausgabe (`xywh_pixels_raw_yolov8`)

Für Graphen mit Ausgabe `[1, 4+C, N]` (Mitte x/y, Breite, Höhe in Eingabepixeln, danach C Wahrscheinlichkeiten). Im Manifest: `"outputs": {"detections": "output0", "box_format": "xywh_pixels_raw_yolov8", "nms_iou": 0.45}` und **alle** Klassen lückenlos ab 0. Schwellen gelten je Klasse; die NMS arbeitet je Klasse, daher kann dasselbe Tier Kandidaten in zwei Klassen erzeugen. Grenzen: 1.000 Kandidaten vor und 100 nach der NMS.

Datenfluss und Risiko: keine neuen Abhängigkeiten, kein Netzwerk, keine zusätzlich gespeicherten Daten. Es gilt weiterhin ausschließlich Shadow-Modus. Der Adapter ist kein Nachweis für Rechte oder Erkennungsgüte. Test: `python -m unittest discover -s camera -p 'test_*.py'`. Rückbau: den Commit zurücknehmen.

### Zähler im Shadow-Feldtest

`--shadow --shadow-stats` (Windows: `-Shadow -ShadowStats`) gibt etwa einmal pro Minute und beim Beenden mit Strg+C die Zahl geprüfter Bilder und der Kandidaten je Klasse auf der Konsole aus. Gezählt wird je Bild, nicht je Tier. Das Programm speichert und sendet davon nichts; ein Dienstprotokoll (z. B. journald) kann die Konsolenzeilen aber aufbewahren. Die Zahlen sind ungeprüft und kein Alarm. Rückbau: Schalter weglassen.

## Installation (Python 3.11 oder neuer)
Im Hauptverzeichnis von BeeKeeper3000 unter Windows:

~~~powershell
python -m venv .venv-camera
.\.venv-camera\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r camera/requirements.txt
~~~

Unter Linux:

~~~sh
python3 -m venv .venv-camera
. .venv-camera/bin/activate
python -m pip install --upgrade pip
python -m pip install -r camera/requirements.txt
~~~

Die Erkennung nutzt nur die CPU. ONNX Runtime steht unter MIT, `opencv-python-headless` unter Apache-2.0. Dies sind optionale direkte Abhängigkeiten, keine vollständige Aufstellung aller transitiven Pakete (SBOM). Vor jeder Veröffentlichung müssen die transitiven Abhängigkeiten erneut geprüft und ihre Versionen für die Zielplattform festgelegt werden.

## Konfiguration
`camera/model-manifest.example.json` in eine lokale, geschützte Datei neben dem ONNX-Modell kopieren und **sämtliche Platzhalter** durch überprüfte Herkunftsdaten ersetzen. Der Modellpfad muss innerhalb des Verzeichnisses mit dem Manifest liegen. SHA-256 lokal berechnen:

~~~powershell
Get-FileHash .\models\your-model.onnx -Algorithm SHA256
~~~

Umgebungsvariablen im selben Terminal setzen. Echte Zugangsdaten niemals in Skripten, im Quellcode oder als Befehlszeilenargumente speichern:

~~~powershell
$env:BEEKEEPER_MODEL_MANIFEST = 'C:\secure\beekeeper\model-manifest.json'
$env:BEEKEEPER_CAMERA_SOURCE = '0' # USB-Kameraindex; alternativ lokale Datei / rtsp(s)://-Adresse
$env:BEEKEEPER_CAMERA_MAX_FPS = '5'
$env:BEEKEEPER_CAMERA_COOLDOWN_SECONDS = '30'
.\scripts\Start-BeeKeeperCamera.ps1 -ModelManifest $env:BEEKEEPER_MODEL_MANIFEST -CameraSource $env:BEEKEEPER_CAMERA_SOURCE -StationId 'station-01' -PythonExe '.\.venv-camera\Scripts\python.exe' -Shadow
~~~

Der Beispielaufruf nutzt `-Shadow`: alle Vorhersagen werden verworfen und keine Ereignisse übertragen. In diesem Repository-Stand muss `-Shadow` für jedes Modell gesetzt bleiben. Manifestvalidator und Runtime lehnen `independently_validated` ab, bis die signierte Attestierung eines unabhängigen Evaluators und die Prüfung gegen einen vertrauenswürdigen Schlüssel tatsächlich implementiert und getestet sind. Ein Statusfeld oder eine frei eingetragene Berichts-URL darf produktive Inferenz nicht freischalten.

Der Kamerastarter liest den Quell-API-Schlüssel aus der DPAPI-geschützten Schlüsseldatei der Basisstation und übergibt ihn ausschließlich über die Prozessumgebung an den Kindprozess. Der Schlüssel erscheint nicht in Befehlszeile oder Protokollen. Die Basisdienste zuvor separat mit `scripts/Start-BeeKeeperStation.ps1` starten. Die Quelladresse ist auf Loopback (`127.0.0.1` oder `::1`) beschränkt; authentifizierte HTTP-Anfragen dürfen Weiterleitungen nicht folgen. Die Kameraquelle ist eine lokale Einstellung. RTSP-Zugangsdaten niemals in Tickets oder Protokolle kopieren.

## Offline-Warteschlange und Fehlerverhalten
- Erkennungen werden vor der Übertragung in einer privaten lokalen SQLite-Versandwarteschlange gespeichert.
- Ereignisse werden erst entfernt, wenn die Quell-API HTTP 200 oder 201 bestätigt.
- Bei vorübergehenden Verbindungsfehlern bleiben Ereignisse erhalten; die Bildaufnahme läuft weiter.
- Ist die begrenzte Warteschlange voll, beendet sich die Laufzeit kontrolliert, statt Beobachtungen stillschweigend zu verwerfen.
- Eine bestehende Ereignis-ID darf nicht für veränderte Inhalte wiederverwendet werden.
- Nach Kameraabbrüchen wird die Verbindung mit begrenzter exponentieller Wartezeit erneut aufgebaut. Einstellbare Bildrate und ONNX-Worker-Threads begrenzen die CPU-Last.
- Für Netzwerk-/Dateiquellen fordert OpenCV/FFmpeg beim Öffnen und Lesen ein Zeitlimit von fünf Sekunden an. Ohne Unterstützung dafür wird die Verarbeitung sicher abgebrochen. Diese Backend-Anforderung garantiert nicht, dass jeder Treiber oder jede Firmware niemals hängen bleibt.
- Rohbilder bleiben ausschließlich während der Auswertung im Arbeitsspeicher und werden von diesem Modul nicht dauerhaft gespeichert.

Unter Windows müssen NTFS-Zugriffsrechte eingeschränkt sein; unter Linux/macOS erhalten Verzeichnisse den Modus 0700 und Datenbankdateien 0600. SQLite ist nicht anwendungsseitig verschlüsselt: BitLocker oder verschlüsselten Datenträger einsetzen. Die Versandwarteschlange ist eine eigene Datenbank und muss vor dem produktiven Einsatz in einem vollständigen Sicherungs-/Wiederherstellungstest berücksichtigt werden.

## Expliziter lokaler Bild-/Videoimport

Für den einzelnen Dateiimport steht zusätzlich der gemeinsame Adapter `adapters/local_media.py` mit CLI `scripts/import_local_media.py` bereit. Er verarbeitet JPEG/PNG/WebP und ausgewählte lokale Videodateien innerhalb eines ausdrücklich erlaubten Stammordners, führt die Inferenz lokal aus und legt nur unbestätigte Metadaten in der privaten SQLite-Outbox ab. Er lädt keine Medien hoch und spricht keine Netzwerk-API an. Größen-, Pixel-, Frame- und Zeitlimits sowie Symlink-/Traversal-Sperren sind dokumentiert und automatisiert getestet. Siehe [Local Media Import](../docs/LOCAL-MEDIA-IMPORT.md).

## Tests

~~~sh
python -m unittest discover -s camera -p 'test_*.py' -v
~~~

Diese Tests verwenden künstliche Metadaten und simulierte Komponenten. Sie belegen **weder Kamerakompatibilität noch Modellqualität, ONNX-Schnittstellenkompatibilität, Feldleistung oder DSGVO-Konformität**. Das optionale [Werkzeug zur Bewertung mit unabhängigen Testbildern](../docs/MODEL-EVALUATION.md) berechnet reproduzierbare Kennzahlen nur mit tatsächlich bereitgestellten, unabhängig annotierten Testdaten. Vor einem Pilotbetrieb auf der genauen Kamera, dem Stream, dem Rechner und dem Modell prüfen.

Für einen begrenzten Hardware-/Bedienungs-Feldtest ohne Modell siehe [Feldtest ohne KI-Erkennung](../docs/NO-MODEL-FIELDTEST.md). Dieser Ablauf startet keine Inferenz und speist keine manuellen Sichtungen in den Source-API-/Bridge-Datenfluss ein.
