/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#pragma once

#include <QDialog>

#include "customconnectionstate.h"
#include "hotkeymanager.h"

class QCheckBox;
class QComboBox;
class QLabel;
class QLineEdit;
class QPushButton;
class QStackedWidget;
class QTableWidget;
class QVBoxLayout;

class SettingsDialog : public QDialog
{
    Q_OBJECT
public:
    explicit SettingsDialog(HotkeyManager *hotkeyManager, QWidget *parent = nullptr);

public Q_SLOTS:
    void refreshDevices();
    void showConnectionPage();

Q_SIGNALS:
    void disconnectRequested(const QString &deviceId);
    void reconnectRequested(const QString &deviceId);
    void sendActionRequested(const QString &deviceId, const QString &deviceName, const QString &action);
    void sendFilesRequested(const QString &deviceId);
    void noticeRequested(const QString &state, const QString &message);

private Q_SLOTS:
    void addMapping();
    void performManualConnect();
    void removeMapping();
    void chooseReceiveDirectory();
    void saveSettings();
    void showShortcutPage();
    void showGeneralSettingsPage();
    void showWifiQrCode();

private:
    struct DeviceEntry {
        QString id;
        QString name;
        bool reachable = false;
        bool paired = false;
        bool pairRequested = false;
        bool pairRequestedByPeer = false;
        bool compatible = false;

        bool isConnected() const
        {
            return CustomConnectionState::isConnected(reachable, paired, compatible);
        }

        bool requiresPairRepair() const
        {
            return CustomConnectionState::requiresPairRepair(reachable, paired, compatible);
        }
    };

    void addMappingRow(const HotkeyBinding &binding);
    void loadGeneralSettings();
    void applyAutoStart(bool enabled);
    void clearConnectedPeople();
    void updateConnectedPeople();
    void updateDiscoveryTable();
    void refreshLocalNetworkInfo();
    void performPairAction(const QString &deviceId);
    void selectPage(int index);
    void showFeedback(const QString &message, const QString &tone = QStringLiteral("info"));

    HotkeyManager *m_hotkeyManager;
    QStackedWidget *m_pages;
    QPushButton *m_devicesNav;
    QPushButton *m_shortcutsNav;
    QPushButton *m_settingsNav;
    QComboBox *m_deviceCombo;
    QLineEdit *m_manualAddress;
    QLabel *m_discoveryFeedback;
    QLabel *m_connectionDot;
    QLabel *m_connectionSummary;
    QLabel *m_wifiName;
    QLabel *m_wifiStatus;
    QLabel *m_downloadLinkSpeed;
    QLabel *m_uploadLinkSpeed;
    QLabel *m_localIp;
    QVBoxLayout *m_connectedPeopleLayout;
    QVBoxLayout *m_nearbyDevicesLayout;
    QLabel *m_mappingHint;
    QTableWidget *m_mappingTable;
    QLineEdit *m_senderName;
    QLineEdit *m_receiveDirectory;
    QCheckBox *m_autoStart;
    QCheckBox *m_stabilityEnhancement;
    QCheckBox *m_diagnosticsEnabled;
    QVector<DeviceEntry> m_devices;
    bool m_refreshInProgress = false;
};
