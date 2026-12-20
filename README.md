# Speech to Text (STT)

Desktop-App f?r Windows und macOS für schnelle Sprache-zu-Text-Diktate.

## macOS

Die macOS-Version verwendet dieselbe Qt/QML-Oberfläche und die gleiche
Transkriptionslogik wie die Windows-App (Groq oder lokales Whisper). Sie wird
mit Python 3.12 oder 3.13 auf einem Mac gebaut:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-macos.txt
PYTHON="$PWD/.venv/bin/python" bash macos/build.sh
open "dist/Speech to Text.app"
```

Für lokales Whisper lädt die App beim ersten Einsatz das gewählte Modell aus
dem Internet. macOS benötigt Mikrofonzugriff; globale Kürzel und automatisches
Einfügen benötigen Zugriff auf **Bedienungshilfen**. Öffne diesen über das
Widget oder **Einstellungen → Tastenkombinationen → Bedienungshilfen öffnen**
und erlaube Speech to Text. Das schwebende Widget bleibt beim Wechsel in andere
Apps sichtbar und wird während der Aufnahme rot. Unter **Einstellungen → Tastenkombinationen**
kannst du mehrere Kürzel hinzufügen: Klicke auf **Tastenkombination
hinzufügen** und drücke die gewünschte Kombination. Mit **Entfernen** löschst
du sie wieder. Für globale Kürzel muss Speech to Text in den macOS-
Bedienungshilfen erlaubt sein; manche systemweit reservierte Kombinationen
können von macOS oder anderen Apps abgefangen werden. Die persönlichen Daten
liegen unter `~/Library/Application Support/Speech to Text`.

GitHub Actions stellt nach erfolgreichem Build ein ZIP f?r Apple Silicon als Artefakt
bereit. Ohne Developer-ID-Signatur und Apple-Notarisierung kann macOS das
Öffnen blockieren. Für eine regulär verteilbare Version sind ein Developer-ID-
Zertifikat und die Notarisierung erforderlich.

Windows-spezifische Funktionen sind auf macOS noch nicht verfügbar: exklusiver
Mikrofonzugriff, Mediensteuerung und Lautstärkeabsenkung, Autostart,
Korrekturerkennung und der Git-basierte App-Updater. Die zugehörigen Schalter
sind deaktiviert. Verlauf, Wörterbuch und die manuelle Aufnahme sind verfügbar.

## Start

Die Windows-Verknüpfung `Speech to Text` auf dem Desktop doppelklicken. Sie startet die App ohne Terminalfenster.

## Verwendung

1. Den Cursor in ein Textfeld setzen – etwa in Word, E-Mail, Browser oder Chat.
2. `Strg + Leertaste` drücken und sprechen.
3. Nochmals `Strg + Leertaste` drücken.

STT transkribiert mit Groq oder lokal mit Whisper, entfernt Füllwörter, wendet deine Wortregeln an, kopiert den Text in die Zwischenablage und fügt ihn automatisch an der Cursorposition ein.

Für Groq ist **Large-v3** voreingestellt. Unter **Einstellungen → Diktat** kannst du das schnellere **Large-v3 Turbo** wählen, das bei kostenpflichtiger Nutzung günstiger ist. Im lokalen Modus stehen `base`, `small`, `medium` und `large-v3` zur Wahl. Größere lokale Modelle brauchen mehr Arbeitsspeicher und Zeit und werden bei der ersten Verwendung heruntergeladen.

Unter **Einstellungen → Ton beim Diktieren** kannst du **Mikrofon beim Diktieren exklusiv nutzen** einschalten. Speech to Text reserviert dann während der Aufnahme das Windows-Standardmikrofon und gibt es beim Beenden oder Abbrechen wieder frei. Wähle in Discord oder Zoom dasselbe Mikrofon. Wenn Windows den Zugriff verweigert, prüfe in den Eigenschaften des Mikrofons unter **Erweitert**, ob der Exklusivmodus und der Vorrang für exklusive Anwendungen aktiviert sind.

