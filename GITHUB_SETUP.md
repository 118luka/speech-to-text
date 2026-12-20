# Private GitHub-Verteilung

Dieses Projekt ist für zwei private Nutzer vorbereitet. Die App prüft beim Start
den GitHub-Stand und zeigt bei einem verfügbaren Update einen Hinweis mit
**Jetzt aktualisieren** und **Später** an.

## Einmalig nach dem Anlegen des privaten Repositories

1. Dieses Verzeichnis als Git-Repository initialisieren und auf das neue private
   GitHub-Repository verbinden.
2. Den zweiten Nutzer als Collaborator einladen. Er akzeptiert die Einladung und
   klont das Repository einmal auf seinen PC.
3. Auf seinem PC müssen Git, Python und die Pakete aus
   `requirements-desktop.txt` installiert sein. Git speichert seine Anmeldung
   über den Windows Git Credential Manager; keine Zugangsdaten gehören in dieses
   Projekt.
4. `update_settings.example.json` in `update_settings.json` kopieren. Die Datei
   bleibt lokal und ist absichtlich in `.gitignore` enthalten.

Danach reicht ein Push nach `main`: Beim nächsten Öffnen prüft die App den
Remote-Stand. Unter **Einstellungen → App → Updates** stehen die laufende Version
und bei einem verfügbaren Update die Zielversion und die jüngsten Änderungen.
Über **Hilfe in Codex öffnen** startet bei einem Problem ein lokaler Codex-Chat
mit vorbereitetem Prompt. Der Prompt übernimmt den Update-Status, und du kannst
ihn vor dem Absenden prüfen. Wenn sich Codex nicht öffnen lässt, liegt der
Prompt in der Zwischenablage. Unter **Details anzeigen** stehen die technischen
Angaben weiterhin zur Ansicht.

**Jetzt aktualisieren** installiert den angezeigten Commit und startet die App
neu. Der Installer prüft, ob die neue Version startet. Falls nicht, versucht er,
zur vorherigen Version zurückzukehren und sie zu öffnen. Der letzte Ausgang
steht unter **Updates**. Lokale Daten wie Wörterbuch, Verlauf und Aufnahmen
liegen weiterhin im App-Ordner.

## Versionsnummern

Vor jeder Veröffentlichung auf `main` die Datei `VERSION` mit aktualisieren.
Für normale Updates geht es von `1.1` auf `1.2`, `1.3` und so weiter. Bei
einer größeren Veröffentlichung beginnt die nächste Hauptversion bei `2.0`.
Die technischen Details zeigen weiterhin den genauen Git-Commit.

## Sicherheit

`.gitignore` schliesst API-Schlüssel, Aufnahmen, Verlauf und Logdateien aus.
Vor dem ersten Commit bitte einmal `git status` prüfen.
