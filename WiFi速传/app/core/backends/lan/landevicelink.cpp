/**
 * SPDX-FileCopyrightText: 2013 Albert Vaca <albertvaka@gmail.com>
 *
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#include "landevicelink.h"

#include <KLocalizedString>

#include "backends/linkprovider.h"
#include "core_debug.h"
#include "daemon.h"
#include "kdeconnectconfig.h"
#include "lanlinkprovider.h"
#include "plugins/share/shareplugin.h"

// This is a huge size for a single packet, but I'm being conservative given there wasn't a limit before and I don't want to break things
static const int MAX_PACKET_SIZE = 32 * 1024 * 1024;
static const auto PACKET_TYPE_CORE_HEARTBEAT = "kdeconnect.custom.heartbeat";
static constexpr int HEARTBEAT_INTERVAL_MS = 5000;
static constexpr int HEARTBEAT_TIMEOUT_MS = 15000;

LanDeviceLink::LanDeviceLink(const DeviceInfo &deviceInfo, LanLinkProvider *parent, QSslSocket *socket)
    : DeviceLink(deviceInfo.id, parent)
    , m_socket(nullptr)
    , m_deviceInfo(deviceInfo)
{
    m_heartbeatTimer.setInterval(HEARTBEAT_INTERVAL_MS);
    m_heartbeatTimer.setTimerType(Qt::CoarseTimer);
    connect(&m_heartbeatTimer, &QTimer::timeout, this, &LanDeviceLink::heartbeatTick);
    reset(socket);
}

void LanDeviceLink::reset(QSslSocket *socket)
{
    m_heartbeatTimer.stop();
    if (m_socket) {
        disconnect(m_socket, nullptr, this, nullptr);
        delete m_socket;
    }

    m_socket = socket;
    socket->setParent(this);

    connect(socket, &QAbstractSocket::disconnected, this, [this, socket]() {
        qCInfo(KDECONNECT_CORE) << "connection_event reason=Disconnected device=" << deviceId()
                                << "generation=" << m_connectionGeneration << "peer=" << socket->peerAddress()
                                << "socketError=" << socket->error() << "message=" << socket->errorString();
        deleteLater();
    });
    connect(socket, &QAbstractSocket::errorOccurred, this, [this, socket](QAbstractSocket::SocketError error) {
        qCWarning(KDECONNECT_CORE) << "connection_event reason=SocketError device=" << deviceId()
                                   << "generation=" << m_connectionGeneration << "error=" << error
                                   << "message=" << socket->errorString();
    });
    connect(socket, &QAbstractSocket::readyRead, this, &LanDeviceLink::dataReceived);

    ++m_connectionGeneration;
    m_heartbeatSequence = 0;
    m_lastHeartbeatReply.start();
    m_heartbeatTimer.start();
    qCInfo(KDECONNECT_CORE) << "connection_event reason=Connected device=" << deviceId() << "generation=" << m_connectionGeneration;
}

void LanDeviceLink::heartbeatTick()
{
    if (!m_socket || m_socket->state() != QAbstractSocket::ConnectedState) {
        return;
    }

    if (m_lastHeartbeatReply.isValid() && m_lastHeartbeatReply.elapsed() >= HEARTBEAT_TIMEOUT_MS) {
        qCWarning(KDECONNECT_CORE) << "connection_event reason=HeartbeatTimeout device=" << deviceId() << "generation=" << m_connectionGeneration;
        m_heartbeatTimer.stop();
        m_socket->abort();
        return;
    }

    NetworkPacket heartbeat(QString::fromLatin1(PACKET_TYPE_CORE_HEARTBEAT));
    heartbeat.set(QStringLiteral("kind"), QStringLiteral("ping"));
    heartbeat.set(QStringLiteral("generation"), m_connectionGeneration);
    heartbeat.set(QStringLiteral("sequence"), ++m_heartbeatSequence);
    if (m_socket->write(heartbeat.serialize()) < 0) {
        qCWarning(KDECONNECT_CORE) << "connection_event reason=HeartbeatWriteFailed device=" << deviceId() << m_socket->errorString();
        m_heartbeatTimer.stop();
        m_socket->abort();
    }
}

QHostAddress LanDeviceLink::hostAddress() const
{
    if (!m_socket) {
        return QHostAddress::Null;
    }
    QHostAddress addr = m_socket->peerAddress();
    if (addr.protocol() == QAbstractSocket::IPv6Protocol) {
        bool success;
        QHostAddress convertedAddr = QHostAddress(addr.toIPv4Address(&success));
        if (success) {
            qCDebug(KDECONNECT_CORE) << "Converting IPv6" << addr << "to IPv4" << convertedAddr;
            addr = convertedAddr;
        }
    }
    return addr;
}

bool LanDeviceLink::sendPacket(NetworkPacket &np)
{
    // FIXME: Remove packet-type-specific logic from the link
    if (np.type() == PACKET_TYPE_SHARE_REQUEST && np.payload()) {
        // A new file to share (even one with no payload, like an empty file, which still has a
        // payload device attached by SharePlugin::shareUrl() even though its size is 0). This
        // goes through the composite job so it gets counted and sequenced with the others.
        // Note: CompositeUploadJob strips the payload device before re-sending this packet as a
        // header once it's this file's turn, so that re-send falls through to the plain write
        // below instead of being mistaken for another new file and re-enqueued.
        Device *device = Daemon::instance()->getDevice(deviceId());
        if (device == nullptr) {
            qCWarning(KDECONNECT_CORE) << "Device disconnected" << deviceId();
            return false;
        }

        if (!m_compositeUploadJob || !m_compositeUploadJob->isRunning()) {
            m_compositeUploadJob = new CompositeUploadJob(device, true);
        }

        m_compositeUploadJob->addSubjob(new UploadJob(np));

        if (!m_compositeUploadJob->isRunning()) {
            m_compositeUploadJob->start();
        }

        return true;
    } else if (np.payload() && np.hasPayload()) { // Infinite stream
        Device *device = Daemon::instance()->getDevice(deviceId());
        if (device == nullptr) {
            qCWarning(KDECONNECT_CORE) << "Device disconnected" << deviceId();
            return false;
        }

        CompositeUploadJob *fireAndForgetJob = new CompositeUploadJob(device, false);
        fireAndForgetJob->addSubjob(new UploadJob(np));
        fireAndForgetJob->start();

        return true;
    } else {
        int written = m_socket->write(np.serialize());

        // Actually we can't detect if a packet is received or not. We keep TCP
        //"ESTABLISHED" connections that look legit (return true when we use them),
        // but that are actually broken (until keepalive detects that they are down).
        return (written != -1);
    }
}

void LanDeviceLink::dataReceived()
{
    if (!m_socket->canReadLine() && m_socket->bytesAvailable() > MAX_PACKET_SIZE) {
        qCWarning(KDECONNECT_CORE) << "Discarding packet that's too large";
        m_socket->readAll();
    }
    while (m_socket->canReadLine()) {
        const QByteArray serializedPacket = m_socket->readLine();
        NetworkPacket packet;
        bool success = NetworkPacket::unserialize(serializedPacket, &packet);
        if (!success) {
            // unserialize already logs
            continue;
        }

        if (packet.type() == QLatin1String(PACKET_TYPE_CORE_HEARTBEAT)) {
            const QString kind = packet.get<QString>(QStringLiteral("kind"));
            if (kind == QLatin1String("ping")) {
                NetworkPacket pong(QString::fromLatin1(PACKET_TYPE_CORE_HEARTBEAT));
                pong.set(QStringLiteral("kind"), QStringLiteral("pong"));
                pong.set(QStringLiteral("replyToGeneration"), packet.get<quint64>(QStringLiteral("generation"), 0));
                pong.set(QStringLiteral("sequence"), packet.get<quint64>(QStringLiteral("sequence"), 0));
                m_socket->write(pong.serialize());
                m_socket->flush();
            } else if (kind == QLatin1String("pong")
                       && packet.get<quint64>(QStringLiteral("replyToGeneration"), 0) == m_connectionGeneration) {
                m_lastHeartbeatReply.restart();
            }
            continue;
        }

        // qCDebug(KDECONNECT_CORE) << "LanDeviceLink dataReceived" << serializedPacket;

        if (packet.hasPayloadTransferInfo()) {
            // qCDebug(KDECONNECT_CORE) << "HasPayloadTransferInfo";
            const QVariantMap transferInfo = packet.payloadTransferInfo();

            QSharedPointer<QSslSocket> socket(new QSslSocket);

            LanLinkProvider::configureSslSocket(socket.data(), deviceId(), true);

            // emit readChannelFinished when the socket gets disconnected. This seems to be a bug in upstream QSslSocket.
            // Needs investigation and upstreaming of the fix. QTBUG-62257
            connect(socket.data(), &QAbstractSocket::disconnected, socket.data(), &QAbstractSocket::readChannelFinished);

            const QString address = m_socket->peerAddress().toString();
            const quint16 port = transferInfo[QStringLiteral("port")].toInt();
            socket->connectToHostEncrypted(address, port, QIODevice::ReadWrite);
            packet.setPayload(socket, packet.payloadSize());
        }

        Q_EMIT receivedPacket(packet);
    }
}

#include "moc_landevicelink.cpp"
