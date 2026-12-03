import QtQuick
import QtQuick.Controls

Rectangle {
    id: panel
    width: candidates.panelWidth * uiScale
    height: Math.min((content.implicitHeight + contentMargin * 2) * uiScale, heightLimit)
    color: "#1c2530"
    radius: 9 * uiScale
    property real uiScale: candidates.uiScale
    property int heightLimit: candidates.heightLimit
    property string selectedWord: candidates.selected >= 0 ? candidates.entries[candidates.selected] : ""
    property string selectedComment: candidates.selected >= 0 ? candidates.comments[candidates.selected] : ""
    property bool tinyViewport: heightLimit / uiScale < 120
    property real contentMargin: tinyViewport ? 3 : 12
    property bool compactViewport: heightLimit / uiScale < 280
    property bool descriptionScrollable: candidates.hasDetails && detailScroll.height > 0
        && detailScroll.contentHeight > detailScroll.height
    function scrollToSelected() {
        const maxY = Math.max(0, candidateScroll.contentHeight - candidateScroll.height)
        let y = Math.max(0, Math.min(maxY, candidateScroll.contentY))
        const top = Math.max(0, candidates.selected) * 44
        if (top < y)
            y = top
        else if (top + 40 > y + candidateScroll.height)
            y = top + 40 - candidateScroll.height
        candidateScroll.contentY = Math.max(0, Math.min(maxY, y))
    }
    Connections {
        target: candidates
        function onScrollDescriptionRequested(delta) {
            if (panel.descriptionScrollable)
                detailScroll.contentY = Math.max(0, Math.min(detailScroll.contentHeight - detailScroll.height,
                    detailScroll.contentY + delta * detailScroll.height))
        }
        function onUpdated() { Qt.callLater(panel.scrollToSelected) }
    }
    property int selectedIndex: candidates.selected
    onSelectedIndexChanged: Qt.callLater(panel.scrollToSelected)
    clip: true
    Column {
        id: content
        x: panel.contentMargin * panel.uiScale; y: panel.contentMargin * panel.uiScale
        scale: panel.uiScale
        transformOrigin: Item.TopLeft
        width: panel.width / panel.uiScale - panel.contentMargin * 2
        spacing: panel.tinyViewport ? 2 : 8
        Text {
            id: reading
            leftPadding: 8
            height: 32
            text: candidates.reading
            textFormat: Text.PlainText
            width: parent.width
            elide: Text.ElideRight
            visible: !panel.compactViewport && text.length > 0
            color: "#b0c0d1"
            font: Qt.application.font
            verticalAlignment: Text.AlignVCenter
        }
        Rectangle { visible: reading.visible; width: parent.width; height: 1; color: "#344455" }
        Row {
            id: middle
            width: parent.width
            spacing: 8
            height: Math.min(Math.max(rows.implicitHeight, details.hasDescription ? Math.min(detailText.implicitHeight + 24, 220) : 0),
                Math.max(0, panel.heightLimit / panel.uiScale - panel.contentMargin * 2
                    - (reading.visible ? reading.height + 1 + content.spacing * 2 : 0)
                    - (auxiliary.visible ? auxiliary.height + content.spacing : 0)
                    - (paging.visible ? paging.height + content.spacing : 0)))
        Flickable {
            id: candidateScroll
            objectName: "candidateScroll"
            width: candidates.hasDetails ? Math.floor((parent.width - parent.spacing) * (candidates.candidateWidth - 24) / (candidates.candidateWidth - 24 + candidates.descriptionWidth)) : parent.width
            height: parent.height
            contentWidth: width
            contentHeight: rows.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            WheelHandler {
                target: null
                onWheel: function(event) {
                    const delta = event.pixelDelta.y || event.angleDelta.y / 3
                    candidateScroll.contentY = Math.max(0, Math.min(candidateScroll.contentHeight - candidateScroll.height,
                        candidateScroll.contentY - delta / panel.uiScale))
                    event.accepted = true
                }
            }
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
        Column {
            id: rows
            width: parent.width
            spacing: 4
            Repeater {
                model: candidates.entries
                delegate: Rectangle {
                    required property int index
                    required property string modelData
                    width: candidateScroll.width; height: 40
                    radius: 6
                    color: candidates.selected === index ? "#2f6fa6" : rowMouse.containsMouse ? "#293847" : "transparent"
                    Text {
                        x: 12
                        anchors.verticalCenter: parent.verticalCenter
                        text: candidates.labels[index]
                        textFormat: Text.PlainText
                        width: 30
                        elide: Text.ElideRight
                        color: candidates.selected === index ? "#ffffff" : "#b0c0d1"
                        font: Qt.application.font
                    }
                    Text {
                        objectName: "candidateWord"
                        x: 44
                        y: (parent.height - height) / 2
                        width: parent.width - 56
                        textFormat: Text.PlainText
                        elide: Text.ElideMiddle
                        text: modelData
                        maximumLineCount: 1
                        wrapMode: Text.NoWrap
                        color: candidates.selected === index ? "#ffffff" : "#edf2f7"
                        font.family: Qt.application.font.family
                        font.pointSize: Qt.application.font.pointSize + 3
                    }
                    ToolTip.visible: rowMouse.containsMouse
                    ToolTip.delay: 600
                    ToolTip.text: modelData + (candidates.comments[index].length ? "\n" + candidates.comments[index] : "")
                    MouseArea {
                        id: rowMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        onClicked: candidates.choose(index)
                    }
                }
            }
        }
        }
        Rectangle {
            id: details
            objectName: "candidateDetails"
            visible: candidates.hasDetails
            width: visible ? parent.width - candidateScroll.width - parent.spacing : 0
            height: parent.height
            property bool hasDescription: candidates.hasDetails
            color: hasDescription ? "#293847" : "transparent"
            radius: 6
            Flickable {
                id: detailScroll
                objectName: "descriptionScroll"
                visible: details.hasDescription
                anchors.fill: parent
                anchors.margins: Math.min(12, details.height / 4)
                anchors.bottomMargin: descriptionHint.visible ? descriptionHint.height + 16 : Math.min(12, details.height / 4)
                clip: true
                contentWidth: width
                contentHeight: detailText.implicitHeight
                boundsBehavior: Flickable.StopAtBounds
                WheelHandler {
                    target: null
                    onWheel: function(event) {
                        const delta = event.pixelDelta.y || event.angleDelta.y / 3
                        detailScroll.contentY = Math.max(0, Math.min(detailScroll.contentHeight - detailScroll.height,
                            detailScroll.contentY - delta / panel.uiScale))
                        event.accepted = true
                    }
                }
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                Text {
                    id: detailText
                    objectName: "descriptionText"
                    width: parent.width - 12
                    text: panel.selectedWord + (panel.selectedComment.length ? "\n\n" + panel.selectedComment : "")
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    color: "#edf2f7"
                    font: Qt.application.font
                    onTextChanged: detailScroll.contentY = 0
                }
            }
            Text {
                id: descriptionHint
                objectName: "descriptionHint"
                x: 12
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 8
                width: parent.width - 24
                visible: candidates.hasDetails && details.height >= 100
                    && detailText.implicitHeight > details.height - 24
                text: candidates.japaneseUi ? "説明: Ctrl+Alt+\nPageUp / PageDown" : "Scroll: Ctrl+Alt+\nPageUp / PageDown"
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                color: "#b0c0d1"
                font: Qt.application.font
            }
        }
        }
        Text {
            id: auxiliary
            width: parent.width
            text: candidates.auxiliary
            textFormat: Text.PlainText
            visible: !panel.compactViewport && text.length > 0
            color: "#b0c0d1"
            font: Qt.application.font
            wrapMode: Text.Wrap
        }
        Row {
            id: paging
            objectName: "candidatePaging"
            property real controlHeight: panel.tinyViewport ? 20 : 32
            property real buttonWidth: Math.min(68, Math.max(0, (width - spacing * 2) / 3))
            visible: candidates.hasPrevious || candidates.hasNext
            width: candidateScroll.width
            spacing: 4
            Button {
                text: candidates.japaneseUi ? "前へ" : "Previous"; width: paging.buttonWidth; height: paging.controlHeight
                enabled: candidates.hasPrevious
                onClicked: candidates.page(-1)
                contentItem: Text { text: parent.text; elide: Text.ElideRight; color: parent.enabled ? "#edf2f7" : "#b0c0d1"; opacity: parent.enabled ? 1 : 0.55; font: Qt.application.font; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                background: Rectangle { radius: 4; color: parent.down ? "#2f6fa6" : parent.hovered ? "#344455" : "#293847"; border.width: parent.visualFocus ? 2 : 0; border.color: "#b0c0d1" }
            }
            Text { width: Math.max(0, paging.width - paging.buttonWidth * 2 - paging.spacing * 2); height: paging.controlHeight; text: candidates.pageText; elide: Text.ElideRight; color: "#b0c0d1"; font: Qt.application.font; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            Button {
                text: candidates.japaneseUi ? "次へ" : "Next"; width: paging.buttonWidth; height: paging.controlHeight
                enabled: candidates.hasNext
                onClicked: candidates.page(1)
                contentItem: Text { text: parent.text; elide: Text.ElideRight; color: parent.enabled ? "#edf2f7" : "#b0c0d1"; opacity: parent.enabled ? 1 : 0.55; font: Qt.application.font; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                background: Rectangle { radius: 4; color: parent.down ? "#2f6fa6" : parent.hovered ? "#344455" : "#293847"; border.width: parent.visualFocus ? 2 : 0; border.color: "#b0c0d1" }
            }
        }
    }
}
