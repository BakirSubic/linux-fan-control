import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami
import org.kde.kcmutils as KCM

KCM.SimpleKCM {
    property string cfg_style
    property alias cfg_showFans: showFans.checked
    property alias cfg_showRpmInPanel: showRpm.checked
    property alias cfg_interval: interval.value
    property alias cfg_port: port.value

    Kirigami.FormLayout {
        QQC2.ComboBox {
            id: styleBox
            Kirigami.FormData.label: i18n("Desktop style:")
            textRole: "text"
            valueRole: "value"
            model: [{ text: i18n("Card (gauges + fans)"), value: "card" }, { text: i18n("Compact tile"), value: "compact" }]
            Component.onCompleted: currentIndex = indexOfValue(cfg_style)
            onActivated: cfg_style = currentValue
        }
        QQC2.CheckBox { id: showFans; text: i18n("Show fan speeds") }
        QQC2.CheckBox { id: showRpm; text: i18n("Show the first fan's RPM in the panel") }
        QQC2.SpinBox { id: interval; Kirigami.FormData.label: i18n("Refresh every (seconds):"); from: 1; to: 10 }
        QQC2.SpinBox { id: port; Kirigami.FormData.label: i18n("Daemon port:"); from: 1; to: 65535 }
    }
}
