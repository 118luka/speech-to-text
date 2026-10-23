import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Qt5Compat.GraphicalEffects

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
    property var historyRows: backend.history()
    property bool historyHasMore: backend.history_has_more()
    property int hiddenHistoryCount: backend.hidden_history_count()
    property var ruleRows: backend.rules()
    property var correctionSuggestion: backend.correction_suggestion()
    property int retryingHistoryIndex: backend.retrying_history_index()
    property var updateStatus: backend.update_status()
    property int setupStep: 0
    property string onboardingMessage: ""
    Shortcut { sequence: "Esc"; onActivated: backend.cancel() }

    // Einheitliche SVG-Icons statt Textzeichen/Emojis.
    component IconRoundButton: RoundButton {
        property url iconSource: ""
        property color iconColor: "#dce7e7"
        text: ""
        contentItem: Item {
            Image {
                id: iconImage
                anchors.centerIn: parent
                width: 21; height: 21
                source: iconSource
                visible: false
            }
            ColorOverlay {
                anchors.fill: iconImage
                source: iconImage
                color: iconColor
            }
        }
    }

    Connections {
        target: backend
        function onRecordingChanged(active) { window.recording = active }
        function onTranscriptChanged(text) { transcript.text = text }
        function onStateChanged(value) { status.text = value; window.onboardingMessage = value }
        function onHistoryChanged() {
            window.historyRows = backend.history()
            window.historyHasMore = backend.history_has_more()
            window.hiddenHistoryCount = backend.hidden_history_count()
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
        width: window.wideLayout ? window.width : Math.min(window.width - 32, 520)
        height: window.wideLayout ? window.height : Math.min(window.height - 32, 760)
        anchors.centerIn: parent
        radius: window.wideLayout ? 0 : 42
        gradient: Gradient {
            GradientStop { position: 0; color: "#3c454d" }
            GradientStop { position: 0.47; color: "#252e36" }
            GradientStop { position: 1; color: "#191d25" }
        }
        border.color: "#59646d"; border.width: window.wideLayout ? 0 : 1

        MouseArea {
            width: parent.width - 132; height: 40; anchors.top: parent.top; anchors.left: parent.left; anchors.margins: 14
            onPressed: window.startSystemMove()
        }
        Row { anchors.top: parent.top; anchors.right: parent.right; anchors.margins: 17; spacing: 5; z: 10
            IconRoundButton {
                id: minimizeButton; iconSource: "icons/minus.svg"; width: 27; height: 25
                onClicked: backend.hide_main()
                background: Rectangle { color: "transparent" }
            }
            IconRoundButton {
                id: maximizeButton; iconSource: "icons/square.svg"; width: 27; height: 25
                onClicked: window.visibility === Window.Maximized ? window.showNormal() : window.showMaximized()
                background: Rectangle { color: "transparent" }
            }
            IconRoundButton {
                id: closeButton; iconSource: "icons/x.svg"; iconColor: "#e8a1aa"; width: 27; height: 25
                onClicked: backend.quit()
                background: Rectangle { color: "transparent" }
            }
        }

        Rectangle {
            anchors.fill: parent; radius: parent.radius
            color: "transparent"; border.width: 1; border.color: "#15191f"
            anchors.margins: 3
        }

        Item {
            id: home
            anchors.fill: parent
            visible: window.page === "home"
            property bool compactHeight: height < 690

            Text { anchors.top: parent.top; anchors.topMargin: 54; anchors.horizontalCenter: parent.horizontalCenter; text: "SPEECH TO TEXT"; color: "#96a0a7"; font.family: "Segoe UI"; font.pixelSize: 9; font.letterSpacing: 2 }
            Text { anchors.top: parent.top; anchors.topMargin: 78; anchors.horizontalCenter: parent.horizontalCenter; text: "Speech to Text"; color: "#f0f4f3"; font.family: "Segoe UI"; font.pixelSize: 22; font.bold: true }
            Text { anchors.top: parent.top; anchors.topMargin: 107; anchors.horizontalCenter: parent.horizontalCenter; text: "Dein persönliches Diktat"; color: "#b1b9bc"; font.family: "Segoe UI"; font.pixelSize: 11 }

            Rectangle {
                id: recordHalo
                width: home.compactHeight ? 160 : 190; height: width; radius: width / 2
                anchors.horizontalCenter: parent.horizontalCenter; anchors.top: parent.top; anchors.topMargin: home.compactHeight ? 125 : 145
                gradient: Gradient { GradientStop { position: 0; color: recording ? "#ff5a69" : "#a05cff" } GradientStop { position: .32; color: "#1e7b81" } GradientStop { position: 1; color: "#1a1d25" } }
                opacity: recording ? 1 : .75
                SequentialAnimation on opacity { running: recording; loops: Animation.Infinite; NumberAnimation { to: .62; duration: 760 } NumberAnimation { to: 1; duration: 760 } }
                layer.enabled: true
                layer.effect: DropShadow { horizontalOffset: 0; verticalOffset: 14; radius: 28; samples: 28; color: "#090d14" }
                Rectangle { anchors.centerIn: parent; width: parent.width - 16; height: width; radius: width / 2; color: "#101820"; border.color: "#465361"; border.width: 1 }
                Row {
                    anchors.centerIn: parent; spacing: 7
                    Repeater { model: 6
                        Rectangle { width: 4; height: [16,28,39,24,34,18][index]; radius: 2; anchors.verticalCenter: parent.verticalCenter; color: recording ? "#ffbdc4" : "#3dd6dc" }
                    }
                }
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: backend.toggle() }
            }

            Text { anchors.top: recordHalo.bottom; anchors.topMargin: 17; anchors.horizontalCenter: parent.horizontalCenter; text: recording ? "AUFNAHME LÄUFT" : "BEREIT"; color: recording ? "#ffb8c0" : "#7ee0d2"; font.family: "Segoe UI"; font.pixelSize: 10; font.bold: true; font.letterSpacing: 1.8 }
            Text { id: status; anchors.top: recordHalo.bottom; anchors.topMargin: 39; width: parent.width - 80; anchors.horizontalCenter: parent.horizontalCenter; horizontalAlignment: Text.AlignHCenter; text: "Klicke auf den Kreis oder drücke Strg + Leertaste"; color: "#b5bdc0"; font.family: "Segoe UI"; font.pixelSize: 11; wrapMode: Text.WordWrap }
            Rectangle { id: line; width: 190; height: 3; radius: 2; color: "#0c1117"; anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: navControls.top; anchors.bottomMargin: 34
                Rectangle { width: recording ? 142 : 74; height: parent.height; radius: 2; gradient: Gradient { GradientStop { position: 0; color: "#46d8dc" } GradientStop { position: 1; color: recording ? "#ff5869" : "#a06bff" } } Behavior on width { NumberAnimation { duration: 220 } } }
            }
            Text { anchors.top: line.bottom; anchors.topMargin: 9; anchors.horizontalCenter: parent.horizontalCenter; text: "GROQ · WHISPER LARGE-V3-TURBO"; color: "#929da2"; font.family: "Segoe UI"; font.pixelSize: 8; font.letterSpacing: 1.4 }

            Row { id: navControls; anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: dictionaryButton.top; anchors.bottomMargin: 14; spacing: 18
                Column { width: 86; spacing: 7
                    IconRoundButton { id: historyNavButton; anchors.horizontalCenter: parent.horizontalCenter; iconSource: "icons/clock-3.svg"; iconColor: "#8ce7f3"; width: 56; height: 56; onClicked: window.page = "history"; background: Rectangle { radius: 28; color: historyNavButton.hovered ? "#254a59" : "#193541"; border.color: "#5eb8cc"; border.width: 1 } }
                    Text { width: parent.width; text: "Verlauf"; horizontalAlignment: Text.AlignHCenter; color: "#c7e9ee"; font.pixelSize: 10; font.bold: true }
                }
                Column { width: 100; spacing: 7
                    IconRoundButton { id: recordNavButton; anchors.horizontalCenter: parent.horizontalCenter; iconSource: recording ? "icons/square.svg" : "icons/mic.svg"; iconColor: recording ? "#ffadb7" : "#53dce0"; width: 72; height: 72; onClicked: backend.toggle(); background: Rectangle { radius: 36; color: recordNavButton.hovered ? "#21343c" : "#18272e"; border.color: recording ? "#ff6978" : "#4bd0d5"; border.width: 2; layer.enabled: true; layer.effect: DropShadow { radius: 18; samples: 20; color: "#142b32" } } }
                    Text { width: parent.width; text: recording ? "Aufnahme stoppen" : "Aufnahme starten"; horizontalAlignment: Text.AlignHCenter; color: recording ? "#ffc2c9" : "#c9f1f2"; font.pixelSize: 10; font.bold: true }
                }
                Column { width: 86; spacing: 7
                    IconRoundButton { id: settingsNavButton; anchors.horizontalCenter: parent.horizontalCenter; iconSource: "icons/settings.svg"; iconColor: "#d7bcff"; width: 56; height: 56; onClicked: window.page = "settings"; background: Rectangle { radius: 28; color: settingsNavButton.hovered ? "#44345a" : "#302642"; border.color: "#9a7bc0"; border.width: 1 } }
                    Text { width: parent.width; text: "Einstellungen"; horizontalAlignment: Text.AlignHCenter; color: "#e1d1f3"; font.pixelSize: 10; font.bold: true }
                }
            }
            Button {
                id: dictionaryButton
                anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: transcriptCard.top; anchors.bottomMargin: 12
                width: 196; height: 40; text: "WÖRTERBUCH"
                onClicked: window.page = "dictionary"
                background: Rectangle { radius: 20; color: dictionaryButton.hovered ? "#294451" : "#1c313b"; border.color: "#527986"; border.width: 1 }
                contentItem: Item {
                    Row {
                        spacing: 8
                        anchors.centerIn: parent
                        Item {
                            width: 16; height: 16
                            Image { id: bookIcon; anchors.fill: parent; source: "icons/book-open.svg"; visible: false }
                            ColorOverlay { anchors.fill: parent; source: bookIcon; color: "#8fe2ed" }
                        }
                        Text { text: dictionaryButton.text; color: "#d7eef1"; font.family: "Segoe UI"; font.pixelSize: 10; font.bold: true; font.letterSpacing: 1.4; anchors.verticalCenter: parent.verticalCenter }
                    }
                }
            }
            Rectangle { id: transcriptCard; width: Math.min(parent.width - 48, 440); height: 88; radius: 16; color: "#15232b"; border.color: "#314852"; border.width: 1; opacity: transcript.text.length ? .98 : .72; anchors.bottom: parent.bottom; anchors.bottomMargin: 22; anchors.horizontalCenter: parent.horizontalCenter
                Text { id: transcript; anchors.fill: parent; anchors.margins: 16; text: "Die letzte Transkription erscheint hier."; color: "#dce7e7"; font.family: "Segoe UI"; font.pixelSize: 11; lineHeight: 1.2; wrapMode: Text.WordWrap; elide: Text.ElideRight }
                MouseArea { anchors.fill: parent; onClicked: if (transcript.text.length) backend.copy_text(transcript.text) }
            }
        }

        Item {
            id: onboarding
            anchors.fill: parent
            visible: window.page === "onboarding"
            Rectangle { anchors.fill: parent; radius: window.wideLayout ? 0 : 42; color: "#17232c" }
            Column {
                id: setupShell
                width: Math.min(parent.width - 64, 460)
                anchors.centerIn: parent
                spacing: 16
                Text { text: "SPEECH TO TEXT"; color: "#7edce8"; font.pixelSize: 10; font.bold: true; font.letterSpacing: 2 }
                Text { text: "Kurze Einrichtung"; color: "#f1f6f5"; font.pixelSize: 27; font.bold: true }
                Text { text: "Schritt " + (window.setupStep + 1) + " von 3"; color: "#9fafb2"; font.pixelSize: 11 }
                Rectangle { width: parent.width; height: 4; radius: 2; color: "#0f181e"
                    Rectangle { width: parent.width * ((window.setupStep + 1) / 3); height: parent.height; radius: 2; color: "#4bd0d5"; Behavior on width { NumberAnimation { duration: 180 } } }
                }
                StackLayout {
                    width: parent.width; height: 250; currentIndex: window.setupStep
                    Item {
                        Column { width: parent.width; spacing: 12
                            Text { text: "1. Mikrofon freigeben"; color: "#e6eeee"; font.pixelSize: 18; font.bold: true }
                            Text { width: parent.width; text: "Windows fragt beim ersten Zugriff möglicherweise nach einer Freigabe. Falls dein Mikrofon nicht erkannt wird, öffne die Windows-Einstellungen und aktiviere den Mikrofonzugriff für Desktop-Apps."; color: "#aab9bc"; font.pixelSize: 11; lineHeight: 1.25; wrapMode: Text.WordWrap }
                            Row { spacing: 9
                                Button { id: openMicSettings; text: "Mikrofon-Einstellungen"; height: 38; onClicked: backend.open_microphone_settings(); background: Rectangle { radius: 11; color: openMicSettings.hovered ? "#294451" : "#203541"; border.color: "#527986" } contentItem: Text { text: openMicSettings.text; color: "#d7eef1"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 10; font.bold: true } }
                                Button { id: testMic; text: "Mikrofon testen"; height: 38; onClicked: backend.test_microphone(); background: Rectangle { radius: 11; color: testMic.hovered ? "#4b7af0" : "#3866e8" } contentItem: Text { text: testMic.text; color: "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 10; font.bold: true } }
                            }
                            Text { width: parent.width; text: window.onboardingMessage || "Tipp: Sprich beim Test kurz in dein Mikrofon."; color: "#86d8bd"; font.pixelSize: 10; wrapMode: Text.WordWrap }
                        }
                    }
                    Item {
                        Column { width: parent.width; spacing: 12
                            Text { text: "2. Groq verbinden"; color: "#e6eeee"; font.pixelSize: 18; font.bold: true }
                            Text { width: parent.width; text: "Für schnelle und genaue Transkriptionen brauchst du einen eigenen Groq-API-Schlüssel. Er bleibt ausschließlich auf diesem PC und wird nie auf GitHub gespeichert."; color: "#aab9bc"; font.pixelSize: 11; lineHeight: 1.25; wrapMode: Text.WordWrap }
                            Button { id: openGroq; text: "Groq-Schlüssel erstellen"; width: 176; height: 38; onClicked: backend.open_groq_keys(); background: Rectangle { radius: 11; color: openGroq.hovered ? "#294451" : "#203541"; border.color: "#527986" } contentItem: Text { text: openGroq.text; color: "#d7eef1"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 10; font.bold: true } }
                            TextField { id: setupApiKey; width: parent.width; height: 42; echoMode: TextInput.Password; placeholderText: "Groq-API-Schlüssel hier einfügen"; color: "#ecf4f2"; placeholderTextColor: "#809095"; background: Rectangle { radius: 11; color: "#101a21"; border.color: "#45616b" } }
                            Text { text: "Du kannst diesen Schritt auch überspringen und später lokalen Whisper verwenden."; color: "#849599"; font.pixelSize: 10 }
                        }
                    }
                    Item {
                        Column { width: parent.width; spacing: 12
                            Text { text: "3. Bereit zum Diktieren"; color: "#e6eeee"; font.pixelSize: 18; font.bold: true }
                            Text { width: parent.width; text: "Wähle deinen Startmodus. Du kannst ihn später jederzeit unter Einstellungen ändern."; color: "#aab9bc"; font.pixelSize: 11; lineHeight: 1.25; wrapMode: Text.WordWrap }
                            ComboBox { id: setupSource; width: parent.width; height: 42; model: ["Groq (schnell & genau)", "Lokal (Whisper)"]; currentIndex: setupApiKey.text.length > 0 ? 0 : 1; background: Rectangle { radius: 11; color: "#101a21"; border.color: "#45616b" } contentItem: Text { leftPadding: 14; text: setupSource.displayText; color: "#eaf0ef"; verticalAlignment: Text.AlignVCenter } }
                            Rectangle { width: parent.width; height: 58; radius: 12; color: "#18312f"; border.color: "#397d72"
                                Text { anchors.fill: parent; anchors.margins: 12; text: "Fertig. Danach startest du Aufnahmen mit Strg + Leertaste, auch wenn die App minimiert ist."; color: "#bdebe0"; font.pixelSize: 10; wrapMode: Text.WordWrap; verticalAlignment: Text.AlignVCenter }
                            }
                        }
                    }
                }
                RowLayout { width: parent.width; spacing: 9
                    Button {
                        id: skipSetup; text: "Später einrichten"; visible: window.setupStep < 2; height: 40
                        onClicked: { backend.finish_onboarding(); window.page = "home" }
                        background: Rectangle { radius: 12; color: "transparent"; border.color: "#4b616a" }
                        contentItem: Text { text: skipSetup.text; color: "#b6c8cc"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 10; font.bold: true }
                    }
                    Item { width: 1; height: 1; Layout.fillWidth: true }
                    Button {
                        id: setupBack; text: "Zurück"; visible: window.setupStep > 0; height: 40
                        onClicked: window.setupStep -= 1
                        background: Rectangle { radius: 12; color: "#20313a"; border.color: "#4b616a" }
                        contentItem: Text { text: setupBack.text; color: "#cbd9da"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 10; font.bold: true }
                    }
                    Button {
                        id: setupNext; text: window.setupStep === 2 ? "Einrichtung abschließen" : "Weiter"; height: 40
                        onClicked: {
                            if (window.setupStep < 2)
                                window.setupStep += 1
                            else {
                                backend.complete_onboarding(setupSource.currentText, setupApiKey.text)
                                window.page = "home"
                            }
                        }
                        background: Rectangle { radius: 12; color: setupNext.hovered ? "#4b7af0" : "#3866e8" }
                        contentItem: Text { text: setupNext.text; color: "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 10; font.bold: true }
                    }
                }
            }
        }

        Item { id: secondary; anchors.fill: parent; visible: window.page === "history" || window.page === "dictionary" || window.page === "settings"
            Rectangle { anchors.fill: parent; radius: window.wideLayout ? 0 : 42; color: "#202a33" }
            Text { anchors.top: parent.top; anchors.topMargin: 50; anchors.horizontalCenter: parent.horizontalCenter; text: window.page === "history" ? "Verlauf" : window.page === "dictionary" ? "Wörterbuch" : "Einstellungen"; color: "#f2f4f2"; font.pixelSize: 25; font.bold: true; font.family: "Segoe UI" }
            IconRoundButton { id: backButton; anchors.left: parent.left; anchors.leftMargin: 28; anchors.top: parent.top; anchors.topMargin: 41; iconSource: "icons/chevron-left.svg"; width: 34; height: 34; onClicked: window.page = "home"; background: Rectangle { color: "transparent" } }
            Flickable {
                id: pageScroller
                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.bottom: parent.bottom
                anchors.margins: 32; anchors.topMargin: 105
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
                        color: parent.pressed ? "#77c6d5" : parent.hovered ? "#5b9dad" : "#466f7a"
                    }
                    background: Rectangle { color: "transparent" }
                }
                Column { id: pageContent; width: parent.width; spacing: 14
                    Repeater { model: window.page === "history" ? window.historyRows : []
                        Rectangle { width: pageContent.width; height: Math.max(198, historyText.implicitHeight + 154); radius: 16; color: "#17212a"; border.color: modelData.status === "fehlgeschlagen" ? "#ba5967" : "#354450"
                            property bool retrying: index === window.retryingHistoryIndex
                            property bool copied: false
                            property bool textExpanded: false
                            property string fullText: modelData.text || (modelData.status === "abgebrochen" ? "Aufnahme abgebrochen – noch nicht transkribiert." : "Transkription fehlgeschlagen.")
                            property bool hasLongText: fullText.length > 320
                            function previewText(value) {
                                return hasLongText && !textExpanded ? value.slice(0, 320).replace(/\s+$/, "") + " …" : value
                            }
                            function copyTranscript() {
                                if (modelData.status === "fertig" && backend.copy_text(modelData.text)) {
                                    copied = true
                                    copyFeedbackTimer.restart()
                                }
                            }
                            MouseArea { anchors.fill: parent; cursorShape: modelData.status === "fertig" ? Qt.PointingHandCursor : Qt.ArrowCursor; onClicked: parent.copyTranscript() }
                            Text { id: historyText; anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.leftMargin: 18; anchors.rightMargin: 18; anchors.topMargin: 17; text: parent.previewText(parent.fullText); wrapMode: Text.WordWrap; color: "#e1e7e6"; font.pixelSize: 12; lineHeight: 1.25; font.family: "Segoe UI" }
                            Text { anchors.left: parent.left; anchors.leftMargin: 18; anchors.bottom: parent.bottom; anchors.bottomMargin: modelData.status === "fertig" ? 100 : 57; text: new Date((modelData.at || 0) * 1000).toLocaleString(); color: "#8ca0a5"; font.pixelSize: 9 }
                            Text { anchors.right: parent.right; anchors.rightMargin: 18; anchors.bottom: parent.bottom; anchors.bottomMargin: modelData.status === "fertig" ? 100 : 57; text: modelData.status === "fertig" ? "FERTIG" : modelData.status === "abgebrochen" ? "ABGEBROCHEN" : "ERNEUT VERSUCHEN"; color: modelData.status === "fertig" ? "#72d6b1" : "#ffabb5"; font.pixelSize: 9; font.bold: true }
                            Button { id: copyHistoryButton; anchors.right: parent.right; anchors.rightMargin: 18; anchors.bottom: parent.bottom; anchors.bottomMargin: 51; width: 122; height: 32; visible: modelData.status === "fertig"; text: parent.copied ? "Kopiert" : "Kopieren"; onClicked: parent.copyTranscript(); background: Rectangle { radius: 10; color: copyHistoryButton.parent.copied ? "#238b69" : "#3866e8" } contentItem: Text { text: copyHistoryButton.text; color: "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 10; font.bold: true } }
                            Button { id: retryFinishedButton; anchors.right: parent.right; anchors.rightMargin: 18; anchors.bottom: parent.bottom; anchors.bottomMargin: 16; width: 122; height: 25; visible: modelData.status === "fertig" && !parent.retrying; text: "Neu transkribieren"; onClicked: backend.retry(index, backend.current_source()); background: Rectangle { radius: 9; color: "#243542"; border.color: "#526e7d" } contentItem: Text { text: retryFinishedButton.text; color: "#c9e0e4"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 9; font.bold: true } }
                            Button { id: moreHistoryButton; anchors.left: parent.left; anchors.leftMargin: 18; anchors.bottom: parent.bottom; anchors.bottomMargin: 16; width: 124; height: 32; visible: parent.hasLongText; text: parent.textExpanded ? "Weniger anzeigen" : "Mehr anzeigen"; onClicked: parent.textExpanded = !parent.textExpanded; background: Rectangle { radius: 10; color: "#202e39"; border.color: "#49626e" } contentItem: Text { text: moreHistoryButton.text; color: "#b9d3da"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 10; font.bold: true } }
                            Timer { id: copyFeedbackTimer; interval: 1800; repeat: false; onTriggered: parent.copied = false }
                            Row { anchors.right: parent.right; anchors.rightMargin: 18; anchors.bottom: parent.bottom; anchors.bottomMargin: 16; spacing: 8; visible: modelData.status !== "fertig" && !parent.retrying
                                ComboBox { id: retrySource; width: 145; height: 31; model: ["Groq (schnell & genau)", "Lokal (Whisper)"]; background: Rectangle { radius: 9; color: "#111a22"; border.color: "#3b4d58" } contentItem: Text { leftPadding: 9; text: retrySource.displayText; color: "#dfe7e5"; verticalAlignment: Text.AlignVCenter; font.pixelSize: 9 } }
                                Button { id: retryButton; text: "Erneut versuchen"; height: 31; onClicked: backend.retry(index, retrySource.currentText); background: Rectangle { radius: 9; color: "#3866e8" } contentItem: Text { text: retryButton.text; color: "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 9; font.bold: true } }
                            }
                            Row { anchors.right: parent.right; anchors.rightMargin: 18; anchors.bottom: parent.bottom; anchors.bottomMargin: 16; spacing: 9; visible: parent.retrying
                                BusyIndicator { running: parent.visible; width: 28; height: 28 }
                                Text { text: "Wird erneut versucht …"; color: "#a9c5ff"; font.pixelSize: 10; anchors.verticalCenter: parent.verticalCenter }
                            }
                        }
                    }
                    Button {
                        id: loadMoreHistoryButton
                        visible: window.page === "history" && window.historyHasMore
                        width: parent.width; height: 40
                        text: "Weitere " + Math.min(10, window.hiddenHistoryCount) + " laden (" + window.hiddenHistoryCount + " ältere)"
                        onClicked: backend.load_more_history()
                        background: Rectangle {
                            radius: 12
                            color: loadMoreHistoryButton.hovered ? "#294451" : "#203541"
                            border.color: "#527986"
                        }
                        contentItem: Text {
                            text: loadMoreHistoryButton.text; color: "#d7eef1"
                            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                            font.pixelSize: 11; font.bold: true
                        }
                    }
                    Column { visible: window.page === "dictionary"; width: parent.width; spacing: 10
                        Rectangle {
                            width: parent.width; height: visible ? 124 : 0; radius: 14
                            visible: window.correctionSuggestion.spoken !== undefined
                            color: "#213553"; border.color: "#5d8dff"
                            Column {
                                anchors.fill: parent; anchors.margins: 13; spacing: 7
                                Text { text: "KORREKTURVORSCHLAG"; color: "#9db9ff"; font.pixelSize: 9; font.bold: true; font.letterSpacing: 1.1 }
                                Text { text: "„" + (window.correctionSuggestion.spoken || "") + "“  →  „" + (window.correctionSuggestion.written || "") + "“"; color: "#f1f5ff"; font.pixelSize: 13; font.bold: true; elide: Text.ElideRight; width: parent.width }
                                Row { spacing: 8
                                    Button { id: acceptSuggestionButton; text: "Übernehmen"; height: 29; onClicked: backend.accept_suggestion(); background: Rectangle { radius: 8; color: "#3866e8" } contentItem: Text { text: acceptSuggestionButton.text; color: "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 10; font.bold: true } }
                                    Button { id: rejectSuggestionButton; text: "Verwerfen"; height: 29; onClicked: backend.reject_suggestion(); background: Rectangle { radius: 8; color: "#17212a"; border.color: "#526473" } contentItem: Text { text: rejectSuggestionButton.text; color: "#c9d3d6"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 10 } }
                                }
                            }
                        }
                        Text { text: "Eigene Schreibweise hinzufügen"; color: "#dce6e6"; font.pixelSize: 13; font.bold: true }
                        Text { text: "Gesprochenes Wort"; color: "#aab8bc"; font.pixelSize: 11 }
                        TextField { id: spoken; width: parent.width; placeholderText: "z. B. Asai"; color: "#eaf0ef"; placeholderTextColor: "#7b898e"; background: Rectangle { radius: 12; color: "#131c24"; border.color: "#3b4d58" } }
                        Text { text: "So schreiben"; color: "#aab8bc"; font.pixelSize: 11 }
                        TextField { id: written; width: parent.width; placeholderText: "z. B. Acai"; color: "#eaf0ef"; placeholderTextColor: "#7b898e"; background: Rectangle { radius: 12; color: "#131c24"; border.color: "#3b4d58" } }
                        Button { id: addRuleButton; text: "Regel hinzufügen"; width: parent.width; onClicked: { backend.add_rule(spoken.text, written.text); spoken.text=""; written.text="" } background: Rectangle { radius: 12; color: "#3866e8" } contentItem: Text { text: addRuleButton.text; color: "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.bold: true } }
                        Repeater { model: window.ruleRows
                            Rectangle { width: pageContent.width; height: 48; radius: 12; color: "#17212a"; Text { anchors.verticalCenter: parent.verticalCenter; anchors.left: parent.left; anchors.leftMargin: 15; text: modelData.spoken + "  →  " + modelData.written; color: "#e1e7e6"; font.pixelSize: 12 } Button { id: deleteRuleButton; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; text: "×"; onClicked: backend.delete_rule(modelData.spoken); background: Rectangle { color: "transparent" } contentItem: Text { text: deleteRuleButton.text; color: "#e88b95"; font.pixelSize: 20 } } }
                        }
                    }
                    Column { visible: window.page === "settings"; width: parent.width; spacing: 12
                        Text { text: "Transkriptionsmodus"; color: "#aab8bc"; font.pixelSize: 11 }
                        ComboBox { id: source; width: parent.width; model: ["Groq (schnell & genau)", "Lokal (Whisper)"]; currentIndex: backend.current_source() === "Lokal (Whisper)" ? 1 : 0; background: Rectangle { radius: 12; color: "#131c24"; border.color: "#3b4d58" } contentItem: Text { leftPadding: 14; text: source.displayText; color: "#eaf0ef"; verticalAlignment: Text.AlignVCenter } }
                        Text { text: "Groq API-Schlüssel"; color: "#aab8bc"; font.pixelSize: 11 }
                        TextField { id: apiKey; width: parent.width; text: backend.current_api_key(); echoMode: TextInput.Password; placeholderText: "Schlüssel einfügen"; color: "#eaf0ef"; placeholderTextColor: "#7b898e"; background: Rectangle { radius: 12; color: "#131c24"; border.color: "#3b4d58" } }
                        Button { id: saveButton; text: "Speichern"; width: parent.width; onClicked: backend.save_settings(source.currentText, apiKey.text); background: Rectangle { radius: 12; color: "#3866e8" } contentItem: Text { text: saveButton.text; color: "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.bold: true } }
                        Text { text: "Der Schlüssel bleibt nur auf diesem PC."; color: "#89979b"; font.pixelSize: 10 }
                        Rectangle { width: parent.width; height: 1; color: "#354450" }
                        Text { text: "Audio während der Aufnahme"; color: "#dce6e6"; font.pixelSize: 13; font.bold: true }
                        ComboBox {
                            id: audioDuckMode; width: parent.width
                            model: ["Aus", "Leiser – 30 %", "Leiser – 20 %", "Stumm"]
                            currentIndex: Math.max(0, model.indexOf(backend.audio_duck_mode()))
                            onActivated: backend.set_audio_duck_mode(currentText)
                            background: Rectangle { radius: 12; color: "#131c24"; border.color: "#3b4d58" }
                            contentItem: Text { leftPadding: 14; text: audioDuckMode.displayText; color: "#eaf0ef"; verticalAlignment: Text.AlignVCenter }
                        }
                        Text { width: parent.width; text: "Aus lässt die Lautstärke unverändert. „Leiser“ senkt die aktuelle Windows-Lautstärke nur während des Diktats; danach wird exakt der vorherige Wert wiederhergestellt."; color: "#89979b"; font.pixelSize: 10; wrapMode: Text.WordWrap }
                        Rectangle { width: parent.width; height: 1; color: "#354450" }
                        Rectangle { width: parent.width; height: 52; radius: 12; color: "#17212a"; border.color: "#3b4d58"
                            Text { anchors.left: parent.left; anchors.leftMargin: 14; anchors.verticalCenter: parent.verticalCenter; text: "Aus Korrekturen lernen"; color: "#dce6e6"; font.pixelSize: 13; font.bold: true }
                            Button { id: learningSwitch; anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter; width: 76; height: 30; checkable: true; checked: backend.learning_enabled(); text: checked ? "AN" : "AUS"; onToggled: backend.set_learning_enabled(checked); background: Rectangle { radius: 15; color: learningSwitch.checked ? "#238b69" : "#2b3943"; border.color: learningSwitch.checked ? "#5bd6ad" : "#566a75" } contentItem: Text { text: learningSwitch.text; color: "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 10; font.bold: true } }
                        }
                        Text { width: parent.width; text: "Nach einem Diktat prüft die App höchstens 90 Sekunden lang Änderungen im aktiven Textfeld. Sie speichert nichts automatisch – jede Regel muss von dir bestätigt werden."; color: "#89979b"; font.pixelSize: 10; wrapMode: Text.WordWrap }
                        Rectangle { width: parent.width; height: 1; color: "#354450" }
                        Rectangle { width: parent.width; height: 52; radius: 12; color: "#17212a"; border.color: "#3b4d58"
                            Text { anchors.left: parent.left; anchors.leftMargin: 14; anchors.right: mediaPauseSwitch.left; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter; text: "Wiedergabe beim Diktieren pausieren"; color: "#dce6e6"; font.pixelSize: 13; font.bold: true; elide: Text.ElideRight }
                            Button { id: mediaPauseSwitch; anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter; width: 76; height: 30; checkable: true; checked: backend.media_pause_enabled(); text: checked ? "AN" : "AUS"; onToggled: backend.set_media_pause_enabled(checked); background: Rectangle { radius: 15; color: mediaPauseSwitch.checked ? "#238b69" : "#2b3943"; border.color: mediaPauseSwitch.checked ? "#5bd6ad" : "#566a75" } contentItem: Text { text: mediaPauseSwitch.text; color: "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 10; font.bold: true } }
                        }
                        Text { width: parent.width; text: "Pausiert Musik oder Videos beim Start der Aufnahme und setzt dieselbe Wiedergabe beim Stoppen fort. Funktioniert mit Apps, die die Windows-Mediensteuerung unterstützen, z. B. Spotify oder Browser-Tabs."; color: "#89979b"; font.pixelSize: 10; wrapMode: Text.WordWrap }
                        Rectangle { width: parent.width; height: 1; color: "#354450" }
                        Text { text: "App-Updates"; color: "#dce6e6"; font.pixelSize: 13; font.bold: true }
                        Text { width: parent.width; text: window.updateStatus.message || "Update-Status wird geprüft …"; color: window.updateStatus.state === "available" ? "#9dc4ff" : window.updateStatus.state === "local_newer" ? "#f0c77a" : "#89979b"; font.pixelSize: 10; wrapMode: Text.WordWrap }
                        Row { spacing: 8
                            Button { id: checkUpdatesButton; text: "Nach Updates suchen"; height: 34; onClicked: backend.check_for_updates(); background: Rectangle { radius: 10; color: checkUpdatesButton.hovered ? "#294451" : "#203541"; border.color: "#527986" } contentItem: Text { text: checkUpdatesButton.text; color: "#d7eef1"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 10; font.bold: true } }
                            Button { id: installUpdateButton; text: "Jetzt aktualisieren"; height: 34; visible: window.updateStatus.state === "available"; onClicked: backend.install_update(); background: Rectangle { radius: 10; color: installUpdateButton.hovered ? "#4b7af0" : "#3866e8" } contentItem: Text { text: installUpdateButton.text; color: "white"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 10; font.bold: true } }
                        }
                        Button {
                            id: restartSetupButton; text: "Einrichtung erneut öffnen"; width: parent.width; height: 34
                            onClicked: { window.setupStep = 0; window.page = "onboarding" }
                            background: Rectangle { radius: 10; color: "transparent"; border.color: "#4b616a" }
                            contentItem: Text { text: restartSetupButton.text; color: "#b6c8cc"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 10; font.bold: true }
                        }
                    }
                }
            }
        }
    }
    onClosing: function(close) { close.accepted = false; backend.quit() }
}
