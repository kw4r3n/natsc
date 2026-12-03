import QtQuick
import QtQuick.Controls

Rectangle {
    id: panel
    width: 272
    height: content.implicitHeight + 24
    color: "#1c2530"
    radius: 9
    focus: true
    Keys.onUpPressed: candidates.move(-1)
    Keys.onDownPressed: candidates.move(1)
    Keys.onReturnPressed: candidates.commit()
    Keys.onEnterPressed: candidates.commit()
    Keys.onEscapePressed: candidates.cancel()
    Keys.onPressed: event => {
        if (event.key === Qt.Key_PageUp || event.key === Qt.Key_PageDown) {
            candidates.page(event.key === Qt.Key_PageUp ? -1 : 1)
            event.accepted = true
        } else if (event.key >= Qt.Key_1 && event.key <= Qt.Key_5) {
            candidates.choose(event.key - Qt.Key_1)
            event.accepted = true
        }
    }
    Column {
        id: content
        x: 12; y: 12
        width: parent.width - 24
        spacing: 8
        Text {
            leftPadding: 8
            height: 32
            text: "こうしょう"
            color: "#b0c0d1"
            font: Qt.application.font
            verticalAlignment: Text.AlignVCenter
        }
        Rectangle { width: parent.width; height: 1; color: "#344455" }
        Column {
            width: parent.width
            spacing: 4
            Repeater {
                model: candidates.entries
                delegate: Rectangle {
                    required property int index
                    required property string modelData
                    width: content.width; height: 40
                    radius: 6
                    color: candidates.selected === index ? "#2f6fa6" : rowMouse.containsMouse ? "#293847" : "transparent"
                    Text {
                        x: 12
                        anchors.verticalCenter: parent.verticalCenter
                        text: index + 1
                        color: candidates.selected === index ? "#ffffff" : "#b0c0d1"
                        font: Qt.application.font
                    }
                    Text {
                        x: 44
                        anchors.verticalCenter: parent.verticalCenter
                        text: modelData
                        color: candidates.selected === index ? "#ffffff" : "#edf2f7"
                        font.family: Qt.application.font.family
                        font.pointSize: Qt.application.font.pointSize + 3
                    }
                    MouseArea {
                        id: rowMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        onClicked: candidates.choose(index)
                    }
                }
            }
        }
        Row {
            width: parent.width
            spacing: 4
            Button {
                text: "前へ"; width: 68; height: 32
                enabled: candidates.hasPrevious
                onClicked: candidates.page(-1)
                contentItem: Text { text: parent.text; color: parent.enabled ? "#edf2f7" : "#b0c0d1"; opacity: parent.enabled ? 1 : 0.55; font: Qt.application.font; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                background: Rectangle { radius: 4; color: parent.down ? "#2f6fa6" : parent.hovered ? "#344455" : "#293847"; border.width: parent.visualFocus ? 2 : 0; border.color: "#b0c0d1" }
            }
            Text { width: 104; height: 32; text: candidates.position; color: "#b0c0d1"; font: Qt.application.font; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            Button {
                text: "次へ"; width: 68; height: 32
                enabled: candidates.hasNext
                onClicked: candidates.page(1)
                contentItem: Text { text: parent.text; color: parent.enabled ? "#edf2f7" : "#b0c0d1"; opacity: parent.enabled ? 1 : 0.55; font: Qt.application.font; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                background: Rectangle { radius: 4; color: parent.down ? "#2f6fa6" : parent.hovered ? "#344455" : "#293847"; border.width: parent.visualFocus ? 2 : 0; border.color: "#b0c0d1" }
            }
        }
    }
}
