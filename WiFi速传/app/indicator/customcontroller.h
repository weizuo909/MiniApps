/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#pragma once

#include <QHash>
#include <QObject>
#include <QPointer>
#include <QSet>

#include "hotkeymanager.h"

class CaptureController;
class DaemonDbusInterface;
class DiagnosticCollector;
class DeviceDbusInterface;
class ReliableTransferDbusInterface;
class SettingsDialog;
class TransferOverlay;

class CustomController : public QObject
{
    Q_OBJECT
public:
    struct ActiveTransfer {
        QString deviceId;
        QString taskId;
        QString state;
        QString direction;
        qulonglong confirmedBytes = 0;
        qulonglong totalBytes = 0;
    };

    explicit CustomController(QObject *parent = nullptr);
    ~CustomController() override;

    HotkeyManager *hotkeyManager() const;
    QList<ActiveTransfer> activeTransfers() const;

public Q_SLOTS:
    void openSettings();
    void openDeviceManagement();
    void openReceiveDirectory();
    void openLogDirectory();
    void exportDiagnostics();
    void refreshDevices();
    void triggerAction(const QString &deviceId, const QString &deviceName, const QString &action);
    void sendSelectedFiles(const QString &deviceId);
    void cancelTransfer(const QString &deviceId, const QString &taskId);
    void disconnectDevice(const QString &deviceId);
    void reconnectDevice(const QString &deviceId);

private:
    void executeBinding(const HotkeyBinding &binding);
    ReliableTransferDbusInterface *transferFor(const QString &deviceId);
    bool deviceConnected(const QString &deviceId) const;
    void sendPath(const QString &deviceId, const QString &path, const QString &kind);
    void sendClipboard(const QString &deviceId, bool filesOnly);
    QString saveClipboardImage() const;
    void showError(const QString &message);

    HotkeyManager *m_hotkeys;
    DaemonDbusInterface *m_daemon;
    CaptureController *m_capture;
    TransferOverlay *m_overlay;
    DiagnosticCollector *m_diagnostics;
    QPointer<SettingsDialog> m_settings;
    QHash<QString, ReliableTransferDbusInterface *> m_transfers;
    QHash<QString, DeviceDbusInterface *> m_devices;
    QHash<QString, bool> m_lastReachability;
    QHash<QString, ActiveTransfer> m_activeTransfers;
    QSet<QString> m_manualDisconnects;
    QString m_pendingRegionDevice;
    bool m_hasCompletedInitialDeviceRefresh = false;
    bool m_refreshInProgress = false;
};
