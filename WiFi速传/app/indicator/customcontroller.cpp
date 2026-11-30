/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#include "customcontroller.h"

#include <QClipboard>
#include <QDBusPendingCallWatcher>
#include <QDBusPendingReply>
#include <QDesktopServices>
#include <QDir>
#include <QFileInfo>
#include <QFileDialog>
#include <QGuiApplication>
#include <QImage>
#include <QMimeData>
#include <QSaveFile>
#include <QScopedValueRollback>
#include <QSettings>
#include <QStandardPaths>
#include <QTimer>
#include <QUrl>
#include <QUuid>

#include "capturecontroller.h"
#include "dbusinterfaces/dbusinterfaces.h"
#include "diagnosticcollector.h"
#include "settingsdialog.h"
#include "transferoverlay.h"

CustomController::CustomController(QObject *parent)
    : QObject(parent)
    , m_hotkeys(new HotkeyManager(this))
    , m_daemon(new DaemonDbusInterface(this))
    , m_capture(new CaptureController(this))
    , m_overlay(new TransferOverlay)
    , m_diagnostics(new DiagnosticCollector(this))
{
    connect(m_daemon, &DaemonDbusInterface::deviceListChanged, this, &CustomController::refreshDevices, Qt::QueuedConnection);
    connect(m_hotkeys, &HotkeyManager::activated, this, &CustomController::executeBinding);
    connect(m_hotkeys, &HotkeyManager::registrationFailed, this, &CustomController::showError);
    connect(m_capture, &CaptureController::captureFailed, this, &CustomController::showError);
    connect(m_capture, &CaptureController::regionCaptured, this, [this](const QString &path) {
        const QString deviceId = m_pendingRegionDevice;
        m_pendingRegionDevice.clear();
        if (!deviceId.isEmpty()) {
            sendPath(deviceId, path, QStringLiteral("screenshot-region"));
        }
    });
    connect(m_capture, &CaptureController::captureCancelled, this, [this]() {
        m_pendingRegionDevice.clear();
    });
    connect(m_diagnostics, &DiagnosticCollector::bundleReady, this, [this](const QString &path) {
        m_overlay->updateTransfer(QString(), QStringLiteral("成功"), QStringLiteral("system"), 1, 1, QStringLiteral("诊断包已导出"));
        QDesktopServices::openUrl(QUrl::fromLocalFile(path));
    });
    connect(m_diagnostics, &DiagnosticCollector::bundleFailed, this, &CustomController::showError);
    QSettings settings(QStringLiteral("WiFiSpeedTransfer"), QStringLiteral("General"));
    m_diagnostics->setEnabled(settings.value(QStringLiteral("diagnosticsEnabled"), false).toBool());
    // Avoid entering a synchronous D-Bus wait while the freshly spawned
    // private daemon is still starting and this controller is only partially
    // constructed. The first refresh runs from the normal event loop instead.
    QTimer::singleShot(900, this, &CustomController::refreshDevices);
}

CustomController::~CustomController()
{
    delete m_overlay;
}

HotkeyManager *CustomController::hotkeyManager() const
{
    return m_hotkeys;
}

QList<CustomController::ActiveTransfer> CustomController::activeTransfers() const
{
    return m_activeTransfers.values();
}

void CustomController::refreshDevices()
{
    if (m_refreshInProgress) {
        return;
    }
    QScopedValueRollback<bool> refreshGuard(m_refreshInProgress, true);

    QDBusPendingReply<QStringList> reply = m_daemon->devices(false, true);
    reply.waitForFinished();
    if (reply.isError()) {
        return;
    }
    for (const QString &deviceId : reply.value()) {
        DeviceDbusInterface capabilityProbe(deviceId);
        if (!capabilityProbe.supportedPlugins().contains(QStringLiteral("reliabletransfer"))) {
            continue;
        }
        if (!m_devices.contains(deviceId)) {
            auto device = new DeviceDbusInterface(deviceId, this);
            m_devices.insert(deviceId, device);
            m_lastReachability.insert(deviceId, device->isReachable());
            if (m_hasCompletedInitialDeviceRefresh && device->isReachable()) {
                m_overlay->updateTransfer(QString(),
                                          QStringLiteral("成功"),
                                          QStringLiteral("system"),
                                          1,
                                          1,
                                          QStringLiteral("已连接“%1”，现在可以发送").arg(device->name()));
            }
            connect(device, &DeviceDbusInterface::reachableChangedProxy, this, [this, device, deviceId](bool reachable) {
                const bool wasReachable = m_lastReachability.value(deviceId, reachable);
                m_lastReachability.insert(deviceId, reachable);
                if (!reachable && wasReachable) {
                    if (!m_manualDisconnects.contains(deviceId)) {
                        m_overlay->updateTransfer(QString(),
                                                  QStringLiteral("等待"),
                                                  QStringLiteral("system"),
                                                  0,
                                                  0,
                                                  QStringLiteral("“%1”连接中断，正在自动恢复").arg(device->name()));
                        QTimer::singleShot(8000, this, [this, device, deviceId]() {
                            if (!device->isReachable() && !m_manualDisconnects.contains(deviceId)) {
                                m_overlay->updateTransfer(QString(),
                                                          QStringLiteral("失败"),
                                                          QStringLiteral("system"),
                                                          0,
                                                          0,
                                                          QStringLiteral("暂时无法连接“%1”，网络恢复后会继续重试").arg(device->name()));
                            }
                        });
                    }
                } else if (reachable && !wasReachable) {
                    m_overlay->updateTransfer(QString(),
                                              QStringLiteral("成功"),
                                              QStringLiteral("system"),
                                              1,
                                              1,
                                              QStringLiteral("已恢复与“%1”的连接").arg(device->name()));
                }
            });
        }
        transferFor(deviceId);
    }
    if (m_settings) {
        QMetaObject::invokeMethod(m_settings, &SettingsDialog::refreshDevices, Qt::QueuedConnection);
    }
    m_hasCompletedInitialDeviceRefresh = true;
}

ReliableTransferDbusInterface *CustomController::transferFor(const QString &deviceId)
{
    if (m_transfers.contains(deviceId)) {
        return m_transfers.value(deviceId);
    }
    auto transfer = new ReliableTransferDbusInterface(deviceId, this);
    connect(transfer,
            &ReliableTransferDbusInterface::transferProgress,
            this,
            [this, deviceId](const QString &taskId,
                             const QString &state,
                             const QString &direction,
                             qulonglong confirmedBytes,
                             qulonglong totalBytes,
                             const QString &message) {
                m_overlay->updateTransfer(taskId, state, direction, confirmedBytes, totalBytes, message);
                if (taskId.isEmpty()) {
                    return;
                }
                if (state == QStringLiteral("成功") || state == QStringLiteral("失败") || state == QStringLiteral("取消")) {
                    m_activeTransfers.remove(taskId);
                } else {
                    ActiveTransfer active;
                    active.deviceId = deviceId;
                    active.taskId = taskId;
                    active.state = state;
                    active.direction = direction;
                    active.confirmedBytes = confirmedBytes;
                    active.totalBytes = totalBytes;
                    m_activeTransfers.insert(taskId, active);
                }
            });
    connect(transfer, &ReliableTransferDbusInterface::transferFinished, this, [this](const QString &taskId, bool, const QString &) {
        m_activeTransfers.remove(taskId);
    });
    m_transfers.insert(deviceId, transfer);
    return transfer;
}

bool CustomController::deviceConnected(const QString &deviceId) const
{
    DeviceDbusInterface *device = m_devices.value(deviceId);
    return device && device->isReachable();
}

void CustomController::executeBinding(const HotkeyBinding &binding)
{
    if (!binding.enabled) {
        return;
    }
    if (!deviceConnected(binding.deviceId)) {
        showError(QStringLiteral("%1 当前离线；连接恢复后再发送").arg(binding.deviceName));
        return;
    }
    if (binding.action == QLatin1String("full-screen")) {
        const QString path = m_capture->captureFullScreen();
        if (!path.isEmpty()) {
            sendPath(binding.deviceId, path, QStringLiteral("screenshot-full"));
        }
    } else if (binding.action == QLatin1String("region")) {
        if (m_capture->isSelecting()) {
            m_capture->cancelRegionCapture();
            return;
        }
        m_pendingRegionDevice = binding.deviceId;
        m_capture->beginRegionCapture();
    } else {
        sendClipboard(binding.deviceId, binding.action == QLatin1String("copied-files"));
    }
}

void CustomController::triggerAction(const QString &deviceId, const QString &deviceName, const QString &action)
{
    HotkeyBinding binding;
    binding.deviceId = deviceId;
    binding.deviceName = deviceName;
    binding.action = action;
    binding.enabled = true;
    executeBinding(binding);
}

void CustomController::sendSelectedFiles(const QString &deviceId)
{
    if (!deviceConnected(deviceId)) {
        showError(QStringLiteral("目标设备当前离线"));
        return;
    }
    const QStringList paths = QFileDialog::getOpenFileNames(nullptr, QStringLiteral("选择要发送的文件"));
    if (paths.isEmpty()) {
        return;
    }
    QDBusPendingReply<QStringList> reply = transferFor(deviceId)->sendFiles(paths);
    auto watcher = new QDBusPendingCallWatcher(reply, this);
    connect(watcher, &QDBusPendingCallWatcher::finished, watcher, &QObject::deleteLater);
}

void CustomController::cancelTransfer(const QString &deviceId, const QString &taskId)
{
    transferFor(deviceId)->cancelTask(taskId);
}

void CustomController::disconnectDevice(const QString &deviceId)
{
    DeviceDbusInterface *device = m_devices.value(deviceId);
    if (!device) {
        return;
    }
    m_manualDisconnects.insert(deviceId);
    m_overlay->updateTransfer(QString(), QStringLiteral("离线"), QStringLiteral("system"), 0, 0, QStringLiteral("已主动断开，不会自动连接"));
    device->disconnectDevice();
}

void CustomController::reconnectDevice(const QString &deviceId)
{
    DeviceDbusInterface *device = m_devices.value(deviceId);
    if (!device) {
        return;
    }
    m_manualDisconnects.remove(deviceId);
    m_overlay->updateTransfer(QString(), QStringLiteral("等待"), QStringLiteral("system"), 0, 0, QStringLiteral("正在重新连接"));
    device->reconnectDevice();
}

QString CustomController::saveClipboardImage() const
{
    const QImage image = qvariant_cast<QImage>(QGuiApplication::clipboard()->mimeData()->imageData());
    if (image.isNull()) {
        return {};
    }
    const QString directory = QStandardPaths::writableLocation(QStandardPaths::GenericCacheLocation) + QStringLiteral("/wifispeedtransfer/screenshots");
    if (!QDir().mkpath(directory)) {
        return {};
    }
    const QString path = QDir(directory).filePath(QStringLiteral("剪贴板图片-%1.png").arg(QUuid::createUuid().toString(QUuid::WithoutBraces)));
    QSaveFile file(path);
    if (!file.open(QIODevice::WriteOnly) || !image.save(&file, "PNG") || !file.commit()) {
        return {};
    }
    return path;
}

void CustomController::sendClipboard(const QString &deviceId, bool filesOnly)
{
    const QMimeData *mime = QGuiApplication::clipboard()->mimeData(QClipboard::Clipboard);
    QStringList paths;
    if (mime->hasUrls()) {
        for (const QUrl &url : mime->urls()) {
            if (url.isLocalFile() && QFileInfo(url.toLocalFile()).isFile()) {
                paths.append(url.toLocalFile());
            }
        }
    }
    ReliableTransferDbusInterface *transfer = transferFor(deviceId);
    if (!paths.isEmpty()) {
        QDBusPendingReply<QStringList> reply = transfer->sendFiles(paths);
        auto watcher = new QDBusPendingCallWatcher(reply, this);
        connect(watcher, &QDBusPendingCallWatcher::finished, watcher, &QObject::deleteLater);
        return;
    }
    if (filesOnly) {
        showError(QStringLiteral("剪贴板中没有已复制的文件"));
        return;
    }
    if (mime->hasImage()) {
        const QString path = saveClipboardImage();
        if (path.isEmpty()) {
            showError(QStringLiteral("无法保存剪贴板图片"));
        } else {
            sendPath(deviceId, path, QStringLiteral("clipboard-image"));
        }
        return;
    }
    if (mime->hasText()) {
        const QString text = mime->text();
        const QByteArray utf8 = text.toUtf8();
        constexpr qsizetype DirectTextBytes = 8 * 1024 * 1024;
        if (utf8.size() > DirectTextBytes) {
            const QString directory = QStandardPaths::writableLocation(QStandardPaths::GenericDataLocation)
                + QStringLiteral("/wifispeedtransfer/reliable-transfer/text");
            if (!QDir().mkpath(directory)) {
                showError(QStringLiteral("无法创建大文本缓存目录"));
                return;
            }
            const QString path = QDir(directory).filePath(QStringLiteral("文字-%1.txt").arg(QUuid::createUuid().toString(QUuid::WithoutBraces)));
            QSaveFile file(path);
            if (!file.open(QIODevice::WriteOnly) || file.write(utf8) != utf8.size() || !file.commit()) {
                showError(QStringLiteral("无法保存待发送的大文本"));
                return;
            }
            sendPath(deviceId, path, QStringLiteral("text"));
            return;
        }
        QDBusPendingReply<QString> reply = transfer->sendText(text);
        auto watcher = new QDBusPendingCallWatcher(reply, this);
        connect(watcher, &QDBusPendingCallWatcher::finished, this, [this, watcher](QDBusPendingCallWatcher *) {
            QDBusPendingReply<QString> result = *watcher;
            if (result.isError() || result.value().isEmpty()) {
                showError(QStringLiteral("文字任务提交失败"));
            }
            watcher->deleteLater();
        });
        return;
    }
    showError(QStringLiteral("剪贴板中没有可发送的文字、图片或文件"));
}

void CustomController::sendPath(const QString &deviceId, const QString &path, const QString &kind)
{
    QDBusPendingReply<QString> reply = transferFor(deviceId)->sendFile(path, kind);
    auto watcher = new QDBusPendingCallWatcher(reply, this);
    connect(watcher, &QDBusPendingCallWatcher::finished, this, [this, watcher](QDBusPendingCallWatcher *) {
        QDBusPendingReply<QString> result = *watcher;
        if (result.isError() || result.value().isEmpty()) {
            showError(QStringLiteral("文件任务提交失败"));
        }
        watcher->deleteLater();
    });
}

void CustomController::showError(const QString &message)
{
    m_overlay->updateTransfer(QString(), QStringLiteral("失败"), QStringLiteral("system"), 0, 0, message);
}

void CustomController::openSettings()
{
    if (!m_settings) {
        m_settings = new SettingsDialog(m_hotkeys);
        m_settings->setAttribute(Qt::WA_DeleteOnClose);
        connect(m_settings, &SettingsDialog::disconnectRequested, this, &CustomController::disconnectDevice);
        connect(m_settings, &SettingsDialog::reconnectRequested, this, &CustomController::reconnectDevice);
        connect(m_settings, &SettingsDialog::sendActionRequested, this, &CustomController::triggerAction);
        connect(m_settings, &SettingsDialog::sendFilesRequested, this, &CustomController::sendSelectedFiles);
        connect(m_settings, &SettingsDialog::noticeRequested, this, [this](const QString &state, const QString &message) {
            const bool complete = state == QStringLiteral("成功");
            m_overlay->updateTransfer(QString(), state, QStringLiteral("system"), complete ? 1 : 0, complete ? 1 : 0, message);
        });
        connect(m_settings, &QDialog::accepted, this, [this]() {
            QSettings settings(QStringLiteral("WiFiSpeedTransfer"), QStringLiteral("General"));
            m_diagnostics->setEnabled(settings.value(QStringLiteral("diagnosticsEnabled"), false).toBool());
        });
    }
    m_settings->show();
    m_settings->raise();
    m_settings->activateWindow();
}

void CustomController::openDeviceManagement()
{
    openSettings();
    if (m_settings) {
        m_settings->showConnectionPage();
    }
}

void CustomController::openReceiveDirectory()
{
    QSettings settings(QStringLiteral("WiFiSpeedTransfer"), QStringLiteral("General"));
    const QString path = settings.value(QStringLiteral("receiveDirectory"), QStandardPaths::writableLocation(QStandardPaths::DownloadLocation)).toString();
    QDir().mkpath(path);
    QDesktopServices::openUrl(QUrl::fromLocalFile(path));
}

void CustomController::openLogDirectory()
{
    const QString path = QStandardPaths::writableLocation(QStandardPaths::GenericDataLocation) + QStringLiteral("/wifispeedtransfer/logs");
    QDir().mkpath(path);
    QDesktopServices::openUrl(QUrl::fromLocalFile(path));
}

void CustomController::exportDiagnostics()
{
    m_diagnostics->exportBundle();
}
