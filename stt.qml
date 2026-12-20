import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: window
    width: 560; height: 760
    minimumWidth: 420; minimumHeight: 680
    visible: false
    title: "Speech to Text"
    color: "transparent"
    flags: Qt.FramelessWindowHint | Qt.Window
    property string page: "home"
    property bool recording: false
    property bool wideLayout: window.visibility === Window.Maximized
    ListModel { id: historyRows; objectName: "historyRows" }
    property int hiddenHistoryCount: 0
    property string historyQuery: ""
    property string mode: "ready"
    property string statusMessage: ""
    property string latestTranscript: ""
    property var waveHeights: [4, 4, 4, 4, 4, 4]
    readonly property color foreground: "#f5f5f5"
    readonly property color muted: "#a6a6a6"
    readonly property color surface: "#151515"
    readonly property color stroke: "#383838"

    function appendHistory(entries) {
        for (const entry of entries) {
            historyRows.append({
                entryText: entry.text || "",
                entryStatus: entry.status || "",
                recordedAt: entry.at || 0,
                historyIndex: entry.historyIndex,
                audioAvailable: entry.audioAvailable
            })
        }
        hiddenHistoryCount = backend.hidden_history_count()
    }

    function refreshHistory() {
        historyRows.clear()
        appendHistory(backend.history())
    }
    onPageChanged: {
        if (page !== "settings" && shortcutCaptureActive)
            backend.cancel_shortcut_capture()
        if (page === "history") {
            refreshHistory()
        } else {
            historyRows.clear()
            historyQuery = ""
            backend.reset_history()
            hiddenHistoryCount = 0
        }
    }

    Timer {
        interval: 50
        repeat: true
        running: window.recording && window.page === "home" && window.visibility !== Window.Minimized
        onTriggered: window.waveHeights = backend.waveform_levels()
    }
    property var ruleRows: backend.rules()
    property var correctionSuggestion: backend.correction_suggestion()
    property int retryingHistoryIndex: backend.retrying_history_index()
    property var updateStatus: backend.update_status()
    property var shortcutRows: isMacOS ? backend.macos_shortcuts() : []
    property bool shortcutCaptureActive: false
    property string shortcutCaptureMessage: ""
    property string promptedUpdateRevision: ""
    readonly property string pendingUpdateRevision: updateStatus.state === "available"
        && !recording && mode !== "working" && retryingHistoryIndex < 0 ? (updateStatus.target_revision || "") : ""
    property int setupStep: 0
    property string onboardingMessage: ""
    Shortcut { sequence: "Esc"; onActivated: backend.cancel() }

    function showUpdatePrompt() {
        const revision = pendingUpdateRevision
        if (!revision || promptedUpdateRevision === revision)
            return
        promptedUpdateRevision = revision
        backend.show_main()
        updatePrompt.open()
    }

    onPendingUpdateRevisionChanged: {
        if (pendingUpdateRevision)
            Qt.callLater(window.showUpdatePrompt)
    }

    component MonoButton: Button {
        id: action
        property bool primary: false
        property int rounding: 11
        property color labelColor: primary || checked ? "#111111" : window.foreground
        font.family: "Segoe UI"
        font.pixelSize: 12
        font.weight: Font.DemiBold
        horizontalPadding: 14
        background: Rectangle {
            radius: action.rounding
            color: action.primary || action.checked
                ? (action.down ? "#c9c9c9" : action.hovered ? "#dedede" : window.foreground)
                : (action.down ? "#363636" : action.hovered ? "#303030" : "#1c1c1c")
            border.width: action.visualFocus ? 2 : 1
            border.color: action.visualFocus ? "#929292" : window.stroke
        }
        contentItem: Text {
            text: action.text
            color: action.labelColor
            font: action.font
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
    }

    component IconButton: MonoButton {
        id: iconButton
        property url iconSource
        property int iconSize: 18
        implicitWidth: 34
        implicitHeight: 34
        horizontalPadding: 0
        Accessible.name: text
        ToolTip.visible: hovered && text.length > 0
        ToolTip.text: text
        ToolTip.delay: 450
        contentItem: Item {
            Image {
                anchors.centerIn: parent
                width: iconButton.iconSize; height: width
                source: iconButton.iconSource
            }
        }
    }

    component NavigationButton: MonoButton {
        id: navigation
        property url iconSource
        implicitHeight: 46
        contentItem: Item {
            Row {
                spacing: 8
                anchors.centerIn: parent
                Image { source: navigation.iconSource; width: 16; height: 16; anchors.verticalCenter: parent.verticalCenter }
                Text { text: navigation.text; color: window.foreground; font: navigation.font; anchors.verticalCenter: parent.verticalCenter }
            }
        }
    }

    component SettingsCard: Rectangle {
        id: card
        property string title
        default property alias entries: entriesColumn.data
        width: parent.width
        implicitHeight: entriesColumn.implicitHeight + 28
        radius: 16
        color: window.surface
        border.color: "#2b2b2b"

        Column {
            id: entriesColumn
            x: 14; y: 14; width: card.width - 28
            spacing: 9
            Text {
                text: card.title
                color: window.muted
                font.pixelSize: 11
                font.weight: Font.DemiBold
                font.letterSpacing: 0.6
            }
        }
    }

    component SettingLabel: Item {
        id: label
        property string title
        property string help
        implicitHeight: Math.max(titleText.height, info.height)

        Text {
            id: titleText
            anchors.verticalCenter: parent.verticalCenter
            width: Math.min(implicitWidth, Math.max(0, parent.width - info.width - 6))
            text: label.title
            color: window.foreground
            font.pixelSize: 13
            font.weight: Font.DemiBold
            wrapMode: Text.Wrap
        }

        Button {
            id: info
            objectName: "settingInfo"
            anchors.left: titleText.right; anchors.leftMargin: 6
            anchors.verticalCenter: parent.verticalCenter
            width: 20; height: 20
            text: "i"
            checkable: true
            hoverEnabled: true
            Accessible.name: "Info zu " + label.title
            Accessible.description: label.help
            Keys.onShortcutOverride: function(event) {
                if (event.key === Qt.Key_Escape && info.checked)
                    event.accepted = true
            }
            Keys.onEscapePressed: info.checked = false
            background: Rectangle {
                anchors.centerIn: parent
                width: 16; height: 16; radius: 8
                color: info.hovered || info.checked ? "#363636" : "transparent"
                border.color: info.visualFocus ? window.foreground : "#656565"
            }
            contentItem: Text {
                text: info.text
                color: info.hovered || info.checked ? window.foreground : window.muted
                font.pixelSize: 10
                font.weight: Font.DemiBold
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
            }
            ToolTip {
                objectName: "settingInfoTip"
                text: label.help
                visible: info.visible && (info.hovered || info.checked)
                delay: info.checked ? 0 : 350
                timeout: -1
                closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
                margins: 10
                padding: 10
                width: Math.min(260, window.width - 20)
                x: -width / 2 + info.width / 2
                y: info.height + 5
                onClosed: info.checked = false
                background: Rectangle { radius: 10; color: "#292929"; border.color: "#515151" }
                contentItem: Text {
                    text: label.help
                    color: window.foreground
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                }
            }
        }
    }

    component SettingRow: RowLayout {
        id: setting
        property alias title: rowLabel.title
        property alias help: rowLabel.help
        width: parent.width
        spacing: 10
        SettingLabel { id: rowLabel; Layout.fillWidth: true }
    }

    component SettingSwitch: Switch {
        id: toggle
        implicitWidth: 42; implicitHeight: 34
        padding: 0
        hoverEnabled: true
        contentItem: Item {}
        indicator: Rectangle {
            width: 42; height: 24; radius: 12
            y: (toggle.height - height) / 2
            color: toggle.checked ? "#dcdcdc" : toggle.hovered ? "#3a3a3a" : "#292929"
            border.color: toggle.visualFocus ? "#f5f5f5" : toggle.checked ? "#dcdcdc" : "#515151"
            Rectangle {
                x: toggle.checked ? 21 : 4
                anchors.verticalCenter: parent.verticalCenter
                width: 16; height: 16; radius: 8
                color: toggle.checked ? "#181818" : "#a8a8a8"
                Behavior on x { NumberAnimation { duration: 110; easing.type: Easing.OutCubic } }
            }
        }
    }

    component SettingsSelect: ComboBox {
        id: select
        implicitWidth: 134; implicitHeight: 34
        leftPadding: 10; rightPadding: 26
        hoverEnabled: true
        font.family: "Segoe UI"
        font.pixelSize: 12
        indicator: Image {
            width: 14; height: 14
            x: select.width - width - 9; y: (select.height - height) / 2
            rotation: select.popup.visible ? 90 : -90
            source: "icons/chevron-left.svg"
        }
        background: Rectangle {
            radius: 9
            color: select.hovered || select.popup.visible ? "#282828" : "#1d1d1d"
            border.color: select.visualFocus || select.popup.visible ? "#818181" : "#404040"
        }
        contentItem: Text {
            text: select.displayText
            font: select.font
            color: window.foreground
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
        delegate: ItemDelegate {
            id: option
            required property int index
            required property string modelData
            width: ListView.view.width
            implicitHeight: 34
            highlighted: select.highlightedIndex === index
            contentItem: RowLayout {
                spacing: 6
                Text {
                    Layout.fillWidth: true
                    text: option.modelData
                    font: select.font
                    color: window.foreground
                    elide: Text.ElideRight
                }
                Image {
                    visible: select.currentIndex === option.index
                    source: "icons/check.svg"
                    Layout.preferredWidth: 14; Layout.preferredHeight: 14
                }
            }
            background: Rectangle {
                radius: 6
                color: option.highlighted || option.hovered ? "#353535" : "transparent"
            }
        }
        popup: Popup {
            objectName: "settingsSelectPopup"
            y: select.height + 4
            width: select.width
            padding: 4
            margins: 10
            implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding
            contentItem: ListView {
                objectName: "settingsSelectOptions"
                clip: true
                implicitHeight: contentHeight
                model: select.popup.visible ? select.delegateModel : null
                currentIndex: select.highlightedIndex
            }
            background: Rectangle { radius: 10; color: "#242424"; border.color: "#505050" }
        }
    }

    Connections {
        target: backend
        function onRecordingChanged(active) { window.recording = active }
        function onModeChanged(value) { window.mode = value }
        function onTranscriptChanged(text) { window.latestTranscript = text }
        function onStateChanged(value) { window.statusMessage = value; window.onboardingMessage = value }
        function onHistoryChanged() {
            if (window.page === "history")
                window.refreshHistory()
        }
        function onRulesChanged() { window.ruleRows = backend.rules() }
        function onCorrectionSuggestionChanged() {
            window.correctionSuggestion = backend.correction_suggestion()
            // Der Fokus bleibt beim bearbeiteten Fremdprogramm. Beim nächsten
            // Öffnen der App steht aber sofort das Wörterbuch bereit.
            if (window.correctionSuggestion.spoken !== undefined)
                window.page = "dictionary"
        }
        function onRetryStateChanged() { window.retryingHistoryIndex = backend.retrying_history_index() }
        function onUpdateStatusChanged() { window.updateStatus = backend.update_status() }
        function onShortcutsChanged() { window.shortcutRows = backend.macos_shortcuts() }
        function onShortcutCaptureChanged(active, message) {
            window.shortcutCaptureActive = active
            window.shortcutCaptureMessage = message
        }
    }
    Component.onCompleted: {
        if (backend.onboarding_needed())
            window.page = "onboarding"
        Qt.callLater(window.showUpdatePrompt)
    }

    Popup {
        id: updatePrompt
        objectName: "updatePrompt"
        anchors.centerIn: Overlay.overlay
        width: Math.min(380, window.width - 48)
        modal: true
        focus: true
        closePolicy: window.updateStatus.state === "installing" ? Popup.NoAutoClose : Popup.CloseOnEscape
        padding: 20
        background: Rectangle {
            radius: 16
            color: window.surface
            border.color: window.stroke
        }
        contentItem: ColumnLayout {
            spacing: 12
            Text {
                Layout.fillWidth: true
                text: window.updateStatus.target_version
                      ? "Version " + window.updateStatus.target_version + " verfügbar"
                      : "Update verfügbar"
                color: window.foreground
                font.pixelSize: 17
                font.bold: true
            }
            Text {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: window.updateStatus.state === "installing"
                      ? window.updateStatus.message
                      : "Bitte aktualisieren Sie die App. Nach dem Update startet Speech to Text neu."
                color: window.foreground
            }
            Text {
                Layout.fillWidth: true
                visible: text.length > 0
                wrapMode: Text.WordWrap
                text: window.updateStatus.install_notice || ""
                color: "#ffb5b5"
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                spacing: 8
                MonoButton {
                    text: "Später"
                    enabled: window.updateStatus.state !== "installing"
                    onClicked: updatePrompt.close()
                }
                MonoButton {
                    objectName: "updatePromptInstall"
                    text: "Jetzt aktualisieren"
                    primary: true
                    enabled: window.pendingUpdateRevision.length > 0
                    onClicked: backend.install_update()
                }
            }
        }
    }

    Rectangle {
        id: appCard
        anchors.fill: parent
        radius: window.wideLayout ? 0 : 20
        color: "#0e0e0e"
        border.color: window.stroke
        border.width: window.wideLayout ? 0 : 1

        Item {
            id: titleBar
            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            height: 64
            z: 10
            MouseArea {
                anchors.fill: parent
                onPressed: window.startSystemMove()
                onDoubleClicked: window.wideLayout ? window.showNormal() : window.showMaximized()
            }
            Row {
                anchors.left: parent.left; anchors.leftMargin: 24; anchors.verticalCenter: parent.verticalCenter
                spacing: 9
                Image { source: "icons/audio-lines.svg"; width: 19; height: 19; anchors.verticalCenter: parent.verticalCenter }
                Text {
                    text: "Speech to Text"; color: window.foreground
                    font.family: "Segoe UI"; font.pixelSize: 13; font.weight: Font.DemiBold
                }
            }
            Row {
                anchors.right: parent.right; anchors.rightMargin: 18; anchors.verticalCenter: parent.verticalCenter
                spacing: 6
                IconButton { iconSource: "icons/minus.svg"; text: "Minimieren"; onClicked: backend.hide_main() }
                IconButton {
                    iconSource: window.wideLayout ? "icons/square.svg" : "icons/expand.svg"
                    text: window.wideLayout ? "Wiederherstellen" : "Maximieren"
                    onClicked: window.wideLayout ? window.showNormal() : window.showMaximized()
                }
                IconButton { iconSource: "icons/x.svg"; text: "Schließen"; onClicked: backend.quit() }
            }
        }

        Item {
            id: home
            objectName: "homePage"
            width: Math.min(parent.width - 48, 620)
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: titleBar.bottom; anchors.bottom: parent.bottom; anchors.bottomMargin: 28
            visible: window.page === "home"

            Rectangle {
                id: capturePanel
                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                anchors.bottom: navigationRow.top; anchors.bottomMargin: 14
                color: window.surface; border.color: window.stroke; radius: 20

                Column {
                    anchors.verticalCenter: parent.verticalCenter
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: parent.width - 44
                    spacing: 12
                    Text {
                        width: parent.width; text: "Diktat"
                        horizontalAlignment: Text.AlignHCenter; color: window.foreground
                        font.family: "Segoe UI"; font.pixelSize: 38; font.weight: Font.DemiBold
                    }
                    Text {
                        width: parent.width; height: 40
                        text: window.statusMessage || (isMacOS && window.shortcutRows.length > 0
                              ? "Klicke zum Aufnehmen oder nutze " + window.shortcutRows[0].label + "."
                              : isMacOS ? "Klicke zum Aufnehmen." : "Klicke zum Aufnehmen oder nutze Strg + Leertaste.")
                        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignTop
                        color: window.muted; wrapMode: Text.WordWrap
                        font.family: "Segoe UI"; font.pixelSize: 13
                    }
                    MonoButton {
                        id: captureButton
                        objectName: "captureButton"
                        anchors.horizontalCenter: parent.horizontalCenter
                        width: 92; height: 92; rounding: 22
                        enabled: window.mode !== "working"
                        text: window.recording ? "Aufnahme stoppen" : "Aufnahme starten"
                        Accessible.name: text
                        onClicked: backend.toggle()
                        contentItem: Item {
                            Image {
                                anchors.centerIn: parent; width: 38; height: 38
                                visible: window.mode !== "working" && (!window.recording || window.mode === "microphone_warning")
                                source: window.mode === "microphone_warning" || window.mode === "error"
                                      ? "icons/triangle-alert.svg" : "icons/audio-lines.svg"
                            }
                            Image {
                                anchors.centerIn: parent; width: 38; height: 38
                                visible: window.mode === "working"
                                source: "icons/loader-circle.svg"
                                RotationAnimation on rotation {
                                    from: 0; to: 360; duration: 1000
                                    loops: Animation.Infinite
                                    running: window.mode === "working" && home.visible && window.visibility !== Window.Minimized
                                }
                            }
                            Row {
                                objectName: "recordingWaveform"
                                anchors.centerIn: parent; spacing: 4; height: 34
                                visible: window.recording && window.mode !== "microphone_warning"
                                Repeater {
                                    model: 6
                                    Rectangle {
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: 3; height: window.waveHeights[index]; radius: 1.5
                                        color: window.foreground
                                        Behavior on height { NumberAnimation { duration: 65 } }
                                    }
                                }
                            }
                        }
                    }
                    Text {
                        width: parent.width; topPadding: 4
                        text: window.mode === "working" ? "Transkription läuft" : captureButton.text
                        color: window.foreground; horizontalAlignment: Text.AlignHCenter
                        font.family: "Segoe UI"; font.pixelSize: 13; font.weight: Font.DemiBold
                    }
                }
            }

            RowLayout {
                id: navigationRow
                anchors.left: parent.left; anchors.right: parent.right
                anchors.bottom: transcriptCard.top; anchors.bottomMargin: 16
                spacing: 8
                NavigationButton { objectName: "historyButton"; Layout.fillWidth: true; Layout.preferredWidth: 1; iconSource: "icons/clock-3.svg"; text: "Verlauf"; onClicked: window.page = "history" }
                NavigationButton { Layout.fillWidth: true; Layout.preferredWidth: 1; iconSource: "icons/book-open.svg"; text: "Wörterbuch"; onClicked: window.page = "dictionary" }
                NavigationButton { Layout.fillWidth: true; Layout.preferredWidth: 1; iconSource: "icons/settings.svg"; text: "Einstellungen"; onClicked: window.page = "settings" }
            }

            Rectangle {
                id: transcriptCard
                anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                height: 126; radius: 16
                color: window.surface; border.color: window.stroke
                Row {
                    anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 16
                    spacing: 8
                    Image { source: "icons/file-text.svg"; width: 16; height: 16 }
                    Text { text: "Letzte Transkription"; color: window.foreground; font.pixelSize: 13; font.weight: Font.DemiBold }
                }
                IconButton {
                    id: copyLatest
                    anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 12
                    visible: window.latestTranscript.length > 0
                    iconSource: copied ? "icons/check.svg" : "icons/copy.svg"
                    text: copied ? "Kopiert" : "Transkription kopieren"
                    property bool copied: false
                    onClicked: if (backend.copy_text(window.latestTranscript)) {
                        copied = true
                        copyFeedback.restart()
                    }
                    Timer { id: copyFeedback; interval: 1100; onTriggered: copyLatest.copied = false }
                }
                Text {
                    anchors.fill: parent; anchors.margins: 16; anchors.topMargin: 54
                    text: window.latestTranscript || "Hier erscheint dein nächstes Diktat."
                    color: window.muted; font.family: "Segoe UI"; font.pixelSize: 13
                    lineHeight: 1.25; wrapMode: Text.Wrap; maximumLineCount: 3; elide: Text.ElideRight
                }
            }
        }

        Loader {
            anchors.fill: parent
            active: window.page === "onboarding"
            sourceComponent: Item {
                id: onboarding
                Rectangle { anchors.fill: parent; radius: window.wideLayout ? 0 : 20; color: "#0e0e0e" }
                Column {
                    id: setupShell
                    width: Math.min(parent.width - 64, 460)
                    anchors.centerIn: parent
                    spacing: 16
                    Text { text: "Kurze Einrichtung"; color: "#f4f4f4"; font.pixelSize: 27; font.bold: true }
                    Text { text: "Schritt " + (window.setupStep + 1) + " von 3"; color: "#ababab"; font.pixelSize: 11 }
                    Rectangle { width: parent.width; height: 4; radius: 2; color: "#161616"
                        Rectangle { width: parent.width * ((window.setupStep + 1) / 3); height: parent.height; radius: 2; color: "#b4b4b4"; Behavior on width { NumberAnimation { duration: 180 } } }
                    }
                    StackLayout {
                        width: parent.width; height: 250; currentIndex: window.setupStep
                        Item {
                            Column { width: parent.width; spacing: 12
                                Text { text: "1. Mikrofon freigeben"; color: "#ececec"; font.pixelSize: 18; font.bold: true }
                                Text { width: parent.width; text: isMacOS ? "macOS fragt beim ersten Zugriff nach der Mikrofonfreigabe. Aktiviere sie bei Bedarf in den Systemeinstellungen." : "Windows fragt beim ersten Zugriff möglicherweise nach einer Freigabe. Falls dein Mikrofon nicht erkannt wird, öffne die Windows-Einstellungen und aktiviere den Mikrofonzugriff für Desktop-Apps."; color: "#b6b6b6"; font.pixelSize: 11; lineHeight: 1.25; wrapMode: Text.WordWrap }
                                Row { spacing: 9
                                    MonoButton { id: openMicSettings; text: "Mikrofon-Einstellungen"; height: 38; onClicked: backend.open_microphone_settings(); }
                                    MonoButton { primary: true; id: testMic; text: "Mikrofon testen"; height: 38; onClicked: backend.test_microphone(); }
                                }
                                Text { width: parent.width; text: window.onboardingMessage || "Tipp: Sprich beim Test kurz in dein Mikrofon."; color: "#c4c4c4"; font.pixelSize: 10; wrapMode: Text.WordWrap }
                            }
                        }
                        Item {
                            Column { width: parent.width; spacing: 12
                                Text { text: "2. Groq verbinden"; color: "#ececec"; font.pixelSize: 18; font.bold: true }
                                Text { width: parent.width; text: "Für schnelle und genaue Transkriptionen brauchst du einen eigenen Groq-API-Schlüssel. Er bleibt ausschließlich auf diesem PC und wird nie auf GitHub gespeichert."; color: "#b6b6b6"; font.pixelSize: 11; lineHeight: 1.25; wrapMode: Text.WordWrap }
                                MonoButton { id: openGroq; text: "Groq-Schlüssel erstellen"; width: 176; height: 38; onClicked: backend.open_groq_keys(); }
                                TextField { id: setupApiKey; width: parent.width; height: 42; echoMode: TextInput.Password; placeholderText: "Groq-API-Schlüssel hier einfügen"; color: "#f2f2f2"; placeholderTextColor: "#8c8c8c"; background: Rectangle { radius: 11; color: "#181818"; border.color: "#5b5b5b" } }
                                Text { text: "Du kannst diesen Schritt auch überspringen und später lokalen Whisper verwenden."; color: "#919191"; font.pixelSize: 10 }
                            }
                        }
                        Item {
                            Column { width: parent.width; spacing: 12
                                Text { text: "3. Bereit zum Diktieren"; color: "#ececec"; font.pixelSize: 18; font.bold: true }
                                Text { width: parent.width; text: "Wähle deinen Startmodus. Du kannst ihn später jederzeit unter Einstellungen ändern."; color: "#b6b6b6"; font.pixelSize: 11; lineHeight: 1.25; wrapMode: Text.WordWrap }
                                ComboBox { id: setupSource; width: parent.width; height: 42; model: ["Groq (schnell & genau)", "Lokal (Whisper)"]; currentIndex: setupApiKey.text.length > 0 ? 0 : 1; background: Rectangle { radius: 11; color: "#181818"; border.color: "#5b5b5b" } contentItem: Text { leftPadding: 14; text: setupSource.displayText; color: "#eeeeee"; verticalAlignment: Text.AlignVCenter } }
                                Rectangle { width: parent.width; height: 58; radius: 12; color: "#1c1c1c"; border.color: "#6d6d6d"
                                    Text { anchors.fill: parent; anchors.margins: 12; text: "Fertig. Danach startest du Aufnahmen mit Strg + Leertaste, auch wenn die App minimiert ist."; color: "#e0e0e0"; font.pixelSize: 10; wrapMode: Text.WordWrap; verticalAlignment: Text.AlignVCenter }
                                }
                            }
                        }
                    }
                    RowLayout { width: parent.width; spacing: 9
                        MonoButton {
                            id: skipSetup; text: "Später einrichten"; visible: window.setupStep < 2; height: 40
                            onClicked: { backend.finish_onboarding(); window.page = "home" }
                        }
                        Item { width: 1; height: 1; Layout.fillWidth: true }
                        MonoButton {
                            id: setupBack; text: "Zurück"; visible: window.setupStep > 0; height: 40
                            onClicked: window.setupStep -= 1
                        }
                        MonoButton {
                            id: setupNext; primary: true; text: window.setupStep === 2 ? "Einrichtung abschließen" : "Weiter"; height: 40
                            onClicked: {
                                if (window.setupStep < 2)
                                    window.setupStep += 1
                                else {
                                    backend.complete_onboarding(setupSource.currentText, setupApiKey.text)
                                    window.page = "home"
                                }
                            }
                        }
                    }
                }
            }
        }

        Loader {
            anchors.fill: parent
            active: window.page === "history" || window.page === "dictionary" || window.page === "settings"
            sourceComponent: Item {
                Rectangle { anchors.fill: parent; radius: window.wideLayout ? 0 : 20; color: "#0e0e0e" }
                Text { anchors.top: parent.top; anchors.topMargin: 73; anchors.horizontalCenter: parent.horizontalCenter; text: window.page === "history" ? "Verlauf" : window.page === "dictionary" ? "Wörterbuch" : "Einstellungen"; color: "#f3f3f3"; font.pixelSize: 25; font.bold: true; font.family: "Segoe UI" }
                IconButton { text: "Zurück"; id: backButton; anchors.left: parent.left; anchors.leftMargin: 28; anchors.top: parent.top; anchors.topMargin: 72; iconSource: "icons/chevron-left.svg"; width: 34; height: 34; onClicked: window.page = "home" }
                TextField {
                    id: historySearch
                    objectName: "historySearch"
                    anchors.left: pageScroller.left; anchors.right: pageScroller.right
                    anchors.top: parent.top; anchors.topMargin: 121
                    height: visible ? 40 : 0
                    visible: window.page === "history"
                    placeholderText: "Transkriptionen durchsuchen …"
                    Accessible.name: placeholderText
                    color: window.foreground
                    placeholderTextColor: window.muted
                    leftPadding: 13
                    background: Rectangle { radius: 11; color: "#1a1a1a"; border.color: historySearch.activeFocus ? "#828282" : window.stroke }
                    onTextEdited: historySearchTimer.restart()
                    Timer {
                        id: historySearchTimer
                        interval: 180
                        onTriggered: if (window.page === "history") {
                            window.historyQuery = historySearch.text.trim()
                            backend.search_history(window.historyQuery)
                            pageScroller.contentY = 0
                            window.refreshHistory()
                        }
                    }
                }
                Flickable {
                    id: pageScroller
                    objectName: "pageScroller"
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.bottom: parent.bottom
                    anchors.leftMargin: Math.max(28, (parent.width - 660) / 2)
                    anchors.rightMargin: anchors.leftMargin; anchors.topMargin: window.page === "history" ? 174 : 125; anchors.bottomMargin: 26
                    contentWidth: width; contentHeight: Math.max(height, pageContent.implicitHeight + 20)
                    clip: true; interactive: true
                    boundsBehavior: Flickable.StopAtBounds
                    maximumFlickVelocity: 3800
                    flickDeceleration: 2200

                    // Das Standard-Mausrad von Flickable bewegt sich bei langen
                    // Transkripten zu wenig. Ein Raster entspricht ungefähr einer
                    // Karte und macht den Verlauf mit wenigen Drehungen erreichbar.
                    WheelHandler {
                        onWheel: function(event) {
                            var delta = event.pixelDelta.y !== 0
                                ? event.pixelDelta.y * 2.2
                                : event.angleDelta.y * 1.15
                            var maximum = Math.max(0, pageScroller.contentHeight - pageScroller.height)
                            pageScroller.contentY = Math.max(0, Math.min(maximum, pageScroller.contentY - delta))
                            event.accepted = true
                        }
                    }

                    ScrollBar.vertical: ScrollBar {
                        policy: ScrollBar.AsNeeded
                        width: 9
                        contentItem: Rectangle {
                            radius: width / 2
                            color: parent.pressed ? "#b6b6b6" : parent.hovered ? "#909090" : "#676767"
                        }
                        background: Rectangle { color: "transparent" }
                    }
                    Column { id: pageContent; width: parent.width - 16; spacing: 14
                        Text {
                            visible: window.page === "history" && historyRows.count === 0
                            text: window.historyQuery.length > 0 ? "Keine Treffer." : "Noch keine Transkriptionen."
                            color: window.muted; font.pixelSize: 14
                        }
                        Repeater { model: historyRows
                            Rectangle { width: pageContent.width; height: Math.max(198, historyText.implicitHeight + 154); radius: 16; color: "#151515"; border.color: entryStatus === "fehlgeschlagen" ? "#757575" : "#383838"
                                property bool retrying: historyIndex === window.retryingHistoryIndex
                                property bool copied: false
                                property bool textExpanded: false
                                property string fullText: entryText || (entryStatus === "abgebrochen" ? "Aufnahme abgebrochen – noch nicht transkribiert." : "Transkription fehlgeschlagen.")
                                property bool hasLongText: fullText.length > 320
                                function previewText(value) {
                                    return hasLongText && !textExpanded ? value.slice(0, 320).replace(/\s+$/, "") + " …" : value
                                }
                                function copyTranscript() {
                                    if (entryStatus === "fertig" && backend.copy_text(entryText)) {
                                        copied = true
                                        copyFeedbackTimer.restart()
                                    }
                                }
                                MouseArea { anchors.fill: parent; cursorShape: entryStatus === "fertig" ? Qt.PointingHandCursor : Qt.ArrowCursor; onClicked: parent.copyTranscript() }
                                Text { id: historyText; anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.leftMargin: 18; anchors.rightMargin: 18; anchors.topMargin: 17; text: parent.previewText(parent.fullText); wrapMode: Text.WordWrap; color: "#e5e5e5"; font.pixelSize: 12; lineHeight: 1.25; font.family: "Segoe UI" }
                                Text { anchors.left: parent.left; anchors.leftMargin: 18; anchors.bottom: parent.bottom; anchors.bottomMargin: entryStatus === "fertig" ? 100 : 57; text: new Date(recordedAt * 1000).toLocaleString(); color: "#9c9c9c"; font.pixelSize: 9 }
                                Text { anchors.right: parent.right; anchors.rightMargin: 18; anchors.bottom: parent.bottom; anchors.bottomMargin: entryStatus === "fertig" ? 100 : 57; text: entryStatus === "fertig" ? "FERTIG" : entryStatus === "abgebrochen" ? "ABGEBROCHEN" : "ERNEUT VERSUCHEN"; color: entryStatus === "fertig" ? "#bebebe" : "#bdbdbd"; font.pixelSize: 9; font.bold: true }
                                MonoButton { primary: true; id: copyHistoryButton; anchors.right: parent.right; anchors.rightMargin: 18; anchors.bottom: parent.bottom; anchors.bottomMargin: 54; width: 155; height: 32; visible: entryStatus === "fertig"; text: parent.copied ? "Kopiert" : "Kopieren"; onClicked: parent.copyTranscript(); }
                                MonoButton { id: retryFinishedButton; anchors.right: parent.right; anchors.rightMargin: 18; anchors.bottom: parent.bottom; anchors.bottomMargin: 16; width: 155; height: 30; visible: entryStatus === "fertig" && audioAvailable && !parent.retrying; text: "Neu transkribieren"; onClicked: backend.retry(historyIndex, backend.current_source()); }
                                MonoButton { id: moreHistoryButton; anchors.left: parent.left; anchors.leftMargin: 18; anchors.bottom: parent.bottom; anchors.bottomMargin: 16; width: 124; height: 32; visible: parent.hasLongText; text: parent.textExpanded ? "Weniger anzeigen" : "Mehr anzeigen"; onClicked: parent.textExpanded = !parent.textExpanded; }
                                Timer { id: copyFeedbackTimer; interval: 1800; repeat: false; onTriggered: parent.copied = false }
                                Row { anchors.right: parent.right; anchors.rightMargin: 18; anchors.bottom: parent.bottom; anchors.bottomMargin: 16; spacing: 8; visible: entryStatus !== "fertig" && audioAvailable && !parent.retrying
                                    ComboBox { id: retrySource; width: 145; height: 31; model: ["Groq (schnell & genau)", "Lokal (Whisper)"]; background: Rectangle { radius: 9; color: "#181818"; border.color: "#393939" } contentItem: Text { leftPadding: 9; text: retrySource.displayText; color: "#e5e5e5"; verticalAlignment: Text.AlignVCenter; font.pixelSize: 9 } }
                                    MonoButton { primary: true; id: retryButton; text: "Erneut versuchen"; height: 31; onClicked: backend.retry(historyIndex, retrySource.currentText); }
                                }
                                Text {
                                    visible: entryStatus !== "fertig" && !audioAvailable && !parent.retrying
                                    anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 18
                                    text: "Audio nicht verfügbar"; color: window.muted; font.pixelSize: 10
                                }
                                Row { anchors.right: parent.right; anchors.rightMargin: 18; anchors.bottom: parent.bottom; anchors.bottomMargin: 16; spacing: 9; visible: parent.retrying
                                    BusyIndicator { running: parent.visible; width: 28; height: 28 }
                                    Text { text: "Wird erneut versucht …"; color: "#c3c3c3"; font.pixelSize: 10; anchors.verticalCenter: parent.verticalCenter }
                                }
                            }
                        }
                        MonoButton {
                            objectName: "olderHistoryButton"
                            text: window.historyQuery.length ? "Weitere Treffer" : "Ältere Einträge"; height: 36
                            visible: window.page === "history" && window.hiddenHistoryCount > 0
                            onClicked: window.appendHistory(backend.load_more_history())
                        }
                        Column { visible: window.page === "dictionary"; width: parent.width; spacing: 10
                            Rectangle {
                                width: parent.width; height: visible ? 124 : 0; radius: 14
                                visible: window.correctionSuggestion.spoken !== undefined
                                color: "#323232"; border.color: "#828282"
                                Column {
                                    anchors.fill: parent; anchors.margins: 13; spacing: 7
                                    Text { text: "KORREKTURVORSCHLAG"; color: "#b8b8b8"; font.pixelSize: 9; font.bold: true; font.letterSpacing: 1.1 }
                                    Text { text: "„" + (window.correctionSuggestion.spoken || "") + "“  →  „" + (window.correctionSuggestion.written || "") + "“"; color: "#f4f4f4"; font.pixelSize: 13; font.bold: true; elide: Text.ElideRight; width: parent.width }
                                    Row { spacing: 8
                                        MonoButton { primary: true; id: acceptSuggestionButton; text: "Übernehmen"; height: 29; onClicked: backend.accept_suggestion(); }
                                        MonoButton { id: rejectSuggestionButton; text: "Verwerfen"; height: 29; onClicked: backend.reject_suggestion(); }
                                    }
                                }
                            }
                            Text { text: "Eigene Schreibweise hinzufügen"; color: "#e3e3e3"; font.pixelSize: 13; font.bold: true }
                            Text { text: "Gesprochenes Wort"; color: "#b5b5b5"; font.pixelSize: 11 }
                            TextField { id: spoken; width: parent.width; placeholderText: "z. B. Asai"; color: "#eeeeee"; placeholderTextColor: "#868686"; background: Rectangle { radius: 12; color: "#1a1a1a"; border.color: "#393939" } }
                            Text { text: "So schreiben"; color: "#b5b5b5"; font.pixelSize: 11 }
                            TextField { id: written; width: parent.width; placeholderText: "z. B. Acai"; color: "#eeeeee"; placeholderTextColor: "#868686"; background: Rectangle { radius: 12; color: "#1a1a1a"; border.color: "#393939" } }
                            MonoButton { primary: true; id: addRuleButton; text: "Regel hinzufügen"; width: parent.width; onClicked: { backend.add_rule(spoken.text, written.text); spoken.text=""; written.text="" } }
                            Repeater { model: window.ruleRows
                                Rectangle { width: pageContent.width; height: 48; radius: 12; color: "#151515"; Text { anchors.verticalCenter: parent.verticalCenter; anchors.left: parent.left; anchors.leftMargin: 15; text: modelData.spoken + "  →  " + modelData.written; color: "#e5e5e5"; font.pixelSize: 12 } IconButton { id: deleteRuleButton; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; text: "Löschen"; iconSource: "icons/x.svg"; onClicked: backend.delete_rule(modelData.spoken); } }
                            }
                        }
                        Column {
                            id: settingsPage
                            objectName: "settingsPage"
                            visible: window.page === "settings"
                            width: parent.width
                            spacing: 12

                            SettingsCard {
                                title: "Diktat"
                                SettingRow {
                                    title: "Sprache in Text umwandeln"
                                    help: "Groq verarbeitet dein Diktat online und kann längere Aufnahmen schon während des Sprechens in Abschnitten senden. Whisper verarbeitet alles auf diesem PC."
                                    SettingsSelect {
                                        id: source
                                        objectName: "transcriptionMode"
                                        Accessible.name: "Sprache in Text umwandeln"
                                        model: ["Online · Groq", "Lokal · Whisper"]
                                        property var sources: ["Groq (schnell & genau)", "Lokal (Whisper)"]
                                        currentIndex: backend.current_source() === sources[1] ? 1 : 0
                                    }
                                }

                                SettingRow {
                                    visible: source.currentIndex === 0
                                    title: "Groq-Sprachmodell"
                                    help: "Versuche Large-v3 bei undeutlichen Diktaten. Turbo ist schneller und bei kostenpflichtiger Nutzung günstiger."
                                    SettingsSelect {
                                        id: groqModel
                                        objectName: "groqModel"
                                        Accessible.name: "Groq-Sprachmodell"
                                        model: ["Large-v3", "Large-v3 Turbo"]
                                        property var models: ["whisper-large-v3", "whisper-large-v3-turbo"]
                                        currentIndex: Math.max(0, models.indexOf(backend.current_groq_model()))
                                    }
                                }
                                SettingRow {
                                    visible: source.currentIndex === 1
                                    title: "Lokales Whisper-Modell"
                                    help: "Größere Modelle brauchen mehr Arbeitsspeicher und Zeit. Whisper lädt das gewählte Modell bei der ersten Verwendung herunter."
                                    SettingsSelect {
                                        id: localModel
                                        objectName: "localModel"
                                        Accessible.name: "Lokales Whisper-Modell"
                                        model: ["base", "small", "medium", "large-v3"]
                                        currentIndex: Math.max(0, model.indexOf(backend.current_local_model()))
                                    }
                                }

                                Column {
                                    width: parent.width
                                    spacing: 6
                                    visible: source.currentIndex === 0
                                    SettingLabel {
                                        width: parent.width
                                        title: "Groq API-Schlüssel"
                                        help: "Den Schlüssel brauchst du für Online-Diktate mit Groq. Die App speichert ihn auf diesem PC."
                                    }
                                    TextField {
                                        id: apiKey
                                        width: parent.width; height: 36
                                        text: backend.current_api_key()
                                        echoMode: TextInput.Password
                                        Accessible.name: "Groq API-Schlüssel"
                                        placeholderText: "Schlüssel einfügen"
                                        color: window.foreground; placeholderTextColor: window.muted
                                        leftPadding: 10; rightPadding: 10
                                        background: Rectangle {
                                            radius: 9; color: "#1d1d1d"
                                            border.color: apiKey.activeFocus ? "#818181" : "#404040"
                                        }
                                    }
                                }

                                MonoButton {
                                    objectName: "saveDictationSettings"
                                    text: "Diktateinstellungen speichern"
                                    width: parent.width; height: 34
                                    onClicked: backend.save_settings(source.sources[source.currentIndex], apiKey.text,
                                                                     groqModel.models[groqModel.currentIndex], localModel.currentText)
                                }
                                SettingRow {
                                    enabled: !isMacOS
                                    title: "Selbstverbesserung aktivieren"
                                    help: "Bis zu 90 Sekunden nach dem Diktat kann die App deine Korrekturen im aktiven Textfeld erkennen und daraus Wortregeln vorschlagen. Du bestätigst jede Regel selbst."
                                    SettingSwitch {
                                        objectName: "learningSwitch"
                                        Accessible.name: "Selbstverbesserung aktivieren"
                                        checked: backend.learning_enabled()
                                        onToggled: backend.set_learning_enabled(checked)
                                    }
                                }
                            }

                            SettingsCard {
                                objectName: "macosShortcutsCard"
                                visible: isMacOS
                                title: "Tastenkombinationen"
                                Text {
                                    width: parent.width
                                    text: "Alle gespeicherten Tastenkombinationen starten oder stoppen das Diktat. Für globale Kürzel muss Speech to Text in den macOS-Bedienungshilfen erlaubt sein."
                                    color: window.muted; font.pixelSize: 11; wrapMode: Text.WordWrap
                                }
                                MonoButton {
                                    width: parent.width; height: 34
                                    text: "Bedienungshilfen öffnen"
                                    onClicked: backend.open_accessibility_settings()
                                }
                                Repeater {
                                    model: window.shortcutRows
                                    delegate: RowLayout {
                                        required property var modelData
                                        width: parent.width
                                        Text {
                                            text: modelData.label
                                            color: window.foreground; font.pixelSize: 13
                                            Layout.fillWidth: true
                                        }
                                        MonoButton {
                                            text: "Entfernen"; height: 32
                                            Accessible.name: modelData.label + " entfernen"
                                            onClicked: backend.remove_macos_shortcut(modelData.spec)
                                        }
                                    }
                                }
                                Text {
                                    visible: window.shortcutRows.length === 0
                                    text: "Keine Tastenkombinationen gespeichert."
                                    color: window.muted; font.pixelSize: 11
                                }
                                MonoButton {
                                    id: recordShortcut
                                    objectName: "recordShortcutButton"
                                    width: parent.width; height: 38
                                    text: window.shortcutCaptureActive ? "Aufzeichnung abbrechen" : "Tastenkombination hinzufügen"
                                    onClicked: {
                                        if (window.shortcutCaptureActive) backend.cancel_shortcut_capture()
                                        else { forceActiveFocus(); backend.begin_shortcut_capture() }
                                    }
                                    onActiveFocusChanged: {
                                        if (!activeFocus && window.shortcutCaptureActive)
                                            backend.cancel_shortcut_capture()
                                    }
                                }
                                Text {
                                    objectName: "shortcutCaptureMessage"
                                    width: parent.width
                                    text: window.shortcutCaptureMessage || "Halte Ctrl, Option, Shift oder ⌘ und drücke eine Taste. F-Tasten gehen auch allein."
                                    color: window.muted; font.pixelSize: 11; wrapMode: Text.WordWrap
                                }
                            }

                            SettingsCard {
                                title: "Ton beim Diktieren"
                                SettingRow {
                                    enabled: !isMacOS
                                    title: "Mikrofon beim Diktieren exklusiv nutzen"
                                    help: "Andere Apps wie Discord und Zoom erhalten während der Aufnahme kein Signal vom selben Mikrofon. Wähle dort das Windows-Standardmikrofon. Falls Windows den exklusiven Zugriff verweigert, startet die Aufnahme nicht."
                                    SettingSwitch {
                                        objectName: "exclusiveMicrophoneSwitch"
                                        Accessible.name: "Mikrofon beim Diktieren exklusiv nutzen"
                                        checked: backend.exclusive_microphone_enabled()
                                        onToggled: backend.set_exclusive_microphone_enabled(checked)
                                    }
                                }
                                SettingRow {
                                    enabled: !isMacOS
                                    title: "PC-Ton beim Sprechen"
                                    help: "Die App kann den PC-Ton während der Aufnahme leiser oder stumm stellen. Danach stellt sie die vorherige Lautstärke wieder her."
                                    SettingsSelect {
                                        id: audioDuckMode
                                        objectName: "audioDuckMode"
                                        Accessible.name: "PC-Ton beim Sprechen"
                                        model: ["Unverändert", "Leiser · 30 %", "Leiser · 20 %", "Stumm"]
                                        property var modes: ["Aus", "Leiser – 30 %", "Leiser – 20 %", "Stumm"]
                                        currentIndex: Math.max(0, modes.indexOf(backend.audio_duck_mode()))
                                        onActivated: backend.set_audio_duck_mode(modes[currentIndex])
                                    }
                                }

                                SettingRow {
                                    enabled: !isMacOS
                                    title: "Musik beim Sprechen automatisch pausieren"
                                    help: "Pausiert Musik und Videos zu Beginn der Aufnahme und setzt sie danach fort. Das klappt mit Apps und Browsern, die sich über die Windows-Mediensteuerung bedienen lassen."
                                    SettingSwitch {
                                        id: mediaPauseSwitch
                                        objectName: "mediaPauseSwitch"
                                        Accessible.name: "Musik beim Sprechen automatisch pausieren"
                                        checked: backend.media_pause_enabled()
                                        onToggled: backend.set_media_pause_enabled(checked)
                                    }
                                }
                            }

                            SettingsCard {
                                title: "Start und Widget"
                                SettingRow {
                                    enabled: !isMacOS
                                    title: "Beim PC-Start automatisch öffnen"
                                    help: "Nach deiner Windows-Anmeldung startet die App minimiert. Das kleine Widget erscheint unten rechts."
                                    SettingSwitch {
                                        id: autostartSwitch
                                        objectName: "autostartSwitch"
                                        Accessible.name: "Beim PC-Start automatisch öffnen"
                                        checked: backend.autostart_enabled()
                                        onToggled: {
                                            autostartError.visible = !backend.set_autostart_enabled(checked)
                                            if (autostartError.visible)
                                                checked = backend.autostart_enabled()
                                        }
                                    }
                                }

                                Text {
                                    id: autostartError
                                    visible: false; width: parent.width
                                    wrapMode: Text.WordWrap
                                    text: "Der Windows-Autostart konnte nicht geändert werden."
                                    color: "#ffb5b5"; font.pixelSize: 11
                                }

                                SettingRow {
                                    title: "Form des Widgets"
                                    help: "Wähle die Form der kleinen Anzeige, die beim Wechsel zu einem anderen Fenster oder beim Minimieren erscheint."
                                    SettingsSelect {
                                        objectName: "widgetStyle"
                                        Accessible.name: "Form des Widgets"
                                        model: ["Kompakt", "Kapsel"]
                                        currentIndex: backend.widget_style() - 1
                                        onActivated: backend.set_widget_style(currentIndex + 1)
                                    }
                                }
                            }

                            SettingsCard {
                                title: "Verlauf"
                                SettingRow {
                                    title: "Aufnahmen löschen nach"
                                    help: "Nur die gespeicherten Audiodateien werden gelöscht. Die transkribierten Texte bleiben im Verlauf erhalten."
                                    SettingsSelect {
                                        id: audioRetention
                                        objectName: "audioRetention"
                                        Accessible.name: "Aufnahmen löschen nach"
                                        model: ["1 Tag", "7 Tagen", "4 Wochen"]
                                        property var days: [1, 7, 28]
                                        currentIndex: days.indexOf(backend.audio_retention_days())
                                        onActivated: backend.set_audio_retention_days(days[currentIndex])
                                    }
                                }
                            }

                            SettingsCard {
                                id: updateCard
                                objectName: "updateCard"
                                title: "App"
                                readonly property var status: window.updateStatus || ({})
                                readonly property bool busy: status.state === "checking" || status.state === "installing"
                                                            || status.state === "authenticating"
                                readonly property var installation: status.install_result || ({})
                                property bool detailsOpen: false
                                property bool codexPromptCopied: false

                                function versionLabel(version, revision) {
                                    if (!version)
                                        return "Commit " + (revision || "").slice(0, 8)
                                    // Ein Build ohne Versionssprung bleibt vom laufenden Build unterscheidbar.
                                    if (version === status.running_version && revision && status.running_revision
                                            && revision !== status.running_revision)
                                        return version + " · " + revision.slice(0, 8)
                                    return version
                                }

                                SettingLabel {
                                    width: parent.width
                                    title: "Updates"
                                    help: isMacOS
                                          ? "Melde dich für Updates einmal im Browser bei GitHub an. Die App prüft danach beim Start automatisch auf neue Versionen."
                                          : "Die App sucht beim Start nach Updates und weist dich auf neue Versionen hin. Über „Jetzt aktualisieren“ installiert sie das Update und startet neu."
                                }
                                Column {
                                    visible: !!updateCard.status.running_version
                                             || !!updateCard.status.running_revision || !!updateCard.status.target_revision
                                    width: parent.width
                                    spacing: 4
                                    Text {
                                        objectName: "updateRunningRevision"
                                        visible: !!updateCard.status.running_version || !!updateCard.status.running_revision
                                        width: parent.width
                                        text: "Laufende Version: " + updateCard.versionLabel(
                                                  updateCard.status.running_version, updateCard.status.running_revision)
                                        textFormat: Text.PlainText
                                        color: window.foreground; font.pixelSize: 12
                                        wrapMode: Text.Wrap
                                    }
                                    Text {
                                        objectName: "updateDiskRevision"
                                        visible: !!updateCard.status.running_revision && !!updateCard.status.local_revision
                                                 && updateCard.status.running_revision !== updateCard.status.local_revision
                                        width: parent.width
                                        text: "Version auf der Festplatte: " + updateCard.versionLabel(
                                                  updateCard.status.local_version, updateCard.status.local_revision)
                                        textFormat: Text.PlainText
                                        color: window.muted; font.pixelSize: 11
                                        wrapMode: Text.Wrap
                                    }
                                    Text {
                                        objectName: "updateTargetRevision"
                                        visible: !!updateCard.status.target_revision
                                                 && updateCard.status.target_revision !== updateCard.status.local_revision
                                        width: parent.width
                                        text: "Version auf GitHub: " + updateCard.versionLabel(
                                                  updateCard.status.target_version, updateCard.status.target_revision)
                                              + (updateCard.status.branch ? " · " + updateCard.status.branch : "")
                                        textFormat: Text.PlainText
                                        color: window.muted; font.pixelSize: 11
                                        wrapMode: Text.Wrap
                                    }
                                }
                                Text {
                                    objectName: "updateStatusText"
                                    width: parent.width
                                    text: {
                                        switch (updateCard.status.state) {
                                        case "checking": return "Suche nach Updates …"
                                        case "current": return "Auf dem neuesten Stand"
                                        case "available": return "Neue Version verfügbar"
                                        case "installing": return "Update wird installiert …"
                                        default: return updateCard.status.message || "Update-Status wird geprüft …"
                                        }
                                    }
                                    textFormat: Text.PlainText
                                    color: window.foreground; font.pixelSize: 12
                                    wrapMode: Text.WordWrap
                                }
                                Column {
                                    id: updateChangeList
                                    objectName: "updateChanges"
                                    visible: updateCard.status.state === "available" && (updateCard.status.changes || []).length > 0
                                    width: parent.width
                                    spacing: 4
                                    Text {
                                        text: "Änderungen in der neuen Version"
                                        color: window.muted; font.pixelSize: 11
                                    }
                                    Repeater {
                                        model: updateChangeList.visible ? updateCard.status.changes || [] : []
                                        Text {
                                            required property string modelData
                                            width: parent.width
                                            text: "• " + modelData
                                            textFormat: Text.PlainText
                                            color: window.foreground; font.pixelSize: 11
                                            wrapMode: Text.Wrap
                                        }
                                    }
                                }
                                Text {
                                    objectName: "updateInstallNotice"
                                    visible: !!updateCard.status.install_notice
                                    width: parent.width
                                    text: updateCard.status.install_notice || ""
                                    textFormat: Text.PlainText
                                    color: window.muted; font.pixelSize: 11
                                    wrapMode: Text.Wrap
                                }
                                Text {
                                    objectName: "updateInstallResult"
                                    visible: !!updateCard.installation.message
                                    width: parent.width
                                    text: updateCard.installation.message || ""
                                    textFormat: Text.PlainText
                                    color: updateCard.installation.state === "success" ? "#b8d9bf" : "#ffb5b5"
                                    font.pixelSize: 11
                                    wrapMode: Text.Wrap
                                }
                                Flow {
                                    width: parent.width; spacing: 8
                                    MonoButton {
                                        objectName: "updateGithubLoginButton"
                                        visible: isMacOS && updateCard.status.state === "sign_in"
                                        primary: true
                                        text: "Bei GitHub anmelden"
                                        height: 34
                                        onClicked: backend.sign_in_for_updates()
                                    }
                                    MonoButton {
                                        visible: isMacOS && !!updateCard.status.device_code
                                        text: "Code " + (updateCard.status.device_code || "") + " kopieren und GitHub öffnen"
                                        height: 34
                                        onClicked: backend.open_github_login()
                                    }
                                    MonoButton {
                                        visible: isMacOS && updateCard.status.state === "authenticating"
                                        text: "Anmeldung abbrechen"
                                        height: 34
                                        onClicked: backend.cancel_github_login()
                                    }
                                    MonoButton {
                                        objectName: "updateCheckButton"
                                        text: "Nach Updates suchen"
                                        height: 34
                                        enabled: !updateCard.busy
                                        onClicked: backend.check_for_updates()
                                    }
                                    MonoButton {
                                        objectName: "updateInstallButton"
                                        primary: true
                                        text: "Jetzt aktualisieren"
                                        height: 34
                                        visible: updateCard.status.state === "available"
                                        enabled: !updateCard.busy
                                        onClicked: backend.install_update()
                                    }
                                    MonoButton {
                                        visible: isMacOS
                                        text: "GitHub-Downloads"
                                        height: 34
                                        onClicked: backend.open_releases()
                                    }
                                    MonoButton {
                                        objectName: "updateCodexButton"
                                        visible: !isMacOS
                                        text: "Hilfe in Codex öffnen"
                                        height: 34
                                        enabled: updateCard.status.state !== "installing"
                                        onClicked: updateCard.codexPromptCopied = !backend.open_update_help_in_codex()
                                    }
                                    MonoButton {
                                        objectName: "updateDetailsButton"
                                        visible: !!updateCard.status.diagnostics
                                        text: updateCard.detailsOpen ? "Details ausblenden" : "Details anzeigen"
                                        height: 34
                                        onClicked: updateCard.detailsOpen = !updateCard.detailsOpen
                                    }
                                }
                                Text {
                                    objectName: "updateCodexFallback"
                                    visible: updateCard.codexPromptCopied
                                    width: parent.width
                                    text: "Codex konnte nicht geöffnet werden. Der fertige Prompt ist in der Zwischenablage."
                                    color: window.muted; font.pixelSize: 11
                                    wrapMode: Text.WordWrap
                                }
                                Rectangle {
                                    visible: updateCard.detailsOpen && !!updateCard.status.diagnostics
                                    width: parent.width
                                    implicitHeight: updateDiagnosticContent.implicitHeight + 20
                                    radius: 9
                                    color: "#1d1d1d"
                                    border.color: "#404040"
                                    Column {
                                        id: updateDiagnosticContent
                                        x: 10; y: 10; width: parent.width - 20
                                        spacing: 8
                                        Text {
                                            objectName: "updateDiagnosticsText"
                                            width: parent.width
                                            text: updateCard.status.diagnostics || ""
                                            textFormat: Text.PlainText
                                            color: window.muted; font.pixelSize: 11
                                            wrapMode: Text.Wrap
                                        }
                                    }
                                }
                                SettingRow {
                                    title: "Ersteinrichtung"
                                    help: "Öffnet den Assistenten für den ersten Start erneut."
                                    MonoButton {
                                        text: "Öffnen"
                                        height: 34
                                        onClicked: { window.setupStep = 0; window.page = "onboarding" }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    onClosing: function(close) { close.accepted = false; backend.quit() }
}

