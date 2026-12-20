// FIXTURE: one simulated 240 x 240 rotary display with its encoder and button.
import QtQuick

Item {
    id: dial
    property string side: "right"
    property string title: ""
    property string mode: ""
    property string detail: ""
    property string pending: ""
    property bool pressed: false
    property int sequence: 0
    property color accent: "#4fc3f7"
    property int angle: 0
    width: 260; height: 300

    function pulse(direction) {
        angle += 15 * direction
        flash.restart()
    }

    Rectangle {
        id: face
        objectName: dial.side + "Face"
        width: 240; height: 240; radius: 120
        anchors.horizontalCenter: parent.horizontalCenter
        color: dial.pressed ? "#1b2a33" : "#10161b"
        border.width: dial.pressed ? 8 : 4
        border.color: dial.accent

        Rectangle {  // detent marker
            width: 6; height: 22; radius: 3; color: dial.accent
            x: parent.width / 2 - 3; y: 6
            transform: Rotation { origin.x: 3; origin.y: 114; angle: dial.angle }
        }
        Rectangle {
            id: glow
            anchors.fill: parent; radius: 120; color: dial.accent; opacity: 0
            SequentialAnimation on opacity {
                id: flash; running: false
                NumberAnimation { to: 0.35; duration: 40 }
                NumberAnimation { to: 0; duration: 220 }
            }
        }
        Column {
            anchors.centerIn: parent
            spacing: 4
            width: 180
            Text { width: parent.width; horizontalAlignment: Text.AlignHCenter
                   text: dial.title; color: "#9fb3c0"; font.pixelSize: 13 }
            Text { objectName: dial.side + "Mode"
                   width: parent.width; horizontalAlignment: Text.AlignHCenter
                   text: dial.mode; color: "white"; font.pixelSize: 26; font.bold: true }
            Text { width: parent.width; horizontalAlignment: Text.AlignHCenter
                   text: dial.detail; color: "#c8d6df"; font.pixelSize: 13; wrapMode: Text.WordWrap }
            Text { width: parent.width; horizontalAlignment: Text.AlignHCenter
                   visible: dial.pending.length > 0
                   text: dial.pending; color: "#ffb74d"; font.pixelSize: 13; wrapMode: Text.WordWrap }
            Text { width: parent.width; horizontalAlignment: Text.AlignHCenter
                   text: "seq " + dial.sequence + (dial.pressed ? " · PRESSED" : "")
                   color: dial.pressed ? dial.accent : "#6f8796"; font.pixelSize: 12 }
        }
        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.LeftButton
            property int carry: 0
            onPressed: sim.press(dial.side)
            onReleased: sim.release(dial.side)
            onWheel: function(wheel) {
                carry += wheel.angleDelta.y
                while (Math.abs(carry) >= 120) {
                    var step = carry > 0 ? 1 : -1
                    carry -= 120 * step
                    sim.turn(dial.side, step)
                    dial.pulse(step)
                }
            }
        }
    }
    Text {
        anchors.top: face.bottom; anchors.topMargin: 10
        anchors.horizontalCenter: parent.horizontalCenter
        text: dial.side === "left" ? "wheel · A / D turn · hold S" : "wheel · J / L turn · hold K"
        color: "#6f8796"; font.pixelSize: 12
    }
}
