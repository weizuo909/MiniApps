/**
 * SPDX-FileCopyrightText: 2013 Albert Vaca <albertvaka@gmail.com>
 *
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#ifndef LANDEVICELINK_H
#define LANDEVICELINK_H

#include <QObject>
#include <QElapsedTimer>
#include <QPointer>
#include <QSslSocket>
#include <QString>
#include <QTimer>

#include "backends/devicelink.h"
#include "compositeuploadjob.h"
#include "deviceinfo.h"
#include "uploadjob.h"
#include <kdeconnectcore_export.h>

class LanLinkProvider;

class KDECONNECTCORE_EXPORT LanDeviceLink : public DeviceLink
{
    Q_OBJECT

public:
    LanDeviceLink(const DeviceInfo &deviceInfo, LanLinkProvider *parent, QSslSocket *socket);
    void reset(QSslSocket *socket);

    bool sendPacket(NetworkPacket &np) override;

    DeviceInfo deviceInfo() const override
    {
        return m_deviceInfo;
    }

    QString address() const override
    {
        return hostAddress().toString();
    }

    QHostAddress hostAddress() const;
    QSslSocket *socket() const
    {
        return m_socket;
    }

private Q_SLOTS:
    void dataReceived();
    void heartbeatTick();

private:
    QSslSocket *m_socket;
    QPointer<CompositeUploadJob> m_compositeUploadJob;
    DeviceInfo m_deviceInfo;
    QTimer m_heartbeatTimer;
    quint64 m_connectionGeneration = 0;
    quint64 m_heartbeatSequence = 0;
    QElapsedTimer m_lastHeartbeatReply;
};

#endif
