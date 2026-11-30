/**
 * SPDX-FileCopyrightText: 2026 WiFi速传 contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#pragma once

#include <QObject>
#include <QSet>

class DaemonDbusInterface;
class QSystemTrayIcon;

class PairingNotifier : public QObject
{
    Q_OBJECT

public:
    PairingNotifier(QSystemTrayIcon *trayIcon, DaemonDbusInterface *daemon, QObject *parent = nullptr);

Q_SIGNALS:
    void openPairingRequested();

private:
    void refresh();

    QSystemTrayIcon *m_trayIcon;
    DaemonDbusInterface *m_daemon;
    QSet<QString> m_visibleRequests;
};
