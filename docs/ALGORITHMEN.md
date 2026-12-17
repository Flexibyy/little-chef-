# Dokumentation der Algorithmen

Alle Verfahren sind klassische, nachvollziehbare Algorithmen. Es gibt keine trainierten Modelle,
keine neuronalen Netze und keine lernenden Komponenten. Einheiten: mm, s, mm/s, mm/s².

## Überblick: Datenfluss pro Kamerabild

```
Kamera-Thread ──Frame(t)──► Rektifizierung (Homographie) ──► Glas: Hough/Marker ─┐
                                                       │                         ▼
                                                       │            Kalman-Filter (p, v, a) ◄── Optical Flow (v)
                                                       ▼                         │
                                               Würfelerkennung                   │ Glasbahn
                                                       │                         ▼
Mikrofon ──Blöcke(t)──► FFT / Spectral Flux ──► Ereignisse ──►  Partikelfilter (Physik-Engine)
                                                                                 │
                                                           Monte-Carlo-Rollout bis Stillstand (Thread)
                                                                                 ▼
                                                           Modus, Kovarianz, Konfidenz, Bahnen ──► UI
```

## 1. Zeitbasis und Synchronisation (`timebase.py`, `vision/camera.py`, `audio/stream.py`)

* Eine gemeinsame monotone Uhr (`time.perf_counter`).
* Jeder Kameraframe erhält den Zeitstempel unmittelbar nach `grab()`. Der Capture-Thread behält nur
  das neueste Bild (keine Warteschlange → minimale Latenz).
* PortAudio liefert pro Block `inputBufferAdcTime` (Zeit des ersten Samples am A/D-Wandler) auf der
  Stream-Uhr. Der Versatz `now() − currentTime` wird in jedem Callback gemessen und exponentiell
  geglättet; damit wird jeder Block auf die gemeinsame Uhr umgerechnet. Ein konstanter Zusatzversatz
  ist über `audio.latency_offset_s` einstellbar.
* Audioereignisse werden erst nach Abschluss der Analyse (Fenster + Abklingmessung,
  ca. 70 ms) mit den simulierten Kollisionen verglichen (`TrackingPipeline.audio_delay`).

## 2. Kalibrierung (`calibration.py`)

* **Automatische Eckenerkennung:** Graubild → bilateraler Filter → Canny → Dilatation → Konturen →
  `approxPolyDP` (ε = 2 % des Umfangs) → konvexe Vierecke mit ≥ 15 % Bildfläche; das grösste wird
  gewählt und mit `cornerSubPix` subpixelgenau verfeinert. Fallback: Otsu-Schwellwert.
* **Homographie:** aus den 4 Ecken und den Massen der Fläche (`getPerspectiveTransform`, DLT).
  `H_img→mm` und `H_img→rect = diag(s, s, 1) · H_img→mm` (s = `px_per_mm`).
* **Rektifizierung:** Jedes Bild wird in eine metrische Draufsicht transformiert. Kreise bleiben dort
  Kreise, Flächen sind perspektivfrei – das vereinfacht alle weiteren Schritte.
* **Hintergrund:** Median von 15 rektifizierten Bildern der leeren Fläche (robust gegen Rauschen).

## 3. Glaserkennung und -verfolgung (`vision/glass_tracker.py`, `kalman.py`, `optical_flow.py`)

### 3.1 Detektion
* **Hough-Kreise** (`HOUGH_GRADIENT`) auf dem geglätteten Graubild, Radiusband
  `[r_innen·(1−tol), r_aussen·(1+tol)]`. Suchfenster (ROI) um die Kalman-Prädiktion
  (Rechenzeit ↓, Fehldetektionen ↓).
* **Farbmarker** (optional): HSV-Schwellwert, morphologisches Öffnen, grösste Kontur mit plausibler
  Fläche, Schwerpunkt aus Bildmomenten `(m10/m00, m01/m00)`.
* **Datenassoziation:** Kandidat mit minimaler Mahalanobis-Distanz zur Prädiktion
  (+ Strafterm für Radiusabweichung); Validierungsgate χ² = 25. Nach ≥ 2 verpassten Frames wird ein
  Kandidat mit passendem Radius zur Neuinitialisierung akzeptiert.

### 3.2 Kalman-Filter (konstante Beschleunigung)
Zustand `x = [px, py, vx, vy, ax, ay]`, Übergang

```
p' = p + v·dt + ½·a·dt²,   v' = v + a·dt,   a' = a
```

Prozessrauschen: diskretes White-Noise-Jerk-Modell mit Spektraldichte q
(`Q = q · [[dt⁵/20, dt⁴/8, dt³/6], [dt⁴/8, dt³/3, dt²/2], [dt³/6, dt²/2, dt]]` pro Achse).
Messungen: Position (Hough/Marker, σ = 1.5 mm) und Geschwindigkeit (Optical Flow).
Update in Joseph-Form (numerisch stabil). Ausgabe: Position, **Geschwindigkeit** und
**Beschleunigung** des Glases – die Eingangsgrössen der Physik.

### 3.3 Optical Flow
* Shi-Tomasi-Ecken in einem Ring um den Glasrand (Spiegelungen, Kanten).
* Pyramidaler Lucas-Kanade (15×15, 3 Ebenen) + Vorwärts-Rückwärts-Prüfung (< 1 px).
* Der Ring enthält bewegte Randmerkmale und evtl. statische Tischtextur. Die Vektoren werden in
  „statisch“ (< 0.6 px) und „bewegt“ getrennt; ist ≥ 25 % bewegt, ist die Glasgeschwindigkeit der
  Median der bewegten Vektoren, sonst ruht das Glas. Die Streuung (MAD) bestimmt die Messunsicherheit.

## 4. Würfelerkennung (`vision/dice_detector.py`)

1. Segmentierung: |Bild − Hintergrund| (max. über Farbkanäle) > Schwelle, oder HSV-Bereich.
2. Morphologisches Öffnen/Schliessen; der bekannte Glasrand wird ausmaskiert.
3. Konturmerkmale: Fläche relativ zu `kante²`, Seitenverhältnis des minimalen Rechtecks,
   Solidität (Fläche/konvexe Hülle).
4. Bewertung `score = exp(−1.5·|ln(A/A_soll)|) · (1/Seitenverhältnis) · Solidität`; bester Kandidat.

## 5. Physik-Engine (`physics/engine.py`)

Der Würfel ist ein Massepunkt mit Position **p**, Geschwindigkeit **v**, Beschleunigung **a** und
Gierrate ω. Integration: semi-implizites Euler-Verfahren (symplektisch, stabil), Schritt 2 ms,
vektorisiert über alle Hypothesen (NumPy).

**Kräfte (Newton: m·a = ΣF):**

* Coulomb-Reibung: `a_R = −μ_eff · g · v/|v|`, mit `μ_eff = μ + μ_kipp · x²/(1+x²)`,
  `x = |v| / v_kipp` (Kippen/Überschlagen bei hoher Geschwindigkeit dissipiert mehr Energie).
* Haftbedingung: ist `|a_R|·dt > |v|`, wird `v = 0` (Reibung kehrt die Bewegung nie um).
* Viskose Dämpfung `−c·v`.
* Optional stochastische Beschleunigung ∝ min(|v|/v_kipp, 1) (nur für Monte Carlo).
* Drehung: Reibmoment bremst ω.

**Glaswand:** Kreis mit Innenradius R, der sich mit der gemessenen Glasbahn bewegt. Der Würfel
(effektiver Radius r ∈ [0.5, 0.62]·Kante, orientierungsabhängig und daher unsicher) muss
`|p − c| ≤ R − r` erfüllen.

**Kollision (Impulsmethode im Bezugssystem der Wand):**

```
n      = (p − c)/|p − c|                 Normalenrichtung
v_rel  = v − v_Glas
v_n    = v_rel · n          (> 0: Würfel bewegt sich relativ zur Wand nach aussen)
J_n    = (1 + e) · v_n                   Normalimpuls pro Masse  (e: Stosszahl)
v     ← v − J_n · n
Schlupf s = v_rel · t + ω · r            (t: Tangente)
J_t    = −sign(s) · min(μ_w · J_n, |s| / (1 + r²/(I/m)))    Coulomb-begrenzt
v     ← v + J_t · t,    ω ← ω + J_t · r / (I/m),    I/m = a²/6 (Würfel)
```

Eindringen wird durch Projektion auf den zulässigen Kreis korrigiert; bei sehr kleinen
Relativgeschwindigkeiten ist e = 0 (Ruhekontakt). So entstehen Impulsübertragung (das Glas schiebt
den Würfel), Richtungswechsel (Abprallen), Verzögerung und Stillstand.

**Rollout bis Stillstand:** Für die Vorhersage wird die Glasbewegung extrapoliert: gleiche Richtung,
konstante Bremsverzögerung (pro Hypothese gezogen) bis zum Stillstand. Simuliert wird, bis alle
Hypothesen ruhen (oder max. 2.5 s).

## 6. Audioanalyse (`audio/analyzer.py`)

Fenster 1024 Samples (Hann), Hop 256 (5.8 ms bei 44.1 kHz).

1. **FFT** → Betragsspektrum |X_k|.
2. **Spectral Flux** `SF = Σ_k max(0, ln(1+10|X_k|) − ln(1+10|X_k^prev|))` – reagiert auf breitbandige
   Transienten (Aufprall).
3. **Adaptiver Schwellwert:** `SF > 3.5 · Median(SF der letzten 0.5 s) + 2`, lokales Maximum
   (Peak-Picking mit einem Hop Verzögerung), Mindestabstand 40 ms, Mindestpegel −45 dBFS.
4. **Zeitpunkt:** Position des Hüllkurvenmaximums im Fenster (Genauigkeit im Test < 6 ms).
5. **Merkmale:** Spitzenpegel, spektraler Schwerpunkt `Σf·P/ΣP`, Energieanteil > 4 kHz und < 500 Hz,
   Crest-Faktor, Abklingrate (lineare Regression der Pegel über die folgenden 6 Hops, dB/s).
6. **Klassifikation (Regeln, Frequenz + Amplitude):**
   * Schwerpunkt ≥ 3 kHz **und** HF-Anteil ≥ 35 % → `glass_impact` (Würfel trifft Glaswand)
   * Schwerpunkt ≥ 1.2 kHz → `table_impact`
   * sonst → `thump` (Glas abgesetzt, Klopfen)
7. **Gleitgeräusch:** Pegel > Rauschboden + 8 dB über > 80 ms bei niedrigem Crest-Faktor
   (Rauschboden: Minimum-Statistik mit schnellem Fallen, langsamem Steigen).

Audio ist **nur ergänzend**: es verändert Gewichte von Hypothesen, nie direkt Positionen.

## 7. Partikelfilter (`prediction/particle_filter.py`)

Jedes Partikel = Würfelzustand **und** eigener Parametersatz (μ, μ_kipp, e, μ_w, r), gezogen aus den
konfigurierten Normalverteilungen → Monte-Carlo über Reibungs- und Kollisionsparameter.

* **Initialisierung:** an der letzten gesehenen Würfelposition (σ = 3 mm), sonst gleichverteilt im Glas.
* **Prädiktion:** Physik-Simulation zwischen zwei Frames, Glas linear interpoliert zwischen den
  Kalman-Positionen. Jede hörbare Wandkollision wird mit Zeit und Normalgeschwindigkeit in einem
  Ringpuffer (6 Einträge) gespeichert.
* **Vision-Update:** Ist der Würfel sichtbar: `w ← w · (exp(−d²/2σ²) + ε)` (robuste Likelihood).
* **Audio-Update:** Für jedes Glas-Aufprallereignis zur Zeit t_a:
  `L = 1.0`, falls das Partikel eine Kollision mit `v_n ≥ 120 mm/s` in `|t − t_a| ≤ 35 ms` hatte,
  sonst `L = 0.35`. Laute simulierte Aufpralle (≥ 240 mm/s) ohne Audioereignis: `L = 0.7`.
* **Resampling:** systematisch, wenn `ESS = 1/Σw² < 0.5·N`; danach kleine Parameter- und
  Positionsstreuung (regularisierter Partikelfilter), damit die Vielfalt erhalten bleibt.
* Bei physikalisch unmöglichen Glassprüngen (Glas angehoben/umgesetzt) wird neu initialisiert.

## 8. Vorhersage der Endposition (`prediction/estimator.py`)

1. 250 Hypothesen gemäss Gewichten ziehen (systematisch).
2. Für jede die Glas-Bremsverzögerung ziehen (2500 ± 900 mm/s²) und bis zum Stillstand simulieren.
3. Auswertung der Endpositionen:
   * Mittelwert und Kovarianz → **2σ-Unsicherheitsellipse** (Eigenzerlegung)
   * **Modus** (wahrscheinlichste Position): 2-D-Histogramm (2 mm) geglättet mit Gauss-Kern
     (Kerndichteschätzung) → Maximum
   * **Konfidenz** = Anteil der Endpositionen innerhalb von 8 mm um den Modus
   * r50 / r90 = Radien um den Modus mit 50 % / 90 % der Wahrscheinlichkeitsmasse
   * Endposition zusätzlich relativ zur erwarteten Glas-Endposition
4. Einige Rollouts werden als **simulierte Bahnen** aufgezeichnet und angezeigt.

Der Rollout läuft in einem eigenen Thread mit begrenzter Rate (12 Hz), damit die Frame-Schleife nie
blockiert. Im Test-/Headless-Modus wird synchron gerechnet (deterministisch, reproduzierbar).

## 9. Simulation und Tests (`simulation/`, `tests/`)

* **Glasbewegung:** Pausen, Verschiebungen mit Minimum-Jerk-Profil
  `s(τ) = 10τ³ − 15τ⁴ + 6τ⁵` (realistische Handbewegung), Schütteln (gefensterte Sinusschwingung).
* **Wahrheit:** dieselbe Physik, aber Schritt 0.5 ms, zufällig gezogene, dem Filter unbekannte
  Parameter und stochastische Anteile.
* **Rendering:** Draufsicht hoher Auflösung → perspektivische Projektion (Homographie) → Rauschen.
* **Audio:** Rauschen −62 dBFS, Gleitrauschen ∝ Glasgeschwindigkeit, Aufprall = gedämpfte
  Teiltöne (4.3/6.65/8.9 kHz, τ = 12 ms) + Klick, Amplitude ∝ Aufprallgeschwindigkeit.
* **Benchmark:** komplette Kette inkl. automatischer Kalibrierung; Fehler während der Bewegung,
  beim Anhalten und final, Vergleich mit der naiven Schätzung „Glasmitte“.

## 10. Effizienz

* Rektifizierung einmal pro Frame, alle Detektoren arbeiten im (kleineren) metrischen Bild.
* Hough-Suche und Optical Flow nur in einer ROI um die Kalman-Prädiktion.
* Physik vollständig vektorisiert (keine Python-Schleife über Partikel).
* Kamera- und Prädiktionsthread entkoppeln Aufnahme, Verarbeitung und Monte-Carlo-Rollout.
* Audio-DSP: ~170 FFTs (1024) pro Sekunde – vernachlässigbare Last.
