/*
 * SPDX-FileCopyrightText: 2016 Aleix Pol Gonzalez <aleixpol@kde.org>
 *
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#include <QApplication>
#include <QCursor>
#include <QDBusConnection>
#include <QDBusMessage>
#include <QIcon>
#include <QMenu>
#include <QPointer>
#include <QProcess>
#ifndef KDECONNECT_WINDOWS_CUSTOM
#include <QQuickStyle>
#endif
#include <QThread>
#include <QTimer>

#include <algorithm>
#include <cstdio>
#include <utility>

#ifdef Q_OS_WIN
#include <Windows.h>
#endif

#ifdef Q_OS_WIN
#include <QSystemTrayIcon>
#else
#include <KStatusNotifierItem>
#endif

#include <KAboutData>
#include <KColorSchemeManager>
#include <KCrash>
#include <KDBusService>
#include <KLocalizedString>

#include "dbusinterfaces/dbusinterfaces.h"
#include "customcontroller.h"
#include "kdeconnect-version.h"
#include "models/devicesmodel.h"
#include "models/devicessortproxymodel.h"

#include <dbushelper.h>
#include <filelogger.h>

#include "indicatorhelper.h"
#include "pairingnotifier.h"
int main(int argc, char **argv)
{
#ifdef Q_OS_WIN
    // Region overlays and centered progress windows use logical Qt geometry;
    // declare Per-Monitor V2 awareness before QApplication creates any HWND.
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    // If ran from a console, redirect the output there
    if (AttachConsole(ATTACH_PARENT_PROCESS)) {
        freopen("CONOUT$", "w", stdout);
        freopen("CONOUT$", "w", stderr);
    }
#endif

    QApplication app(argc, argv);
    installKdeConnectFileLogger(QStringLiteral("kdeconnect-indicator"));

    // User-initiated launches open the main window. Background launchers such
    // as Windows startup and the daemon must opt in to tray-only startup.
    const bool launchInBackground = app.arguments().contains(QStringLiteral("--background"), Qt::CaseInsensitive);
#ifdef Q_OS_WIN
    constexpr wchar_t ShowMainEventName[] = L"Local\\WiFiSpeedTransfer.ShowMainWindow";
    HANDLE showMainEvent = CreateEventW(nullptr, FALSE, FALSE, ShowMainEventName);
    const bool ownsShowMainEvent = showMainEvent != nullptr && GetLastError() != ERROR_ALREADY_EXISTS;
    // Directly launching kdeconnect-indicator.exe while the branded instance
    // is already running should raise that instance too.
    if (showMainEvent != nullptr && !ownsShowMainEvent && !launchInBackground) {
        SetEvent(showMainEvent);
    }
#endif

    IndicatorHelper helper;
    helper.startDaemon();

    KAboutData aboutData(QStringLiteral("wifispeedtransfer"),
                         QStringLiteral("WiFi速传"),
#ifdef KDECONNECT_CUSTOM_VERSION
                         QStringLiteral(KDECONNECT_CUSTOM_VERSION),
#else
                         QStringLiteral(KDECONNECT_VERSION_STRING),
#endif
                         QStringLiteral("局域网可靠传输、剪贴板同步与快捷键工具"),
                         KAboutLicense::GPL,
                         QStringLiteral("© 2016–2025 KDE Connect Team；© 2026 WiFi速传 contributors"));
    aboutData.addAuthor(i18n("Aleix Pol Gonzalez"), {}, QStringLiteral("aleixpol@kde.org"));
    aboutData.addAuthor(i18n("Albert Vaca Cintora"), {}, QStringLiteral("albertvaka@kde.org"));
    aboutData.setProgramLogo(QIcon::fromTheme(QStringLiteral("wifispeedtransfer")));
    KAboutData::setApplicationData(aboutData);

#if defined(Q_OS_WIN) || defined(Q_OS_MAC)
    // Ensure we have a suitable color theme set for light/dark mode. KColorSchemeManager implicitly applies
    // a suitable default theme.
    KColorSchemeManager::instance();
    // Force breeze style to ensure coloring works consistently in dark mode. Specifically tab colors have
    // troubles on windows.
    QApplication::setStyle(QStringLiteral("breeze"));
    // Force breeze icon theme to ensure we can correctly adapt icons to color changes WRT dark/light mode.
    // Without this we may end up with hicolor and fail to support icon recoloring.
    QIcon::setThemeName(QStringLiteral("breeze"));
    QIcon::setFallbackThemeName(QStringLiteral("hicolor"));
#else
    QIcon::setFallbackThemeName(QStringLiteral("breeze"));
#endif

#ifndef KDECONNECT_WINDOWS_CUSTOM
    // Default to org.kde.desktop style unless the user forces another style
    if (qEnvironmentVariableIsEmpty("QT_QUICK_CONTROLS_STYLE")) {
        QQuickStyle::setStyle(QStringLiteral("org.kde.desktop"));
    }
#endif

    KCrash::initialize();

    KDBusService dbusService(KDBusService::Unique);

    DevicesModel model;
    // The custom UI always keeps paired devices visible and exposes exactly
    // two connection states: connected or offline.
    model.setDisplayFilter(DevicesModel::Paired);
    DevicesSortProxyModel proxyModel;
    proxyModel.setSourceModel(&model);
    QMenu *menu = new QMenu;

    DaemonDbusInterface iface;
    CustomController customController;
    QObject::connect(&dbusService,
                     &KDBusService::activateRequested,
                     &customController,
                     [&customController](const QStringList &arguments, const QString &) {
                         if (!arguments.contains(QStringLiteral("--background"), Qt::CaseInsensitive)) {
                             customController.openSettings();
                         }
                     });

    // Double-clicking either executable opens the main page. Tests retain an
    // explicit override, while background startup remains tray-only.
    if (!launchInBackground || qEnvironmentVariableIntValue("KDECONNECT_CUSTOM_SHOW_SETTINGS") == 1) {
        // Give the freshly spawned private D-Bus/daemon a brief moment to come
        // online before SettingsDialog performs its initial synchronous reads.
        // This also makes the very first portable launch reliably show a window.
        QTimer::singleShot(700, &customController, &CustomController::openSettings);
    }
#ifdef Q_OS_WIN
    QTimer showMainEventTimer;
    if (showMainEvent != nullptr) {
        QObject::connect(&showMainEventTimer, &QTimer::timeout, &customController, [&customController, showMainEvent]() {
            if (WaitForSingleObject(showMainEvent, 0) == WAIT_OBJECT_0) {
                customController.openSettings();
            }
        });
        showMainEventTimer.start(100);
    }
#endif

    auto connectedDeviceNames = [&proxyModel]() {
        QStringList names;
        for (int row = 0; row < proxyModel.rowCount(); ++row) {
            QObject *object = proxyModel.data(proxyModel.index(row, 0), DevicesModel::DeviceRole).value<QObject *>();
            if (auto device = qobject_cast<DeviceDbusInterface *>(object);
                device && device->supportedPlugins().contains(QStringLiteral("reliabletransfer")) && device->isReachable()) {
                names.append(device->name());
            }
        }
        return names;
    };

    auto refreshMenu = [&iface, &proxyModel, &menu, &customController, &connectedDeviceNames]() {
        menu->clear();
        menu->addAction(QIcon::fromTheme(QStringLiteral("configure")), QStringLiteral("快捷键与传输设置"), &customController, &CustomController::openSettings);
        menu->addAction(QIcon::fromTheme(QStringLiteral("network-connect")),
                        QStringLiteral("配对与设备管理"),
                        &customController,
                        &CustomController::openDeviceManagement);
        menu->addSeparator();
        const QStringList connectedNames = connectedDeviceNames();
        menu->addSection(connectedNames.isEmpty()
                             ? QStringLiteral("当前已连接：0 人")
                             : QStringLiteral("当前已连接：%1 人 · %2").arg(connectedNames.size()).arg(connectedNames.join(QStringLiteral("、"))));
        QList<DeviceDbusInterface *> connectedDevices;
        QList<DeviceDbusInterface *> offlineDevices;
        for (int i = 0, count = proxyModel.rowCount(); i < count; ++i) {
            QObject *deviceObject = proxyModel.data(proxyModel.index(i, 0), DevicesModel::DeviceRole).value<QObject *>();
            DeviceDbusInterface *device = qobject_cast<DeviceDbusInterface *>(deviceObject);
            if (device == nullptr)
                continue;
            if (!device->supportedPlugins().contains(QStringLiteral("reliabletransfer")))
                continue;

            (device->isReachable() ? connectedDevices : offlineDevices).append(device);
        }

        menu->addSection(QStringLiteral("已连接人员（%1 人）").arg(connectedDevices.size()));
        if (connectedDevices.isEmpty()) {
            QAction *emptyAction = menu->addAction(QStringLiteral("暂时没有已连接人员"));
            emptyAction->setEnabled(false);
        }
        for (DeviceDbusInterface *device : std::as_const(connectedDevices)) {
            QMenu *deviceMenu = menu->addMenu(QIcon::fromTheme(device->iconName()), device->name());
            deviceMenu->addAction(QStringLiteral("发送剪贴板文字 / 图片"), deviceMenu, [&customController, device]() {
                customController.triggerAction(device->id(), device->name(), QStringLiteral("clipboard"));
            });
            deviceMenu->addAction(QStringLiteral("发送已复制文件"), deviceMenu, [&customController, device]() {
                customController.triggerAction(device->id(), device->name(), QStringLiteral("copied-files"));
            });
            deviceMenu->addAction(QStringLiteral("选择文件并发送…"), deviceMenu, [&customController, device]() {
                customController.sendSelectedFiles(device->id());
            });
            deviceMenu->addSeparator();
            deviceMenu->addAction(QStringLiteral("整屏截图并发送"), deviceMenu, [&customController, device]() {
                customController.triggerAction(device->id(), device->name(), QStringLiteral("full-screen"));
            });
            deviceMenu->addAction(QStringLiteral("框选截图并发送"), deviceMenu, [&customController, device]() {
                customController.triggerAction(device->id(), device->name(), QStringLiteral("region"));
            });
            deviceMenu->addSeparator();
            deviceMenu->addAction(QStringLiteral("主动断开"), deviceMenu, [&customController, device]() {
                customController.disconnectDevice(device->id());
            });
        }

        if (!offlineDevices.isEmpty()) {
            menu->addSeparator();
            menu->addSection(QStringLiteral("离线设备"));
            for (DeviceDbusInterface *device : std::as_const(offlineDevices)) {
                QMenu *deviceMenu = menu->addMenu(QIcon::fromTheme(device->iconName()), QStringLiteral("%1 · 离线").arg(device->name()));
                deviceMenu->addAction(QStringLiteral("重新连接"), deviceMenu, [&customController, device]() {
                    customController.reconnectDevice(device->id());
                });
            }
        }
        const QList<CustomController::ActiveTransfer> transfers = customController.activeTransfers();
        if (!transfers.isEmpty()) {
            menu->addSeparator();
            menu->addSection(QStringLiteral("当前传输"));
            for (const CustomController::ActiveTransfer &transfer : transfers) {
                const int percent = transfer.totalBytes == 0 ? 0 : int(std::min<qulonglong>(100, transfer.confirmedBytes * 100 / transfer.totalBytes));
                const QString direction = transfer.direction == QLatin1String("receive") ? QStringLiteral("接收") : QStringLiteral("发送");
                QMenu *taskMenu = menu->addMenu(QStringLiteral("%1%2 · %3%").arg(direction, transfer.state).arg(percent));
                taskMenu->addAction(QStringLiteral("取消任务"), taskMenu, [&customController, transfer]() {
                    customController.cancelTransfer(transfer.deviceId, transfer.taskId);
                });
            }
        }
        const QStringList requests = iface.pairingRequests();
        if (!requests.isEmpty()) {
            bool sectionAdded = false;
            for (const auto &req : requests) {
                DeviceDbusInterface device(req);
                if (!sectionAdded) {
                    menu->addSection(QStringLiteral("配对请求"));
                    sectionAdded = true;
                }
                auto pairMenu = menu->addMenu(device.name());
                pairMenu->addAction(QStringLiteral("接受配对"), pairMenu, [req]() {
                    DeviceDbusInterface request(req);
                    request.acceptPairing();
                });
                pairMenu->addAction(QStringLiteral("拒绝"), pairMenu, [req]() {
                    DeviceDbusInterface request(req);
                    request.cancelPairing();
                });
            }
        }
        menu->addSeparator();
        menu->addAction(QIcon::fromTheme(QStringLiteral("folder-download")), QStringLiteral("打开接收目录"), &customController, &CustomController::openReceiveDirectory);
        menu->addAction(QIcon::fromTheme(QStringLiteral("document-open-recent")), QStringLiteral("打开日志目录"), &customController, &CustomController::openLogDirectory);
        menu->addAction(QIcon::fromTheme(QStringLiteral("document-save")), QStringLiteral("导出诊断包"), &customController, &CustomController::exportDiagnostics);
        // Add quit menu
#if defined(Q_OS_MAC)
        menu->addAction(i18n("Quit"), qApp, []() {
            auto message = QDBusMessage::createMethodCall(QStringLiteral("org.kde.kdeconnect.daemon"),
                                                          QStringLiteral("/MainApplication"),
                                                          QStringLiteral("org.qtproject.Qt.QCoreApplication"),
                                                          QStringLiteral("quit"));
            QDBusConnection::sessionBus().call(message, QDBus::NoBlock);
            qApp->quit();
        });
#elif defined(Q_OS_WIN)
        menu->addAction(QIcon::fromTheme(QStringLiteral("application-exit")), QStringLiteral("退出程序"), qApp, []() {
            auto message = QDBusMessage::createMethodCall(QStringLiteral("org.kde.wifispeedtransfer.daemon"),
                                                          QStringLiteral("/MainApplication"),
                                                          QStringLiteral("org.qtproject.Qt.QCoreApplication"),
                                                          QStringLiteral("quit"));
            QDBusConnection::sessionBus().call(message, QDBus::Block, 2000);
            qApp->quit();
        });
#endif
    };

    QObject::connect(&iface, &DaemonDbusInterface::pairingRequestsChanged, &model, refreshMenu);
    QObject::connect(&model, &DevicesModel::rowsInserted, &model, refreshMenu);
    QObject::connect(&model, &DevicesModel::rowsRemoved, &model, refreshMenu);
    QObject::connect(&model, &DevicesModel::rowsChanged, &model, refreshMenu);
    QObject::connect(menu, &QMenu::aboutToShow, &model, refreshMenu);

    // Run icon to add icon path (if necessary)
    helper.iconPathHook();

#ifdef Q_OS_WIN
    QSystemTrayIcon systray;
    helper.systrayIconHook(systray);
    systray.setVisible(true);
    auto updateTrayTooltip = [&systray, &connectedDeviceNames]() {
        const QStringList connectedNames = connectedDeviceNames();
        systray.setToolTip(connectedNames.isEmpty()
                               ? QStringLiteral("WiFi速传 · 当前已连接 0 人")
                               : QStringLiteral("WiFi速传 · 当前已连接 %1 人：%2")
                                     .arg(connectedNames.size())
                                     .arg(connectedNames.join(QStringLiteral("、"))));
    };
    QObject::connect(&model, &DevicesModel::rowsInserted, &model, updateTrayTooltip);
    QObject::connect(&model, &DevicesModel::rowsRemoved, &model, updateTrayTooltip);
    QObject::connect(&model, &DevicesModel::rowsChanged, &model, updateTrayTooltip);
    QObject::connect(&systray, &QSystemTrayIcon::activated, &systray, [&customController](QSystemTrayIcon::ActivationReason reason) {
        if (reason == QSystemTrayIcon::Trigger) {
            customController.openSettings();
        }
    });

    systray.setContextMenu(menu);
    PairingNotifier pairingNotifier(&systray, &iface);
    QObject::connect(&pairingNotifier, &PairingNotifier::openPairingRequested, &customController, &CustomController::openDeviceManagement);
    updateTrayTooltip();
#else
    KStatusNotifierItem systray;
    helper.systrayIconHook(systray);
    systray.setToolTip(QStringLiteral("wifispeedtransfer"), QStringLiteral("WiFi速传"), QStringLiteral("WiFi速传"));
    systray.setCategory(KStatusNotifierItem::Communications);
    systray.setStatus(KStatusNotifierItem::Passive);
    systray.setStandardActionsEnabled(false);
    QObject::connect(&model, &DevicesModel::rowsChanged, &model, [&systray, &model]() {
        const auto count = model.rowCount();
#ifndef Q_OS_MACOS // On MacOS, setting status to Active disables color theme syncing of the menu icon
        systray.setStatus(count == 0 ? KStatusNotifierItem::Passive : KStatusNotifierItem::Active);
#endif
        systray.setToolTip(QStringLiteral("wifispeedtransfer"), QStringLiteral("WiFi速传"), i18np("%1 device connected", "%1 devices connected", count));
    });

    systray.setContextMenu(menu);
#endif

    refreshMenu();
    // UI automation can display the real tray menu without clicking the
    // notification area. This is opt-in and has no effect in normal use.
    if (qEnvironmentVariableIntValue("KDECONNECT_CUSTOM_SHOW_TRAY_MENU") == 1) {
        QTimer::singleShot(0, menu, [menu]() {
            menu->popup(QCursor::pos());
        });
    }

    app.setQuitOnLastWindowClosed(false);

    const int exitCode = app.exec();
#ifdef Q_OS_WIN
    if (showMainEvent != nullptr) {
        CloseHandle(showMainEvent);
    }
#endif
    return exitCode;
}
