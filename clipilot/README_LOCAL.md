# ClipPilot 2.6.1 Preview — Manual Clip Studio (Mac + iPhone)

## Was ist neu?

Diese Variante benötigt **keinen Google-YouTube-API-Schlüssel und keinen Twitch-API-Schlüssel**.

Du gibst im Dashboard einen Stream-/VOD-Link als Quellenangabe ein, wählst die Originalvideodatei aus, die dir der Creator bereitgestellt hat, und ClipPilot verarbeitet sie lokal.

- Unterstützte Quellen-Links: Twitch-VOD/Clip-Seiten und YouTube-Videos.
- Unterstützte Videodateien: MP4, MOV, MKV, WEBM und M4V.
- Lokale Transkription mit faster-whisper und Videoschnitt mit FFmpeg.
- 9:16-Export mit wortgenauen Untertiteln, Titel und Qualitätssignal.
- Doppelte Quellen-URLs und identische Originaldatei-Fingerabdrücke (SHA-256) werden abgewiesen.
- Fertige Clips kommen in eine Warteschlange: frühestens zum nächsten vollen 30-Minuten-Slot, danach jeweils im Abstand von 30 Minuten.
- Du kannst Clips nach dem manuellen TikTok-Upload in ClipPilot abhaken.

## Warum Link + Originaldatei?

Ein Twitch- oder YouTube-Link ist zunächst nur die Quellenangabe. ClipPilot lädt in dieser Variante keine Video-Inhalte automatisch von Twitch oder YouTube herunter.

Bei Twitch kann der Streamer dich als Editor eintragen. Im Twitch-Creator-Dashboard unter **Inhalt → Videoproduzent** kann der Streamer oder ein berechtigter Editor eine gespeicherte VOD-Aufzeichnung über **Herunterladen** lokal speichern. Diese Datei wählst du anschließend in ClipPilot aus. Twitch dokumentiert diese Download-Funktion im Video Producer. VODs werden je nach Kontotyp unterschiedlich lange gespeichert; lade die Datei rechtzeitig herunter.

Bei YouTube muss der Creator dir die Originaldatei direkt bereitstellen oder dir einen eigenen Download-Link geben. Ein öffentlicher YouTube-Link allein ist nicht ausreichend.

Verarbeite nur Material, für das der Creator dir die erforderlichen Rechte zum Bearbeiten und zur externen Veröffentlichung eingeräumt hat. Rechte an Musik, Gastauftritten oder eingeblendeten Drittinhalten können zusätzlich zu beachten sein.

## Einrichtung auf dem Mac

Voraussetzungen: macOS, Homebrew und Internetzugang. Das Installationsskript richtet ffmpeg-full (mit libass für Untertitel), Python 3.13 und Deno ein. Die eigentliche Clip-Verarbeitung läuft lokal auf dem Mac.

1. Lade das Repository herunter und entpacke die ZIP-Datei.
2. Öffne den Ordner `clipilot`.
3. Installiere mit:
   ```bash
   bash Install_ClipPilot.command
   ```
4. Starte ClipPilot:
   ```bash
   bash Start_ClipPilot.command
   ```
5. Beim ersten Start erscheint ein ClipPilot-Verbindungstoken im Terminal.
6. Öffne `http://127.0.0.1:8765/mobile` und speichere das Token über „Einmalige Verbindung einrichten“.

**Du musst kein Projekt in Google Cloud erstellen und keinen YouTube-/Twitch-API-Schlüssel besorgen.**

## Stream/VOD verarbeiten

1. Trage den Twitch- oder YouTube-VOD-Link ein.
2. Trage den Namen des Streamers ein.
3. Wähle die Originalvideodatei aus, die du direkt vom Creator erhalten oder über eine von Twitch vorgesehene Editor-Funktion heruntergeladen hast.
4. Bestätige, dass der Creator das Schneiden und die externe Veröffentlichung ausdrücklich erlaubt.
5. Wähle Clip-Anzahl und Länge und klicke auf „Stream analysieren und Clips erstellen“.

ClipPilot verarbeitet die Datei auf deinem Mac. Je nach Länge des VODs kann die Analyse einige Zeit dauern. Lass den Mac eingeschaltet und verhindere den Ruhezustand.

## 30-Minuten-Warteschlange

Jeder erstellte Clip erhält einen eigenen Veröffentlichungs-Slot. Der erste Slot liegt beim nächsten vollen 30-Minuten-Zeitpunkt; weitere Clips werden jeweils 30 Minuten später eingeplant. Das entspricht maximal zwei geplanten Clips pro Stunde.

Die Warteschlange **veröffentlicht nicht automatisch**. Öffne den Clip als MP4, lade ihn selbst über TikTok hoch und hake ihn anschließend in ClipPilot ab. ClipPilot benötigt für einen automatischen TikTok-Direct-Post eine registrierte TikTok-App, genehmigte Berechtigungen und die Autorisierung des Kontos. Ohne diese Anbindung wäre ein automatischer Upload nicht verlässlich möglich.

## Auf dem iPhone nutzen

1. Mac und iPhone müssen im selben WLAN sein.
2. Starte ClipPilot auf dem Mac.
3. Ermittle die lokale IP-Adresse deines Macs.
4. Öffne auf dem iPhone `http://MAC-IP:8765/mobile` und ersetze MAC-IP durch die Adresse deines Macs.
5. Trage das ClipPilot-Verbindungstoken einmalig ein.

Das iPhone dient als Fernsteuerung. Die Videoverarbeitung läuft auf dem Mac.

## Autostart / Hintergrundbetrieb

1. Stoppe den manuell gestarteten Server mit `Ctrl + C`.
2. Im ClipPilot-Ordner:
   ```bash
   bash Install_ClipPilot_Autostart.command
   ```
3. Der LaunchAgent startet den Server bei der nächsten Benutzeranmeldung und hält ihn bei Abstürzen am Leben.
4. Stoppen/entfernen:
   ```bash
   bash Stop_ClipPilot_Autostart.command
   ```

Der Mac muss eingeschaltet sein und darf nicht schlafen. Der Bildschirm kann ausgeschaltet sein. Das iPhone allein kann den Mac nicht ersetzen.

## Lokale Daten

Unter `~/.clippilot/` liegen u. a.:
- `token.txt`: lokales ClipPilot-Verbindungstoken.
- `clips/`: erstellte MP4-Clips.
- `manual_media_state.json`: verarbeitete Quellen und Dateifingerabdrücke.
- `publish_queue.json`: 30-Minuten-Warteschlange.
- `server.log` / `server-error.log`: Hintergrund-Logs.

Teile Token, Logs oder Konfigurationsdateien nicht öffentlich.

## Qualität und Duplikate

ClipPilot nutzt lokale Transkription mit Wort-Zeitstempeln. Die Highlight-Auswahl bewertet u. a. Reaktionen, Hook-Stärke, Sprachdichte und Satzgrenzen. Das ist eine Heuristik und keine Garantie für virale Clips. Kontrolliere vor der Veröffentlichung Untertitel, Titel, Bildausschnitt und Nutzungsrechte.

Duplikatkontrolle:
- Derselbe VOD-/Video-Link kann nicht erneut als neue Quelle verarbeitet werden.
- Derselbe SHA-256-Fingerabdruck einer Originaldatei kann nicht erneut verarbeitet werden.
- Mehrere Clips aus einem VOD werden in einem einzigen Verarbeitungslauf erzeugt und zeitlich voneinander getrennt.

## Update

Stoppe ClipPilot mit `Ctrl + C` und führe im neuen ClipPilot-Ordner aus:
```bash
bash Update_ClipPilot.command
```
Danach:
```bash
bash Start_ClipPilot.command
```

## Wichtige Einschränkungen

- Kein automatischer Trend-Scanner und keine automatische Suche nach neuen Streamern in dieser Schlüssel-freien Variante.
- Kein automatischer Download von YouTube-/Twitch-Videos anhand eines normalen Watch-/VOD-Links.
- Kein automatischer TikTok-Upload. Der Export-Plan ist eine Warteschlange für manuelle Veröffentlichungen.
- Kein kostenloser 24/7-Cloud-Server: der Mac muss laufen.
