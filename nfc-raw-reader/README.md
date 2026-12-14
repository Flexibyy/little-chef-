# NFC Raw Reader (Android)

Liest NFC-Tags/Karten und gibt die Daten so roh wie möglich als Hex aus.

## Installation
`NfcRaw.apk` aufs Handy laden, öffnen, „Installation aus unbekannten Quellen“ erlauben. NFC einschalten.

## Was ausgegeben wird
- UID, Technologie-Liste
- NfcA: ATQA, SAK · NfcB: ApplicationData, ProtocolInfo · NfcF: IDm, PMm, SystemCode · NfcV: DSFID, ResponseFlags · IsoDep: ATS / ATTRIB-Antwort
- Speicher-Dumps (Checkbox „Speicher dumpen“):
  - Type 2 / Ultralight / NTAG: alle Seiten via `READ 0x30`, dazu `GET_VERSION`, `READ_SIG`, `READ_CNT`
  - MIFARE Classic: Sektoren, die sich mit Standard-Schlüsseln öffnen lassen
  - ISO 15693: `GET SYSTEM INFO` + alle Blöcke
  - FeliCa: Polling, Request System Code
  - ISO 14443-4: einige SELECT-APDUs (PPSE, PSE, NDEF-App), GET CHALLENGE
- NDEF: rohe Nachricht + jeder Record (TNF, Type, ID, Payload)
- Jede Antwort mit Länge und Laufzeit in ms

## Rohbefehl-Konsole
Technologie wählen, Hex eingeben (z. B. `30 04` = Seiten 4–7 lesen), „Senden“. Der Tag muss am Handy bleiben.

## Grenzen
Android gibt Frames ohne CRC/Paritätsbits weiter. Echte Funk-Rohdaten (Feldstärke, Modulation, Bit-Timing) sind für Apps nicht zugänglich. Mit „NDEF-Check aus“ fragt Android den Tag nicht selbst nach NDEF ab.

## Selbst bauen
`echo "sdk.dir=/pfad/zum/android-sdk" > local.properties && ./gradlew assembleRelease`
