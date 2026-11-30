/**
 * SPDX-FileCopyrightText: 2026 WiFi速传 contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#include "pairingnotifier.h"

#include <QSystemTrayIcon>
#include <QTimer>

#include "dbusinterfaces/dbusinterfaces.h"

PairingNotifier::PairingNotifier(QSystemTrayIcon *trayIcon, DaemonDbusInterface *daemon, QObject *parent)
    : QObject(parent)
    , m_trayIcon(trayIcon)
    , m_daemon(daemon)
{
    Q_ASSERT(m_trayIcon);
    Q_ASSERT(m_daemon);
    connect(m_daemon, &DaemonDbusInterface::pairingRequestsChanged, this, [this]() {
        // Device objects and their D-Bus properties are exported in the same
        // event-loop turn. Defer the read so the notification has the device
        // name when available.
        QTimer::singleShot(0, this, &PairingNotifier::refresh);
    });
    connect(m_trayIcon, &QSystemTrayIcon::messageClicked, this, [this]() {
        if (!m_visibleRequests.isEmpty()) {
            Q_EMIT openPairingRequested();
        }
    });
    QTimer::singleShot(0, this, &PairingNotifier::refresh);
}

void PairingNotifier::refresh()
{
    const QStringList requestIds = m_daemon->pairingRequests();
    const QSet<QString> current(requestIds.cbegin(), requestIds.cend());
    const QSet<QString> newlyVisible = current - m_visibleRequests;
    m_visibleRequests = current;
    if (newlyVisible.isEmpty()) {
        return;
    }

    QStringList details;
    for (const QString &deviceId : newlyVisible) {
        DeviceDbusInterface device(deviceId);
        const QString deviceName = device.name().trimmed();
        const QString name = deviceName.isEmpty() ? QStringLiteral("未知设备") : deviceName;
        details.append(name);
    }
    details.append(QStringLiteral("请在 30 秒内点击此提醒，查看验证码并确认。"));
    m_trayIcon->showMessage(QStringLiteral("收到配对请求"), details.join(QStringLiteral("\n\n")), QSystemTrayIcon::Information, 30000);
}
