/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#pragma once

#include <memory>

#include <QElapsedTimer>
#include <QFutureWatcher>
#include <QHash>
#include <QJsonObject>
#include <QPointer>
#include <QQueue>
#include <QSslSocket>
#include <QTimer>
#include <QVariantMap>

#include <core/kdeconnectplugin.h>

class QFile;
class QCryptographicHash;
class Server;

#define PACKET_TYPE_RELIABLE_OFFER QStringLiteral("kdeconnect.reliable.offer")
#define PACKET_TYPE_RELIABLE_ACCEPT QStringLiteral("kdeconnect.reliable.accept")
#define PACKET_TYPE_RELIABLE_PROGRESS QStringLiteral("kdeconnect.reliable.progress")
#define PACKET_TYPE_RELIABLE_COMPLETE QStringLiteral("kdeconnect.reliable.complete")
#define PACKET_TYPE_RELIABLE_VERIFIED QStringLiteral("kdeconnect.reliable.verified")
#define PACKET_TYPE_RELIABLE_CANCEL QStringLiteral("kdeconnect.reliable.cancel")
#define PACKET_TYPE_RELIABLE_TEXT QStringLiteral("kdeconnect.reliable.text")

class ReliableTransferPlugin : public KdeConnectPlugin
{
    Q_OBJECT
    Q_CLASSINFO("D-Bus Interface", "org.kde.kdeconnect.device.reliabletransfer")

public:
    explicit ReliableTransferPlugin(QObject *parent, const QVariantList &args);
    ~ReliableTransferPlugin() override;

    void connected() override;
    void disconnectedByUser() override;
    void receivePacket(const NetworkPacket &np) override;
    QString dbusPath() const override;

    Q_SCRIPTABLE QString sendText(const QString &text);
    Q_SCRIPTABLE QStringList sendFiles(const QStringList &paths);
    Q_SCRIPTABLE QString sendFile(const QString &path, const QString &kind);
    Q_SCRIPTABLE QString receiveDirectorySetting() const;
    Q_SCRIPTABLE void setReceiveDirectory(const QString &path);
    Q_SCRIPTABLE void cancelTask(const QString &taskId);
    Q_SCRIPTABLE QVariantMap task(const QString &taskId) const;

Q_SIGNALS:
    Q_SCRIPTABLE void transferProgress(const QString &taskId,
                                       const QString &state,
                                       const QString &direction,
                                       qulonglong confirmedBytes,
                                       qulonglong totalBytes,
                                       const QString &message);
    Q_SCRIPTABLE void transferFinished(const QString &taskId, bool success, const QString &message);
    Q_SCRIPTABLE void textReceived(const QString &taskId, const QString &senderName);

private:
    struct OutboundTask;
    struct InboundTask;

    static constexpr qint64 MaximumItemBytes = 10LL * 1024LL * 1024LL * 1024LL;
    static constexpr qint64 MaximumTextBytes = 64LL * 1024LL * 1024LL;
    static constexpr qsizetype MaximumTextCharacters = 16LL * 1024LL * 1024LL;
    static constexpr qint64 DirectTextBytes = 8LL * 1024LL * 1024LL;
    static constexpr qint64 ChunkBytes = 1024LL * 1024LL;
    static constexpr qint64 ProgressByteInterval = 4LL * 1024LL * 1024LL;
    static constexpr qint64 PendingLifetimeMs = 5LL * 60LL * 1000LL;

    QString enqueueFile(const QString &path, const QString &kind);
    void loadPendingOutbound();
    void cleanupExpiredState();
    void sendDirectTextTask(const QJsonObject &taskObject);
    void scheduleTextRetry(const QString &taskId);
    void finishTextVerified(const NetworkPacket &np);
    void startNextOutbound();
    void prepareOutboundHash();
    void startOutboundOffer();
    void acceptOutboundSocket();
    void beginOutboundStream();
    void pumpOutbound();
    void outboundFailed(const QString &reason, bool retryable);
    void finishOutboundVerified(const NetworkPacket &np);
    void cleanupOutbound(bool removeJournal);

    void receiveOffer(const NetworkPacket &np);
    void receiveText(const NetworkPacket &np);
    void receiveInboundData();
    void processInboundFrames();
    void finalizeInbound();
    void finishInboundHash(const QByteArray &hash);
    void inboundFailed(const QString &reason, bool tellPeer);
    void cleanupInbound(bool keepPart);

    void sendProgress(bool force = false);
    void sendVerified(const QString &taskId, qint64 bytes, const QByteArray &sha256, const QString &path);
    void sendCancel(const QString &taskId, const QString &reason);
    void sendState(const QString &taskId,
                   const QString &state,
                   qint64 bytes,
                   qint64 total,
                   const QString &message,
                   const QString &direction = QString());

    QString stateRoot() const;
    QString outboundJournalPath(const QString &taskId) const;
    QString inboundJournalPath(const QString &taskId) const;
    QString inboundPartPath(const QString &taskId) const;
    QString receiptPath(const QString &taskId) const;
    bool writeJsonAtomically(const QString &path, const QJsonObject &object) const;
    QJsonObject readJson(const QString &path) const;
    void saveOutboundJournal() const;
    void saveInboundJournal() const;
    QString receiveDirectory() const;
    QString uniqueDestination(const QString &fileName) const;
    QString textFallbackPath(const QString &taskId) const;
    static QString safeName(const QString &name);
    static QByteArray hashFile(const QString &path);
    static bool flushToDisk(QFile &file);
    static bool setHiddenPartFile(const QString &path);

    bool acquireGlobalSlot();
    void releaseGlobalSlot();

    QQueue<QString> m_sendQueue;
    QHash<QString, QJsonObject> m_pendingTexts;
    QHash<QString, int> m_textAttempts;
    std::unique_ptr<OutboundTask> m_outbound;
    std::unique_ptr<InboundTask> m_inbound;
    QPointer<QFutureWatcher<QByteArray>> m_outboundHashWatcher;
    QPointer<QFutureWatcher<QByteArray>> m_inboundHashWatcher;
    QTimer m_outboundTimer;
    QTimer m_inboundTimer;
    QTimer m_globalSlotRetryTimer;
    bool m_hasGlobalSlot = false;
};
