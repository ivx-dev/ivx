// FIXTURE: M0 SITL cockpit window. A 1280 x 400 main display above two
// simulated rotary displays and the simulator controls. Not ivx-hmi product UI.
import QtQuick
import QtQuick.Window

Window {
    id: root
    objectName: "cockpit"
    width: 1280; height: 780
    visible: true
    color: "#07090b"
    title: "IVX SITL cockpit · M0 host · SIMULATOR"

    property var v: sim.view
    property var req: v.request
    function mhz(hz) { return (hz / 1e6).toFixed(1) + " MHz" }
    function line(e) {
        return "t=" + e.t + "  " + e.event + "  " + JSON.stringify(e.result)
    }

    component Btn: Rectangle {
        id: btn
        property string label: ""
        property bool on: false
        signal clicked()
        width: Math.max(86, txt.implicitWidth + 18); height: 28; radius: 4
        color: on ? "#2e5e73" : (area.pressed ? "#26323a" : "#182128")
        border.color: on ? "#4fc3f7" : "#2c3a44"
        Text { id: txt; anchors.centerIn: parent; text: btn.label; color: "#d7e3ea"; font.pixelSize: 12 }
        MouseArea { id: area; anchors.fill: parent; onClicked: btn.clicked() }
    }

    Item {
        id: keys
        anchors.fill: parent
        focus: true
        Keys.onPressed: function(event) {
            var k = event.key
            if (event.isAutoRepeat && (k === Qt.Key_S || k === Qt.Key_K)) { event.accepted = true; return }
            if ((event.modifiers & Qt.ControlModifier) && k === Qt.Key_Q) Qt.quit()
            else if ((event.modifiers & Qt.ControlModifier) && k === Qt.Key_R) sim.reset()
            else if (k === Qt.Key_Escape) Qt.quit()
            else if (k === Qt.Key_Backspace) sim.reset()
            else if (k === Qt.Key_A) { sim.turn("left", -1); leftDial.pulse(-1) }
            else if (k === Qt.Key_D) { sim.turn("left", 1); leftDial.pulse(1) }
            else if (k === Qt.Key_J) { sim.turn("right", -1); rightDial.pulse(-1) }
            else if (k === Qt.Key_L) { sim.turn("right", 1); rightDial.pulse(1) }
            else if (k === Qt.Key_S) sim.press("left")
            else if (k === Qt.Key_K) sim.press("right")
            else if (k === Qt.Key_N) sim.request("map")
            else if (k === Qt.Key_R) sim.request("radio")
            else if (k === Qt.Key_T) sim.toggleDelay()
            else if (k === Qt.Key_G) sim.deliver()
            else if (k === Qt.Key_U) sim.repeat()
            else if (k === Qt.Key_F) sim.toggleWithhold()
            else if (k === Qt.Key_E) sim.receipt()
            else if (k === Qt.Key_V) sim.advance()
            else if (k === Qt.Key_1) sim.setProvider("confirm")
            else if (k === Qt.Key_2) sim.setProvider("ack-confirm")
            else if (k === Qt.Key_3) sim.setProvider("ack-only")
            else if (k === Qt.Key_4) sim.setProvider("silent")
            else return
            event.accepted = true
        }
        Keys.onReleased: function(event) {
            if (event.isAutoRepeat) return
            if (event.key === Qt.Key_S) sim.release("left")
            else if (event.key === Qt.Key_K) sim.release("right")
        }
    }

    // ------------------------------------------------ 1280 x 400 main display
    Rectangle {
        id: display
        objectName: "mainDisplay"
        width: 1280; height: 400
        color: "#0d1216"
        border.color: "#22303a"

        Rectangle {
            width: parent.width; height: 34; color: "#111a20"
            Text { x: 14; anchors.verticalCenter: parent.verticalCenter
                   text: "IVX · M0 host SITL · virtual clock " + v.now + " ns"
                   color: "#9fb3c0"; font.pixelSize: 13 }
            Text { objectName: "foreground"
                   anchors.centerIn: parent
                   text: "Foreground: " + (v.foreground === "map" ? "Navigation (map)" : "FM radio")
                   color: "white"; font.pixelSize: 14; font.bold: true }
            Rectangle {
                anchors.right: parent.right; anchors.rightMargin: 12; anchors.verticalCenter: parent.verticalCenter
                width: 96; height: 22; radius: 3; color: "#5d3b00"
                Text { anchors.centerIn: parent; text: "SIMULATOR"; color: "#ffcc80"; font.pixelSize: 12; font.bold: true }
            }
        }

        // Native application region.
        Item {
            id: app
            x: 0; y: 34; width: 860; height: 366

            Item {  // FM radio card: confirmed state only from the service mirror.
                anchors.fill: parent
                visible: v.foreground === "radio"
                Text { x: 40; y: 28; text: "FM RADIO"; color: "#4fc3f7"; font.pixelSize: 16; font.bold: true }
                Text { objectName: "confirmedFrequency"
                       x: 40; y: 60
                       text: v.confirmedKnown ? mhz(v.confirmedHz) : "— unknown —"
                       color: v.confirmedKnown ? "white" : "#ef9a9a"; font.pixelSize: 84; font.bold: true }
                Text { x: 44; y: 170
                       text: v.confirmedKnown
                             ? "Confirmed · state revision " + v.confirmedRevision + (v.confirmedFresh ? "" : " · stale")
                             : "Effect unknown until a fresh snapshot"
                       color: "#9fb3c0"; font.pixelSize: 16 }
                Rectangle {
                    objectName: "requestPanel"
                    x: 40; y: 214; width: 780; height: 110; radius: 6
                    color: "#121b21"; border.color: req.pending ? "#ffb74d" : "#22303a"
                    visible: req.id > 0
                    Column {
                        x: 18; y: 12; spacing: 6
                        Text { objectName: "requestPhase"
                               text: "Request #" + req.id + " → " + mhz(req.hz) + " · " + req.phase
                               color: req.phase === "CONFIRMED" ? "#81c784"
                                    : req.phase === "UNCONFIRMED" ? "#ef9a9a" : "#ffb74d"
                               font.pixelSize: 20; font.bold: true }
                        Text { text: req.phase === "DISPATCHED" ? "Pending: sent to the radio service, no receipt yet"
                                   : req.phase === "ACKNOWLEDGED" ? "Receipt without effect: the confirmed frequency above is unchanged"
                                   : req.phase === "CONFIRMED" ? "Effect confirmed with evidence; display follows the new state revision"
                                   : req.phase === "UNCONFIRMED" ? "Deadline passed without evidence: effect unknown"
                                   : ""
                               color: "#c8d6df"; font.pixelSize: 15 }
                        Text { text: "Radio provider (fixture): " + v.provider
                               color: "#6f8796"; font.pixelSize: 13 }
                    }
                }
            }

            Item {  // Map placeholder: no map assets in M0.
                anchors.fill: parent
                visible: v.foreground === "map"
                Grid {
                    anchors.fill: parent; anchors.margins: 20
                    columns: 16; rows: 7
                    Repeater { model: 112
                        Rectangle { width: 51; height: 46; color: "transparent"; border.color: "#1d2b33" } }
                }
                Rectangle {
                    anchors.centerIn: parent
                    width: 60 + 30 * Math.max(0, v.zoom + 2); height: width; radius: width / 2
                    color: "transparent"; border.color: "#81c784"; border.width: 2
                }
                Text { objectName: "zoomLevel"
                       x: 40; y: 28; text: "MAP PLACEHOLDER · zoom level " + v.zoom
                       color: "#81c784"; font.pixelSize: 22; font.bold: true }
                Text { x: 40; y: 62; text: "Map camera fixture counts ZoomStep messages only"
                       color: "#9fb3c0"; font.pixelSize: 14 }
            }
        }

        // Binding and activity status (right region of the panel).
        Rectangle {
            x: 860; y: 34; width: 420; height: 366; color: "#0a0f12"; border.color: "#1b252c"
            Column {
                x: 20; y: 18; spacing: 9; width: 380
                Text { text: "RIGHT DIAL BINDING (L8 → L7 → face)"; color: "#4fc3f7"; font.pixelSize: 14; font.bold: true }
                Text { objectName: "activeBinding"
                       text: v.activeRevision ? "Active  " + v.activeMode + "  r" + v.activeRevision + "  · cut ≤ " + v.cut
                                              : "Active  none (barrier: no routing)"
                       color: v.activeRevision ? "white" : "#ef9a9a"; font.pixelSize: 16 }
                Text { text: v.offerRevision ? "Offered " + v.offerMode + "  r" + v.offerRevision
                                               + (v.withhold ? "  · receipt WITHHELD" : "  · awaiting face receipt")
                                             : "Offered —"
                       color: v.offerRevision ? "#ffb74d" : "#6f8796"; font.pixelSize: 15 }
                Text { text: v.deferredRevision ? "Deferred " + v.deferredMode + "  r" + v.deferredRevision + "  · until gesture ends"
                                                : "Deferred —"
                       color: v.deferredRevision ? "#ffb74d" : "#6f8796"; font.pixelSize: 15 }
                Text { text: "Held gesture: " + (v.held ? "yes" : "no") + "   Face shows: " + v.face.mode + " r" + v.face.revision
                       color: "#c8d6df"; font.pixelSize: 14 }
                Text { text: "In transit (delayed turns): " + (v.inTransit.length ? v.inTransit.join(", ") : "none")
                              + (v.delay ? "   · DELAY ON" : "")
                       color: v.inTransit.length ? "#ffb74d" : "#6f8796"; font.pixelSize: 14 }
                Text { objectName: "counts"
                       text: "tune " + v.counts.tune + " · zoom " + v.counts.zoom + " · blocked " + v.counts.blocked
                             + " · denied " + v.counts.denied + " · probe " + v.counts.probe
                       color: "#c8d6df"; font.pixelSize: 14 }
                Text { width: 380; wrapMode: Text.WordWrap
                       text: "Left dial: no binding in M0 (input probe). Nina, audio, phone and vehicle are not part of this loop."
                       color: "#6f8796"; font.pixelSize: 12 }
            }
        }
    }

    // ------------------------------------------- dials and simulator controls
    Dial {
        id: leftDial
        side: "left"; x: 20; y: 420
        accent: "#b0bec5"
        title: "LEFT · input probe"
        mode: "Σ " + v.leftTotal
        detail: "no binding"
        pressed: v.leftPressed
        sequence: v.leftSequence
    }
    Dial {
        id: rightDial
        side: "right"; x: 1000; y: 420
        accent: v.face.mode === "MAP_ZOOM" ? "#81c784" : "#4fc3f7"
        title: "RIGHT · face r" + v.face.revision
        mode: v.face.mode === "MAP_ZOOM" ? "ZOOM" : "FM"
        detail: v.face.mode === "MAP_ZOOM" ? "level " + v.zoom
                : (v.confirmedKnown ? mhz(v.confirmedHz) : "unknown")
        pending: v.offerRevision ? "→ " + v.offerMode + " r" + v.offerRevision + " pending"
               : (v.deferredRevision ? "→ " + v.deferredMode + " r" + v.deferredRevision + " deferred" : "")
        pressed: v.rightPressed
        sequence: v.rightSequence
    }

    Column {
        x: 300; y: 414; width: 680; spacing: 6
        Flow {
            width: parent.width; spacing: 6
            Btn { label: "N · Navigation"; on: v.foreground === "map"; onClicked: sim.request("map") }
            Btn { label: "R · Radio"; on: v.foreground === "radio"; onClicked: sim.request("radio") }
            Btn { label: "T · Delay turns"; on: v.delay; onClicked: sim.toggleDelay() }
            Btn { label: "G · Deliver delayed"; onClicked: sim.deliver() }
            Btn { label: "U · Repeat turn"; onClicked: sim.repeat() }
            Btn { label: "F · Withhold receipt"; on: v.withhold; onClicked: sim.toggleWithhold() }
            Btn { label: "E · Send receipt"; onClicked: sim.receipt() }
            Btn { label: "1 · Confirm"; on: v.provider === "confirm"; onClicked: sim.setProvider("confirm") }
            Btn { label: "2 · Ack, then confirm"; on: v.provider === "ack-confirm"; onClicked: sim.setProvider("ack-confirm") }
            Btn { label: "3 · Ack only"; on: v.provider === "ack-only"; onClicked: sim.setProvider("ack-only") }
            Btn { label: "4 · Silent"; on: v.provider === "silent"; onClicked: sim.setProvider("silent") }
            Btn { label: "V · Clock +100 ns"; onClicked: sim.advance() }
            Btn { label: "⌫ · Reset"; onClicked: sim.reset() }
            Btn { label: "Esc · Exit"; onClicked: Qt.quit() }
        }
        Rectangle {
            width: parent.width; height: 236; color: "#0b1013"; border.color: "#1b252c"
            Column {
                objectName: "eventLog"
                x: 10; y: 6; spacing: 1
                Text { text: "TRACE (newest last)"; color: "#4fc3f7"; font.pixelSize: 12; font.bold: true }
                Repeater {
                    model: v.log
                    Text { text: root.line(modelData); color: "#c8d6df"; font.family: "monospace"; font.pixelSize: 12
                           width: 660; elide: Text.ElideRight }
                }
            }
        }
    }
}
