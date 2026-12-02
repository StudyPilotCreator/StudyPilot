# ClipPilot 2.6 Preview 1 — YouTube Trend Studio

## Überblick

Die 2.6-Vorschau ergänzt ClipPilot um einen Trend-Monitor auf Basis der offiziellen YouTube Data API. Er nutzt das deutsche Gaming-Chart `videos.list(chart=mostPopular, regionCode=DE, videoCategoryId=20)`, filtert Kandidaten anhand verfügbarer Sprachmetadaten und einer vorsichtigen Text-Heuristik auf Deutsch und berechnet bei wiederholten Scans die Veränderung der Aufrufzahlen pro Stunde.

**Wichtig:** Seit dem 21. Juli 2025 enthält YouTubes `mostPopular`-Chart nicht mehr das frühere allgemeine Trending-Angebot. Es bildet Charts für angesagte Musik, Filme und Gaming ab. ClipPilot nutzt deshalb bewusst das deutsche Gaming-Chart. Es ist keine vollständige Suche nach allen deutschsprachigen Streamern oder YouTubern.

## YouTube Data API einrichten

1. Öffne [Google Cloud Console](https://console.cloud.google.com/).
2. Erstelle ein Projekt oder wähle ein bestehendes.
3. Aktiviere die **YouTube Data API v3**.
4. Erstelle einen API-Schlüssel.
5. Öffne ClipPilot lokal am Mac: `http://127.0.0.1:8765/mobile`.
6. Füge den Schlüssel im Bereich **YouTube Trend Studio** ein und speichere ihn.

Der API-Schlüssel wird in `~/.clippilot/youtube_trends_config.json` gespeichert. Der Status-Endpunkt gibt ihn nicht zurück. Teile den Schlüssel niemals in Screenshots, Chats oder GitHub-Commits.

Der Scanner fragt standardmäßig alle 2 Stunden ein Chart mit bis zu 50 Videos ab. Das sind ungefähr 12 Videos-Chart-Abfragen am Tag und liegt deutlich unter den üblichen Standardkontingenten der YouTube Data API. Prüfe dennoch den tatsächlichen Verbrauch im Google Cloud Console-Projekt.

## Was der Trend-Monitor macht

- Fragt nur das offizielle deutsche Gaming-`mostPopular`-Chart ab.
- Prüft verfügbare Sprachmetadaten und nutzt bei fehlender Angabe einen konservativen Deutsch-/Englisch-Textvergleich.
- Berechnet bei späteren Scans eine beobachtete Aufrufzunahme pro Stunde sowie die durchschnittlichen Aufrufe pro Stunde seit Veröffentlichung.
- Zeigt Video, Kanal, Aufrufe, Veröffentlichungszeit und Trend-Signal im Dashboard.
- Merkt sich Video-IDs und Kandidatenstatus lokal und verwirft ältere Trendmetadaten nach einem rollierenden 7-Tage-Fenster.
- Überwacht alle 2 Stunden, solange der lokale ClipPilot-Server läuft und der Mac nicht schläft.

Trend- oder Sprachwerte sind Näherungen: Die Chart-Auswahl ist YouTubes eigene Popularitätsbewertung; ein einzelner Scan kann noch keine echte kurzfristige Wachstumskurve ermitteln. Die Textheuristik kann Sprachfehler machen.

## Creator-Freigaben und Originaldateien

Ein Trend-Kandidat ist **nicht automatisch zur Bearbeitung freigegeben**. Ein Kanal darf nur freigeschaltet werden, wenn der Creator ausdrücklich sowohl das Schneiden als auch die externe Veröffentlichung erlaubt hat.

Die Trend-API dient nur der Metadatenerkennung. Sie lädt keine Videos herunter. Die YouTube-API-Entwicklerrichtlinien untersagen ohne vorherige schriftliche Genehmigung von YouTube das Herunterladen, Importieren, Zwischenspeichern oder Speichern von Kopien audiovisueller YouTube-Inhalte über API-Clients.

Deshalb akzeptiert die Funktion `Originaldatei des Creators verarbeiten` nur eine Videodatei, die der Creator dir direkt bereitgestellt hat. Unterstützte Dateien: MP4, MOV, MKV, WEBM und M4V. ClipPilot speichert den SHA-256-Fingerabdruck und die Video-ID, damit dasselbe Video nicht erneut als neues Clip-Set verarbeitet wird.

## Clip- und Export-Warteschlange

- Die bestehende lokale Whisper-/FFmpeg-Pipeline analysiert die vom Creator bereitgestellte Originaldatei.
- Clips enthalten Titel, Wort-Zeit-Untertitel, Start-/Endzeit und ein heuristisches Qualitätssignal.
- Neu erstellte Clips erhalten einen Slot in der Export-Warteschlange: frühestens zum nächsten vollen 30-Minuten-Slot, danach jeweils 30 Minuten Abstand.
- Bereits verarbeitete Video-IDs und identische Originaldatei-Hashes werden abgelehnt.
- Du prüfst jeden Clip und veröffentlichst ihn selbst. Der Queue-Eintrag lässt sich danach als manuell veröffentlicht markieren.

Die Warteschlange ist kein automatischer TikTok-Uploader. TikToks Content-Sharing-Richtlinien sagen ausdrücklich, dass Apps nicht zum Kopieren beliebiger Inhalte von anderen Plattformen gedacht sind. Außerdem benötigt Direct Post eine geprüfte Entwickler-App und genehmigte `video.publish`-Berechtigung; nicht geprüfte Apps dürfen nur privat veröffentlichen. Die Obergrenze liegt typischerweise bei etwa 15 Posts je Creator in 24 Stunden, kann aber je Konto variieren. Ein automatischer öffentlicher Upload alle 30 Minuten (48 pro Tag) ist daher kein realistisches oder zulässiges Versprechen.

## Lokale Dateien

- API-Konfiguration: `~/.clippilot/youtube_trends_config.json`
- Kandidaten und Aufruf-Snapshots: `~/.clippilot/youtube_trends_state.json`
- Scan-Verlauf: `~/.clippilot/youtube_trends_history.jsonl`
- Verarbeitete Creator-Dateien: `~/.clippilot/creator_media_state.json`
- Export-Warteschlange: `~/.clippilot/publish_queue.json`

## Systemanforderungen

Der Mac muss eingeschaltet sein, ClipPilot muss laufen und der Mac darf nicht schlafen. Der Bildschirm darf ausgehen. Für einen dauerhaften Betrieb kann der LaunchAgent aus 2.4.7/2.5 genutzt werden. Das iPhone ist nur die Fernsteuerung, nicht das Gerät, das Videos im Hintergrund verarbeitet.
