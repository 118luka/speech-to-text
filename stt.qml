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
    property var waveHeights: [8, 15, 27, 16, 23, 9]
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
    property int setupStep: 0
    property string onboardingMessage: ""
    Shortcut { sequence: "Esc"; onActivated: backend.cancel() }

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
    }
    Component.onCompleted: {
        if (backend.onboarding_needed())
            window.page = "onboarding"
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
                        text: window.statusMessage || "Klicke zum Aufnehmen oder nutze Strg + Leertaste."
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
                                Text { width: parent.width; text: "Windows fragt beim ersten Zugriff möglicherweise nach einer Freigabe. Falls dein Mikrofon nicht erkannt wird, öffne die Windows-Einstellungen und aktiviere den Mikrofonzugriff für Desktop-Apps."; color: "#b6b6b6"; font.pixelSize: 11; lineHeight: 1.25; wrapMode: Text.WordWrap }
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
                        Column { visible: window.page === "settings"; width: parent.width; spacing: 12
                            Text { text: "Transkriptionsmodus"; color: "#b5b5b5"; font.pixelSize: 11 }
                            ComboBox { id: source; width: parent.width; model: ["Groq (schnell & genau)", "Lokal (Whisper)"]; currentIndex: backend.current_source() === "Lokal (Whisper)" ? 1 : 0; background: Rectangle { radius: 12; color: "#1a1a1a"; border.color: "#393939" } contentItem: Text { leftPadding: 14; text: source.displayText; color: "#eeeeee"; verticalAlignment: Text.AlignVCenter } }
                            Text { text: "Groq API-Schlüssel"; color: "#b5b5b5"; font.pixelSize: 11 }
                            TextField { id: apiKey; width: parent.width; text: backend.current_api_key(); echoMode: TextInput.Password; placeholderText: "Schlüssel einfügen"; color: "#eeeeee"; placeholderTextColor: "#868686"; background: Rectangle { radius: 12; color: "#1a1a1a"; border.color: "#393939" } }
                            MonoButton { primary: true; id: saveButton; text: "Speichern"; width: parent.width; onClicked: backend.save_settings(source.currentText, apiKey.text); }
                            Text { text: "Der Schlüssel bleibt nur auf diesem PC."; color: "#949494"; font.pixelSize: 10 }
                            Text {
                                width: parent.width; wrapMode: Text.WordWrap
                                visible: source.currentIndex === 0
                                text: "Bei längeren Diktaten sendet Groq-Transkription fertige Audioabschnitte schon während der Aufnahme. Auffällige Textstellen können automatisch für dieses Diktat korrigiert werden."
                                color: window.muted; font.pixelSize: 11
                            }
                            Rectangle { width: parent.width; height: 1; color: "#383838" }
                            Text { text: "Widget und Verlauf"; color: "#e3e3e3"; font.pixelSize: 13; font.bold: true }
                            Text { text: "Widget-Form"; color: window.muted; font.pixelSize: 11 }
                            ComboBox {
                                id: widgetStyle; objectName: "widgetStyle"
                                width: parent.width; model: ["Version 1 · Kompakt", "Version 2 · Kapsel"]
                                currentIndex: backend.widget_style() - 1
                                onActivated: backend.set_widget_style(currentIndex + 1)
                                background: Rectangle { radius: 12; color: "#1a1a1a"; border.color: "#393939" }
                                contentItem: Text { leftPadding: 14; text: widgetStyle.displayText; color: window.foreground; verticalAlignment: Text.AlignVCenter }
                            }
                            Text { text: "Audioaufnahmen löschen nach"; color: window.muted; font.pixelSize: 11 }
                            ComboBox {
                                id: audioRetention; objectName: "audioRetention"
                                width: parent.width; model: ["1 Tag", "7 Tagen", "4 Wochen"]
                                property var days: [1, 7, 28]
                                currentIndex: days.indexOf(backend.audio_retention_days())
                                onActivated: backend.set_audio_retention_days(days[currentIndex])
                                background: Rectangle { radius: 12; color: "#1a1a1a"; border.color: "#393939" }
                                contentItem: Text { leftPadding: 14; text: audioRetention.displayText; color: window.foreground; verticalAlignment: Text.AlignVCenter }
                            }
                            Text { width: parent.width; wrapMode: Text.WordWrap; text: "Transkripte bleiben im Verlauf erhalten."; color: window.muted; font.pixelSize: 11 }
                            Rectangle { width: parent.width; height: 1; color: "#383838" }
                            Text { text: "Audio während der Aufnahme"; color: "#e3e3e3"; font.pixelSize: 13; font.bold: true }
                            ComboBox {
                                id: audioDuckMode; width: parent.width
                                model: ["Aus", "Leiser – 30 %", "Leiser – 20 %", "Stumm"]
                                currentIndex: Math.max(0, model.indexOf(backend.audio_duck_mode()))
                                onActivated: backend.set_audio_duck_mode(currentText)
                                background: Rectangle { radius: 12; color: "#1a1a1a"; border.color: "#393939" }
                                contentItem: Text { leftPadding: 14; text: audioDuckMode.displayText; color: "#eeeeee"; verticalAlignment: Text.AlignVCenter }
                            }
                            Text { width: parent.width; text: "Aus lässt die Lautstärke unverändert. „Leiser“ senkt die aktuelle Windows-Lautstärke nur während des Diktats; danach wird exakt der vorherige Wert wiederhergestellt."; color: "#949494"; font.pixelSize: 10; wrapMode: Text.WordWrap }
                            Rectangle { width: parent.width; height: 1; color: "#383838" }
                            Rectangle { width: parent.width; height: 52; radius: 12; color: "#151515"; border.color: "#393939"
                                Text { anchors.left: parent.left; anchors.leftMargin: 14; anchors.verticalCenter: parent.verticalCenter; text: "Aus Korrekturen lernen"; color: "#e3e3e3"; font.pixelSize: 13; font.bold: true }
                                MonoButton { id: learningSwitch; anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter; width: 76; height: 30; checkable: true; checked: backend.learning_enabled(); text: checked ? "AN" : "AUS"; onToggled: backend.set_learning_enabled(checked); }
                            }
                            Text { width: parent.width; text: "Nach einem Diktat prüft die App höchstens 90 Sekunden lang Änderungen im aktiven Textfeld. Sie speichert nichts automatisch – jede Regel muss von dir bestätigt werden."; color: "#949494"; font.pixelSize: 10; wrapMode: Text.WordWrap }
                            Rectangle { width: parent.width; height: 1; color: "#383838" }
                            Rectangle { width: parent.width; height: 52; radius: 12; color: "#151515"; border.color: "#393939"
                                Text { anchors.left: parent.left; anchors.leftMargin: 14; anchors.right: mediaPauseSwitch.left; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter; text: "Wiedergabe beim Diktieren pausieren"; color: "#e3e3e3"; font.pixelSize: 13; font.bold: true; elide: Text.ElideRight }
                                MonoButton { id: mediaPauseSwitch; anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter; width: 76; height: 30; checkable: true; checked: backend.media_pause_enabled(); text: checked ? "AN" : "AUS"; onToggled: backend.set_media_pause_enabled(checked); }
                            }
                            Text { width: parent.width; text: "Pausiert Musik oder Videos beim Start der Aufnahme und setzt dieselbe Wiedergabe beim Stoppen fort. Funktioniert mit Apps, die die Windows-Mediensteuerung unterstützen, z. B. Spotify oder Browser-Tabs."; color: "#949494"; font.pixelSize: 10; wrapMode: Text.WordWrap }
                            Rectangle { width: parent.width; height: 1; color: "#383838" }
                            Text { text: "App-Updates"; color: "#e3e3e3"; font.pixelSize: 13; font.bold: true }
                            Text { width: parent.width; text: window.updateStatus.message || "Update-Status wird geprüft …"; color: window.updateStatus.state === "available" ? "#bfbfbf" : window.updateStatus.state === "local_newer" ? "#cacaca" : "#949494"; font.pixelSize: 10; wrapMode: Text.WordWrap }
                            Row { spacing: 8
                                MonoButton { id: checkUpdatesButton; text: "Nach Updates suchen"; height: 34; onClicked: backend.check_for_updates(); }
                                MonoButton { primary: true; id: installUpdateButton; text: "Jetzt aktualisieren"; height: 34; visible: window.updateStatus.state === "available"; onClicked: backend.install_update(); }
                            }
                            MonoButton {
                                id: restartSetupButton; text: "Einrichtung erneut öffnen"; width: parent.width; height: 34
                                onClicked: { window.setupStep = 0; window.page = "onboarding" }
                            }
                        }
                    }
                }
            }
        }
    }
    onClosing: function(close) { close.accepted = false; backend.quit() }
}
