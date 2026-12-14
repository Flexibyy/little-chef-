# Augenruhe

Android-App für den Pixel 10 Pro: legt einen starken Rot- und Dunkelfilter über den **ganzen** Bildschirm,
auch über Statusleiste, Benachrichtigungen und Sperrbildschirm. Maximaler Komfort, Optik egal.

## Installieren

1. `apk/Augenruhe.apk` aufs Handy laden und öffnen. «Installation aus dieser Quelle zulassen» bestätigen.
2. App öffnen › **Bedienungshilfe einschalten** › Augenruhe › einschalten.
   Ist der Schalter ausgegraut (Android sperrt das bei Apps ausserhalb des Play Store):
   Einstellungen › Apps › Augenruhe › ⋮ oben rechts › **Eingeschränkte Einstellungen zulassen**, dann nochmals.
3. Nachtlicht und Augenkomfort-Modus von Pixel ausschalten.

## Funktionen

- **Farbe** 500 K (rein rot) bis 6500 K, **Filterstärke** bis 95 %, **Abdunkeln** bis 95 %
- Voreinstellungen *Maximum*, *Nacht*, *Sanft*
- Zeitplan: immer an, feste Zeiten, oder Sonnenuntergang bis Sonnenaufgang (Standort optional, Standard Bern)
- Sanftes Ein- und Ausblenden, Live-Vorschau beim Ziehen der Regler
- Kachel in den Schnelleinstellungen zum schnellen Ein- und Ausschalten
- Keine Internet-Berechtigung, keine Werbung, keine Bibliotheken

## Wie es funktioniert

Ein Bedienungshilfen-Dienst (`FilterService`) legt ein Fenster vom Typ `TYPE_ACCESSIBILITY_OVERLAY` über alles.
Das Fenster lässt Berührungen durch. Farbfilter und Abdunklung werden zu einer Overlay-Farbe verrechnet
(`FilterMath.overlayColor`). Ein Overlay kann Farben nur überblenden, nicht wirklich herausfiltern.
Deshalb ist die Stärke bei 95 % begrenzt, sonst wäre der Bildschirm einfarbig.

## Bauen

```
./gradlew assembleRelease      # APK: app/build/outputs/apk/release/app-release.apk
./gradlew testDebugUnitTest    # Tests für die Sonnenzeiten
```

Braucht JDK 17+ und das Android SDK (Platform 35). Die Release-APK ist mit dem Debug-Schlüssel signiert.
