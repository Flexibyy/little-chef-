# Offline Dice Tracking & Prediction System

Lokale, deterministisch-probabilistische Software, die vorhersagt, **wo ein Würfel unter einem
umgedrehten, verschobenen Glas zum Stillstand kommt**.

* klassische Bildverarbeitung mit OpenCV (Konturen, Hough-Kreise, Farbsegmentierung, Lucas-Kanade Optical Flow, Kalman-Filter)
* klassische Signalverarbeitung (FFT, Spectral Flux, Transientenerkennung, regelbasierte Klassifikation)
* eigene Newton'sche 2-D-Physik-Engine (Reibung, Trägheit, Impulsübertragung, Wandkollisionen, Stillstand)
* Monte-Carlo-Partikelfilter mit variierenden Reibungs- und Kollisionsparametern

**Keine KI, kein Machine Learning, keine neuronalen Netze, keine API-Aufrufe, keine Internetverbindung.**
Abhängigkeiten: nur `numpy`, `opencv-python` und optional `sounddevice` (PortAudio) für das Mikrofon.

---

## 1. Projektstruktur

```
.
├── main.py                       Einstiegspunkt (CLI)
├── requirements.txt
├── config/default.json           alle Parameter (Physik, Kamera, Audio, Glas, Würfel, Vorhersage, UI)
├── scripts/
│   ├── install.sh / install.bat  Installation (virtuelle Umgebung + Abhängigkeiten)
│   ├── run.sh / run.bat          Startskript
│   └── test.sh                   Testsystem + Benchmark
├── dicetrack/
│   ├── config.py                 Konfigurations-Dataclasses, JSON laden/speichern, --set Overrides
│   ├── timebase.py               gemeinsame monotone Uhr (Audio/Video-Synchronisation), FPS-Messung
│   ├── calibration.py            Homographie Kamera -> Tisch (mm), automatische Eckenerkennung, Hintergrund
│   ├── pipeline.py               Verarbeitungskette pro Frame (ohne UI)
│   ├── vision/
│   │   ├── camera.py             Kamera-Thread, automatische Geräteerkennung, Zeitstempel
│   │   ├── glass_tracker.py      Glaserkennung (Hough / Farbmarker) + Tracking
│   │   ├── kalman.py             Kalman-Filter mit konstanter Beschleunigung (Position, v, a)
│   │   ├── optical_flow.py       Lucas-Kanade Flow am Glasrand -> Geschwindigkeitsmessung
│   │   └── dice_detector.py      Würfelerkennung (Hintergrunddifferenz / HSV, Formmerkmale)
│   ├── audio/
│   │   ├── stream.py             Mikrofon (PortAudio), automatische Geräteerkennung, Zeitstempel
│   │   └── analyzer.py           FFT, Spectral Flux, Onsets, Merkmale, Klassifikation, Gleitgeräusch
│   ├── physics/
│   │   └── engine.py             vektorisierte Physik-Engine (unabhängig von UI/Vision/Audio)
│   ├── prediction/
│   │   ├── particle_filter.py    physikbasierter Partikelfilter (Vision- und Audio-Update)
│   │   └── estimator.py          Monte-Carlo-Rollout bis Stillstand, Modus, Konfidenz, Ellipse
│   ├── ui/
│   │   ├── app.py                Hauptfenster, Tastatur/Maus, Headless-Modus
│   │   ├── drawing.py            Kamera-Overlay, 2-D-Spielfläche, Statusleiste, Audioanzeige
│   │   └── calibration_ui.py     interaktive Kalibrierung
│   └── simulation/
│       ├── scenario.py           simulierte Glasbewegungen + "wahre" Würfelbewegung (Ground Truth)
│       ├── render.py             synthetische Kamerabilder und Mikrofonsignale
│       ├── sources.py            simulierte Kamera/Mikrofon (gleiche Schnittstelle wie Hardware)
│       └── benchmark.py          Genauigkeitsmessung über viele Szenarien
├── tests/                        pytest-Testsuite (Physik, Audio, Vision, Filter, End-to-End)
└── docs/ALGORITHMEN.md           Dokumentation der Algorithmen
```

## 2. Installation

Voraussetzung: Python ≥ 3.9.

**Linux / macOS**
```bash
./scripts/install.sh
# Linux: PortAudio für das Mikrofon, falls nicht vorhanden
sudo apt install libportaudio2
```

**Windows**
```bat
scripts\install.bat
```

Manuell:
```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Nach der Installation wird keine Internetverbindung mehr benötigt.

## 3. Start

```bash
./scripts/run.sh                     # Live: Kamera + Mikrofon werden automatisch erkannt
./scripts/run.sh --simulate          # Demo ohne Hardware (synthetische Kamera/Mikrofon + Wahrheit)
./scripts/run.sh --calibrate         # Spielfläche neu kalibrieren
./scripts/run.sh --list-devices      # gefundene Kameras und Mikrofone anzeigen
./scripts/run.sh --camera 1 --mic 3  # Geräte manuell wählen
./scripts/run.sh --no-audio          # ohne Audioanalyse
./scripts/run.sh --set physics.mu_table=0.4 --set glass.inner_radius_mm=40
```
(Windows: `scripts\run.bat` mit denselben Argumenten.)

### Tasten im Hauptfenster

| Taste | Funktion |
|---|---|
| `Q` / `ESC` | Beenden |
| `C` | Kalibrierung starten |
| `B` | Hintergrund (leere Fläche) neu aufnehmen |
| `R` | Tracking zurücksetzen |
| `D` + Klick | Würfelposition manuell in der Spielfläche setzen |
| `SPACE` | Pause |
| `T` / `P` / `F` | Bahnen / Partikel / Optical-Flow-Vektoren ein/aus |
| `S` | Konfiguration speichern |
| `H` | Hilfe ein/aus |

### Benutzeroberfläche

* **links:** Live-Kamerabild mit erkannter Spielfläche, Glas (Rand + Geschwindigkeitsvektor),
  Optical-Flow-Vektoren, Würfelkontur, aktueller Schätzung und vorhergesagter Endposition
* **rechts:** 2-D-Spielfläche (mm, Draufsicht) mit Glas, Geschwindigkeits-/Beschleunigungsvektor,
  Partikelwolke, aktueller Schätzung (2σ-Ellipse), simulierten Bewegungsbahnen, Endpositionen
  aller Monte-Carlo-Rollouts, vorhergesagter Endposition (Modus) mit 2σ-Ellipse und 90 %-Radius,
  Zoom-Ausschnitt um das Glas
* **unten:** FPS, Verarbeitungszeit, Latenz (Aufnahme → Ergebnis), Glasstatus, v und |a|,
  Würfelstatus, effektive Partikelzahl, Endposition (absolut und relativ zum Glas),
  **Konfidenz**, r50/r90-Unsicherheitsradien, Rollout-Rechenzeit, Audiopegel, Spektrum,
  erkannte Aufprallereignisse und Gleitgeräusch-Pegel

## 4. Kalibrierung

1. Eine rechteckige Spielfläche bekannter Grösse verwenden (z. B. Filzmatte, A3-Papier) und die
   Masse in `config/default.json` unter `surface.width_mm` / `surface.height_mm` eintragen.
2. `--calibrate` starten (oder `C` im laufenden Programm). Die Ecken werden automatisch gesucht
   (gelbes Viereck) → `A` übernimmt sie. Alternativ die vier Ecken anklicken und `ENTER` drücken.
3. Glas und Würfel entfernen und `B` drücken: das Bild der leeren Fläche wird als Referenz für die
   Würfelerkennung gespeichert (`S` überspringt).
4. Glasmasse in `glass.inner_radius_mm` / `glass.outer_radius_mm` (Rand, der den Tisch berührt)
   und Würfelkante in `dice.edge_mm` eintragen.

Die Kalibrierung wird in `config/calibration.json` (+ Hintergrundbild) gespeichert und beim
nächsten Start geladen.

Tipps: Kamera möglichst senkrecht über dem Tisch, gleichmässige Beleuchtung, matte Oberfläche
mit Kontrast zum Glasrand. Optional kann ein farbiger Punkt auf den Glasboden geklebt werden
(`glass.detection_method = "auto"` oder `"marker"`, HSV-Bereich `glass.marker_hsv_*`).

## 5. Konfigurierbare physikalische Parameter

Alle Parameter stehen in `config/default.json` (Abschnitt `physics`, `prediction`) und können mit
`--set abschnitt.name=wert` überschrieben werden. Die wichtigsten:

| Parameter | Bedeutung | Standard |
|---|---|---|
| `physics.mu_table` (`_std`) | Gleitreibung Würfel/Tisch (Mittel, Streuung für Monte Carlo) | 0.32 (0.07) |
| `physics.mu_tumble_extra` | zusätzliche Dissipation beim Kippen/Rollen bei hoher Geschwindigkeit | 0.25 |
| `physics.tumble_speed` | Geschwindigkeit, ab der Kippen dominiert (mm/s) | 250 |
| `physics.restitution_wall` (`_std`) | Stosszahl Würfel/Glaswand | 0.35 (0.12) |
| `physics.mu_wall` (`_std`) | Reibung Würfel/Glaswand (Drehimpulsübertragung) | 0.25 (0.08) |
| `physics.viscous_damping` | lineare Dämpfung (1/s) | 0.4 |
| `physics.rest_speed` | Stillstandsschwelle (mm/s) | 6 |
| `physics.random_accel` | stochastische Beschleunigung (nicht modelliertes Kippen) | 400 mm/s² |
| `physics.substep_s` | Integrationsschritt | 2 ms |
| `prediction.num_particles` | Partikel (Hypothesen) | 400 |
| `prediction.rollout_particles` | Monte-Carlo-Rollouts pro Vorhersage | 250 |
| `prediction.glass_stop_decel` (`_std`) | angenommene Bremsverzögerung des Glases | 2500 (900) mm/s² |
| `prediction.confidence_radius_mm` | Radius für den Konfidenzwert | 8 mm |

## 6. Testsystem

```bash
./scripts/test.sh          # pytest-Suite + Benchmark über 5 Szenarien
python -m pytest tests -q  # nur Tests
python main.py --benchmark 20
python main.py --simulate --headless 600 --screenshot ui.png   # ohne Fenster, Screenshot der UI
```

Der Simulator erzeugt zufällige Glasbewegungen (Verschieben mit Minimum-Jerk-Profil, Schütteln,
Pausen), simuliert dazu einen "wahren" Würfel mit **unbekannten, zufällig gezogenen** Parametern
und feinerem Zeitschritt, rendert perspektivische Kamerabilder (Filz, Würfel mit Augen, transparentes
Glas mit Rand und Glanzpunkten, Sensorrauschen) und ein Mikrofonsignal (Hintergrundrauschen,
Gleitgeräusch, klirrende Aufpralle). Ab der ersten Bewegung ist der Würfel unsichtbar; die
Vorhersage stützt sich dann nur auf die gemessene Glasbewegung, die Physik und das Audio.

Testabdeckung: Coulomb-Bremsweg, keine Richtungsumkehr durch Reibung, Würfel bleibt im Glas,
Stosszahl, Impulsübertragung beim Schieben, Spin durch tangentialen Impuls, Rollout bis Stillstand,
Onset-Zeitpunkt (< 6 ms) und Klassifikation, automatische Eckenerkennung, Homographie, Glaserkennung
(< 1,5 mm), Geschwindigkeitsschätzung, Würfelerkennung, Kalman-Filter, Resampling, Audio-Likelihood,
End-to-End-Genauigkeit.

### Ergebnisse (Simulation, 10 Szenarien, Seeds 100–109)

| Kennzahl | Mittel | Median | Max |
|---|---|---|---|
| Fehler der Endposition (final) | 7.6 mm | 3.1 mm | 39.9 mm |
| Fehler direkt beim Anhalten des Glases | 7.4 mm | 3.3 mm | 39.4 mm |
| Fehler während der letzten Bewegung (70 %) | 14.4 mm | 10.6 mm | 61.6 mm |
| naive Schätzung "Würfel liegt in der Glasmitte" | 21.0 mm | 26.3 mm | 28.0 mm |

In 70 % der Szenarien liegt der Fehler unter einer halben Würfelkante (8 mm). Ausreisser entstehen,
wenn mehrere Abprallrichtungen physikalisch plausibel sind; dies wird durch einen niedrigen
Konfidenzwert und grosse r90-Radien angezeigt. Verarbeitungszeit ca. 15 ms pro Frame (ohne Rendering)
auf einer CPU; der Monte-Carlo-Rollout läuft in einem eigenen Thread (ca. 12 Hz).

**Wichtig:** Diese Zahlen stammen aus der Simulation. Mit realer Hardware hängt die Genauigkeit von
Kameraposition, Beleuchtung, Glasform und den physikalischen Parametern ab; diese sollten mit einigen
Versuchen (Endposition bekannt) angepasst werden (`physics.*`).

## 7. Grenzen des Modells

* Der Würfel wird als 2-D-Scheibe mit unsicherem effektivem Radius modelliert; echtes Kippen und
  Überschlagen wird durch erhöhte Reibung und stochastische Beschleunigung approximiert.
* Das Glas wird als starrer Kreisring angenommen, der auf dem Tisch gleitet (nicht angehoben).
* Die Hough-Erkennung benötigt einen sichtbaren Glasrand; bei starken Spiegelungen hilft ein Farbmarker.
* Audio ergänzt nur (Gewichtung von Hypothesen mit passenden Aufprallzeitpunkten) und kann die
  Physik nicht ersetzen.

Details zu allen Algorithmen: [docs/ALGORITHMEN.md](docs/ALGORITHMEN.md).
