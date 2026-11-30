/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#include "settingsdialog.h"

#include <algorithm>

#include <QCheckBox>
#include <QClipboard>
#include <QComboBox>
#include <QCoreApplication>
#include <QCursor>
#include <QDBusPendingReply>
#include <QDialogButtonBox>
#include <QDir>
#include <QFileDialog>
#include <QFormLayout>
#include <QFrame>
#include <QGuiApplication>
#include <QHeaderView>
#include <QHostAddress>
#include <QHBoxLayout>
#include <QIcon>
#include <QKeySequenceEdit>
#include <QLabel>
#include <QLineEdit>
#include <QMessageBox>
#include <QNetworkInterface>
#include <QPixmap>
#include <QPushButton>
#include <QAbstractItemView>
#include <QScreen>
#include <QScrollArea>
#include <QScopedValueRollback>
#include <QSettings>
#include <QSizePolicy>
#include <QStackedWidget>
#include <QStandardPaths>
#include <QStyle>
#include <QTableWidget>
#include <QTemporaryFile>
#include <QTimer>
#include <QVBoxLayout>
#include <QXmlStreamReader>

#include "dbusinterfaces/dbusinterfaces.h"
#include "wifiqrcode.h"

#ifdef Q_OS_WIN
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <Windows.h>
#include <iphlpapi.h>
#include <wlanapi.h>
#endif

namespace
{
struct LocalNetworkSnapshot {
    bool adapterFound = false;
    bool connected = false;
    QString adapterName;
    QString ssid;
    QString ipv4;
    QString downloadLinkSpeed;
    QString uploadLinkSpeed;
};

struct WifiCredentials {
    QString ssid;
    QString password;
    QString securityType;
    bool hidden = false;
    QString error;
};

#ifdef Q_OS_WIN
struct NativeWifiConnection {
    bool connected = false;
    GUID interfaceGuid{};
    QString ssid;
    QString profileName;
    qulonglong receiveBitsPerSecond = 0;
    qulonglong transmitBitsPerSecond = 0;
    QString error;
};

NativeWifiConnection nativeWifiConnection()
{
    NativeWifiConnection result;
    HANDLE client = nullptr;
    DWORD negotiatedVersion = 0;
    DWORD status = WlanOpenHandle(WLAN_API_VERSION_2_0, nullptr, &negotiatedVersion, &client);
    if (status != ERROR_SUCCESS) {
        result.error = QStringLiteral("无法访问 Windows 无线网络服务（错误 %1）").arg(status);
        return result;
    }

    PWLAN_INTERFACE_INFO_LIST interfaces = nullptr;
    status = WlanEnumInterfaces(client, nullptr, &interfaces);
    if (status != ERROR_SUCCESS || interfaces == nullptr) {
        result.error = QStringLiteral("无法读取无线网卡（错误 %1）").arg(status);
        WlanCloseHandle(client, nullptr);
        return result;
    }

    for (DWORD index = 0; index < interfaces->dwNumberOfItems; ++index) {
        const WLAN_INTERFACE_INFO &interface = interfaces->InterfaceInfo[index];
        DWORD dataSize = 0;
        WLAN_OPCODE_VALUE_TYPE opcodeType{};
        PWLAN_CONNECTION_ATTRIBUTES attributes = nullptr;
        status = WlanQueryInterface(client,
                                    &interface.InterfaceGuid,
                                    wlan_intf_opcode_current_connection,
                                    nullptr,
                                    &dataSize,
                                    reinterpret_cast<PVOID *>(&attributes),
                                    &opcodeType);
        if (status != ERROR_SUCCESS || attributes == nullptr || attributes->isState != wlan_interface_state_connected) {
            if (attributes) {
                WlanFreeMemory(attributes);
            }
            continue;
        }
        const DOT11_SSID &dot11Ssid = attributes->wlanAssociationAttributes.dot11Ssid;
        result.connected = true;
        result.interfaceGuid = interface.InterfaceGuid;
        result.ssid = QString::fromUtf8(reinterpret_cast<const char *>(dot11Ssid.ucSSID), int(dot11Ssid.uSSIDLength));
        result.profileName = QString::fromWCharArray(attributes->strProfileName);
        result.receiveBitsPerSecond = qulonglong(attributes->wlanAssociationAttributes.ulRxRate) * 1000ULL;
        result.transmitBitsPerSecond = qulonglong(attributes->wlanAssociationAttributes.ulTxRate) * 1000ULL;
        WlanFreeMemory(attributes);
        break;
    }
    WlanFreeMemory(interfaces);
    WlanCloseHandle(client, nullptr);
    if (!result.connected && result.error.isEmpty()) {
        result.error = QStringLiteral("当前没有已连接的无线网络");
    }
    return result;
}
#endif

bool looksLikeWireless(const QNetworkInterface &interface)
{
    if (interface.type() == QNetworkInterface::Wifi) {
        return true;
    }
    const QString description = (interface.humanReadableName() + QLatin1Char(' ') + interface.name()).toLower();
    return description.contains(QStringLiteral("wi-fi")) || description.contains(QStringLiteral("wifi"))
        || description.contains(QStringLiteral("wlan")) || description.contains(QStringLiteral("wireless"));
}

QString readableLinkSpeed(qulonglong bitsPerSecond)
{
    if (bitsPerSecond == 0) {
        return QStringLiteral("暂不可用");
    }
    const double mbps = double(bitsPerSecond) / 1000000.0;
    if (mbps >= 1000.0) {
        return QStringLiteral("%1 Gbps").arg(mbps / 1000.0, 0, 'f', mbps >= 10000.0 ? 0 : 1);
    }
    return QStringLiteral("%1 Mbps").arg(mbps, 0, 'f', mbps >= 100.0 ? 0 : 1);
}

LocalNetworkSnapshot localNetworkSnapshot()
{
    LocalNetworkSnapshot best;
    int bestScore = -1;
    for (const QNetworkInterface &interface : QNetworkInterface::allInterfaces()) {
        if (!looksLikeWireless(interface)) {
            continue;
        }

        const bool qtConnected = interface.flags().testFlag(QNetworkInterface::IsUp)
            && interface.flags().testFlag(QNetworkInterface::IsRunning);
        QString ipv4;
        for (const QNetworkAddressEntry &entry : interface.addressEntries()) {
            const QHostAddress address = entry.ip();
            if (address.protocol() != QAbstractSocket::IPv4Protocol || address.isLoopback()) {
                continue;
            }
            const quint32 value = address.toIPv4Address();
            if ((value & 0xFFFF0000u) == 0xA9FE0000u) {
                continue;
            }
            ipv4 = address.toString();
            break;
        }

        bool connected = qtConnected;
        QString downloadLinkSpeed = QStringLiteral("暂不可用");
        QString uploadLinkSpeed = QStringLiteral("暂不可用");
#ifdef Q_OS_WIN
        MIB_IFROW row{};
        row.dwIndex = interface.index();
        if (GetIfEntry(&row) == NO_ERROR) {
            connected = row.dwOperStatus == IF_OPER_STATUS_OPERATIONAL;
            downloadLinkSpeed = readableLinkSpeed(row.dwSpeed);
            uploadLinkSpeed = downloadLinkSpeed;
        }
#endif
        const int score = (connected ? 4 : 0) + (!ipv4.isEmpty() ? 2 : 0) + (interface.type() == QNetworkInterface::Wifi ? 1 : 0);
        if (score <= bestScore) {
            continue;
        }
        bestScore = score;
        best.adapterFound = true;
        best.connected = connected;
        best.adapterName = interface.humanReadableName().trimmed();
        best.ipv4 = ipv4;
        best.downloadLinkSpeed = connected ? downloadLinkSpeed : QStringLiteral("—");
        best.uploadLinkSpeed = connected ? uploadLinkSpeed : QStringLiteral("—");
    }
#ifdef Q_OS_WIN
    const NativeWifiConnection native = nativeWifiConnection();
    if (native.connected) {
        best.adapterFound = true;
        best.connected = true;
        best.ssid = native.ssid;
        best.downloadLinkSpeed = readableLinkSpeed(native.receiveBitsPerSecond);
        best.uploadLinkSpeed = readableLinkSpeed(native.transmitBitsPerSecond);
    }
#endif
    return best;
}

WifiCredentials currentWifiCredentials()
{
    WifiCredentials result;
#ifdef Q_OS_WIN
    const NativeWifiConnection connection = nativeWifiConnection();
    if (!connection.connected) {
        result.error = connection.error;
        return result;
    }
    result.ssid = connection.ssid;

    HANDLE client = nullptr;
    DWORD negotiatedVersion = 0;
    DWORD status = WlanOpenHandle(WLAN_API_VERSION_2_0, nullptr, &negotiatedVersion, &client);
    if (status != ERROR_SUCCESS) {
        result.error = QStringLiteral("无法访问 Windows 无线网络服务（错误 %1）").arg(status);
        return result;
    }

    LPWSTR profileXml = nullptr;
    DWORD flags = WLAN_PROFILE_GET_PLAINTEXT_KEY;
    DWORD grantedAccess = 0;
    status = WlanGetProfile(client,
                            &connection.interfaceGuid,
                            reinterpret_cast<LPCWSTR>(connection.profileName.utf16()),
                            nullptr,
                            &profileXml,
                            &flags,
                            &grantedAccess);
    if (status != ERROR_SUCCESS || profileXml == nullptr) {
        result.error = status == ERROR_ACCESS_DENIED
            ? QStringLiteral("Windows 不允许读取已保存的无线密码。请在“隐私和安全性 → 位置”中允许桌面应用访问位置后重试。")
            : QStringLiteral("无法读取此无线网络的保存信息（错误 %1）").arg(status);
        if (profileXml) {
            WlanFreeMemory(profileXml);
        }
        WlanCloseHandle(client, nullptr);
        return result;
    }

    QString authentication;
    QString encryption;
    QXmlStreamReader xml(QString::fromWCharArray(profileXml));
    while (!xml.atEnd()) {
        xml.readNext();
        if (!xml.isStartElement()) {
            continue;
        }
        const QStringView name = xml.name();
        if (name == QLatin1String("authentication")) {
            authentication = xml.readElementText();
        } else if (name == QLatin1String("encryption")) {
            encryption = xml.readElementText();
        } else if (name == QLatin1String("keyMaterial")) {
            result.password = xml.readElementText();
        } else if (name == QLatin1String("nonBroadcast")) {
            result.hidden = xml.readElementText().compare(QStringLiteral("true"), Qt::CaseInsensitive) == 0;
        }
    }
    WlanFreeMemory(profileXml);
    WlanCloseHandle(client, nullptr);
    if (xml.hasError()) {
        result.error = QStringLiteral("无线网络配置无法解析");
        return result;
    }

    if (authentication.compare(QStringLiteral("open"), Qt::CaseInsensitive) == 0 && result.password.isEmpty()) {
        result.securityType = QStringLiteral("nopass");
    } else if (encryption.contains(QStringLiteral("WEP"), Qt::CaseInsensitive)) {
        result.securityType = QStringLiteral("WEP");
    } else if (!result.password.isEmpty()) {
        result.securityType = QStringLiteral("WPA");
    } else {
        result.error = QStringLiteral("此网络使用企业认证或不可导出的凭据，无法生成密码二维码");
    }
#else
    result.error = QStringLiteral("当前系统暂不支持读取无线网络密码");
#endif
    return result;
}

QComboBox *createActionCombo(QWidget *parent, const QString &selectedAction)
{
    auto combo = new QComboBox(parent);
    combo->addItem(QStringLiteral("发送剪贴板（文字或图片）"), QStringLiteral("clipboard"));
    combo->addItem(QStringLiteral("发送已复制文件"), QStringLiteral("copied-files"));
    combo->addItem(QStringLiteral("整屏截图并发送"), QStringLiteral("full-screen"));
    combo->addItem(QStringLiteral("框选区域截图并发送"), QStringLiteral("region"));
    const int selected = combo->findData(selectedAction);
    combo->setCurrentIndex(selected >= 0 ? selected : 0);
    combo->setMinimumHeight(36);
    return combo;
}
}

SettingsDialog::SettingsDialog(HotkeyManager *hotkeyManager, QWidget *parent)
    : QDialog(parent)
    , m_hotkeyManager(hotkeyManager)
    , m_pages(new QStackedWidget(this))
    , m_devicesNav(new QPushButton(QStringLiteral("设备与发送"), this))
    , m_shortcutsNav(new QPushButton(QStringLiteral("快捷键"), this))
    , m_settingsNav(new QPushButton(QStringLiteral("设置"), this))
    , m_deviceCombo(new QComboBox(this))
    , m_manualAddress(new QLineEdit(this))
    , m_discoveryFeedback(new QLabel(this))
    , m_connectionDot(new QLabel(QStringLiteral("●"), this))
    , m_connectionSummary(new QLabel(this))
    , m_wifiName(new QLabel(this))
    , m_wifiStatus(new QLabel(this))
    , m_downloadLinkSpeed(new QLabel(this))
    , m_uploadLinkSpeed(new QLabel(this))
    , m_localIp(new QLabel(this))
    , m_connectedPeopleLayout(nullptr)
    , m_nearbyDevicesLayout(nullptr)
    , m_mappingHint(new QLabel(this))
    , m_mappingTable(new QTableWidget(this))
    , m_senderName(new QLineEdit(this))
    , m_receiveDirectory(new QLineEdit(this))
    , m_autoStart(new QCheckBox(QStringLiteral("随计算机开机启动"), this))
    , m_stabilityEnhancement(new QCheckBox(QStringLiteral("主动增强连接稳定性（推荐）"), this))
    , m_diagnosticsEnabled(new QCheckBox(QStringLiteral("启用详细诊断采集（出现问题时开启）"), this))
{
    setObjectName(QStringLiteral("settingsDialog"));
    setWindowTitle(QStringLiteral("WiFi速传"));
    setWindowIcon(QIcon::fromTheme(QStringLiteral("wifispeedtransfer")));
    setWindowFlag(Qt::WindowContextHelpButtonHint, false);
    QScreen *screen = QGuiApplication::screenAt(QCursor::pos());
    if (!screen) {
        screen = QGuiApplication::primaryScreen();
    }
    const QSize available = screen ? screen->availableGeometry().size() : QSize(1024, 768);
    resize(QSize(1060, 740).boundedTo(available - QSize(40, 64)));
    setMinimumSize(std::max(720, std::min(860, available.width() - 40)),
                   std::max(520, std::min(620, available.height() - 64)));

    auto root = new QHBoxLayout(this);
    root->setContentsMargins(0, 0, 0, 0);
    root->setSpacing(0);

    auto sidebar = new QWidget(this);
    sidebar->setObjectName(QStringLiteral("sidebar"));
    sidebar->setFixedWidth(222);
    auto sidebarLayout = new QVBoxLayout(sidebar);
    sidebarLayout->setContentsMargins(18, 24, 18, 18);
    sidebarLayout->setSpacing(8);

    auto brandRow = new QHBoxLayout;
    brandRow->setSpacing(11);
    auto brandMark = new QLabel(sidebar);
    brandMark->setObjectName(QStringLiteral("brandMark"));
    brandMark->setFixedSize(42, 42);
    brandMark->setAlignment(Qt::AlignCenter);
    brandMark->setPixmap(QPixmap(QStringLiteral(":/branding/wifispeedtransfer-logo.png")).scaled(42, 42, Qt::KeepAspectRatio, Qt::SmoothTransformation));
    brandMark->setAccessibleName(QStringLiteral("WiFi速传 Logo"));
    auto brandText = new QVBoxLayout;
    brandText->setSpacing(1);
    auto appName = new QLabel(QStringLiteral("WiFi速传"), sidebar);
    appName->setObjectName(QStringLiteral("appName"));
    auto appTagline = new QLabel(QStringLiteral("局域网可靠传输"), sidebar);
    appTagline->setObjectName(QStringLiteral("appTagline"));
    brandText->addWidget(appName);
    brandText->addWidget(appTagline);
    brandRow->addWidget(brandMark);
    brandRow->addLayout(brandText, 1);
    sidebarLayout->addLayout(brandRow);
    sidebarLayout->addSpacing(26);

    const QList<QPushButton *> navButtons = {m_devicesNav, m_shortcutsNav, m_settingsNav};
    for (QPushButton *button : navButtons) {
        button->setProperty("nav", true);
        button->setCheckable(true);
        button->setAutoExclusive(true);
        button->setMinimumHeight(46);
        button->setCursor(Qt::PointingHandCursor);
        button->setAccessibleName(button->text());
        sidebarLayout->addWidget(button);
    }
    m_devicesNav->setObjectName(QStringLiteral("devicesNav"));
    m_shortcutsNav->setObjectName(QStringLiteral("shortcutsNav"));
    m_settingsNav->setObjectName(QStringLiteral("settingsNav"));
    m_devicesNav->setChecked(true);
    sidebarLayout->addStretch();

    auto sidebarTip = new QLabel(QStringLiteral("双击程序会打开此页面\n关闭后继续在托盘运行"), sidebar);
    sidebarTip->setObjectName(QStringLiteral("sidebarTip"));
    sidebarTip->setWordWrap(true);
    sidebarLayout->addWidget(sidebarTip);
    QString versionText = QStringLiteral("桌面免安装版");
#ifdef KDECONNECT_CUSTOM_VERSION
    versionText += QStringLiteral(" · %1").arg(QStringLiteral(KDECONNECT_CUSTOM_VERSION));
#endif
    auto versionLabel = new QLabel(versionText, sidebar);
    versionLabel->setObjectName(QStringLiteral("versionLabel"));
    sidebarLayout->addWidget(versionLabel);
    root->addWidget(sidebar);

    auto mainPanel = new QWidget(this);
    mainPanel->setObjectName(QStringLiteral("mainPanel"));
    auto mainLayout = new QVBoxLayout(mainPanel);
    mainLayout->setContentsMargins(0, 0, 0, 0);
    mainLayout->setSpacing(0);

    auto devicePage = new QWidget(this);
    devicePage->setObjectName(QStringLiteral("pageContent"));
    auto devicePageLayout = new QVBoxLayout(devicePage);
    devicePageLayout->setContentsMargins(32, 28, 32, 32);
    devicePageLayout->setSpacing(18);
    auto deviceHeader = new QHBoxLayout;
    auto deviceHeading = new QVBoxLayout;
    deviceHeading->setSpacing(4);
    auto deviceTitle = new QLabel(QStringLiteral("设备与发送"), devicePage);
    deviceTitle->setObjectName(QStringLiteral("pageTitle"));
    auto deviceSubtitle = new QLabel(QStringLiteral("连接同一局域网中的设备，配对后即可直接发送"), devicePage);
    deviceSubtitle->setObjectName(QStringLiteral("pageSubtitle"));
    deviceHeading->addWidget(deviceTitle);
    deviceHeading->addWidget(deviceSubtitle);
    auto refreshButton = new QPushButton(QStringLiteral("刷新设备"), devicePage);
    refreshButton->setObjectName(QStringLiteral("refreshDevicesButton"));
    refreshButton->setMinimumSize(104, 40);
    refreshButton->setAccessibleName(QStringLiteral("刷新附近设备"));
    deviceHeader->addLayout(deviceHeading, 1);
    deviceHeader->addWidget(refreshButton, 0, Qt::AlignTop);
    devicePageLayout->addLayout(deviceHeader);

    auto connectionHero = new QWidget(devicePage);
    connectionHero->setObjectName(QStringLiteral("connectionHero"));
    auto heroLayout = new QVBoxLayout(connectionHero);
    heroLayout->setContentsMargins(20, 16, 20, 16);
    heroLayout->setSpacing(14);
    auto connectionRow = new QHBoxLayout;
    connectionRow->setSpacing(12);
    m_connectionDot->setObjectName(QStringLiteral("connectionDot"));
    m_connectionDot->setAccessibleName(QStringLiteral("连接状态"));
    m_connectionSummary->setObjectName(QStringLiteral("connectionSummary"));
    m_connectionSummary->setText(QStringLiteral("尚未连接设备"));
    m_connectionSummary->setWordWrap(true);
    m_connectionSummary->setTextInteractionFlags(Qt::TextSelectableByMouse);
    auto heroHint = new QLabel(QStringLiteral("安全直连 · 断点续传 · 大文件校验"), connectionHero);
    heroHint->setObjectName(QStringLiteral("heroHint"));
    connectionRow->addWidget(m_connectionDot);
    connectionRow->addWidget(m_connectionSummary, 1);
    connectionRow->addWidget(heroHint);
    heroLayout->addLayout(connectionRow);

    auto networkMetrics = new QHBoxLayout;
    networkMetrics->setSpacing(10);
    const auto addMetric = [connectionHero, networkMetrics](const QString &title, QLabel *value, const QString &objectName, const QString &accessibleName) {
        auto metric = new QWidget(connectionHero);
        metric->setObjectName(QStringLiteral("networkMetric"));
        auto metricLayout = new QVBoxLayout(metric);
        metricLayout->setContentsMargins(12, 9, 12, 10);
        metricLayout->setSpacing(2);
        auto label = new QLabel(title, metric);
        label->setObjectName(QStringLiteral("metricLabel"));
        value->setParent(metric);
        value->setObjectName(objectName);
        value->setProperty("networkValue", true);
        value->setAccessibleName(accessibleName);
        value->setTextInteractionFlags(Qt::TextSelectableByMouse);
        value->setText(QStringLiteral("正在读取…"));
        metricLayout->addWidget(label);
        metricLayout->addWidget(value);
        networkMetrics->addWidget(metric, 1);
    };
    addMetric(QStringLiteral("网络名称"), m_wifiName, QStringLiteral("wifiNameValue"), QStringLiteral("当前无线网络名称"));
    addMetric(QStringLiteral("无线状态"), m_wifiStatus, QStringLiteral("wifiStatusValue"), QStringLiteral("本机无线连接状态"));
    addMetric(QStringLiteral("下行链接"), m_downloadLinkSpeed, QStringLiteral("downloadLinkSpeedValue"), QStringLiteral("本机无线下行链接速率"));
    addMetric(QStringLiteral("上行链接"), m_uploadLinkSpeed, QStringLiteral("uploadLinkSpeedValue"), QStringLiteral("本机无线上传链接速率"));
    addMetric(QStringLiteral("本机 IPv4"), m_localIp, QStringLiteral("localIpValue"), QStringLiteral("本机无线 IPv4 地址"));
    heroLayout->addLayout(networkMetrics);

    auto wifiShareRow = new QHBoxLayout;
    wifiShareRow->setSpacing(10);
    auto wifiShareHint = new QLabel(QStringLiteral("让手机扫码加入当前无线网络；密码仅在你点击后临时读取。"), connectionHero);
    wifiShareHint->setObjectName(QStringLiteral("wifiShareHint"));
    wifiShareHint->setWordWrap(true);
    auto wifiQrButton = new QPushButton(QStringLiteral("显示联网二维码"), connectionHero);
    wifiQrButton->setObjectName(QStringLiteral("wifiQrButton"));
    wifiQrButton->setProperty("role", QStringLiteral("primary"));
    wifiQrButton->setAccessibleName(QStringLiteral("显示当前无线网络联网二维码"));
    wifiQrButton->setMinimumSize(138, 36);
    wifiShareRow->addWidget(wifiShareHint, 1);
    wifiShareRow->addWidget(wifiQrButton);
    heroLayout->addLayout(wifiShareRow);
    devicePageLayout->addWidget(connectionHero);

    auto connectedTitle = new QLabel(QStringLiteral("在线设备"), devicePage);
    connectedTitle->setObjectName(QStringLiteral("sectionTitle"));
    devicePageLayout->addWidget(connectedTitle);
    m_connectedPeopleLayout = new QVBoxLayout;
    m_connectedPeopleLayout->setContentsMargins(0, 0, 0, 0);
    m_connectedPeopleLayout->setSpacing(10);
    devicePageLayout->addLayout(m_connectedPeopleLayout);

    auto nearbyTitle = new QLabel(QStringLiteral("附近设备"), devicePage);
    nearbyTitle->setObjectName(QStringLiteral("sectionTitle"));
    devicePageLayout->addWidget(nearbyTitle);
    m_nearbyDevicesLayout = new QVBoxLayout;
    m_nearbyDevicesLayout->setContentsMargins(0, 0, 0, 0);
    m_nearbyDevicesLayout->setSpacing(10);
    devicePageLayout->addLayout(m_nearbyDevicesLayout);

    auto manualPanel = new QWidget(devicePage);
    manualPanel->setObjectName(QStringLiteral("manualPanel"));
    auto manualLayout = new QVBoxLayout(manualPanel);
    manualLayout->setContentsMargins(16, 13, 16, 13);
    manualLayout->setSpacing(8);
    auto manualTitle = new QLabel(QStringLiteral("找不到对方？使用 IP 定向发现"), manualPanel);
    manualTitle->setObjectName(QStringLiteral("compactTitle"));
    manualLayout->addWidget(manualTitle);
    auto manualRow = new QHBoxLayout;
    m_manualAddress->setObjectName(QStringLiteral("manualAddressInput"));
    m_manualAddress->setAccessibleName(QStringLiteral("对方 IPv4 地址"));
    m_manualAddress->setPlaceholderText(QStringLiteral("对方的 WLAN IPv4，例如 192.168.0.133"));
    m_manualAddress->setMinimumHeight(40);
    auto manualButton = new QPushButton(QStringLiteral("开始查找"), manualPanel);
    manualButton->setObjectName(QStringLiteral("findByIpButton"));
    manualButton->setMinimumSize(104, 40);
    manualButton->setAccessibleName(QStringLiteral("按 IP 查找设备"));
    manualRow->addWidget(m_manualAddress, 1);
    manualRow->addWidget(manualButton);
    manualLayout->addLayout(manualRow);
    m_discoveryFeedback->setObjectName(QStringLiteral("discoveryFeedback"));
    m_discoveryFeedback->setWordWrap(true);
    m_discoveryFeedback->setText(QStringLiteral("自动发现通常在 5 秒内完成；两台电脑需要处于同一局域网。"));
    manualLayout->addWidget(m_discoveryFeedback);
    devicePageLayout->addWidget(manualPanel);
    devicePageLayout->addStretch();

    auto deviceScroll = new QScrollArea(this);
    deviceScroll->setObjectName(QStringLiteral("pageScroll"));
    deviceScroll->viewport()->setObjectName(QStringLiteral("pageViewport"));
    deviceScroll->setWidgetResizable(true);
    deviceScroll->setFrameShape(QFrame::NoFrame);
    deviceScroll->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    deviceScroll->setWidget(devicePage);
    m_pages->addWidget(deviceScroll);

    auto shortcutsPage = new QWidget(this);
    shortcutsPage->setObjectName(QStringLiteral("pageContent"));
    auto shortcutsLayout = new QVBoxLayout(shortcutsPage);
    shortcutsLayout->setContentsMargins(32, 28, 32, 32);
    shortcutsLayout->setSpacing(16);
    auto shortcutsTitle = new QLabel(QStringLiteral("快捷键"), shortcutsPage);
    shortcutsTitle->setObjectName(QStringLiteral("pageTitle"));
    auto shortcutsSubtitle = new QLabel(QStringLiteral("把常用发送动作绑定为全局快捷键，无需打开窗口"), shortcutsPage);
    shortcutsSubtitle->setObjectName(QStringLiteral("pageSubtitle"));
    shortcutsLayout->addWidget(shortcutsTitle);
    shortcutsLayout->addWidget(shortcutsSubtitle);

    auto targetCard = new QWidget(shortcutsPage);
    targetCard->setObjectName(QStringLiteral("settingsCard"));
    auto targetLayout = new QHBoxLayout(targetCard);
    targetLayout->setContentsMargins(16, 14, 16, 14);
    targetLayout->setSpacing(12);
    auto deviceLabel = new QLabel(QStringLiteral("目标设备"), targetCard);
    deviceLabel->setObjectName(QStringLiteral("compactTitle"));
    m_deviceCombo->setObjectName(QStringLiteral("shortcutDeviceCombo"));
    m_deviceCombo->setAccessibleName(QStringLiteral("快捷键目标设备"));
    m_deviceCombo->setMinimumHeight(40);
    auto connectionPageButton = new QPushButton(QStringLiteral("去连接设备"), targetCard);
    connectionPageButton->setObjectName(QStringLiteral("connectDeviceButton"));
    connectionPageButton->setMinimumSize(112, 40);
    targetLayout->addWidget(deviceLabel);
    targetLayout->addWidget(m_deviceCombo, 1);
    targetLayout->addWidget(connectionPageButton);
    shortcutsLayout->addWidget(targetCard);

    m_mappingTable->setColumnCount(4);
    m_mappingTable->setHorizontalHeaderLabels(
        {QStringLiteral("启用"), QStringLiteral("设备"), QStringLiteral("动作"), QStringLiteral("快捷键（点击后按组合键）")});
    m_mappingTable->horizontalHeader()->setSectionResizeMode(0, QHeaderView::ResizeToContents);
    m_mappingTable->horizontalHeader()->setSectionResizeMode(1, QHeaderView::Stretch);
    m_mappingTable->horizontalHeader()->setSectionResizeMode(2, QHeaderView::Stretch);
    m_mappingTable->horizontalHeader()->setSectionResizeMode(3, QHeaderView::Stretch);
    m_mappingTable->verticalHeader()->setVisible(false);
    m_mappingTable->setSelectionBehavior(QAbstractItemView::SelectRows);
    m_mappingTable->setAlternatingRowColors(true);
    m_mappingTable->setShowGrid(false);
    m_mappingTable->setMinimumHeight(220);
    m_mappingTable->setObjectName(QStringLiteral("mappingTable"));
    m_mappingTable->setAccessibleName(QStringLiteral("快捷键映射列表"));

    m_mappingHint->setObjectName(QStringLiteral("mappingHint"));
    m_mappingHint->setWordWrap(true);
    m_mappingHint->setText(QStringLiteral("尚未设置快捷键。请先选择目标设备，再点击“添加快捷键映射”。"));
    shortcutsLayout->addWidget(m_mappingHint);

    auto mappingButtons = new QHBoxLayout;
    auto addButton = new QPushButton(QStringLiteral("添加快捷键"), shortcutsPage);
    addButton->setObjectName(QStringLiteral("addShortcutButton"));
    addButton->setProperty("role", QStringLiteral("primary"));
    addButton->setAccessibleName(QStringLiteral("添加快捷键映射"));
    auto removeButton = new QPushButton(QStringLiteral("删除所选"), shortcutsPage);
    removeButton->setObjectName(QStringLiteral("removeShortcutButton"));
    removeButton->setProperty("role", QStringLiteral("danger"));
    addButton->setMinimumSize(150, 38);
    removeButton->setMinimumSize(110, 38);
    mappingButtons->addWidget(addButton);
    mappingButtons->addWidget(removeButton);
    mappingButtons->addStretch();
    shortcutsLayout->addLayout(mappingButtons);
    shortcutsLayout->addWidget(m_mappingTable, 1);
    m_pages->addWidget(shortcutsPage);

    auto settingsPage = new QWidget(this);
    settingsPage->setObjectName(QStringLiteral("pageContent"));
    auto settingsLayout = new QVBoxLayout(settingsPage);
    settingsLayout->setContentsMargins(32, 28, 32, 32);
    settingsLayout->setSpacing(16);
    auto settingsTitle = new QLabel(QStringLiteral("设置"), settingsPage);
    settingsTitle->setObjectName(QStringLiteral("pageTitle"));
    auto settingsSubtitle = new QLabel(QStringLiteral("设置设备名称、接收位置和后台行为"), settingsPage);
    settingsSubtitle->setObjectName(QStringLiteral("pageSubtitle"));
    settingsLayout->addWidget(settingsTitle);
    settingsLayout->addWidget(settingsSubtitle);

    auto identityCard = new QWidget(settingsPage);
    identityCard->setObjectName(QStringLiteral("settingsCard"));
    auto identityLayout = new QVBoxLayout(identityCard);
    identityLayout->setContentsMargins(18, 16, 18, 18);
    identityLayout->setSpacing(12);
    auto identityTitle = new QLabel(QStringLiteral("传输信息"), identityCard);
    identityTitle->setObjectName(QStringLiteral("sectionTitle"));
    identityLayout->addWidget(identityTitle);
    auto form = new QFormLayout;
    form->setHorizontalSpacing(18);
    form->setVerticalSpacing(12);
    m_senderName->setObjectName(QStringLiteral("senderNameInput"));
    m_senderName->setAccessibleName(QStringLiteral("本机显示名称"));
    m_senderName->setMinimumHeight(40);
    m_receiveDirectory->setObjectName(QStringLiteral("receiveDirectoryInput"));
    m_receiveDirectory->setAccessibleName(QStringLiteral("文件接收目录"));
    m_receiveDirectory->setMinimumHeight(40);
    auto directoryRow = new QHBoxLayout;
    auto browseButton = new QPushButton(QStringLiteral("选择目录"), identityCard);
    browseButton->setObjectName(QStringLiteral("chooseReceiveDirectoryButton"));
    browseButton->setMinimumSize(104, 40);
    directoryRow->addWidget(m_receiveDirectory, 1);
    directoryRow->addWidget(browseButton);
    form->addRow(QStringLiteral("本机名称"), m_senderName);
    form->addRow(QStringLiteral("接收位置"), directoryRow);
    identityLayout->addLayout(form);
    settingsLayout->addWidget(identityCard);

    auto behaviorCard = new QWidget(settingsPage);
    behaviorCard->setObjectName(QStringLiteral("settingsCard"));
    auto behaviorLayout = new QVBoxLayout(behaviorCard);
    behaviorLayout->setContentsMargins(18, 16, 18, 18);
    behaviorLayout->setSpacing(10);
    auto behaviorTitle = new QLabel(QStringLiteral("后台与诊断"), behaviorCard);
    behaviorTitle->setObjectName(QStringLiteral("sectionTitle"));
    m_autoStart->setObjectName(QStringLiteral("autoStartCheck"));
    m_autoStart->setAccessibleName(QStringLiteral("随计算机开机启动"));
    m_stabilityEnhancement->setObjectName(QStringLiteral("stabilityEnhancementCheck"));
    m_stabilityEnhancement->setAccessibleName(QStringLiteral("主动增强连接稳定性"));
    m_diagnosticsEnabled->setObjectName(QStringLiteral("diagnosticsCheck"));
    m_diagnosticsEnabled->setAccessibleName(QStringLiteral("启用详细诊断采集"));
    behaviorLayout->addWidget(behaviorTitle);
    behaviorLayout->addWidget(m_autoStart);
    behaviorLayout->addWidget(m_stabilityEnhancement);
    auto stabilityNote = new QLabel(
        QStringLiteral("后台心跳和自动重连始终运行；增强模式会在传输期间阻止自动休眠和后台节流，结束后立即恢复。"),
        behaviorCard);
    stabilityNote->setObjectName(QStringLiteral("cardNote"));
    stabilityNote->setWordWrap(true);
    stabilityNote->setAccessibleName(QStringLiteral("增强稳定性功能说明"));
    behaviorLayout->addWidget(stabilityNote);
    behaviorLayout->addWidget(m_diagnosticsEnabled);
    auto diagnosticsNote = new QLabel(QStringLiteral("诊断默认关闭；仅在排查问题时开启，日志保存在本机。"), behaviorCard);
    diagnosticsNote->setObjectName(QStringLiteral("cardNote"));
    diagnosticsNote->setWordWrap(true);
    behaviorLayout->addWidget(diagnosticsNote);
    settingsLayout->addWidget(behaviorCard);
    settingsLayout->addStretch();

    auto settingsScroll = new QScrollArea(this);
    settingsScroll->setObjectName(QStringLiteral("pageScroll"));
    settingsScroll->viewport()->setObjectName(QStringLiteral("pageViewport"));
    settingsScroll->setWidgetResizable(true);
    settingsScroll->setFrameShape(QFrame::NoFrame);
    settingsScroll->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    settingsScroll->setWidget(settingsPage);
    m_pages->addWidget(settingsScroll);

    mainLayout->addWidget(m_pages, 1);
    auto footer = new QWidget(mainPanel);
    footer->setObjectName(QStringLiteral("footer"));
    auto footerLayout = new QHBoxLayout(footer);
    footerLayout->setContentsMargins(32, 12, 32, 14);
    auto saveHint = new QLabel(QStringLiteral("更改仅在点击“保存更改”后生效"), footer);
    saveHint->setObjectName(QStringLiteral("footerHint"));
    auto buttons = new QDialogButtonBox(QDialogButtonBox::Save | QDialogButtonBox::Cancel, footer);
    buttons->button(QDialogButtonBox::Save)->setText(QStringLiteral("保存更改"));
    buttons->button(QDialogButtonBox::Cancel)->setText(QStringLiteral("关闭"));
    buttons->button(QDialogButtonBox::Save)->setObjectName(QStringLiteral("saveSettingsButton"));
    buttons->button(QDialogButtonBox::Save)->setProperty("role", QStringLiteral("primary"));
    buttons->button(QDialogButtonBox::Cancel)->setObjectName(QStringLiteral("closeSettingsButton"));
    buttons->button(QDialogButtonBox::Save)->setMinimumSize(112, 40);
    buttons->button(QDialogButtonBox::Cancel)->setMinimumSize(92, 40);
    footerLayout->addWidget(saveHint);
    footerLayout->addStretch();
    footerLayout->addWidget(buttons);
    mainLayout->addWidget(footer);
    root->addWidget(mainPanel, 1);

    setStyleSheet(QStringLiteral(
        "QDialog#settingsDialog { background: #F5F7FB; color: #172033; font-family: 'Microsoft YaHei UI'; }"
        "#sidebar { background: #111827; }"
        "#brandMark { background: transparent; }"
        "#appName { color: #FFFFFF; font-size: 17px; font-weight: 650; }"
        "#appTagline, #versionLabel { color: #94A3B8; font-size: 11px; }"
        "#sidebarTip { color: #CBD5E1; background: #1F2937; border: 1px solid #334155; border-radius: 9px; padding: 10px 11px; line-height: 1.4; }"
        "QPushButton[nav='true'] { background: transparent; color: #CBD5E1; border: none; border-radius: 9px; padding: 0 14px; text-align: left; font-size: 14px; }"
        "QPushButton[nav='true']:hover { background: #1F2937; color: #FFFFFF; }"
        "QPushButton[nav='true']:checked { background: #1E3A8A; color: #FFFFFF; font-weight: 600; border-left: 3px solid #60A5FA; padding-left: 11px; }"
        "#mainPanel, #pageScroll, #pageViewport, #pageContent { background: #F5F7FB; border: none; }"
        "#pageTitle { color: #172033; font-size: 25px; font-weight: 650; }"
        "#pageSubtitle, #cardNote, #footerHint { color: #667085; }"
        "#sectionTitle { color: #273044; font-size: 15px; font-weight: 650; }"
        "#compactTitle { color: #273044; font-weight: 600; }"
        "#connectionHero { background: #EDF4FF; border: 1px solid #C9DDFE; border-radius: 12px; }"
        "#connectionDot { color: #94A3B8; font-size: 18px; }"
        "#connectionSummary { color: #173B72; font-size: 15px; font-weight: 650; }"
        "#heroHint { color: #52709D; }"
        "#networkMetric { background: rgba(255, 255, 255, 185); border: 1px solid #D7E5FA; border-radius: 9px; }"
        "#metricLabel { color: #6B7E99; font-size: 11px; }"
        "QLabel[networkValue='true'] { color: #193B6A; font-size: 13px; font-weight: 650; }"
        "#wifiShareHint { color: #52709D; font-size: 11px; }"
        "#connectedPersonRow, #nearbyDeviceRow, #settingsCard, #manualPanel { background: #FFFFFF; border: 1px solid #E1E7EF; border-radius: 11px; }"
        "#deviceAvatar { background: #EAF1FF; color: #2457A6; border-radius: 20px; font-size: 16px; font-weight: 700; }"
        "#connectedPersonName, #nearbyDeviceName { color: #172033; font-weight: 650; }"
        "#deviceStatusOnline { color: #047857; background: #ECFDF3; border-radius: 8px; padding: 2px 7px; }"
        "#deviceStatusMuted { color: #667085; }"
        "#discoveryFeedback { color: #667085; background: transparent; }"
        "#discoveryFeedback[tone='success'] { color: #047857; }"
        "#discoveryFeedback[tone='warning'] { color: #B45309; }"
        "#discoveryFeedback[tone='error'] { color: #B42318; }"
        "#emptyState { color: #667085; background: #FFFFFF; border: 1px dashed #CBD5E1; border-radius: 11px; padding: 18px; }"
        "#mappingHint { background: #FFF9E8; color: #725519; border: 1px solid #F3D999; border-radius: 9px; padding: 10px 12px; }"
        "#footer { background: #FFFFFF; border-top: 1px solid #E1E7EF; }"
        "QLineEdit, QComboBox, QKeySequenceEdit { background: #FFFFFF; color: #172033; border: 1px solid #C9D2DF; border-radius: 8px; padding: 6px 10px; selection-background-color: #2563EB; selection-color: #FFFFFF; }"
        "QLineEdit:focus, QComboBox:focus, QKeySequenceEdit:focus { border: 2px solid #4F83E7; padding: 5px 9px; }"
        "QComboBox QAbstractItemView { background: #FFFFFF; color: #172033; border: 1px solid #C9D2DF; selection-background-color: #EAF1FF; selection-color: #172033; }"
        "QTableWidget { background: #FFFFFF; alternate-background-color: #FAFBFC; color: #172033; border: 1px solid #E1E7EF; border-radius: 10px; selection-background-color: #EAF1FF; selection-color: #172033; }"
        "QTableWidget::item { color: #172033; padding: 7px; border-bottom: 1px solid #EDF0F4; }"
        "QHeaderView::section { background: #F8FAFC; color: #475467; padding: 9px; border: none; border-bottom: 1px solid #E1E7EF; font-weight: 600; }"
        "QPushButton { background: #FFFFFF; color: #344054; border: 1px solid #C9D2DF; border-radius: 8px; padding: 6px 13px; }"
        "QPushButton:hover { background: #F3F7FF; border-color: #8AAAE5; color: #1D4E9E; }"
        "QPushButton:pressed { background: #E5EEFF; }"
        "QPushButton:disabled { background: #F2F4F7; color: #98A2B3; border-color: #E4E7EC; }"
        "QPushButton[role='primary'] { background: #2563EB; color: #FFFFFF; border-color: #2563EB; font-weight: 600; }"
        "QPushButton[role='primary']:hover { background: #1D4ED8; border-color: #1D4ED8; color: #FFFFFF; }"
        "QPushButton[role='danger'] { color: #B42318; background: #FFFFFF; border-color: #F2C5C1; }"
        "QPushButton[role='danger']:hover { background: #FFF3F2; border-color: #E99A94; color: #912018; }"
        "QCheckBox { color: #273044; spacing: 9px; padding: 4px 0; }"
        "QScrollBar:vertical { background: transparent; width: 10px; margin: 3px; }"
        "QScrollBar::handle:vertical { background: #B6C0CE; min-height: 32px; border-radius: 4px; }"
        "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"));

    connect(m_devicesNav, &QPushButton::clicked, this, [this]() { selectPage(0); });
    connect(m_shortcutsNav, &QPushButton::clicked, this, &SettingsDialog::showShortcutPage);
    connect(m_settingsNav, &QPushButton::clicked, this, &SettingsDialog::showGeneralSettingsPage);
    connect(refreshButton, &QPushButton::clicked, this, &SettingsDialog::refreshDevices);
    connect(manualButton, &QPushButton::clicked, this, &SettingsDialog::performManualConnect);
    connect(m_manualAddress, &QLineEdit::returnPressed, this, &SettingsDialog::performManualConnect);
    connect(wifiQrButton, &QPushButton::clicked, this, &SettingsDialog::showWifiQrCode);
    connect(connectionPageButton, &QPushButton::clicked, this, &SettingsDialog::showConnectionPage);
    connect(addButton, &QPushButton::clicked, this, &SettingsDialog::addMapping);
    connect(removeButton, &QPushButton::clicked, this, &SettingsDialog::removeMapping);
    connect(browseButton, &QPushButton::clicked, this, &SettingsDialog::chooseReceiveDirectory);
    connect(buttons, &QDialogButtonBox::accepted, this, &SettingsDialog::saveSettings);
    connect(buttons, &QDialogButtonBox::rejected, this, &QDialog::reject);

    auto discoveryUiTimer = new QTimer(this);
    discoveryUiTimer->setInterval(5000);
    discoveryUiTimer->setTimerType(Qt::CoarseTimer);
    connect(discoveryUiTimer, &QTimer::timeout, this, [this]() {
        if (isVisible() && m_pages->currentIndex() == 0) {
            refreshDevices();
        }
    });
    discoveryUiTimer->start();

    selectPage(0);
    loadGeneralSettings();
    // Let the dialog become visible before its first D-Bus query. On a cold
    // portable launch the daemon may still be coming online; the page can show
    // immediately and the existing periodic refresh will recover naturally.
    QTimer::singleShot(0, this, &SettingsDialog::refreshDevices);
    for (const HotkeyBinding &binding : m_hotkeyManager->bindings()) {
        addMappingRow(binding);
    }
}

void SettingsDialog::loadGeneralSettings()
{
    QSettings settings(QStringLiteral("WiFiSpeedTransfer"), QStringLiteral("General"));
    m_receiveDirectory->setText(settings.value(QStringLiteral("receiveDirectory"), QStandardPaths::writableLocation(QStandardPaths::DownloadLocation)).toString());
    m_autoStart->setChecked(settings.value(QStringLiteral("autoStart"), true).toBool());
    m_stabilityEnhancement->setChecked(settings.value(QStringLiteral("stabilityEnhancementEnabled"), true).toBool());
    m_diagnosticsEnabled->setChecked(settings.value(QStringLiteral("diagnosticsEnabled"), false).toBool());
    DaemonDbusInterface daemon;
    QDBusPendingReply<QString> nameReply = daemon.announcedName();
    nameReply.waitForFinished();
    if (!nameReply.isError()) {
        m_senderName->setText(nameReply.value());
    }
}

void SettingsDialog::refreshDevices()
{
    // Synchronous D-Bus calls may run a nested event loop. Device-list signals
    // or timers arriving in that loop must not clear m_devices while the outer
    // refresh is still rendering it.
    if (m_refreshInProgress) {
        return;
    }
    QScopedValueRollback<bool> refreshGuard(m_refreshInProgress, true);

    refreshLocalNetworkInfo();
    const QString selectedId = m_deviceCombo->currentData().toString();
    m_deviceCombo->clear();
    m_deviceCombo->setEnabled(true);
    m_devices.clear();
    DaemonDbusInterface daemon;
    // Keep paired offline devices visible and also expose currently discovered
    // unpaired peers so this single custom settings page can complete pairing.
    QDBusPendingReply<QStringList> reply = daemon.devices(false, false);
    reply.waitForFinished();
    if (reply.isError()) {
        clearConnectedPeople();
        while (QLayoutItem *item = m_nearbyDevicesLayout->takeAt(0)) {
            delete item->widget();
            delete item;
        }
        m_deviceCombo->addItem(QStringLiteral("无法读取 KDE 设备"));
        m_deviceCombo->setEnabled(false);
        m_connectionSummary->setText(QStringLiteral("暂时无法读取设备"));
        m_connectionSummary->setToolTip(reply.error().message());
        m_connectionDot->setStyleSheet(QStringLiteral("color: #D97706;"));
        auto errorLabel = new QLabel(QStringLiteral("设备服务暂时不可用，请稍后刷新。"), this);
        errorLabel->setObjectName(QStringLiteral("emptyState"));
        errorLabel->setWordWrap(true);
        errorLabel->setToolTip(reply.error().message());
        m_nearbyDevicesLayout->addWidget(errorLabel);
        showFeedback(QStringLiteral("无法刷新设备：%1").arg(reply.error().message()), QStringLiteral("error"));
        return;
    }
    for (const QString &deviceId : reply.value()) {
        DeviceDbusInterface device(deviceId);
        DeviceEntry entry;
        entry.id = deviceId;
        entry.name = device.name();
        entry.reachable = device.isReachable();
        entry.paired = device.isPaired();
        entry.pairRequested = device.isPairRequested();
        entry.pairRequestedByPeer = device.isPairRequestedByPeer();
        entry.compatible = device.supportedPlugins().contains(QStringLiteral("reliabletransfer"));
        m_devices.append(entry);
        if (entry.paired && !entry.requiresPairRepair()) {
            m_deviceCombo->addItem(QStringLiteral("%1 · %2").arg(entry.name, entry.isConnected() ? QStringLiteral("已连接") : QStringLiteral("离线")), entry.id);
        }
    }
    if (m_deviceCombo->count() == 0) {
        m_deviceCombo->addItem(QStringLiteral("尚无已配对的兼容设备"));
        m_deviceCombo->setEnabled(false);
    }
    updateDiscoveryTable();
    updateConnectedPeople();
    const int previous = m_deviceCombo->findData(selectedId);
    if (previous >= 0) {
        m_deviceCombo->setCurrentIndex(previous);
    }
}

void SettingsDialog::refreshLocalNetworkInfo()
{
    const LocalNetworkSnapshot snapshot = localNetworkSnapshot();
    if (!snapshot.adapterFound) {
        m_wifiName->setText(QStringLiteral("—"));
        m_wifiName->setAccessibleName(QStringLiteral("无线网络名称：不可用"));
        m_wifiStatus->setText(QStringLiteral("未检测到无线网卡"));
        m_wifiStatus->setAccessibleName(QStringLiteral("无线网络：未检测到无线网卡"));
        m_wifiStatus->setToolTip(QStringLiteral("系统没有提供可用的 Wi-Fi 网络接口"));
        m_downloadLinkSpeed->setText(QStringLiteral("—"));
        m_downloadLinkSpeed->setAccessibleName(QStringLiteral("下行链接速率：不可用"));
        m_uploadLinkSpeed->setText(QStringLiteral("—"));
        m_uploadLinkSpeed->setAccessibleName(QStringLiteral("上行链接速率：不可用"));
        m_localIp->setText(QStringLiteral("—"));
        m_localIp->setAccessibleName(QStringLiteral("本机 IPv4：不可用"));
        return;
    }

    const QString adapter = snapshot.adapterName.isEmpty() ? QStringLiteral("Wi-Fi") : snapshot.adapterName;
    m_wifiName->setText(snapshot.ssid.isEmpty() ? (snapshot.connected ? QStringLiteral("已连接网络") : QStringLiteral("—")) : snapshot.ssid);
    m_wifiName->setAccessibleName(QStringLiteral("无线网络名称：%1").arg(m_wifiName->text()));
    m_wifiName->setToolTip(snapshot.ssid.isEmpty() ? QStringLiteral("系统未提供无线网络名称") : snapshot.ssid);
    m_wifiStatus->setText(snapshot.connected ? QStringLiteral("已连接") : QStringLiteral("未连接"));
    m_wifiStatus->setAccessibleName(QStringLiteral("无线网络：%1").arg(m_wifiStatus->text()));
    m_wifiStatus->setToolTip(QStringLiteral("无线网卡：%1").arg(adapter));
    m_downloadLinkSpeed->setText(snapshot.downloadLinkSpeed);
    m_downloadLinkSpeed->setAccessibleName(QStringLiteral("下行链接速率：%1").arg(m_downloadLinkSpeed->text()));
    m_downloadLinkSpeed->setToolTip(snapshot.connected ? QStringLiteral("当前无线网卡的接收协商速率") : QStringLiteral("无线网络连接后显示下行链接速率"));
    m_uploadLinkSpeed->setText(snapshot.uploadLinkSpeed);
    m_uploadLinkSpeed->setAccessibleName(QStringLiteral("上行链接速率：%1").arg(m_uploadLinkSpeed->text()));
    m_uploadLinkSpeed->setToolTip(snapshot.connected ? QStringLiteral("当前无线网卡的发送协商速率") : QStringLiteral("无线网络连接后显示上行链接速率"));
    m_localIp->setText(snapshot.ipv4.isEmpty() ? QStringLiteral("未获取") : snapshot.ipv4);
    m_localIp->setAccessibleName(QStringLiteral("本机 IPv4：%1").arg(m_localIp->text()));
    m_localIp->setToolTip(snapshot.ipv4.isEmpty() ? QStringLiteral("当前无线网卡没有有效的 IPv4 地址") : QStringLiteral("%1 · %2").arg(adapter, snapshot.ipv4));
}

void SettingsDialog::showWifiQrCode()
{
    const WifiCredentials credentials = currentWifiCredentials();
    if (!credentials.error.isEmpty()) {
        showFeedback(credentials.error, QStringLiteral("error"));
        Q_EMIT noticeRequested(QStringLiteral("失败"), QStringLiteral("联网二维码生成失败：%1").arg(credentials.error));
        return;
    }

    QString payload = QStringLiteral("WIFI:T:%1;S:%2;").arg(credentials.securityType, WifiQrCode::escapeField(credentials.ssid));
    if (credentials.securityType != QLatin1String("nopass")) {
        payload += QStringLiteral("P:%1;").arg(WifiQrCode::escapeField(credentials.password));
    }
    payload += QStringLiteral("H:%1;;").arg(credentials.hidden ? QStringLiteral("true") : QStringLiteral("false"));
    QString error;
    const QImage qr = WifiQrCode::create(payload, 360, &error);
    if (qr.isNull()) {
        showFeedback(error, QStringLiteral("error"));
        Q_EMIT noticeRequested(QStringLiteral("失败"), QStringLiteral("联网二维码生成失败：%1").arg(error));
        return;
    }

    auto dialog = new QDialog(this);
    dialog->setObjectName(QStringLiteral("wifiQrDialog"));
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setWindowTitle(QStringLiteral("无线联网二维码"));
    dialog->setWindowIcon(QIcon::fromTheme(QStringLiteral("wifispeedtransfer")));
    dialog->setWindowFlag(Qt::WindowContextHelpButtonHint, false);
    dialog->setModal(true);
    dialog->setMinimumWidth(430);
    auto layout = new QVBoxLayout(dialog);
    layout->setContentsMargins(26, 22, 26, 22);
    layout->setSpacing(10);

    auto title = new QLabel(QStringLiteral("扫码加入“%1”").arg(credentials.ssid), dialog);
    title->setObjectName(QStringLiteral("qrTitle"));
    title->setAlignment(Qt::AlignCenter);
    title->setWordWrap(true);
    auto subtitle = new QLabel(QStringLiteral("可扫码加入，也可查看或复制密码后手动连接。"), dialog);
    subtitle->setObjectName(QStringLiteral("qrSubtitle"));
    subtitle->setAlignment(Qt::AlignCenter);
    subtitle->setWordWrap(true);
    auto qrImage = new QLabel(dialog);
    qrImage->setObjectName(QStringLiteral("wifiQrImage"));
    qrImage->setAccessibleName(QStringLiteral("%1 的无线联网二维码").arg(credentials.ssid));
    qrImage->setAlignment(Qt::AlignCenter);
    qrImage->setPixmap(QPixmap::fromImage(qr));

    auto passwordPanel = new QFrame(dialog);
    passwordPanel->setObjectName(QStringLiteral("wifiPasswordPanel"));
    auto passwordLayout = new QVBoxLayout(passwordPanel);
    passwordLayout->setContentsMargins(14, 10, 14, 10);
    passwordLayout->setSpacing(7);
    auto passwordTitle = new QLabel(QStringLiteral("无线密码"), passwordPanel);
    passwordTitle->setObjectName(QStringLiteral("wifiPasswordTitle"));
    auto passwordRow = new QHBoxLayout;
    passwordRow->setSpacing(8);
    auto passwordValue = new QLineEdit(passwordPanel);
    passwordValue->setObjectName(QStringLiteral("wifiPasswordValue"));
    passwordValue->setAccessibleName(QStringLiteral("当前无线网络密码"));
    passwordValue->setReadOnly(true);
    passwordValue->setEchoMode(QLineEdit::Normal);
    passwordValue->setText(credentials.securityType == QLatin1String("nopass") ? QStringLiteral("无需密码") : credentials.password);
    passwordValue->setMinimumHeight(36);
    auto togglePasswordButton = new QPushButton(QStringLiteral("隐藏密码"), passwordPanel);
    togglePasswordButton->setObjectName(QStringLiteral("wifiPasswordToggleButton"));
    togglePasswordButton->setAccessibleName(QStringLiteral("隐藏无线密码"));
    togglePasswordButton->setEnabled(credentials.securityType != QLatin1String("nopass"));
    auto copyPasswordButton = new QPushButton(QStringLiteral("复制密码"), passwordPanel);
    copyPasswordButton->setObjectName(QStringLiteral("wifiPasswordCopyButton"));
    copyPasswordButton->setAccessibleName(QStringLiteral("复制无线密码"));
    copyPasswordButton->setEnabled(credentials.securityType != QLatin1String("nopass"));
    passwordRow->addWidget(passwordValue, 1);
    passwordRow->addWidget(togglePasswordButton);
    passwordRow->addWidget(copyPasswordButton);
    passwordLayout->addWidget(passwordTitle);
    passwordLayout->addLayout(passwordRow);

    auto countdown = new QLabel(QStringLiteral("为保护无线密码，二维码将在 60 秒后自动关闭"), dialog);
    countdown->setObjectName(QStringLiteral("wifiQrCountdown"));
    countdown->setAlignment(Qt::AlignCenter);
    countdown->setWordWrap(true);
    auto closeButton = new QPushButton(QStringLiteral("关闭二维码"), dialog);
    closeButton->setObjectName(QStringLiteral("wifiQrCloseButton"));
    closeButton->setProperty("role", QStringLiteral("primary"));
    closeButton->setMinimumSize(128, 38);

    layout->addWidget(title);
    layout->addWidget(subtitle);
    layout->addWidget(qrImage, 0, Qt::AlignCenter);
    layout->addWidget(passwordPanel);
    layout->addWidget(countdown);
    layout->addWidget(closeButton, 0, Qt::AlignCenter);
    dialog->setStyleSheet(QStringLiteral(
        "QDialog#wifiQrDialog { background: #F8FAFC; color: #172033; font-family: 'Microsoft YaHei UI'; }"
        "#qrTitle { color: #172033; font-size: 18px; font-weight: 650; }"
        "#qrSubtitle, #wifiQrCountdown { color: #667085; }"
        "#wifiQrImage { background: #FFFFFF; border: 1px solid #E1E7EF; border-radius: 12px; padding: 10px; }"
        "#wifiPasswordPanel { background: #FFFFFF; border: 1px solid #E1E7EF; border-radius: 10px; }"
        "#wifiPasswordTitle { color: #475467; font-size: 12px; font-weight: 600; }"
        "#wifiPasswordValue { background: #F8FAFC; color: #172033; border: 1px solid #D0D5DD; border-radius: 7px; padding: 6px 10px; selection-background-color: #2563EB; }"
        "QPushButton { background: #2563EB; color: white; border: none; border-radius: 8px; padding: 8px 16px; font-weight: 600; }"
        "QPushButton:hover { background: #1D4ED8; }"
        "QPushButton:disabled { background: #D0D5DD; color: #667085; }"));
    connect(closeButton, &QPushButton::clicked, dialog, &QDialog::close);
    connect(togglePasswordButton, &QPushButton::clicked, dialog, [passwordValue, togglePasswordButton]() {
        const bool currentlyVisible = passwordValue->echoMode() == QLineEdit::Normal;
        passwordValue->setEchoMode(currentlyVisible ? QLineEdit::Password : QLineEdit::Normal);
        togglePasswordButton->setText(currentlyVisible ? QStringLiteral("显示密码") : QStringLiteral("隐藏密码"));
        togglePasswordButton->setAccessibleName(currentlyVisible ? QStringLiteral("显示无线密码") : QStringLiteral("隐藏无线密码"));
    });
    connect(copyPasswordButton, &QPushButton::clicked, dialog, [credentials, copyPasswordButton]() {
        QGuiApplication::clipboard()->setText(credentials.password);
        copyPasswordButton->setText(QStringLiteral("已复制"));
        QTimer::singleShot(1600, copyPasswordButton, [copyPasswordButton]() {
            copyPasswordButton->setText(QStringLiteral("复制密码"));
        });
    });

    auto countdownTimer = new QTimer(dialog);
    countdownTimer->setInterval(1000);
    countdownTimer->setProperty("secondsRemaining", 60);
    connect(countdownTimer, &QTimer::timeout, dialog, [dialog, countdown, countdownTimer]() {
        const int remaining = countdownTimer->property("secondsRemaining").toInt() - 1;
        countdownTimer->setProperty("secondsRemaining", remaining);
        if (remaining <= 0) {
            dialog->close();
            return;
        }
        countdown->setText(QStringLiteral("为保护无线密码，二维码将在 %1 秒后自动关闭").arg(remaining));
    });
    countdownTimer->start();
    showFeedback(QStringLiteral("已生成当前无线网络的联网二维码；60 秒后自动关闭。"), QStringLiteral("success"));
    dialog->show();
}

void SettingsDialog::showConnectionPage()
{
    selectPage(0);
    refreshDevices();
}

void SettingsDialog::showShortcutPage()
{
    selectPage(1);
}

void SettingsDialog::showGeneralSettingsPage()
{
    selectPage(2);
}

void SettingsDialog::selectPage(int index)
{
    if (index < 0 || index >= m_pages->count()) {
        return;
    }
    m_pages->setCurrentIndex(index);
    m_devicesNav->setChecked(index == 0);
    m_shortcutsNav->setChecked(index == 1);
    m_settingsNav->setChecked(index == 2);
    if (QWidget *footer = findChild<QWidget *>(QStringLiteral("footer"))) {
        footer->setVisible(index != 0);
    }
}

void SettingsDialog::showFeedback(const QString &message, const QString &tone)
{
    m_discoveryFeedback->setText(message);
    m_discoveryFeedback->setProperty("tone", tone);
    m_discoveryFeedback->style()->unpolish(m_discoveryFeedback);
    m_discoveryFeedback->style()->polish(m_discoveryFeedback);
}

void SettingsDialog::updateDiscoveryTable()
{
    const QVector<DeviceEntry> devices = m_devices;
    while (QLayoutItem *item = m_nearbyDevicesLayout->takeAt(0)) {
        delete item->widget();
        delete item;
    }

    int nearbyCount = 0;
    for (const DeviceEntry &entry : devices) {
        if (entry.isConnected()) {
            continue;
        }
        ++nearbyCount;
        auto deviceRow = new QWidget(this);
        deviceRow->setObjectName(QStringLiteral("nearbyDeviceRow"));
        auto rowLayout = new QHBoxLayout(deviceRow);
        rowLayout->setContentsMargins(14, 11, 14, 11);
        rowLayout->setSpacing(12);

        auto avatar = new QLabel(entry.name.trimmed().isEmpty() ? QStringLiteral("设") : entry.name.trimmed().left(1).toUpper(), deviceRow);
        avatar->setObjectName(QStringLiteral("deviceAvatar"));
        avatar->setFixedSize(40, 40);
        avatar->setAlignment(Qt::AlignCenter);

        auto deviceMeta = new QVBoxLayout;
        deviceMeta->setSpacing(2);
        auto nameLabel = new QLabel(entry.name, deviceRow);
        nameLabel->setObjectName(QStringLiteral("nearbyDeviceName"));
        nameLabel->setTextInteractionFlags(Qt::TextSelectableByMouse);
        auto statusLabel = new QLabel(deviceRow);
        statusLabel->setObjectName(QStringLiteral("deviceStatusMuted"));
        if (entry.requiresPairRepair()) {
            statusLabel->setText(QStringLiteral("旧配对需要修复"));
        } else if (entry.paired) {
            statusLabel->setText(QStringLiteral("已配对 · 当前离线"));
        } else if (entry.pairRequestedByPeer) {
            statusLabel->setText(QStringLiteral("对方正在等待你确认"));
        } else if (entry.pairRequested) {
            statusLabel->setText(QStringLiteral("已发送请求 · 等待对方确认"));
        } else {
            statusLabel->setText(entry.reachable ? QStringLiteral("已发现 · 可以配对") : QStringLiteral("当前不可达"));
        }
        deviceMeta->addWidget(nameLabel);
        deviceMeta->addWidget(statusLabel);

        rowLayout->addWidget(avatar);
        rowLayout->addLayout(deviceMeta, 1);

        if (entry.paired && !entry.requiresPairRepair()) {
            auto unpairButton = new QPushButton(QStringLiteral("解除配对"), deviceRow);
            unpairButton->setObjectName(QStringLiteral("unpairButton_%1").arg(entry.id));
            unpairButton->setProperty("role", QStringLiteral("danger"));
            unpairButton->setMinimumSize(92, 36);
            unpairButton->setAccessibleName(QStringLiteral("解除与%1的配对").arg(entry.name));
            connect(unpairButton, &QPushButton::clicked, this, [this, id = entry.id]() { performPairAction(id); });
            rowLayout->addWidget(unpairButton);

            auto reconnect = new QPushButton(QStringLiteral("重新连接"), deviceRow);
            reconnect->setObjectName(QStringLiteral("reconnectButton_%1").arg(entry.id));
            reconnect->setProperty("role", QStringLiteral("primary"));
            reconnect->setMinimumSize(98, 36);
            reconnect->setAccessibleName(QStringLiteral("重新连接%1").arg(entry.name));
            connect(reconnect, &QPushButton::clicked, this, [this, reconnect, id = entry.id]() {
                reconnect->setEnabled(false);
                Q_EMIT reconnectRequested(id);
                QTimer::singleShot(1000, this, &SettingsDialog::refreshDevices);
            });
            rowLayout->addWidget(reconnect);
        } else {
            auto action = new QPushButton(deviceRow);
            action->setObjectName(QStringLiteral("pairActionButton_%1").arg(entry.id));
            action->setMinimumSize(112, 36);
            if (entry.requiresPairRepair()) {
                action->setText(QStringLiteral("修复配对"));
                action->setToolTip(QStringLiteral("清除双方旧配对后重新发起配对；请确保双方都安装同一最新版"));
                action->setProperty("role", QStringLiteral("primary"));
                action->setEnabled(entry.reachable);
            } else if (entry.pairRequestedByPeer) {
                action->setText(QStringLiteral("接受配对"));
                action->setProperty("role", QStringLiteral("primary"));
            } else if (entry.pairRequested) {
                action->setText(QStringLiteral("取消请求"));
            } else {
                action->setText(QStringLiteral("请求配对"));
                action->setProperty("role", QStringLiteral("primary"));
                action->setEnabled(entry.reachable);
            }
            action->setAccessibleName(QStringLiteral("%1：%2").arg(entry.name, action->text()));
            connect(action, &QPushButton::clicked, this, [this, id = entry.id]() { performPairAction(id); });
            rowLayout->addWidget(action);
        }
        m_nearbyDevicesLayout->addWidget(deviceRow);
    }

    if (nearbyCount == 0) {
        auto emptyLabel = new QLabel(devices.isEmpty() ? QStringLiteral("正在查找附近设备…\n请确认两台电脑处于同一局域网，并保持程序运行。")
                                                         : QStringLiteral("没有其他待连接设备。已连接的设备会显示在上方。"),
                                     this);
        emptyLabel->setObjectName(QStringLiteral("emptyState"));
        emptyLabel->setWordWrap(true);
        emptyLabel->setAlignment(Qt::AlignCenter);
        m_nearbyDevicesLayout->addWidget(emptyLabel);
    }

    if (devices.isEmpty()) {
        showFeedback(QStringLiteral("未发现附近设备。请确认两台电脑连接同一 WLAN；也可在下方填写对方的 WLAN IPv4 地址。"),
                     QStringLiteral("warning"));
        return;
    }
    const int incompatibleCount = std::count_if(devices.cbegin(), devices.cend(), [](const DeviceEntry &entry) {
        return entry.requiresPairRepair();
    });
    showFeedback(incompatibleCount > 0
                     ? QStringLiteral("发现 %1 台旧配对或版本不一致的设备。请确保双方安装同一最新版，再点击“修复配对”。").arg(incompatibleCount)
                     : QStringLiteral("已发现 %1 台设备。配对完成后，可直接从在线设备卡片发送。").arg(devices.size()),
                 incompatibleCount > 0 ? QStringLiteral("warning") : QStringLiteral("success"));
}

void SettingsDialog::performManualConnect()
{
    const QString text = m_manualAddress->text().trimmed();
    const QHostAddress address(text);
    if (address.protocol() != QAbstractSocket::IPv4Protocol || address.isLoopback() || address.isMulticast()
        || address == QHostAddress::AnyIPv4 || address == QHostAddress::Broadcast) {
        showFeedback(QStringLiteral("地址无效：请输入对方 WLAN 的 IPv4 地址，例如 192.168.0.133。"), QStringLiteral("error"));
        return;
    }
    DaemonDbusInterface daemon;
    QStringList addresses = daemon.customDevices();
    const QString normalized = address.toString();
    if (!addresses.contains(normalized)) {
        addresses.append(normalized);
        daemon.setCustomDevices(addresses);
    } else {
        daemon.setCustomDevices(addresses);
    }
    showFeedback(QStringLiteral("已向 %1 发起查找，正在等待对方响应…").arg(normalized), QStringLiteral("success"));
    Q_EMIT noticeRequested(QStringLiteral("等待"), QStringLiteral("正在查找 %1").arg(normalized));
    QTimer::singleShot(800, this, &SettingsDialog::refreshDevices);
    QTimer::singleShot(3000, this, &SettingsDialog::refreshDevices);
}

void SettingsDialog::clearConnectedPeople()
{
    while (QLayoutItem *item = m_connectedPeopleLayout->takeAt(0)) {
        delete item->widget();
        delete item;
    }
}

void SettingsDialog::updateConnectedPeople()
{
    const QVector<DeviceEntry> devices = m_devices;
    clearConnectedPeople();
    int connectedCount = 0;
    QStringList connectedNames;
    for (const DeviceEntry &entry : devices) {
        if (!entry.isConnected()) {
            continue;
        }
        ++connectedCount;
        connectedNames.append(entry.name);

        auto personRow = new QWidget(this);
        personRow->setObjectName(QStringLiteral("connectedPersonRow"));
        auto rowLayout = new QHBoxLayout(personRow);
        rowLayout->setContentsMargins(14, 11, 14, 11);
        rowLayout->setSpacing(10);
        auto avatar = new QLabel(entry.name.trimmed().isEmpty() ? QStringLiteral("设") : entry.name.trimmed().left(1).toUpper(), personRow);
        avatar->setObjectName(QStringLiteral("deviceAvatar"));
        avatar->setFixedSize(40, 40);
        avatar->setAlignment(Qt::AlignCenter);
        auto personMeta = new QVBoxLayout;
        personMeta->setSpacing(2);
        auto nameLabel = new QLabel(entry.name, personRow);
        nameLabel->setObjectName(QStringLiteral("connectedPersonName"));
        nameLabel->setTextInteractionFlags(Qt::TextSelectableByMouse);
        auto onlineLabel = new QLabel(QStringLiteral("在线 · 可以立即发送"), personRow);
        onlineLabel->setObjectName(QStringLiteral("deviceStatusOnline"));
        onlineLabel->setSizePolicy(QSizePolicy::Fixed, QSizePolicy::Preferred);
        personMeta->addWidget(nameLabel);
        personMeta->addWidget(onlineLabel, 0, Qt::AlignLeft);

        auto sendFilesButton = new QPushButton(QStringLiteral("发文件"), personRow);
        sendFilesButton->setObjectName(QStringLiteral("sendFilesButton_%1").arg(entry.id));
        sendFilesButton->setProperty("role", QStringLiteral("primary"));
        sendFilesButton->setMinimumSize(82, 36);
        sendFilesButton->setAccessibleName(QStringLiteral("向%1发送文件").arg(entry.name));
        connect(sendFilesButton, &QPushButton::clicked, this, [this, id = entry.id]() { Q_EMIT sendFilesRequested(id); });

        auto clipboardButton = new QPushButton(QStringLiteral("发剪贴板"), personRow);
        clipboardButton->setObjectName(QStringLiteral("sendClipboardButton_%1").arg(entry.id));
        clipboardButton->setMinimumSize(92, 36);
        clipboardButton->setAccessibleName(QStringLiteral("向%1发送剪贴板").arg(entry.name));
        connect(clipboardButton, &QPushButton::clicked, this, [this, id = entry.id, name = entry.name]() {
            Q_EMIT sendActionRequested(id, name, QStringLiteral("clipboard"));
        });

        auto screenshotButton = new QPushButton(QStringLiteral("截全屏"), personRow);
        screenshotButton->setObjectName(QStringLiteral("sendScreenshotButton_%1").arg(entry.id));
        screenshotButton->setMinimumSize(82, 36);
        screenshotButton->setAccessibleName(QStringLiteral("截全屏并发送给%1").arg(entry.name));
        connect(screenshotButton, &QPushButton::clicked, this, [this, id = entry.id, name = entry.name]() {
            Q_EMIT sendActionRequested(id, name, QStringLiteral("full-screen"));
        });

        auto disconnectButton = new QPushButton(QStringLiteral("断开"), personRow);
        disconnectButton->setObjectName(QStringLiteral("disconnectButton_%1").arg(entry.id));
        disconnectButton->setProperty("role", QStringLiteral("danger"));
        disconnectButton->setMinimumSize(72, 36);
        disconnectButton->setToolTip(QStringLiteral("断开与“%1”的连接（不会解除配对）").arg(entry.name));
        disconnectButton->setAccessibleName(QStringLiteral("断开与%1的连接").arg(entry.name));
        connect(disconnectButton, &QPushButton::clicked, this, [this, disconnectButton, deviceId = entry.id]() {
            disconnectButton->setEnabled(false);
            Q_EMIT disconnectRequested(deviceId);
        });
        rowLayout->addWidget(avatar);
        rowLayout->addLayout(personMeta, 1);
        rowLayout->addWidget(sendFilesButton);
        rowLayout->addWidget(clipboardButton);
        rowLayout->addWidget(screenshotButton);
        rowLayout->addWidget(disconnectButton);
        m_connectedPeopleLayout->addWidget(personRow);
    }

    if (connectedCount == 0) {
        auto emptyLabel = new QLabel(QStringLiteral("暂无在线设备\n在下方找到对方设备并完成配对后，即可一键发送。"), this);
        emptyLabel->setObjectName(QStringLiteral("emptyState"));
        emptyLabel->setAlignment(Qt::AlignCenter);
        emptyLabel->setWordWrap(true);
        m_connectedPeopleLayout->addWidget(emptyLabel);
    }

    const QString connectedText = connectedCount == 0 ? QStringLiteral("尚未连接设备") : QStringLiteral("已连接 %1 台设备，可以开始发送").arg(connectedCount);
    m_connectionSummary->setText(connectedText);
    m_connectionSummary->setToolTip(connectedNames.isEmpty() ? connectedText : connectedNames.join(QStringLiteral("、")));
    m_connectionDot->setStyleSheet(connectedCount == 0 ? QStringLiteral("color: #687B82;") : QStringLiteral("color: #087A55;"));
}

void SettingsDialog::performPairAction(const QString &deviceId)
{
    const auto it = std::find_if(m_devices.cbegin(), m_devices.cend(), [&deviceId](const DeviceEntry &entry) {
        return entry.id == deviceId;
    });
    if (it == m_devices.cend()) {
        return;
    }

    DeviceDbusInterface device(deviceId);
    QDBusPendingReply<> reply;
    QString successMessage;
    QString noticeState = QStringLiteral("成功");
    if (it->requiresPairRepair()) {
        showFeedback(QStringLiteral("正在清除与“%1”的旧配对并重新发起配对…").arg(it->name), QStringLiteral("warning"));
        reply = device.unpair();
        reply.waitForFinished();
        if (reply.isError()) {
            const QString message = QStringLiteral("修复配对失败：%1").arg(reply.error().message());
            showFeedback(message, QStringLiteral("error"));
            Q_EMIT noticeRequested(QStringLiteral("失败"), message);
            QTimer::singleShot(500, this, &SettingsDialog::refreshDevices);
            return;
        }
        reply = device.requestPairing();
        successMessage = QStringLiteral("已重新向“%1”发送配对请求，请在对方设备确认").arg(it->name);
        noticeState = QStringLiteral("等待");
    } else if (it->paired) {
        if (QMessageBox::question(this,
                                  QStringLiteral("解除配对"),
                                  QStringLiteral("确定要解除与“%1”的配对吗？未完成的传输会立即结束。").arg(it->name))
            != QMessageBox::Yes) {
            return;
        }
        reply = device.unpair();
        successMessage = QStringLiteral("已解除与“%1”的配对").arg(it->name);
    } else if (it->pairRequestedByPeer) {
        reply = device.acceptPairing();
        successMessage = QStringLiteral("已接受“%1”的配对请求，正在建立连接").arg(it->name);
    } else if (it->pairRequested) {
        reply = device.cancelPairing();
        successMessage = QStringLiteral("已取消向“%1”发送的配对请求").arg(it->name);
    } else {
        reply = device.requestPairing();
        successMessage = QStringLiteral("配对请求已发送给“%1”，请在对方设备确认").arg(it->name);
        noticeState = QStringLiteral("等待");
    }
    reply.waitForFinished();
    if (reply.isError()) {
        const QString message = QStringLiteral("配对操作失败：%1").arg(reply.error().message());
        showFeedback(message, QStringLiteral("error"));
        Q_EMIT noticeRequested(QStringLiteral("失败"), message);
    } else {
        showFeedback(successMessage, noticeState == QStringLiteral("等待") ? QStringLiteral("warning") : QStringLiteral("success"));
        Q_EMIT noticeRequested(noticeState, successMessage);
    }
    QTimer::singleShot(350, this, &SettingsDialog::refreshDevices);
}

void SettingsDialog::addMapping()
{
    const QString deviceId = m_deviceCombo->currentData().toString();
    if (deviceId.isEmpty()) {
        QMessageBox::information(this, QStringLiteral("没有设备"), QStringLiteral("请先在 WiFi速传 中完成配对。"));
        return;
    }
    const auto device = std::find_if(m_devices.cbegin(), m_devices.cend(), [&deviceId](const DeviceEntry &entry) {
        return entry.id == deviceId;
    });
    if (device == m_devices.cend() || !device->paired) {
        QMessageBox::information(this, QStringLiteral("设备尚未配对"), QStringLiteral("请先完成配对，再创建快捷键映射。"));
        return;
    }
    HotkeyBinding binding;
    binding.deviceId = deviceId;
    binding.deviceName = m_deviceCombo->currentText().section(QStringLiteral(" · "), 0, 0);
    binding.action = QStringLiteral("clipboard");
    binding.enabled = true;
    addMappingRow(binding);
}

void SettingsDialog::addMappingRow(const HotkeyBinding &binding)
{
    const int row = m_mappingTable->rowCount();
    m_mappingTable->insertRow(row);
    auto enabledItem = new QTableWidgetItem;
    enabledItem->setFlags(Qt::ItemIsEnabled | Qt::ItemIsUserCheckable | Qt::ItemIsSelectable);
    enabledItem->setCheckState(binding.enabled ? Qt::Checked : Qt::Unchecked);
    enabledItem->setData(Qt::UserRole, binding.deviceId);
    m_mappingTable->setItem(row, 0, enabledItem);
    auto deviceItem = new QTableWidgetItem(binding.deviceName);
    deviceItem->setData(Qt::UserRole, binding.deviceId);
    m_mappingTable->setItem(row, 1, deviceItem);
    m_mappingTable->setCellWidget(row, 2, createActionCombo(m_mappingTable, binding.action));
    auto sequenceEdit = new QKeySequenceEdit(binding.sequence, m_mappingTable);
    sequenceEdit->setMaximumSequenceLength(1);
    sequenceEdit->setMinimumHeight(34);
    sequenceEdit->setToolTip(QStringLiteral("点击这里，然后直接按下组合键"));
    sequenceEdit->setAccessibleName(QStringLiteral("%1的快捷键录入框").arg(binding.deviceName));
    m_mappingTable->setCellWidget(row, 3, sequenceEdit);
    m_mappingTable->setRowHeight(row, 42);
    m_mappingHint->setText(QStringLiteral("录入方法：点击表格最后一列的输入框，然后直接按下所需组合键；每条映射只保存一个组合键。"));
}

void SettingsDialog::removeMapping()
{
    QList<int> rows;
    for (const QModelIndex &index : m_mappingTable->selectionModel()->selectedRows()) {
        rows.append(index.row());
    }
    std::sort(rows.begin(), rows.end(), std::greater<int>());
    for (int row : std::as_const(rows)) {
        m_mappingTable->removeRow(row);
    }
    if (m_mappingTable->rowCount() == 0) {
        m_mappingHint->setText(QStringLiteral("尚未设置快捷键。请先选择目标设备，再点击“添加快捷键映射”。"));
    }
}

void SettingsDialog::chooseReceiveDirectory()
{
    const QString directory = QFileDialog::getExistingDirectory(this, QStringLiteral("选择接收目录"), m_receiveDirectory->text());
    if (!directory.isEmpty()) {
        m_receiveDirectory->setText(directory);
    }
}

void SettingsDialog::applyAutoStart(bool enabled)
{
#ifdef Q_OS_WIN
    QSettings runKey(QStringLiteral("HKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion\\Run"), QSettings::NativeFormat);
    if (enabled) {
        runKey.setValue(QStringLiteral("WiFiSpeedTransfer"),
                        QStringLiteral("\"%1\" --background").arg(QDir::toNativeSeparators(QCoreApplication::applicationFilePath())));
    } else {
        runKey.remove(QStringLiteral("WiFiSpeedTransfer"));
    }
    runKey.sync();
#else
    Q_UNUSED(enabled)
#endif
}

void SettingsDialog::saveSettings()
{
    const QString receiveDirectory = m_receiveDirectory->text().trimmed();
    QTemporaryFile writeProbe(QDir(receiveDirectory).filePath(QStringLiteral(".kdeconnect-write-test-XXXXXX")));
    if (receiveDirectory.isEmpty() || !QDir().mkpath(receiveDirectory) || !writeProbe.open()) {
        QMessageBox::warning(this, QStringLiteral("接收目录不可用"), QStringLiteral("请选择当前用户可写入的接收目录。"));
        Q_EMIT noticeRequested(QStringLiteral("失败"), QStringLiteral("设置未保存：接收目录不可用"));
        return;
    }
    writeProbe.close();
    QVector<HotkeyBinding> bindings;
    for (int row = 0; row < m_mappingTable->rowCount(); ++row) {
        HotkeyBinding binding;
        binding.enabled = m_mappingTable->item(row, 0)->checkState() == Qt::Checked;
        binding.deviceId = m_mappingTable->item(row, 1)->data(Qt::UserRole).toString();
        binding.deviceName = m_mappingTable->item(row, 1)->text();
        binding.action = qobject_cast<QComboBox *>(m_mappingTable->cellWidget(row, 2))->currentData().toString();
        binding.sequence = qobject_cast<QKeySequenceEdit *>(m_mappingTable->cellWidget(row, 3))->keySequence();
        if (binding.deviceId.isEmpty() || binding.action.isEmpty() || binding.sequence.isEmpty()) {
            QMessageBox::warning(this, QStringLiteral("设置不完整"), QStringLiteral("每条映射都必须选择设备、动作和快捷键。"));
            Q_EMIT noticeRequested(QStringLiteral("失败"), QStringLiteral("设置未保存：快捷键映射不完整"));
            return;
        }
        bindings.append(binding);
    }
    const QString error = m_hotkeyManager->setBindings(bindings);
    const bool hasHotkeyFailure = !error.isEmpty();
    if (hasHotkeyFailure) {
        QMessageBox::warning(this, QStringLiteral("部分快捷键未注册"), error);
    }

    DaemonDbusInterface daemon;
    if (!m_senderName->text().trimmed().isEmpty()) {
        daemon.setAnnouncedName(m_senderName->text().trimmed());
    }
    for (const DeviceEntry &entry : std::as_const(m_devices)) {
        ReliableTransferDbusInterface transfer(entry.id);
        transfer.setReceiveDirectory(receiveDirectory);
    }
    QSettings settings(QStringLiteral("WiFiSpeedTransfer"), QStringLiteral("General"));
    settings.setValue(QStringLiteral("receiveDirectory"), receiveDirectory);
    settings.setValue(QStringLiteral("autoStart"), m_autoStart->isChecked());
    settings.setValue(QStringLiteral("stabilityEnhancementEnabled"), m_stabilityEnhancement->isChecked());
    settings.setValue(QStringLiteral("diagnosticsEnabled"), m_diagnosticsEnabled->isChecked());
    settings.sync();
    applyAutoStart(m_autoStart->isChecked());
    Q_EMIT noticeRequested(hasHotkeyFailure ? QStringLiteral("失败") : QStringLiteral("成功"),
                           hasHotkeyFailure ? QStringLiteral("设置已保存，但部分快捷键未注册") : QStringLiteral("设置已保存"));
    accept();
}
