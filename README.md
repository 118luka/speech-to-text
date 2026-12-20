# Speech to Text (STT)

Lokale Windows-App für schnelle Sprache-zu-Text-Diktate.

## macOS

Eine separate native macOS-App liegt unter `macos/`. Sie benötigt macOS 13
oder neuer und die Apple Command Line Tools. Im Projektordner ausführen:

```sh
xcode-select --install # falls die Tools noch fehlen
bash macos/build.sh
open "build/Speech to Text.app"
```

Beim ersten Start Zugriff auf Mikrofon und Spracherkennung erlauben. Sprache
wählen, die Aufnahme starten und stoppen, dann den Text kopieren. Die App
verlangt Apples lokale Spracherkennung; wenn diese für die Sprache oder das
Gerät nicht verfügbar ist, wird keine Online-Erkennung als Ersatz verwendet.
Eventuell muss das Sprachmodell zuerst in macOS verfügbar gemacht werden.

Ein ZIP der gebauten App steht nach erfolgreichem GitHub-Actions-Lauf als
Artefakt **Speech-to-Text-macOS** bereit. Der Build ist ad hoc signiert,
aber nicht von Apple notarisiert. Die macOS-App ist eine eigenständige
Version: Sie übernimmt den Aufbau der Diktat-Startseite. Die Sprache wird
unter **Einstellungen** gewählt. Verlauf und Wörterbuch sind noch nicht
verfügbar; ihre Schaltflächen sind deaktiviert. Systemweite Tastenkombination,
automatisches Einfügen und Groq-Anbindung fehlen ebenfalls noch.

## Start

Die Windows-Verknüpfung `Speech to Text` auf dem Desktop doppelklicken. Sie startet die App ohne Terminalfenster.

## Verwendung

1. Den Cursor in ein Textfeld setzen – etwa in Word, E-Mail, Browser oder Chat.
2. `Strg + Leertaste` drücken und sprechen.
3. Nochmals `Strg + Leertaste` drücken.

STT transkribiert lokal, entfernt Füllwörter, wendet deine Wortregeln an, kopiert den Text in die Zwischenablage und fügt ihn automatisch an der Cursorposition ein.

`base` ist voreingestellt für Geschwindigkeit. In der App kann `small` gewählt werden, wenn die Genauigkeit wichtiger ist.

Unter **Einstellungen → Ton beim Diktieren** kannst du **Mikrofon beim Diktieren exklusiv nutzen** einschalten. Speech to Text reserviert dann während der Aufnahme das Windows-Standardmikrofon und gibt es beim Beenden oder Abbrechen wieder frei. Wähle in Discord oder Zoom dasselbe Mikrofon. Wenn Windows den Zugriff verweigert, prüfe in den Eigenschaften des Mikrofons unter **Erweitert**, ob der Exklusivmodus und der Vorrang für exklusive Anwendungen aktiviert sind.

