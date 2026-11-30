import QtQuick
import QtQuick.Layouts
import QtQuick.Shapes
import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.components as PC3
import org.kde.kirigami as Kirigami

PlasmoidItem {
    id: root

    // ── data from the fan-control daemon ──────────────────────────────
    readonly property string api: "http://127.0.0.1:" + Plasmoid.configuration.port
    property bool online: false
    property bool panic: false
    property real cpu: NaN
    property real gpu: NaN
    property real cpuW: NaN
    property real gpuW: NaN
    property string profileKey: ""
    property var profiles: []      // [{key, name}]; only reassigned when it changes
    property int firstRpm: -1      // first visible fan, for the panel
    // {name, rpm, pct, color, icon}. Updated in place on each poll so delegates are reused:
    // bars animate to the new value instead of being rebuilt from zero every second.
    ListModel { id: fanModel }
    property var cpuHist: []
    property var gpuHist: []

    readonly property bool inPanel: Plasmoid.formFactor === PlasmaCore.Types.Horizontal
                                    || Plasmoid.formFactor === PlasmaCore.Types.Vertical
    readonly property var curveColors: ({ cpu: "#4f86e6", gpu: "#2eb88a", ram: "#b56ee6", pump: "#e8913a", "case": "#e7578a" })
    readonly property color hot: "#ef5f5f"
    readonly property color warm: "#f0a83a"

    function tempColor(v, fallback) { return v >= 90 ? hot : v >= 80 ? warm : fallback }
    function fmt(v) { return isNaN(v) ? "–" : Math.round(v) + "°" }

    function refresh() {
        const x = new XMLHttpRequest()
        x.onreadystatechange = function () {
            if (x.readyState !== XMLHttpRequest.DONE) return
            if (x.status === 200) {
                try { parse(JSON.parse(x.responseText)); online = true } catch (e) { online = false }
            } else {
                online = false
            }
        }
        x.open("GET", api + "/api/state")
        x.send()
    }

    function setProfile(key) {
        const x = new XMLHttpRequest()
        x.open("POST", api + "/api/profile")
        x.setRequestHeader("Content-Type", "application/json")
        x.setRequestHeader("X-Client", "plasmoid")
        x.onreadystatechange = function () { if (x.readyState === XMLHttpRequest.DONE) refresh() }
        x.send(JSON.stringify({ name: key }))
    }

    function parse(s) {
        const cfg = s.config, names = cfg.names || {}, hidden = cfg.hidden || []
        const sensor = (pred) => s.sensors.find(pred)
        const primary = s.primary || {}
        const c = sensor(t => t.id === primary.cpu) || sensor(t => t.chip === "k10temp" && t.label === "Tctl")
                  || sensor(t => ["k10temp", "coretemp", "zenpower"].includes(t.chip))
        // NVIDIA core or AMD edge temp, chosen by the daemon (integrated GPUs without a fan are never picked)
        const g = sensor(t => t.id === primary.gpu) || sensor(t => t.chip === "nvidia")
        cpu = c && c.value !== null ? c.value : NaN
        gpu = g && g.value !== null ? g.value : NaN
        cpuW = s.power && s.power.cpu != null ? s.power.cpu : NaN
        gpuW = s.power && s.power.gpu0 != null ? s.power.gpu0 : NaN
        panic = s.panic
        profileKey = cfg.active_profile || ""
        const profs = Object.keys(cfg.profiles || {}).map(k => ({ key: k, name: cfg.profiles[k].name }))
        if (JSON.stringify(profs) !== JSON.stringify(profiles)) profiles = profs
        cpuHist = cpuHist.concat([cpu]).slice(-60)
        gpuHist = gpuHist.concat([gpu]).slice(-60)

        const out = []
        let gpuShown = false
        for (const ctl of s.controls) {
            if (hidden.includes(ctl.id)) continue
            const cc = (cfg.controls || {})[ctl.id] || { mode: "auto" }
            const gpuFan = ctl.kind === "nvidia" || ctl.kind === "amdgpu"
            if (gpuFan) { if (gpuShown) continue; gpuShown = true }
            const pairId = (cfg.pairs || {})[ctl.id] || ctl.fan_guess
            const fan = s.fans.find(f => f.id === pairId)
            const name = gpuFan ? "GPU fans" : (names[ctl.id] || ctl.label)
            out.push({
                name: name,
                rpm: fan && fan.rpm !== null ? fan.rpm : -1,
                pct: ctl.percent === null ? 0 : ctl.percent,
                color: curveColors[cc.mode === "curve" ? cc.curve : ""] || Kirigami.Theme.disabledTextColor,
                icon: /pump/i.test(name) ? "drop" : gpuFan ? "gpu" : "fan"
            })
        }
        syncFans(out)
    }

    function syncFans(rows) {
        for (let i = 0; i < rows.length; i++) {
            if (i < fanModel.count) fanModel.set(i, rows[i])
            else fanModel.append(rows[i])
        }
        if (fanModel.count > rows.length) fanModel.remove(rows.length, fanModel.count - rows.length)
        firstRpm = rows.length ? rows[0].rpm : -1
    }

    Timer {
        interval: Math.max(1, Plasmoid.configuration.interval) * 1000
        running: true; repeat: true; triggeredOnStart: true
        onTriggered: root.refresh()
    }

    Plasmoid.backgroundHints: PlasmaCore.Types.DefaultBackground | PlasmaCore.Types.ConfigurableBackground
    Plasmoid.icon: "temperature-normal"
    toolTipMainText: "Fan Control"
    toolTipSubText: !online ? i18n("Fan control daemon is not running")
                    : i18n("CPU %1 · GPU %2 · %3 profile", fmt(cpu), fmt(gpu), (profiles.find(p => p.key === profileKey) || { name: "" }).name)
    preferredRepresentation: inPanel ? compactRepresentation : fullRepresentation

    // ── small reusable pieces ─────────────────────────────────────────
    component MaskIcon: Kirigami.Icon {
        property string name
        source: Qt.resolvedUrl("../icons/" + name + ".svg")
        isMask: true
        color: Kirigami.Theme.textColor
    }

    component Gauge: Item {
        id: gauge
        property real value: 0
        property real maximum: 100
        property color color: "#4f86e6"
        implicitWidth: Kirigami.Units.gridUnit * 3
        implicitHeight: implicitWidth
        Behavior on value { NumberAnimation { duration: 500; easing.type: Easing.OutCubic } }
        Shape {
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.alpha(Kirigami.Theme.textColor, 0.1)
                strokeWidth: 5; fillColor: "transparent"; capStyle: ShapePath.RoundCap
                PathAngleArc { centerX: gauge.width / 2; centerY: gauge.height / 2; radiusX: gauge.width / 2 - 4; radiusY: gauge.height / 2 - 4; startAngle: 135; sweepAngle: 270 }
            }
            ShapePath {
                strokeColor: gauge.color
                strokeWidth: 5; fillColor: "transparent"; capStyle: ShapePath.RoundCap
                PathAngleArc {
                    centerX: gauge.width / 2; centerY: gauge.height / 2; radiusX: gauge.width / 2 - 4; radiusY: gauge.height / 2 - 4; startAngle: 135
                    sweepAngle: 270 * Math.max(0.001, Math.min(1, (isNaN(gauge.value) ? 0 : gauge.value) / gauge.maximum))
                }
            }
        }
    }

    component Spark: Canvas {
        property var points: []
        property color color: "#4f86e6"
        onPointsChanged: requestPaint()
        onWidthChanged: requestPaint()
        onPaint: {
            const ctx = getContext("2d")
            ctx.reset()
            const v = points.filter(p => !isNaN(p))
            if (v.length < 2) return
            let lo = Math.min(...v), hi = Math.max(...v)
            if (hi - lo < 6) { const m = (hi + lo) / 2; lo = m - 3; hi = m + 3 }
            const xy = v.map((p, i) => [i / (v.length - 1) * width, height - 2 - (p - lo) / (hi - lo) * (height - 5)])
            const grad = ctx.createLinearGradient(0, 0, 0, height)
            grad.addColorStop(0, Qt.alpha(color, 0.3)); grad.addColorStop(1, Qt.alpha(color, 0))
            ctx.beginPath(); ctx.moveTo(xy[0][0], height)
            xy.forEach(p => ctx.lineTo(p[0], p[1]))
            ctx.lineTo(width, height); ctx.closePath(); ctx.fillStyle = grad; ctx.fill()
            ctx.beginPath(); xy.forEach((p, i) => i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1]))
            ctx.strokeStyle = color; ctx.lineWidth = 1.75; ctx.stroke()
        }
    }

    component TempTile: Rectangle {
        id: tile
        property string label
        property string iconName
        property real temp: NaN
        property real watts: NaN
        property color accent
        radius: Kirigami.Units.cornerRadius * 2
        color: Qt.alpha(Kirigami.Theme.textColor, 0.04)
        border.color: Qt.alpha(Kirigami.Theme.textColor, 0.07)
        implicitHeight: row.implicitHeight + Kirigami.Units.largeSpacing * 2
        RowLayout {
            id: row
            anchors.fill: parent
            anchors.margins: Kirigami.Units.largeSpacing
            spacing: Kirigami.Units.largeSpacing
            Gauge { value: tile.temp; color: root.tempColor(tile.temp, tile.accent) }
            ColumnLayout {
                spacing: 0
                PC3.Label { text: tile.label; opacity: 0.6; font.pointSize: Kirigami.Theme.smallFont.pointSize }
                PC3.Label { text: root.fmt(tile.temp); font.pointSize: Kirigami.Theme.defaultFont.pointSize * 1.6; font.weight: Font.DemiBold }
                PC3.Label {
                    visible: !isNaN(tile.watts)
                    text: Math.round(tile.watts) + " W"
                    opacity: 0.6; font.pointSize: Kirigami.Theme.smallFont.pointSize
                }
            }
        }
    }

    // ── panel: "⌂ 46°  ▭ 42°" ─────────────────────────────────────────
    compactRepresentation: MouseArea {
        id: compact
        readonly property bool vertical: Plasmoid.formFactor === PlasmaCore.Types.Vertical
        Layout.minimumWidth: vertical ? -1 : grid.implicitWidth + Kirigami.Units.smallSpacing * 2
        Layout.minimumHeight: vertical ? grid.implicitHeight : -1
        hoverEnabled: true
        onClicked: root.expanded = !root.expanded

        GridLayout {
            id: grid
            anchors.centerIn: parent
            flow: compact.vertical ? GridLayout.TopToBottom : GridLayout.LeftToRight
            columnSpacing: Kirigami.Units.largeSpacing
            rowSpacing: Kirigami.Units.smallSpacing
            Repeater {
                model: ["cpu", "gpu"]
                delegate: RowLayout {
                    readonly property real temp: modelData === "cpu" ? root.cpu : root.gpu
                    spacing: Kirigami.Units.smallSpacing
                    MaskIcon { name: modelData; Layout.preferredWidth: Kirigami.Units.iconSizes.small; Layout.preferredHeight: width; opacity: 0.75 }
                    PC3.Label { text: root.fmt(parent.temp); color: root.tempColor(parent.temp, Kirigami.Theme.textColor); font.weight: Font.DemiBold; font.features: { "tnum": 1 } }
                }
            }
            RowLayout {
                visible: Plasmoid.configuration.showRpmInPanel && fanModel.count > 0
                spacing: Kirigami.Units.smallSpacing
                MaskIcon { name: "fan"; Layout.preferredWidth: Kirigami.Units.iconSizes.small; Layout.preferredHeight: width; opacity: 0.6 }
                PC3.Label { text: Math.max(0, root.firstRpm); opacity: 0.75; font.features: { "tnum": 1 } }
            }
        }
        Rectangle {
            visible: root.panic
            anchors { right: parent.right; top: parent.top; margins: 2 }
            width: 6; height: 6; radius: 3; color: root.hot
        }
    }

    // ── desktop card / compact tile / panel popup ─────────────────────
    fullRepresentation: Item {
        id: full
        readonly property bool tile: !root.inPanel && Plasmoid.configuration.style === "compact"
        Layout.preferredWidth: Kirigami.Units.gridUnit * (tile ? 11 : 17)
        Layout.preferredHeight: col.implicitHeight + Kirigami.Units.largeSpacing * 2
        Layout.minimumHeight: col.implicitHeight + Kirigami.Units.largeSpacing * 2
        Layout.minimumWidth: Kirigami.Units.gridUnit * 10

        ColumnLayout {
            id: col
            anchors.fill: parent
            anchors.margins: Kirigami.Units.largeSpacing
            spacing: Kirigami.Units.largeSpacing

            RowLayout {
                Layout.fillWidth: true
                MaskIcon { name: "fan"; visible: !full.tile; Layout.preferredWidth: Kirigami.Units.iconSizes.small; Layout.preferredHeight: width }
                PC3.Label {
                    text: full.tile ? i18n("Temps") : "Fan Control"
                    font.weight: full.tile ? Font.Normal : Font.DemiBold
                    opacity: full.tile ? 0.6 : 1
                    Layout.fillWidth: true
                }
                PC3.Label {
                    text: root.panic ? i18n("PANIC") : (root.profiles.find(p => p.key === root.profileKey) || { name: "" }).name
                    color: root.panic ? root.hot : Kirigami.Theme.textColor
                    opacity: root.panic ? 1 : 0.6
                    font.pointSize: Kirigami.Theme.smallFont.pointSize
                }
            }

            PC3.Label {
                visible: !root.online
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                opacity: 0.7
                text: i18n("Can't reach the fan control daemon on port %1. Is fan-control.service running?", Plasmoid.configuration.port)
            }

            // compact tile: two big numbers + sparkline
            ColumnLayout {
                visible: root.online && full.tile
                Layout.fillWidth: true
                spacing: Kirigami.Units.smallSpacing
                RowLayout {
                    Layout.fillWidth: true
                    Repeater {
                        model: ["CPU", "GPU"]
                        delegate: ColumnLayout {
                            readonly property real temp: modelData === "CPU" ? root.cpu : root.gpu
                            Layout.fillWidth: true
                            spacing: 0
                            PC3.Label { text: modelData; opacity: 0.6; font.pointSize: Kirigami.Theme.smallFont.pointSize }
                            PC3.Label { text: root.fmt(parent.temp); color: root.tempColor(parent.temp, Kirigami.Theme.textColor); font.pointSize: Kirigami.Theme.defaultFont.pointSize * 1.8; font.weight: Font.DemiBold }
                        }
                    }
                }
                Spark { Layout.fillWidth: true; Layout.preferredHeight: Kirigami.Units.gridUnit * 1.6; points: root.cpuHist; color: "#4f86e6" }
            }

            // card: gauges + fans
            GridLayout {
                visible: root.online && !full.tile
                Layout.fillWidth: true
                columns: 2
                columnSpacing: Kirigami.Units.smallSpacing
                TempTile { Layout.fillWidth: true; label: "CPU"; temp: root.cpu; watts: root.cpuW; accent: "#4f86e6" }
                TempTile { Layout.fillWidth: true; label: "GPU"; temp: root.gpu; watts: root.gpuW; accent: "#2eb88a" }
            }

            ColumnLayout {
                visible: root.online && !full.tile && Plasmoid.configuration.showFans
                Layout.fillWidth: true
                spacing: Kirigami.Units.smallSpacing
                Repeater {
                    model: fanModel
                    delegate: ColumnLayout {
                        id: fanRow
                        required property string name
                        required property int rpm
                        required property real pct
                        required property color color
                        required property string icon
                        Layout.fillWidth: true
                        spacing: 2
                        RowLayout {
                            Layout.fillWidth: true
                            MaskIcon {
                                name: fanRow.icon; opacity: 0.7
                                Layout.preferredWidth: Kirigami.Units.iconSizes.small * 0.85; Layout.preferredHeight: width
                                RotationAnimation on rotation {
                                    running: fanRow.icon === "fan" && fanRow.rpm > 0
                                    from: 0; to: 360; loops: Animation.Infinite
                                    duration: Math.max(350, 3000 - fanRow.pct * 25)
                                }
                            }
                            PC3.Label { text: fanRow.name; Layout.fillWidth: true; elide: Text.ElideRight; font.pointSize: Kirigami.Theme.smallFont.pointSize }
                            PC3.Label {
                                text: fanRow.rpm > 0 ? fanRow.rpm + " rpm" : fanRow.rpm === 0 ? i18n("stopped") : "–"
                                opacity: 0.6; font.pointSize: Kirigami.Theme.smallFont.pointSize; font.features: { "tnum": 1 }
                            }
                        }
                        Rectangle {
                            Layout.fillWidth: true
                            Layout.leftMargin: Kirigami.Units.iconSizes.small * 0.85 + Kirigami.Units.smallSpacing
                            implicitHeight: 3; radius: 2
                            color: Qt.alpha(Kirigami.Theme.textColor, 0.08)
                            Rectangle {
                                height: parent.height; radius: 2; color: fanRow.color
                                width: parent.width * Math.min(1, fanRow.pct / 100)
                                Behavior on width { NumberAnimation { duration: 500; easing.type: Easing.OutCubic } }
                            }
                        }
                    }
                }
            }

            // profile switcher (popup from the panel, and on the desktop card)
            RowLayout {
                visible: root.online && root.profiles.length > 0 && !full.tile
                Layout.fillWidth: true
                spacing: 2
                Repeater {
                    model: root.profiles
                    delegate: PC3.Button {
                        Layout.fillWidth: true
                        text: modelData.name
                        checkable: true
                        checked: modelData.key === root.profileKey
                        flat: !checked
                        font.pointSize: Kirigami.Theme.smallFont.pointSize
                        onClicked: root.setProfile(modelData.key)
                    }
                }
            }
        }
    }
}
