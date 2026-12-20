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
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 620, height: 440), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "Speech to Text"
        window.center()
        let content = NSStackView()
        content.orientation = .vertical
        content.alignment = .leading
        content.spacing = 12
        content.edgeInsets = NSEdgeInsets(top: 20, left: 20, bottom: 20, right: 20)
        content.translatesAutoresizingMaskIntoConstraints = false
        window.contentView!.addSubview(content)
        NSLayoutConstraint.activate([
            content.leadingAnchor.constraint(equalTo: window.contentView!.leadingAnchor),
            content.trailingAnchor.constraint(equalTo: window.contentView!.trailingAnchor),
            content.topAnchor.constraint(equalTo: window.contentView!.topAnchor),
            content.bottomAnchor.constraint(equalTo: window.contentView!.bottomAnchor)
        ])
        let heading = NSTextField(labelWithString: "Speech to Text")
        heading.font = .boldSystemFont(ofSize: 22)
        content.addArrangedSubview(heading)
        let row = NSStackView()
        row.orientation = .horizontal
        row.spacing = 10
        language.addItems(withTitles: ["Deutsch", "English"])
        button.target = self
        button.action = #selector(toggleRecording)
        let copy = NSButton(title: "Text kopieren", target: self, action: #selector(copyText))
        row.addArrangedSubview(language)
        row.addArrangedSubview(button)
        row.addArrangedSubview(copy)
        content.addArrangedSubview(row)
        status.lineBreakMode = .byWordWrapping
        status.maximumNumberOfLines = 0
        content.addArrangedSubview(status)
        status.widthAnchor.constraint(equalTo: content.widthAnchor, constant: -40).isActive = true
        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true
        scroll.borderType = .bezelBorder
        output.isEditable = true
        output.font = .systemFont(ofSize: 15)
        output.isVerticallyResizable = true
        output.textContainer?.widthTracksTextView = true
        scroll.documentView = output
        content.addArrangedSubview(scroll)
        scroll.widthAnchor.constraint(equalTo: content.widthAnchor, constant: -40).isActive = true
        scroll.heightAnchor.constraint(greaterThanOrEqualToConstant: 180).isActive = true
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
            button.title = "Aufnahme stoppen"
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
        button.title = "Aufnahme starten"
        status.stringValue = "Aufnahme beendet. Text kann bearbeitet und kopiert werden."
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
