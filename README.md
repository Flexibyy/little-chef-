# Samsung TV IR

Mini-Android-App, die über den eingebauten IR-Blaster des Handys einen Samsung-TV steuert.

## Installieren
`SamsungTvIr.apk` aufs Handy laden und öffnen (Installation aus unbekannten Quellen erlauben).

## USB-C-Blaster
Funktioniert mit den gängigen USB-C-IR-Sticks, die sich am Handy wie Kopfhörer anmelden.
Die App gibt das IR-Signal als Ton aus (19 kHz gegenphasig auf links/rechts = 38 kHz an der LED).
Ohne eingebauten IR-Sender schaltet die App automatisch auf USB-C; oben lässt sich der Modus wechseln.
Die Lautstärke wird beim Senden kurz auf Maximum gestellt.

## Bedienung
- **Großer roter Knopf**: Power ein/aus (umschalten)
- **EIN / AUS**: diskrete Codes (funktionieren bei vielen, nicht allen Modellen)
- Lautstärke, Kanal, Steuerkreuz, OK, Home, Zurück, Mute, Quelle

Handy dabei auf den TV richten (IR-Sender sitzt meist oben am Handy).

## Selbst bauen
```
./gradlew assembleRelease
```
