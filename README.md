# Samsung TV IR

Mini-Android-App, die über den eingebauten IR-Blaster des Handys einen Samsung-TV steuert.

## Installieren
`SamsungTvIr.apk` aufs Handy laden und öffnen (Installation aus unbekannten Quellen erlauben).

## Tiqiaa-USB-Stick (ZaZa Remote, VID 10C4 / PID 8468)
Wird direkt per USB angesteuert (Protokoll nach XenRE/tiqiaa-usb-ir). Stick einstecken,
App öffnen bzw. beim Einstecken auswählen, beim ersten Senden USB-Zugriff erlauben.

## Audio-Blaster
Funktioniert mit den gängigen USB-C-IR-Sticks, die sich am Handy wie Kopfhörer anmelden.
Die App gibt das IR-Signal als Ton aus (19 kHz gegenphasig auf links/rechts = 38 kHz an der LED).
Ohne eingebauten IR-Sender schaltet die App automatisch auf USB-C; oben lässt sich der Modus wechseln.
Die Lautstärke wird beim Senden kurz auf Maximum gestellt.

## Lichterkette
Reiter „Lichterkette“:
- **Deine Fernbedienung**: 9 frei anlernbare Tasten. Lange drücken, Original-Fernbedienung auf den
  Tiqiaa-Stick richten, Taste drücken – fertig. Kurz drücken sendet. Grün = angelernt.
- **Standard 24-Tasten- und 44-Tasten-RGB**: die verbreitetsten NEC-Codes für LED-Lichterketten.

## Bedienung
- **Großer roter Knopf**: Power ein/aus (umschalten)
- **EIN / AUS**: diskrete Codes (funktionieren bei vielen, nicht allen Modellen)
- Lautstärke, Kanal, Steuerkreuz, OK, Home, Zurück, Mute, Quelle

Handy dabei auf den TV richten (IR-Sender sitzt meist oben am Handy).

## Selbst bauen
```
./gradlew assembleRelease
```
