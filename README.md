# Speech to Text (STT)

Lokale Windows-App für schnelle Sprache-zu-Text-Diktate.

## Start

Die Windows-Verknüpfung `Speech to Text` auf dem Desktop doppelklicken. Sie startet die App ohne Terminalfenster.

## Verwendung

1. Den Cursor in ein Textfeld setzen – etwa in Word, E-Mail, Browser oder Chat.
2. `Strg + Leertaste` drücken und sprechen.
3. Nochmals `Strg + Leertaste` drücken.

STT transkribiert mit Groq oder lokal mit Whisper, entfernt Füllwörter, wendet deine Wortregeln an, kopiert den Text in die Zwischenablage und fügt ihn automatisch an der Cursorposition ein.

Für Groq ist **Large-v3** voreingestellt. Unter **Einstellungen → Diktat** kannst du das schnellere **Large-v3 Turbo** wählen, das bei kostenpflichtiger Nutzung günstiger ist. Im lokalen Modus stehen `base`, `small`, `medium` und `large-v3` zur Wahl. Größere lokale Modelle brauchen mehr Arbeitsspeicher und Zeit und werden bei der ersten Verwendung heruntergeladen.

Unter **Einstellungen → Ton beim Diktieren** kannst du **Mikrofon beim Diktieren exklusiv nutzen** einschalten. Speech to Text reserviert dann während der Aufnahme das Windows-Standardmikrofon und gibt es beim Beenden oder Abbrechen wieder frei. Wähle in Discord oder Zoom dasselbe Mikrofon. Wenn Windows den Zugriff verweigert, prüfe in den Eigenschaften des Mikrofons unter **Erweitert**, ob der Exklusivmodus und der Vorrang für exklusive Anwendungen aktiviert sind.
