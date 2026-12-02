# ClipPilot 2.6 — YouTube Trend Studio & Creator Clips (Mac + iPhone)

## Aktueller Ablauf in Version 2.6

1. YouTube Data API v3 im YouTube Trend Studio verbinden.
2. ClipPilot scannt das offizielle deutsche Gaming-`mostPopular`-Chart und zeigt deutschsprachige Trend-Kandidaten.
3. Nur Creator mit ausdrücklicher Erlaubnis zum Schneiden und zur externen Veröffentlichung freigeben.
4. Die Originalvideodatei direkt vom Creator erhalten und im Dashboard hochladen.
5. ClipPilot analysiert das Original lokal, erstellt 9:16-Clips mit Untertiteln und legt sie in die Export-Warteschlange.
6. Die Warteschlange plant einen Clip pro 30-Minuten-Slot. Du prüfst den Clip und veröffentlichst ihn anschließend manuell.

**Wichtig:** Version 2.6 lädt keine YouTube-Videos über ihre URL herunter. Die Trend-API liest nur Metadaten; die Originaldatei muss vom Creator direkt bereitgestellt werden. Das frühere Link-Download-Feature ist in 2.6 deaktiviert. YouTube bietet seit Juli 2025 kein allgemeines Trending-Chart über die Data API mehr; das offizielle `mostPopular`-Chart umfasst Musik-, Film- und Gaming-Charts. ClipPilot verwendet das Gaming-Chart für Deutschland und findet daher nicht alle deutschsprachigen Streamer oder YouTuber.

Die Videobearbeitung läuft lokal auf deinem Mac. Der Mac muss eingeschaltet sein und ClipPilot muss laufen. Der Mac darf nicht schlafen, wenn automatische Trend-Scans aktiv sein sollen.

## ## Installation auf dem Mac

Voraussetzung: macOS, Homebrew und Internetzugang. Das Installationsskript richtet ffmpeg-full (mit libass für eingebrannte Untertitel), Python 3.13, Deno, yt-dlp und die yt-dlp-EJS-Zusatzkomponenten ein.

1. Lade das Repository von GitHub herunter oder klone es.
2. Öffne im Terminal den Ordner clipilot.
3. Installiere die Komponenten mit:
   bash Install_ClipPilot.command
4. Starte ClipPilot mit:
   bash Start_ClipPilot.command
5. Lass das Terminal geöffnet. Beim Start wird ein Verbindungstoken angezeigt.
6. Öffne auf deinem Mac http://127.0.0.1:8765.
7. Öffne "Einmalige Verbindung einrichten", füge das Token aus dem Terminal ein und speichere die Verbindung.
8. Öffne im Dashboard das YouTube Trend Studio. Die Originalvideodatei des Creators kannst du dort direkt auswählen und verarbeiten.

Beim ersten Start kann Whisper sein Sprachmodell herunterladen. Das ist nicht der Download des YouTube-Videos durch dich, sondern die lokale Spracherkennungs-Komponente.

## Bestehende ClipPilot-Installation aktualisieren

Wenn ClipPilot bereits auf deinem Mac installiert ist, stoppe zuerst den Server mit Control + C. Führe dann im ClipPilot-Ordner aus:
   bash Update_ClipPilot.command

Das Update lädt die aktuellen Programmdateien aus dem 2.6-Entwicklungszweig, prüft/erneuert die Python-Umgebung und aktualisiert die Komponenten. Danach mit bash Start_ClipPilot.command neu starten.

## Auf dem iPhone verwenden

1. Mac und iPhone müssen im selben WLAN sein.
2. Starte ClipPilot auf dem Mac und lass das Terminal offen.
3. Ermittle die lokale IP-Adresse deines Macs (WLAN-Einstellungen oder die Ausgabe im Start-Terminal).
4. Öffne auf dem iPhone in Safari http://MAC-IP:8765/mobile und ersetze MAC-IP durch die angezeigte IP-Adresse.
5. Trage das Token aus dem Mac-Terminal einmalig ein und speichere die Verbindung.
6. Öffne das YouTube Trend Studio, prüfe die Kandidaten und lade eine Creator-Originaldatei hoch.

Optional: Safari → Teilen → Zum Home-Bildschirm, um ClipPilot wie eine App zu öffnen.

## Verarbeitung und Qualität

- Creator-Originaldateien werden lokal mit FFmpeg verarbeitet. Der direkte YouTube-Link-Download aus älteren Versionen ist in ClipPilot 2.6 deaktiviert; nutze nur Videodateien, die der Creator dir direkt bereitgestellt hat.
- Transkription standardmäßig mit dem mehrsprachigen faster-whisper-Modell small, Beam Search (beam size 5), Sprachaktivitätserkennung und Wort-Zeitstempeln. Das verbessert die Erkennung gegenüber dem bisherigen base-Standard, benötigt aber mehr Rechenzeit. Bei sehr langen Videos kann die lokale Verarbeitung viele Stunden dauern; stelle vor dem Start genügend freien Speicherplatz und eine stabile Stromversorgung sicher. Bei Dialekten, Musik, mehreren gleichzeitig sprechenden Personen oder schlechter Tonqualität können weiterhin Fehler auftreten.
- Wortgenaue, eingebrannte ASS-Untertitel: Die vollständige kurze Textzeile bleibt lesbar; das gerade gesprochene Wort wird zeitlich passend grün hervorgehoben. Die Zeilen bleiben einzeilig und werden nach Zeichenlänge und Sprechtempo gruppiert.
- Zweisprachige Titelgenerierung (Deutsch/Englisch): ClipPilot nutzt die von Whisper erkannte Sprache und prüft zusätzlich die Sprache des jeweiligen Clips. Statt nur die ersten gesprochenen Wörter abzuschneiden, sucht es nach einer vollständigen, aussagekräftigen Aussage im gesamten Clip. Bei klar erkennbaren Hinweisen auf einen Fail, eine peinliche Situation, eine Enthüllung, eine Überraschung oder Humor werden kurze natürliche Formulierungen in derselben Sprache verwendet. Ohne eindeutigen Hinweis wird eine echte Transkript-Aussage bevorzugt; es wird kein konkretes Ereignis erfunden. Titel erscheinen etwa vier Sekunden oben mittig. Die Logik läuft lokal und regelbasiert, nicht über einen bezahlten Cloud-KI-Dienst; sie kann Kontext und Ironie daher nicht so gut verstehen wie ein großes generatives Sprachmodell.
- Erweiterte Highlight-Bewertung: Hook-Phrasen, Reaktionen, Emotionen, Fragen, Wendungen, Kontraste, Sprachdichte und vollständige Satzgrenzen werden stärker berücksichtigt. Generische Begrüßungen, lange Anläufe, Werbe-/Abo-Aufrufe, Stille und abgeschnittene Satzanfänge erhalten Abzüge. Die Suche prüft mehr mögliche Startpunkte; ausgewählte Clips werden zeitlich voneinander getrennt und nach Bewertung sortiert. Es bleibt eine Transkript-Heuristik und keine Garantie für virale oder visuell erkannte Highlights.
- Dezente Titelposition am oberen Bildrand und Untertitel im unteren Safe-Bereich; die beiden Textelemente erhalten getrennte Bildbereiche.
- 9:16-MP4-Export mit höherer H.264-Bildqualität (CRF 20, medium) und 160-kbit/s-Audio.
- Standardauswahl: 3 Clips mit je 45 Sekunden. Wählbare Längen: 30, 45, 60 und 70 Sekunden.

Die Highlight-Auswahl ist eine automatische Heuristik und versteht nicht jedes Video vollständig. Sie garantiert keine viralen Clips. Prüfe die Ergebnisse vor dem Veröffentlichen.

## Fehlerbehebung

- **Token falsch:** Token im Terminal erneut prüfen. In der Website lässt sich das gespeicherte Token löschen und neu eintragen.
- **Server nicht erreichbar:** Prüfen, ob das Start-Terminal noch läuft. Auf dem iPhone müssen beide Geräte im selben WLAN sein.
- **YouTube-Seite muss neu geladen werden / JavaScript-Prüfung scheitert:** Update_ClipPilot.command ausführen, danach den Server neu starten. Wenn YouTube die Verbindung oder das Video weiter blockiert, wird das nicht umgangen.
- **Anmeldung oder Altersbestätigung erforderlich:** Dieses Video kann ClipPilot nicht abrufen. Einen anderen öffentlich erreichbaren Link testen.
- **Fehler mit metadata_errors:** Das ist eine PyAV/faster-whisper-Versionsunverträglichkeit. Update_ClipPilot.command ausführen; das pinnt PyAV auf eine kompatible Version unter 19.
- **FFmpeg-/Untertitelfilter fehlt oder Export endet mit Fehler:** Update_ClipPilot.command ausführen. ClipPilot nutzt ffmpeg-full mit libass; das Startskript prüft den Untertitelfilter.

## Sicherheit

Das Token nicht weitergeben. Es wird nur im lokalen Browser gespeichert, wenn du die Verbindung erfolgreich prüfst. Beim Löschen der gespeicherten Verbindung wird das Token aus diesem Browser entfernt. Beende den Server, wenn du ClipPilot nicht mehr brauchst.


## ClipPilot 2.4.7 — Auto Studio und Hintergrundbetrieb

Diese Version ergänzt einen persistenten Auto-Worker im lokalen Mac-Server und ein Auto-Dashboard unter /mobile:

- Freigegebene YouTube-Video-Links in einer Quellenliste speichern.
- Auto-Modus verarbeitet die Liste nacheinander; pro Quelle werden standardmäßig zwei Clips erstellt.
- Intervall, Clip-Anzahl und Clip-Länge über das iPhone-Dashboard einstellen.
- Status und letzte Auto-Worker-Ereignisse einsehen.
- Auto-Konfiguration und Ereignisprotokoll bleiben in ~/.clippilot/auto_config.json und ~/.clippilot/auto_history.jsonl erhalten.
- Der Worker läuft nur, solange der ClipPilot-Server läuft. Automatische Uploads sind in 2.4.7 noch nicht aktiviert: Dafür wird eine offizielle Plattform-API mit autorisiertem Konto und App-Zugang benötigt.

**Diese Beta ist kein automatischer Viralsuche-Bot:** Die Auto-Quellen sind aktuell einzelne Video-Links, die du selbst einträgst. Sie werden nicht automatisch durch beliebige Streamer-Videos ersetzt. Verarbeite und veröffentliche nur Inhalte, für die du Rechte/Erlaubnis hast.

### Mac-Hintergrundbetrieb / Autostart

1. ClipPilot zuerst aktualisieren und einmal manuell starten, um Installation/Token einzurichten.
2. Den manuell gestarteten ClipPilot-Server zuerst mit Ctrl+C stoppen, damit Port 8765 frei ist.
3. Im ClipPilot-Ordner bash Install_ClipPilot_Autostart.command ausführen.
4. Der LaunchAgent startet den Server bei Anmeldung und hält ihn bei Abstürzen am Leben. Logs: ~/.clippilot/server.log und ~/.clippilot/server-error.log.
5. Server-Dashboard lokal: http://127.0.0.1:8765; iPhone im selben WLAN: http://MAC-IP:8765/mobile.
6. Entfernen/stoppen: bash Stop_ClipPilot_Autostart.command.

Der Mac darf nicht in den Ruhezustand wechseln, wenn Auto-Jobs laufen sollen. Display ausschalten ist in Ordnung; Schlafen verhindern muss separat in macOS aktiviert werden. Der LaunchAgent startet erst nach Benutzeranmeldung.


## ClipPilot 2.5.0 Preview 1 — Twitch-Monitor

Diese Vorschau baut auf 2.4.7 auf und ergänzt unter `/mobile` ein Twitch Auto Studio:

- Twitch-Developer-App über Client ID und Client Secret verbinden.
- Freigegebene Twitch-Kanäle anhand ihrer Kanal-URL hinzufügen.
- Alle zwei Stunden öffentlichen Live-Status und neue Archiv-VODs über die offizielle Twitch-Helix-API erkennen.
- Neue VOD-IDs dauerhaft speichern, damit dieselbe VOD nicht erneut eingereiht wird.
- Kanalstatus, neue VODs, Warteschlange und Scan-Verlauf im mobilen Dashboard sehen.
- Einstellungen, Queue und Verlauf lokal unter `~/.clippilot/` speichern.

**Wichtig: Dies ist zunächst die Twitch-Erkennungsstufe, noch nicht der vollständige Clipper.** Diese Vorschau lädt keine kompletten VODs herunter, analysiert keine Highlights, erzeugt noch keine Twitch-MP4-Clips und veröffentlicht nicht automatisch bei TikTok. Die offizielle Twitch-API bietet zwar „Create Clip From VOD“, verlangt dafür aber den Scope `editor:manage:clips` und einen Benutzer, der Editor des jeweiligen Kanals ist. Eine allgemeine Clipping-Erlaubnis ersetzt diese technische Berechtigung nicht.

Die spätere TikTok-Veröffentlichung erfordert eine registrierte und geprüfte App sowie den genehmigten Scope `video.publish`. Bis dahin werden keine Videos automatisch veröffentlicht.

### Twitch-Einrichtung

Siehe [TWITCH_SETUP.md](TWITCH_SETUP.md). Das Client Secret wird ausschließlich lokal in `~/.clippilot/twitch_config.json` gespeichert und nicht an das Dashboard zurückgegeben. Teile es nicht in Screenshots, Chats oder GitHub.

### Update-Skript in dieser Vorschau

Das Update-Skript bezieht die Programmdateien ausdrücklich aus dem Branch `clipilot-2.5-twitch-auto`. Nach einem späteren Merge kann die Quelle auf `main` umgestellt werden.


## ClipPilot 2.6.0 Preview 1 — YouTube Trend Studio

Die 2.6-Vorschau ergänzt den bisherigen lokalen Editor und das Twitch-Monitor-Modul um einen YouTube-Trendmonitor:

- Offizielles YouTube Data API Gaming-\`mostPopular\`-Chart für Deutschland abfragen.
- Deutsche Sprache anhand der verfügbaren Video-Sprachmetadaten und einer vorsichtigen Text-Heuristik erkennen.
- Wiederholte Aufruf-Snapshots vergleichen, um eine beobachtete Aufrufzunahme pro Stunde zu berechnen.
- Trend-Kandidaten, Freigaben und Scan-Zeitplan im mobilen Dashboard anzeigen.
- Creator-Kanäle nur nach ausdrücklicher Erlaubnis zum Bearbeiten und zur externen Veröffentlichung freigeben.
- Originaldateien, die Creator direkt bereitstellen, lokal analysieren und in 9:16-Clips umwandeln.
- Gleiche Video-IDs und identische Originaldatei-Hashes nicht erneut verarbeiten.
- Clips in eine Export-Warteschlange legen, mit einem Slot alle 30 Minuten.

**Wichtige Grenzen:** Seit 21. Juli 2025 zeigt \`mostPopular\` nicht mehr das frühere allgemeine Trending-Angebot, sondern Charts für Musik, Filme und Gaming. ClipPilot nutzt das Gaming-Chart für Deutschland; damit werden nicht alle Creator oder deutschsprachigen Streamer gefunden. Der YouTube-Trendmonitor liest nur Metadaten und lädt keine YouTube-Videodateien herunter. Für die Verarbeitung muss der Creator die Originaldatei direkt bereitstellen. Siehe [YOUTUBE_SETUP.md](YOUTUBE_SETUP.md).

Die Export-Warteschlange veröffentlicht nicht automatisch bei TikTok. TikToks offizielle Content-Sharing-Richtlinien verbieten einen App-Anwendungsfall, der beliebige Inhalte von anderen Plattformen kopiert; Direct Post benötigt außerdem App-Prüfung und genehmigte Berechtigungen. Die 30-Minuten-Abstände sind daher eine **manuelle Export-/Veröffentlichungsplanung**, keine automatische Posting-Zusage.

### Einrichtung

1. ClipPilot mit \`bash Update_ClipPilot.command\` aktualisieren (lädt die 2.6-Vorschau aus dem entsprechenden Branch).
2. Server neu starten.
3. Im lokalen Dashboard auf dem Mac YouTube Data API v3 Key eintragen.
4. Trendscan starten oder den 2-Stunden-Auto-Scan einschalten.
5. Nur Creator mit ausdrücklicher Clip- und externer Veröffentlichungsfreigabe freischalten.
6. Den Originalvideofile direkt vom Creator beziehen und unter „Originaldatei des Creators verarbeiten“ analysieren lassen.

