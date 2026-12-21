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

## macOS-Notarisierung

Für Releases außerhalb des Mac App Store braucht der Projekteigentümer eine
Apple-Developer-Mitgliedschaft und ein Zertifikat **Developer ID Application**.
Exportiere das Zertifikat zusammen mit seinem privaten Schlüssel als
passwortgeschützte `.p12`-Datei. Erstelle für die Einreichung ein
[anwendungsspezifisches Apple-Passwort](https://support.apple.com/de-de/102654).

Hinterlege im Repository unter **Settings → Secrets and variables → Actions**
diese Repository-Secrets.

| Secret | Wert |
|---|---|
| `MACOS_CERTIFICATE_BASE64` | Passwortgeschütztes `.p12` als Base64 |
| `MACOS_CERTIFICATE_PASSWORD` | Exportpasswort der `.p12` |
| `APPLE_ID` | Apple-Account des berechtigten Teammitglieds |
| `APPLE_TEAM_ID` | Apple Developer Team ID |
| `APPLE_APP_PASSWORD` | Anwendungsspezifisches Passwort für die Notarisierung |

Setze danach unter **Variables** die Repository-Variable
`MACOS_NOTARIZE` auf `true`. Builds auf `main` signieren dann mit Developer ID,
reichen die App bei Apple ein und hängen das genehmigte Notarisierungsticket an.
Ein Fehler stoppt den Release. Der nächste Release braucht eine neue Nummer in
`VERSION`, damit der bereits veröffentlichte Download erhalten bleibt.

## Sicherheit

`.gitignore` schliesst API-Schlüssel, Aufnahmen, Verlauf und Logdateien aus.
Vor dem ersten Commit bitte einmal `git status` prüfen.
