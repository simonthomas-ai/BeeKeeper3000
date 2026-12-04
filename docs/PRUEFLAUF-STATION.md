# Prüflauf mit eigenen Bildern

Ziel: zählen, was ein Modell erkennt, verwechselt oder übersieht. Das ist keine Freigabe; Alarme bleiben gesperrt. Bilder und Berichte bleiben lokal und gehören nicht ins Repository.

## 1. Voraussetzungen
- Python 3.11 oder neuer, `pip install -r camera/requirements.txt`
- Geklärte Nutzungsrechte an Modell und Trainingsdaten, eingetragen im Manifest (siehe `camera/README.md`). Ohne vollständige Angaben startet nichts.
- Eigene Testbilder, die nicht zum Training genutzt wurden: Asiatische Hornisse, Europäische Hornisse, Bienen, Wespen und Bilder ohne Insekt; verschiedene Tage und Lichtverhältnisse.

## 2. Bilder markieren
Eine Zeile je Bild in `test.jsonl`. `image_id` ist der Dateipfad unterhalb des Bilderordners, `predictions` bleibt leer. Koordinaten in Pixeln des Originalbilds. Klassennummern wie im Manifest (hornet3000: 0 amel, 1 vcra, 2 vespsp, 3 vvel, 4 vzon).

    {"image_id":"tag1/bild1.jpg","image_sha256":"<SHA-256>","ground_truth":[{"class_id":3,"bbox_xyxy":[10,10,100,100]}],"predictions":[]}

SHA-256: Windows `Get-FileHash bild1.jpg`, Linux `sha256sum bild1.jpg` (in Kleinbuchstaben eintragen). Die Markierungen sollte eine fachkundige Person setzen, ohne die Vorhersagen zu kennen. Fotos möglichst ohne Drehvermerk der Kamera verwenden oder vorher fest drehen.

## 3. Lauf
    python -m camera.predict_holdout --manifest manifest.json --images bilder --annotations test.jsonl --output vorhersagen.jsonl --confusion verwechslungen.json
    python -m camera.evaluate_detections --annotations vorhersagen.jsonl --output bericht.json

Vorhandene Ausgabedateien werden nicht überschrieben.

## 4. Lesen
- `verwechslungen.json`: je Zeile wahre Klasse, erkannte Klasse, Anzahl. `uebersehen` = nicht gefunden, `nichts_da` = Fehlalarm. Zählschwelle 0,25, Überlappung 0,5.
- Besonders prüfen: wahr 1 (geschützte Europäische Hornisse) als erkannt 3; wahr 3 als `uebersehen`.
- Die Schwellen im Manifest filtern bereits vor der Auswertung.
- `bericht.json`: Präzision und Trefferquote je Klasse (`docs/MODEL-EVALUATION.md`).

## Datenfluss, Grenzen, Rückbau
Kein Netzwerk, keine Kamera, keine Outbox. Keine neuen Abhängigkeiten (ONNX Runtime 1.32.0, MIT; OpenCV 4.14.0.94, Apache-2.0). Ergebnisse gelten nur für diese Bilder. Rückbau: Commit zurücknehmen.
