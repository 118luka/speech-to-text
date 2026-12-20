import AppKit
import AVFoundation
import Speech

final class AppDelegate: NSObject, NSApplicationDelegate {
    private var window: NSWindow!
    private let output = NSTextView()
    private let status = NSTextField(labelWithString: "Bereit")
    private let button = NSButton(title: "Aufnahme starten", target: nil, action: nil)
    private let language = NSPopUpButton()
    private let engine = AVAudioEngine()
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var recording = false
    private var starting = false
    private var generation = 0

    func applicationDidFinishLaunching(_ notification: Notification) {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 560, height: 760), styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView], backing: .buffered, defer: false)
        window.title = "Speech to Text"
        window.titlebarAppearsTransparent = true
        window.isMovableByWindowBackground = true
        window.minSize = NSSize(width: 420, height: 680)
        window.appearance = NSAppearance(named: .darkAqua)
        window.backgroundColor = NSColor(white: 0.055, alpha: 1)
        window.center()
        let root = window.contentView!
        let panel = NSView()
        panel.wantsLayer = true
        panel.layer?.backgroundColor = NSColor(white: 0.082, alpha: 1).cgColor
        panel.layer?.borderColor = NSColor(white: 0.22, alpha: 1).cgColor
        panel.layer?.borderWidth = 1
        panel.layer?.cornerRadius = 20
        panel.translatesAutoresizingMaskIntoConstraints = false
        root.addSubview(panel)
        let title = NSTextField(labelWithString: "Diktat")
        title.font = .systemFont(ofSize: 38, weight: .semibold)
        title.alignment = .center
        title.translatesAutoresizingMaskIntoConstraints = false
        panel.addSubview(title)
        status.stringValue = "Klicke zum Aufnehmen."
        status.textColor = NSColor(white: 0.65, alpha: 1)
        status.alignment = .center
        status.lineBreakMode = .byWordWrapping
        status.maximumNumberOfLines = 0
        status.translatesAutoresizingMaskIntoConstraints = false
        panel.addSubview(status)
        button.title = ""
        button.image = NSImage(systemSymbolName: "waveform", accessibilityDescription: "Aufnahme starten")
        button.imageScaling = .scaleProportionallyUpOrDown
        button.bezelStyle = .regularSquare
        button.target = self
        button.action = #selector(toggleRecording)
        button.translatesAutoresizingMaskIntoConstraints = false
        panel.addSubview(button)
        let caption = NSTextField(labelWithString: "Aufnahme starten")
        caption.alignment = .center
        caption.font = .systemFont(ofSize: 13, weight: .semibold)
        caption.identifier = NSUserInterfaceItemIdentifier("captureCaption")
        caption.translatesAutoresizingMaskIntoConstraints = false
        panel.addSubview(caption)
        let nav = NSStackView()
        nav.orientation = .horizontal
        nav.distribution = .fillEqually
        nav.spacing = 8
        nav.translatesAutoresizingMaskIntoConstraints = false
        root.addSubview(nav)
        let history = NSButton(title: "Verlauf", target: nil, action: nil)
        let dictionary = NSButton(title: "Wörterbuch", target: nil, action: nil)
        history.isEnabled = false
        dictionary.isEnabled = false
        history.toolTip = "Auf dem Mac noch nicht verfügbar"
        dictionary.toolTip = "Auf dem Mac noch nicht verfügbar"
        let settings = NSButton(title: "Einstellungen", target: self, action: #selector(showSettings))
        [history, dictionary, settings].forEach { nav.addArrangedSubview($0) }
        let transcript = NSView()
        transcript.wantsLayer = true
        transcript.layer?.backgroundColor = NSColor(white: 0.082, alpha: 1).cgColor
        transcript.layer?.borderColor = NSColor(white: 0.22, alpha: 1).cgColor
        transcript.layer?.borderWidth = 1
        transcript.layer?.cornerRadius = 16
        transcript.translatesAutoresizingMaskIntoConstraints = false
        root.addSubview(transcript)
        let transcriptTitle = NSTextField(labelWithString: "Letzte Transkription")
        transcriptTitle.font = .systemFont(ofSize: 13, weight: .semibold)
        transcriptTitle.translatesAutoresizingMaskIntoConstraints = false
        transcript.addSubview(transcriptTitle)
        let copy = NSButton(title: "Kopieren", target: self, action: #selector(copyText))
        copy.translatesAutoresizingMaskIntoConstraints = false
        transcript.addSubview(copy)
        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true
        scroll.drawsBackground = false
        scroll.translatesAutoresizingMaskIntoConstraints = false
        output.drawsBackground = false
        output.textColor = NSColor(white: 0.8, alpha: 1)
        output.font = .systemFont(ofSize: 13)
        output.isVerticallyResizable = true
        output.textContainer?.widthTracksTextView = true
        scroll.documentView = output
        transcript.addSubview(scroll)
        language.addItems(withTitles: ["Deutsch", "English"])
        NSLayoutConstraint.activate([
            panel.topAnchor.constraint(equalTo: root.topAnchor, constant: 64),
            panel.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 24),
            panel.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -24),
            panel.bottomAnchor.constraint(equalTo: nav.topAnchor, constant: -14),
            title.centerXAnchor.constraint(equalTo: panel.centerXAnchor),
            title.bottomAnchor.constraint(equalTo: status.topAnchor, constant: -12),
            status.centerXAnchor.constraint(equalTo: panel.centerXAnchor),
            status.widthAnchor.constraint(lessThanOrEqualTo: panel.widthAnchor, constant: -44),
            status.bottomAnchor.constraint(equalTo: button.topAnchor, constant: -12),
            button.centerXAnchor.constraint(equalTo: panel.centerXAnchor),
            button.centerYAnchor.constraint(equalTo: panel.centerYAnchor, constant: 22),
            button.widthAnchor.constraint(equalToConstant: 92),
            button.heightAnchor.constraint(equalToConstant: 92),
            caption.topAnchor.constraint(equalTo: button.bottomAnchor, constant: 12),
            caption.centerXAnchor.constraint(equalTo: panel.centerXAnchor),
            nav.leadingAnchor.constraint(equalTo: panel.leadingAnchor),
            nav.trailingAnchor.constraint(equalTo: panel.trailingAnchor),
            nav.bottomAnchor.constraint(equalTo: transcript.topAnchor, constant: -16),
            nav.heightAnchor.constraint(equalToConstant: 40),
            transcript.leadingAnchor.constraint(equalTo: panel.leadingAnchor),
            transcript.trailingAnchor.constraint(equalTo: panel.trailingAnchor),
            transcript.bottomAnchor.constraint(equalTo: root.bottomAnchor, constant: -28),
            transcript.heightAnchor.constraint(equalToConstant: 126),
            transcriptTitle.leadingAnchor.constraint(equalTo: transcript.leadingAnchor, constant: 16),
            transcriptTitle.topAnchor.constraint(equalTo: transcript.topAnchor, constant: 16),
            copy.trailingAnchor.constraint(equalTo: transcript.trailingAnchor, constant: -12),
            copy.centerYAnchor.constraint(equalTo: transcriptTitle.centerYAnchor),
            scroll.leadingAnchor.constraint(equalTo: transcript.leadingAnchor, constant: 16),
            scroll.trailingAnchor.constraint(equalTo: transcript.trailingAnchor, constant: -16),
            scroll.topAnchor.constraint(equalTo: transcriptTitle.bottomAnchor, constant: 12),
            scroll.bottomAnchor.constraint(equalTo: transcript.bottomAnchor, constant: -12)
        ])
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc private func toggleRecording() {
        if recording { stopRecording(); return }
        guard !starting else { return }
        starting = true
        button.isEnabled = false
        status.stringValue = "Berechtigungen werden geprüft …"
        let current = generation
        SFSpeechRecognizer.requestAuthorization { [weak self] speech in
            guard let self else { return }
            guard speech == .authorized else {
                DispatchQueue.main.async { self.permissionFailed("Spracherkennung nicht erlaubt. Prüfe Systemeinstellungen → Datenschutz & Sicherheit → Spracherkennung.", generation: current) }
                return
            }
            AVCaptureDevice.requestAccess(for: .audio) { granted in
                DispatchQueue.main.async {
                    guard current == self.generation else { return }
                    if granted { self.startRecording() }
                    else { self.permissionFailed("Mikrofon nicht erlaubt. Prüfe Systemeinstellungen → Datenschutz & Sicherheit → Mikrofon.", generation: current) }
                }
            }
        }
    }

    private func permissionFailed(_ message: String, generation current: Int) {
        guard current == generation else { return }
        starting = false
        button.isEnabled = true
        status.stringValue = message
    }

    private func startRecording() {
        starting = false
        button.isEnabled = true
        let locale = Locale(identifier: language.indexOfSelectedItem == 0 ? "de-DE" : "en-US")
        guard let recognizer = SFSpeechRecognizer(locale: locale), recognizer.isAvailable else {
            status.stringValue = "Spracherkennung für diese Sprache ist zurzeit nicht verfügbar."
            return
        }
        guard recognizer.supportsOnDeviceRecognition else {
            status.stringValue = "Lokale Spracherkennung ist für diese Sprache auf diesem Mac nicht verfügbar."
            return
        }
        generation += 1
        task?.cancel()
        let newRequest = SFSpeechAudioBufferRecognitionRequest()
        newRequest.requiresOnDeviceRecognition = true
        newRequest.shouldReportPartialResults = true
        request = newRequest
        let current = generation
        task = recognizer.recognitionTask(with: newRequest) { [weak self] result, error in
            DispatchQueue.main.async {
                guard let self, current == self.generation else { return }
                if let result { self.output.string = result.bestTranscription.formattedString }
                if let error {
                    self.stopRecording()
                    self.status.stringValue = "Erkennung beendet: \(error.localizedDescription)"
                } else if result?.isFinal == true {
                    self.stopRecording()
                }
            }
        }
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0 && format.channelCount > 0 else {
            task?.cancel(); task = nil; request = nil
            status.stringValue = "Kein nutzbares Mikrofon gefunden."
            return
        }
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in newRequest.append(buffer) }
        do {
            engine.prepare()
            try engine.start()
            output.string = ""
            recording = true
            language.isEnabled = false
            button.image = NSImage(systemSymbolName: "stop.fill", accessibilityDescription: "Aufnahme stoppen")
        setCaptureCaption("Aufnahme stoppen")
            status.stringValue = "Aufnahme läuft · Verarbeitung auf diesem Mac"
        } catch {
            input.removeTap(onBus: 0)
            task?.cancel(); task = nil; request = nil
            status.stringValue = "Mikrofon konnte nicht gestartet werden: \(error.localizedDescription)"
        }
    }

    private func stopRecording() {
        guard recording else { return }
        recording = false
        engine.stop()
        engine.inputNode.removeTap(onBus: 0)
        request?.endAudio()
        request = nil
        language.isEnabled = true
        button.image = NSImage(systemSymbolName: "waveform", accessibilityDescription: "Aufnahme starten")
        setCaptureCaption("Aufnahme starten")
        status.stringValue = "Aufnahme beendet. Text kann bearbeitet und kopiert werden."
    }

    private func setCaptureCaption(_ text: String) {
        guard let panel = button.superview else { return }
        (panel.subviews.first { $0.identifier?.rawValue == "captureCaption" } as? NSTextField)?.stringValue = text
    }

    @objc private func showSettings() {
        let alert = NSAlert()
        alert.messageText = "Einstellungen"
        alert.informativeText = "Sprache für die lokale Spracherkennung"
        alert.accessoryView = language
        language.frame = NSRect(x: 0, y: 0, width: 240, height: 26)
        alert.addButton(withTitle: "Fertig")
        alert.runModal()
    }

    @objc private func copyText() {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(output.string, forType: .string)
        status.stringValue = "Text in die Zwischenablage kopiert."
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationWillTerminate(_ notification: Notification) {
        generation += 1
        stopRecording()
        task?.cancel()
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
