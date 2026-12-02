# ClipPilot 2.5 Preview — Twitch verbinden

Diese Vorschau ergänzt ClipPilot um eine Twitch-Kanalüberwachung. Sie fragt über die offizielle Twitch-Helix-API ab, ob ein Kanal live ist und welche öffentlichen Archiv-VODs zuletzt erschienen sind.

## Was diese Vorschau kann

- Twitch-Kanäle über ihre Kanal-URL hinzufügen.
- Die ausdrückliche Clipping-Erlaubnis und optionale Kanalregeln pro Kanal dokumentieren.
- Alle zwei Stunden den Live-Status und die jüngsten öffentlichen Archiv-VODs prüfen.
- Neue VOD-IDs dauerhaft speichern und nicht erneut in die Warteschlange aufnehmen.
- Die VOD-Warteschlange und den Scan-Verlauf im Dashboard anzeigen.

## Was noch nicht enthalten ist

Diese Vorschau lädt keine kompletten Twitch-VODs herunter, analysiert noch keine Highlights, erzeugt noch keine MP4-Clips und veröffentlicht nicht automatisch auf TikTok. Die öffentliche Twitch-API liefert Kanal-/Stream-/VOD-Metadaten. Für die offizielle Clip-Erstellung aus einem VOD ist zusätzlich eine Twitch-Benutzerautorisierung mit dem Scope `editor:manage:clips` nötig. Der angemeldete Benutzer muss außerdem Editor des jeweiligen Kanals sein. Die Erlaubnis eines Streamers zum Clippen ist wichtig, ersetzt aber diese technische API-Berechtigung nicht.

Die spätere TikTok-Veröffentlichung benötigt eine registrierte TikTok-App, einen genehmigten `video.publish`-Scope und eine ausdrückliche Autorisierung des TikTok-Kontos. Ungeprüfte Direct-Post-Apps können laut TikTok nur private Inhalte veröffentlichen.

## Twitch-Developer-App erstellen

1. Öffne [Twitch Developer Console](https://dev.twitch.tv/console/apps) und melde dich mit deinem Twitch-Konto an.
2. Erstelle eine neue Anwendung für ClipPilot.
3. Kopiere die **Client ID** und erzeuge ein **Client Secret**.
4. Trage beide Werte ausschließlich im lokalen ClipPilot-Dashboard unter „Twitch Auto Studio“ ein.
5. Trage das Client Secret direkt am Mac unter http://127.0.0.1:8765/mobile ein. Verwende dafür nicht das iPhone-Dashboard über ein fremdes oder öffentliches WLAN.\n6. Teile das Client Secret niemals in einem Chat, Screenshot, GitHub-Commit oder einer Nachricht.

Für die reine öffentliche Kanal-/VOD-Metadatenabfrage verwendet ClipPilot den OAuth-Client-Credentials-Flow. Das Secret wird lokal in `~/.clippilot/twitch_config.json` gespeichert; die Datei wird auf dem Mac mit restriktiven Dateirechten angelegt. Es wird nicht im Dashboard zurückgegeben.

## Twitch-Kanäle hinzufügen

1. Füge eine Kanaladresse wie `https://www.twitch.tv/kanalname` hinzu.
2. Bestätige nur dann die Clipping-Erlaubnis, wenn der Streamer die Verwendung und Veröffentlichung tatsächlich erlaubt hat.
3. Optional kannst du Hinweise zu Hashtags, Markierungen oder Logos hinterlegen.
4. Klicke auf „Jetzt prüfen“, um den ersten Metadaten-Scan zu starten.
5. Aktiviere „Überwachung starten“, damit ClipPilot den Mac-seitigen Hintergrund-Worker alle zwei Stunden prüft.

Die Überwachung läuft nur, solange der ClipPilot-Server auf dem Mac läuft und der Mac nicht schläft. Der Bildschirm darf ausgeschaltet sein; der Mac darf aber nicht in den Ruhezustand wechseln.

## Lokale Dateien

- Twitch-App-Konfiguration: `~/.clippilot/twitch_config.json`
- Überwachungsstatus und Duplikatdatenbank: `~/.clippilot/twitch_state.json`
- Monitor-Verlauf: `~/.clippilot/twitch_history.jsonl`

Diese Dateien enthalten Kanalmetadaten und vertrauliche API-Zugangsdaten. Teile sie nicht öffentlich.

## Nächste Ausbaustufen

1. Twitch-Editor-OAuth mit `editor:manage:clips` und Prüfung, für welche Streamer das Konto Editor ist.
2. Autorisierte VOD-Clip-Erstellung und Kandidatenanalyse mit Transkription/Qualitätsbewertung.
3. Dauerhafte Clip-Fingerprints, globale Duplikatprüfung und Review-Warteschlange.
4. TikTok-Upload nach offizieller App-Prüfung und Kontoverknüpfung; ein Upload alle 30 Minuten ist ein Zielintervall, keine Zusage, dass Plattformlimits oder Freigaben es jederzeit erlauben.
