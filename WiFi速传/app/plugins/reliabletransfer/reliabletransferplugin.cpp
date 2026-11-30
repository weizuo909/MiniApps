/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#include "reliabletransferplugin.h"
#include "reliabletransferprotocol.h"
#include "reliabletransferstorage.h"

#include <algorithm>

#include <QClipboard>
#include <QCryptographicHash>
#include <QDateTime>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QGuiApplication>
#include <QMimeData>
#include <QMetaObject>
#include <QSaveFile>
#include <QSettings>
#include <QStandardPaths>
#include <QUuid>
#include <QtConcurrentRun>

#include <KPluginFactory>
#include <KSystemClipboard>

#include <core/backends/lan/lanlinkprovider.h>
#include <core/backends/lan/server.h>
#include <core/daemon.h>
#include <core/kdeconnectconfig.h>

#include "plugin_reliabletransfer_debug.h"

#ifdef Q_OS_WIN
#include <Windows.h>
#include <io.h>
#endif

K_PLUGIN_CLASS_WITH_JSON(ReliableTransferPlugin, "kdeconnect_reliabletransfer.json")

using namespace KdeConnectReliableTransfer;

namespace
{
const int MaximumBufferedBytes = 2 * 1024 * 1024 + int(FrameHeaderBytes) * 2;
int s_activeFileTransfers = 0;

#ifdef Q_OS_WIN
bool s_executionStateHeld = false;
bool s_previousPowerThrottlingValid = false;
PROCESS_POWER_THROTTLING_STATE s_previousPowerThrottling{};

using GetProcessInformationFunction = BOOL(WINAPI *)(HANDLE, PROCESS_INFORMATION_CLASS, LPVOID, DWORD);
using SetProcessInformationFunction = BOOL(WINAPI *)(HANDLE, PROCESS_INFORMATION_CLASS, LPVOID, DWORD);
#endif

bool stabilityEnhancementEnabled()
{
    QSettings settings(QStringLiteral("WiFiSpeedTransfer"), QStringLiteral("General"));
    return settings.value(QStringLiteral("stabilityEnhancementEnabled"), true).toBool();
}

void enableTransferStabilityProtection()
{
    if (!stabilityEnhancementEnabled()) {
        qCInfo(KDECONNECT_PLUGIN_RELIABLETRANSFER) << "stability_event reason=ProtectionDisabledByUser";
        return;
    }

#ifdef Q_OS_WIN
    // Keep the system awake only while a real file transfer (including hash
    // calculation and final verification) is active. Windows automatically
    // drops this thread-scoped request if the daemon exits unexpectedly.
    s_executionStateHeld = SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED) != 0;
    if (!s_executionStateHeld) {
        qCWarning(KDECONNECT_PLUGIN_RELIABLETRANSFER) << "stability_event reason=SystemRequiredFailed error=" << GetLastError();
    }

    // Background processes can be assigned EcoQoS. Temporarily opt the daemon
    // out of execution-speed throttling, but only when the previous state can
    // be captured and restored exactly after the last transfer completes.
    HMODULE kernel32 = GetModuleHandleW(L"kernel32.dll");
    auto getProcessInformation = kernel32
        ? reinterpret_cast<GetProcessInformationFunction>(GetProcAddress(kernel32, "GetProcessInformation"))
        : nullptr;
    auto setProcessInformation = kernel32
        ? reinterpret_cast<SetProcessInformationFunction>(GetProcAddress(kernel32, "SetProcessInformation"))
        : nullptr;
    s_previousPowerThrottling = {};
    s_previousPowerThrottling.Version = PROCESS_POWER_THROTTLING_CURRENT_VERSION;
    s_previousPowerThrottlingValid = getProcessInformation
        && setProcessInformation
        && getProcessInformation(GetCurrentProcess(),
                                 ProcessPowerThrottling,
                                 &s_previousPowerThrottling,
                                 sizeof(s_previousPowerThrottling));
    if (s_previousPowerThrottlingValid) {
        PROCESS_POWER_THROTTLING_STATE highQos{};
        highQos.Version = PROCESS_POWER_THROTTLING_CURRENT_VERSION;
        highQos.ControlMask = PROCESS_POWER_THROTTLING_EXECUTION_SPEED;
        highQos.StateMask = 0;
        if (!setProcessInformation(GetCurrentProcess(), ProcessPowerThrottling, &highQos, sizeof(highQos))) {
            qCWarning(KDECONNECT_PLUGIN_RELIABLETRANSFER) << "stability_event reason=HighQosFailed error=" << GetLastError();
            s_previousPowerThrottlingValid = false;
        }
    }
    qCInfo(KDECONNECT_PLUGIN_RELIABLETRANSFER) << "stability_event reason=ProtectionEnabled systemRequired=" << s_executionStateHeld
                                               << "highQos=" << s_previousPowerThrottlingValid;
#else
    qCInfo(KDECONNECT_PLUGIN_RELIABLETRANSFER) << "stability_event reason=ProtectionEnabled platform=non-windows";
#endif
}

void disableTransferStabilityProtection()
{
#ifdef Q_OS_WIN
    if (s_previousPowerThrottlingValid) {
        HMODULE kernel32 = GetModuleHandleW(L"kernel32.dll");
        auto setProcessInformation = kernel32
            ? reinterpret_cast<SetProcessInformationFunction>(GetProcAddress(kernel32, "SetProcessInformation"))
            : nullptr;
        if (!setProcessInformation
            || !setProcessInformation(GetCurrentProcess(),
                                      ProcessPowerThrottling,
                                      &s_previousPowerThrottling,
                                      sizeof(s_previousPowerThrottling))) {
            qCWarning(KDECONNECT_PLUGIN_RELIABLETRANSFER) << "stability_event reason=RestoreHighQosFailed error=" << GetLastError();
        }
        s_previousPowerThrottlingValid = false;
    }
    if (s_executionStateHeld) {
        if (SetThreadExecutionState(ES_CONTINUOUS) == 0) {
            qCWarning(KDECONNECT_PLUGIN_RELIABLETRANSFER) << "stability_event reason=SystemRequiredClearFailed error=" << GetLastError();
        }
        s_executionStateHeld = false;
    }
#endif
    qCInfo(KDECONNECT_PLUGIN_RELIABLETRANSFER) << "stability_event reason=ProtectionReleased";
}

QString newTaskId()
{
    return QUuid::createUuid().toString(QUuid::WithoutBraces);
}

QByteArray hexToHash(const QString &hex)
{
    const QByteArray value = QByteArray::fromHex(hex.toLatin1());
    return value.size() == Sha256Bytes ? value : QByteArray();
}

bool pathIsInside(const QString &path, const QString &root)
{
    const QString cleanPath = QDir::cleanPath(QFileInfo(path).absoluteFilePath());
    QString cleanRoot = QDir::cleanPath(QFileInfo(root).absoluteFilePath());
    if (!cleanRoot.endsWith(QDir::separator())) {
        cleanRoot += QDir::separator();
    }
#ifdef Q_OS_WIN
    return cleanPath.startsWith(cleanRoot, Qt::CaseInsensitive);
#else
    return cleanPath.startsWith(cleanRoot);
#endif
}

bool isOwnedEphemeralSource(const QJsonObject &object)
{
    const QString kind = object.value(QStringLiteral("kind")).toString();
    const QString sourcePath = object.value(QStringLiteral("sourcePath")).toString();
    if (!isEphemeralSource(kind) || sourcePath.isEmpty()) {
        return false;
    }
    const QString textRoot = QStandardPaths::writableLocation(QStandardPaths::GenericDataLocation)
        + QStringLiteral("/wifispeedtransfer/reliable-transfer/text");
    const QString screenshotRoot = QStandardPaths::writableLocation(QStandardPaths::GenericCacheLocation)
        + QStringLiteral("/wifispeedtransfer/screenshots");
    return pathIsInside(sourcePath, textRoot) || pathIsInside(sourcePath, screenshotRoot);
}
}

struct ReliableTransferPlugin::OutboundTask
{
    QString id;
    QString sourcePath;
    QString fileName;
    QString kind;
    QByteArray sha256;
    qint64 totalBytes = 0;
    qint64 confirmedBytes = 0;
    qint64 nextOffset = 0;
    qint64 createdMs = 0;
    qint64 expiresMs = 0;
    int attempts = 0;
    QPointer<Server> server;
    QPointer<QSslSocket> socket;
    std::unique_ptr<QFile> file;
    bool finishFrameQueued = false;
    bool completePacketSent = false;
};

struct ReliableTransferPlugin::InboundTask
{
    QString id;
    QString fileName;
    QString kind;
    QString partPath;
    QString finalPath;
    QByteArray sha256;
    QByteArray readBuffer;
    qint64 totalBytes = 0;
    qint64 confirmedBytes = 0;
    qint64 lastReportedBytes = 0;
    qint64 createdMs = 0;
    qint64 expiresMs = 0;
    quint16 port = 0;
    QPointer<QSslSocket> socket;
    std::unique_ptr<QFile> file;
    QElapsedTimer progressClock;
    bool finalizing = false;
};

ReliableTransferPlugin::ReliableTransferPlugin(QObject *parent, const QVariantList &args)
    : KdeConnectPlugin(parent, args)
{
    m_outboundTimer.setSingleShot(true);
    m_inboundTimer.setSingleShot(true);
    m_globalSlotRetryTimer.setSingleShot(true);
    m_globalSlotRetryTimer.setInterval(500);

    connect(&m_outboundTimer, &QTimer::timeout, this, [this]() {
        if (m_outbound) {
            outboundFailed(QStringLiteral("等待接收端响应超时"), true);
        }
    });
    connect(&m_inboundTimer, &QTimer::timeout, this, [this]() {
        if (m_inbound && !m_inbound->finalizing) {
            inboundFailed(QStringLiteral("接收数据超时"), false);
        }
    });
    connect(&m_globalSlotRetryTimer, &QTimer::timeout, this, &ReliableTransferPlugin::startNextOutbound);
}

ReliableTransferPlugin::~ReliableTransferPlugin()
{
    m_outboundTimer.stop();
    m_inboundTimer.stop();
    m_globalSlotRetryTimer.stop();
    if (m_outboundHashWatcher) {
        m_outboundHashWatcher->disconnect(this);
    }
    if (m_inboundHashWatcher) {
        m_inboundHashWatcher->disconnect(this);
    }
    cleanupInbound(true);
    cleanupOutbound(false);
}

QString ReliableTransferPlugin::dbusPath() const
{
    return QStringLiteral("/modules/kdeconnect/devices/%1/reliabletransfer").arg(device()->id());
}

void ReliableTransferPlugin::connected()
{
    cleanupExpiredState();
    QTimer::singleShot(0, this, &ReliableTransferPlugin::loadPendingOutbound);
}

void ReliableTransferPlugin::cleanupExpiredState()
{
    const qint64 now = QDateTime::currentMSecsSinceEpoch();
    const QDir inboundDirectory(stateRoot() + QStringLiteral("/inbound/") + device()->id());
    for (const QString &fileName : inboundDirectory.entryList({QStringLiteral("*.json")}, QDir::Files)) {
        const QString journalPath = inboundDirectory.filePath(fileName);
        const QString taskId = QFileInfo(fileName).completeBaseName();
        const QJsonObject object = readJson(journalPath);
        const bool valid = validTaskId(taskId) && object.value(QStringLiteral("taskId")).toString() == taskId
            && object.value(QStringLiteral("deviceId")).toString() == device()->id();
        if (!valid || qint64(object.value(QStringLiteral("expiresMs")).toDouble()) <= now) {
            if (validTaskId(taskId)) {
                QFile::remove(inboundPartPath(taskId));
            }
            QFile::remove(journalPath);
        }
    }

    // Receipts are only needed for replaying an acknowledgement after a short
    // disconnect.  Retaining one week is generous while bounding disk growth.
    const QDir receipts(stateRoot() + QStringLiteral("/receipts/") + device()->id());
    constexpr qint64 ReceiptLifetimeMs = 7LL * 24LL * 60LL * 60LL * 1000LL;
    for (const QString &fileName : receipts.entryList({QStringLiteral("*.json")}, QDir::Files)) {
        const QString path = receipts.filePath(fileName);
        const QJsonObject object = readJson(path);
        const qint64 completed = qint64(object.value(QStringLiteral("completedMs")).toDouble());
        if (object.isEmpty() || completed <= 0 || completed + ReceiptLifetimeMs <= now) {
            QFile::remove(path);
        }
    }
}

void ReliableTransferPlugin::disconnectedByUser()
{
    m_globalSlotRetryTimer.stop();
    if (m_outbound) {
        sendCancel(m_outbound->id, QStringLiteral("用户主动断开"));
        sendState(m_outbound->id, QStringLiteral("取消"), m_outbound->confirmedBytes, m_outbound->totalBytes, QStringLiteral("用户主动断开"));
        cleanupOutbound(true);
    }
    if (m_inbound) {
        sendCancel(m_inbound->id, QStringLiteral("用户主动断开"));
        sendState(m_inbound->id, QStringLiteral("取消"), m_inbound->confirmedBytes, m_inbound->totalBytes, QStringLiteral("用户主动断开"));
        cleanupInbound(false);
    }
    for (auto it = m_pendingTexts.cbegin(); it != m_pendingTexts.cend(); ++it) {
        sendCancel(it.key(), QStringLiteral("用户主动断开"));
        if (isOwnedEphemeralSource(it.value())) {
            QFile::remove(it.value().value(QStringLiteral("sourcePath")).toString());
        }
        QFile::remove(outboundJournalPath(it.key()));
    }
    m_pendingTexts.clear();
    m_textAttempts.clear();
    m_sendQueue.clear();

    const QDir outboundDirectory(stateRoot() + QStringLiteral("/outbound/") + device()->id());
    for (const QString &fileName : outboundDirectory.entryList({QStringLiteral("*.json")}, QDir::Files)) {
        const QString journalPath = outboundDirectory.filePath(fileName);
        const QJsonObject object = readJson(journalPath);
        if (isOwnedEphemeralSource(object)) {
            QFile::remove(object.value(QStringLiteral("sourcePath")).toString());
        }
        QFile::remove(journalPath);
    }
}

QString ReliableTransferPlugin::stateRoot() const
{
    return QStandardPaths::writableLocation(QStandardPaths::GenericDataLocation) + QStringLiteral("/wifispeedtransfer/reliable-transfer");
}

QString ReliableTransferPlugin::outboundJournalPath(const QString &taskId) const
{
    if (!validTaskId(taskId)) {
        return {};
    }
    return stateRoot() + QStringLiteral("/outbound/") + device()->id() + QLatin1Char('/') + taskId + QStringLiteral(".json");
}

QString ReliableTransferPlugin::inboundJournalPath(const QString &taskId) const
{
    if (!validTaskId(taskId)) {
        return {};
    }
    return stateRoot() + QStringLiteral("/inbound/") + device()->id() + QLatin1Char('/') + taskId + QStringLiteral(".json");
}

QString ReliableTransferPlugin::inboundPartPath(const QString &taskId) const
{
    if (!validTaskId(taskId)) {
        return {};
    }
    return QDir(receiveDirectory()).filePath(QStringLiteral(".%1.part").arg(taskId));
}

QString ReliableTransferPlugin::receiptPath(const QString &taskId) const
{
    if (!validTaskId(taskId)) {
        return {};
    }
    return stateRoot() + QStringLiteral("/receipts/") + device()->id() + QLatin1Char('/') + taskId + QStringLiteral(".json");
}

bool ReliableTransferPlugin::writeJsonAtomically(const QString &path, const QJsonObject &object) const
{
    return KdeConnectReliableTransfer::writeJsonAtomically(path, object);
}

QJsonObject ReliableTransferPlugin::readJson(const QString &path) const
{
    return readJsonBounded(path);
}

void ReliableTransferPlugin::saveOutboundJournal() const
{
    if (!m_outbound) {
        return;
    }
    QJsonObject object;
    object.insert(QStringLiteral("taskId"), m_outbound->id);
    object.insert(QStringLiteral("deviceId"), device()->id());
    object.insert(QStringLiteral("sourcePath"), m_outbound->sourcePath);
    object.insert(QStringLiteral("fileName"), m_outbound->fileName);
    object.insert(QStringLiteral("kind"), m_outbound->kind);
    object.insert(QStringLiteral("sha256"), QString::fromLatin1(m_outbound->sha256.toHex()));
    object.insert(QStringLiteral("totalBytes"), double(m_outbound->totalBytes));
    object.insert(QStringLiteral("confirmedBytes"), double(m_outbound->confirmedBytes));
    object.insert(QStringLiteral("createdMs"), double(m_outbound->createdMs));
    object.insert(QStringLiteral("expiresMs"), double(m_outbound->expiresMs));
    object.insert(QStringLiteral("attempts"), m_outbound->attempts);
    object.insert(QStringLiteral("state"), QStringLiteral("pending"));
    writeJsonAtomically(outboundJournalPath(m_outbound->id), object);
}

void ReliableTransferPlugin::saveInboundJournal() const
{
    if (!m_inbound) {
        return;
    }
    QJsonObject object;
    object.insert(QStringLiteral("taskId"), m_inbound->id);
    object.insert(QStringLiteral("deviceId"), device()->id());
    object.insert(QStringLiteral("fileName"), m_inbound->fileName);
    object.insert(QStringLiteral("kind"), m_inbound->kind);
    object.insert(QStringLiteral("partPath"), m_inbound->partPath);
    object.insert(QStringLiteral("finalPath"), m_inbound->finalPath);
    object.insert(QStringLiteral("sha256"), QString::fromLatin1(m_inbound->sha256.toHex()));
    object.insert(QStringLiteral("totalBytes"), double(m_inbound->totalBytes));
    object.insert(QStringLiteral("confirmedBytes"), double(m_inbound->confirmedBytes));
    object.insert(QStringLiteral("createdMs"), double(m_inbound->createdMs));
    object.insert(QStringLiteral("expiresMs"), double(m_inbound->expiresMs));
    writeJsonAtomically(inboundJournalPath(m_inbound->id), object);
}

QString ReliableTransferPlugin::safeName(const QString &name)
{
    return KdeConnectReliableTransfer::safeFileName(name);
}

QString ReliableTransferPlugin::receiveDirectory() const
{
    const QString configured = receiveDirectorySetting();
    const QString path = QDir(configured).filePath(QStringLiteral("来自-") + safeName(device()->name()));
    QDir().mkpath(path);
    return path;
}

QString ReliableTransferPlugin::receiveDirectorySetting() const
{
    QSettings settings(QStringLiteral("WiFiSpeedTransfer"), QStringLiteral("General"));
    return settings.value(QStringLiteral("receiveDirectory"),
                          config()->getString(QStringLiteral("incoming_path"), QStandardPaths::writableLocation(QStandardPaths::DownloadLocation)))
        .toString();
}

void ReliableTransferPlugin::setReceiveDirectory(const QString &path)
{
    if (path.trimmed().isEmpty()) {
        return;
    }
    const QFileInfo info(path.trimmed());
    const QString absolutePath = info.absoluteFilePath();
    if (!absolutePath.isEmpty() && QDir().mkpath(absolutePath)) {
        config()->set(QStringLiteral("incoming_path"), absolutePath);
        QSettings settings(QStringLiteral("WiFiSpeedTransfer"), QStringLiteral("General"));
        settings.setValue(QStringLiteral("receiveDirectory"), absolutePath);
        settings.sync();
    }
}

QString ReliableTransferPlugin::uniqueDestination(const QString &fileName) const
{
    const QString safeFileName = safeName(fileName);
    const QFileInfo info(safeFileName);
    const QString stem = info.completeBaseName();
    const QString suffix = info.completeSuffix();
    QDir directory(receiveDirectory());
    QString candidate = directory.filePath(safeFileName);
    for (int index = 2; QFileInfo::exists(candidate); ++index) {
        const QString numbered = suffix.isEmpty() ? QStringLiteral("%1 (%2)").arg(stem).arg(index)
                                                  : QStringLiteral("%1 (%2).%3").arg(stem).arg(index).arg(suffix);
        candidate = directory.filePath(numbered);
    }
    return candidate;
}

QString ReliableTransferPlugin::textFallbackPath(const QString &taskId) const
{
    return uniqueDestination(QStringLiteral("来自-%1-文字-%2.txt").arg(safeName(device()->name()), taskId.left(8)));
}

QByteArray ReliableTransferPlugin::hashFile(const QString &path)
{
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly)) {
        return {};
    }
    QCryptographicHash hash(QCryptographicHash::Sha256);
    QByteArray buffer(4 * 1024 * 1024, Qt::Uninitialized);
    while (!file.atEnd()) {
        const qint64 count = file.read(buffer.data(), buffer.size());
        if (count < 0) {
            return {};
        }
        if (count > 0) {
            hash.addData(QByteArrayView(buffer.constData(), count));
        }
    }
    return hash.result();
}

bool ReliableTransferPlugin::flushToDisk(QFile &file)
{
    if (!file.flush()) {
        return false;
    }
#ifdef Q_OS_WIN
    const intptr_t nativeHandle = _get_osfhandle(static_cast<int>(file.handle()));
    return nativeHandle != -1 && FlushFileBuffers(reinterpret_cast<HANDLE>(nativeHandle));
#else
    return true;
#endif
}

bool ReliableTransferPlugin::setHiddenPartFile(const QString &path)
{
#ifdef Q_OS_WIN
    const DWORD attributes = GetFileAttributesW(reinterpret_cast<LPCWSTR>(path.utf16()));
    return attributes != INVALID_FILE_ATTRIBUTES
        && SetFileAttributesW(reinterpret_cast<LPCWSTR>(path.utf16()), attributes | FILE_ATTRIBUTE_HIDDEN);
#else
    Q_UNUSED(path)
    return true;
#endif
}

QString ReliableTransferPlugin::sendText(const QString &text)
{
    if (text.size() > MaximumTextCharacters) {
        sendState(QString(), QStringLiteral("失败"), 0, 0, QStringLiteral("文字过大，请先保存为 TXT 文件再发送"));
        return {};
    }
    const QByteArray utf8 = text.toUtf8();
    if (utf8.size() > MaximumTextBytes) {
        sendState(QString(), QStringLiteral("失败"), 0, utf8.size(), QStringLiteral("文字超过 64 MB，请先保存为 TXT 文件再发送"));
        return {};
    }

    const QString taskId = newTaskId();
    const QString cachePath = stateRoot() + QStringLiteral("/text/") + device()->id() + QLatin1Char('/') + taskId + QStringLiteral(".txt");
    QDir().mkpath(QFileInfo(cachePath).absolutePath());
    QSaveFile cache(cachePath);
    if (!cache.open(QIODevice::WriteOnly) || cache.write(utf8) != utf8.size() || !cache.commit()) {
        sendState(taskId, QStringLiteral("失败"), 0, utf8.size(), QStringLiteral("无法保存待发送文字"));
        return {};
    }

    QJsonObject object;
    object.insert(QStringLiteral("taskId"), taskId);
    object.insert(QStringLiteral("deviceId"), device()->id());
    object.insert(QStringLiteral("sourcePath"), cachePath);
    object.insert(QStringLiteral("fileName"), QStringLiteral("文字-%1.txt").arg(taskId.left(8)));
    object.insert(QStringLiteral("kind"), utf8.size() <= DirectTextBytes ? QStringLiteral("direct-text") : QStringLiteral("text"));
    object.insert(QStringLiteral("sha256"), QString::fromLatin1(QCryptographicHash::hash(utf8, QCryptographicHash::Sha256).toHex()));
    object.insert(QStringLiteral("totalBytes"), double(utf8.size()));
    object.insert(QStringLiteral("confirmedBytes"), 0);
    object.insert(QStringLiteral("createdMs"), double(QDateTime::currentMSecsSinceEpoch()));
    object.insert(QStringLiteral("expiresMs"), double(QDateTime::currentMSecsSinceEpoch() + PendingLifetimeMs));
    object.insert(QStringLiteral("attempts"), 0);
    object.insert(QStringLiteral("state"), QStringLiteral("pending"));
    if (!writeJsonAtomically(outboundJournalPath(taskId), object)) {
        QFile::remove(cachePath);
        return {};
    }

    if (object.value(QStringLiteral("kind")).toString() == QLatin1String("direct-text")) {
        sendDirectTextTask(object);
    } else {
        m_sendQueue.prepend(taskId);
        startNextOutbound();
    }
    return taskId;
}

QString ReliableTransferPlugin::sendFile(const QString &path, const QString &kind)
{
    return enqueueFile(path, kind);
}

QStringList ReliableTransferPlugin::sendFiles(const QStringList &paths)
{
    constexpr qsizetype MaximumFileListItems = 1000;
    if (paths.size() > MaximumFileListItems) {
        sendState(QString(), QStringLiteral("失败"), 0, 0, QStringLiteral("一次最多发送 1000 个文件"));
        return {};
    }
    QStringList taskIds;
    taskIds.reserve(paths.size());
    for (const QString &path : paths) {
        const QString taskId = enqueueFile(path, QStringLiteral("file"));
        if (!taskId.isEmpty()) {
            taskIds.append(taskId);
        }
    }
    return taskIds;
}

QString ReliableTransferPlugin::enqueueFile(const QString &path, const QString &kind)
{
    const QFileInfo info(path);
    if (!info.exists() || !info.isFile() || !info.isReadable() || info.size() < 0 || info.size() > MaximumItemBytes) {
        sendState(QString(), QStringLiteral("失败"), 0, std::max<qint64>(0, info.size()), QStringLiteral("文件不存在、不可读或超过 10 GB"));
        return {};
    }

    const QString taskId = newTaskId();
    QJsonObject object;
    object.insert(QStringLiteral("taskId"), taskId);
    object.insert(QStringLiteral("deviceId"), device()->id());
    object.insert(QStringLiteral("sourcePath"), info.absoluteFilePath());
    object.insert(QStringLiteral("fileName"), safeName(info.fileName()));
    object.insert(QStringLiteral("kind"), kind.isEmpty() ? QStringLiteral("file") : kind);
    object.insert(QStringLiteral("sha256"), QString());
    object.insert(QStringLiteral("totalBytes"), double(info.size()));
    object.insert(QStringLiteral("confirmedBytes"), 0);
    object.insert(QStringLiteral("createdMs"), double(QDateTime::currentMSecsSinceEpoch()));
    object.insert(QStringLiteral("expiresMs"), double(QDateTime::currentMSecsSinceEpoch() + PendingLifetimeMs));
    object.insert(QStringLiteral("attempts"), 0);
    object.insert(QStringLiteral("state"), QStringLiteral("pending"));
    if (!writeJsonAtomically(outboundJournalPath(taskId), object)) {
        return {};
    }
    m_sendQueue.enqueue(taskId);
    sendState(taskId, QStringLiteral("等待"), 0, info.size(), QStringLiteral("已加入发送队列"));
    startNextOutbound();
    return taskId;
}

void ReliableTransferPlugin::loadPendingOutbound()
{
    const QDir directory(stateRoot() + QStringLiteral("/outbound/") + device()->id());
    const qint64 now = QDateTime::currentMSecsSinceEpoch();
    for (const QString &fileName : directory.entryList({QStringLiteral("*.json")}, QDir::Files, QDir::Time | QDir::Reversed)) {
        const QString path = directory.filePath(fileName);
        QJsonObject object = readJson(path);
        const QString taskId = object.value(QStringLiteral("taskId")).toString();
        const bool valid = validTaskId(taskId) && QFileInfo(fileName).completeBaseName() == taskId
            && object.value(QStringLiteral("deviceId")).toString() == device()->id();
        if (!valid || object.value(QStringLiteral("expiresMs")).toDouble() <= now) {
            QFile::remove(path);
            if (valid && isOwnedEphemeralSource(object)) {
                QFile::remove(object.value(QStringLiteral("sourcePath")).toString());
            }
            continue;
        }
        object.insert(QStringLiteral("attempts"), 0);
        writeJsonAtomically(path, object);
        if (object.value(QStringLiteral("kind")).toString() == QLatin1String("direct-text")) {
            sendDirectTextTask(object);
        } else if (!m_sendQueue.contains(taskId) && (!m_outbound || m_outbound->id != taskId)) {
            m_sendQueue.enqueue(taskId);
        }
    }
    startNextOutbound();
}

void ReliableTransferPlugin::sendDirectTextTask(const QJsonObject &taskObject)
{
    const QString taskId = taskObject.value(QStringLiteral("taskId")).toString();
    if (m_pendingTexts.contains(taskId)) {
        return;
    }
    const QString sourcePath = taskObject.value(QStringLiteral("sourcePath")).toString();
    const qint64 totalBytes = qint64(taskObject.value(QStringLiteral("totalBytes")).toDouble(-1));
    const QByteArray expectedHash = hexToHash(taskObject.value(QStringLiteral("sha256")).toString());
    const QFileInfo source(sourcePath);
    const bool valid = validTaskId(taskId) && taskObject.value(QStringLiteral("deviceId")).toString() == device()->id()
        && taskObject.value(QStringLiteral("kind")).toString() == QLatin1String("direct-text") && isOwnedEphemeralSource(taskObject)
        && totalBytes >= 0 && totalBytes <= DirectTextBytes && source.isFile() && source.isReadable() && source.size() == totalBytes
        && !expectedHash.isEmpty();
    QFile file(sourcePath);
    if (!valid || !file.open(QIODevice::ReadOnly)) {
        QFile::remove(outboundJournalPath(taskId));
        sendState(taskId, QStringLiteral("失败"), 0, 0, QStringLiteral("待发送文字已不存在"));
        return;
    }
    const QByteArray utf8 = file.read(DirectTextBytes + 1);
    if (utf8.size() != totalBytes || QCryptographicHash::hash(utf8, QCryptographicHash::Sha256) != expectedHash) {
        file.close();
        QFile::remove(sourcePath);
        QFile::remove(outboundJournalPath(taskId));
        sendState(taskId, QStringLiteral("失败"), 0, totalBytes, QStringLiteral("待发送文字内容已变化"));
        return;
    }
    NetworkPacket packet(PACKET_TYPE_RELIABLE_TEXT);
    packet.set(QStringLiteral("taskId"), taskId);
    packet.set(QStringLiteral("senderId"), KdeConnectConfig::instance().deviceId());
    packet.set(QStringLiteral("receiverId"), device()->id());
    packet.set(QStringLiteral("senderName"), KdeConnectConfig::instance().name());
    packet.set(QStringLiteral("bytes"), qint64(utf8.size()));
    packet.set(QStringLiteral("sha256"), taskObject.value(QStringLiteral("sha256")).toString());
    packet.set(QStringLiteral("text"), QString::fromUtf8(utf8));
    if (!sendPacket(packet)) {
        sendState(taskId, QStringLiteral("失败"), 0, utf8.size(), QStringLiteral("设备当前离线"));
        return;
    }
    m_pendingTexts.insert(taskId, taskObject);
    m_textAttempts.insert(taskId, m_textAttempts.value(taskId) + 1);
    sendState(taskId, QStringLiteral("校验"), 0, utf8.size(), QStringLiteral("文字已提交，等待接收端持久化回执"));
    scheduleTextRetry(taskId);
}

void ReliableTransferPlugin::scheduleTextRetry(const QString &taskId)
{
    const int attempt = m_textAttempts.value(taskId);
    if (attempt >= 3) {
        QTimer::singleShot(4000, this, [this, taskId]() {
            if (!m_pendingTexts.contains(taskId)) {
                return;
            }
            const QJsonObject object = m_pendingTexts.take(taskId);
            const qint64 total = qint64(object.value(QStringLiteral("totalBytes")).toDouble());
            sendState(taskId, QStringLiteral("失败"), 0, total, QStringLiteral("未收到接收端文字回执；任务保留至连接恢复，且不会无限重试"));
            Q_EMIT transferFinished(taskId, false, QStringLiteral("未收到接收端回执"));
        });
        return;
    }
    const int delay = attempt == 1 ? 1000 : 2000;
    QTimer::singleShot(delay, this, [this, taskId]() {
        if (!m_pendingTexts.contains(taskId)) {
            return;
        }
        const QJsonObject object = m_pendingTexts.take(taskId);
        sendDirectTextTask(object);
    });
}

bool ReliableTransferPlugin::acquireGlobalSlot()
{
    if (m_hasGlobalSlot) {
        return true;
    }
    if (s_activeFileTransfers >= 2) {
        return false;
    }
    if (s_activeFileTransfers == 0) {
        enableTransferStabilityProtection();
    }
    ++s_activeFileTransfers;
    m_hasGlobalSlot = true;
    return true;
}

void ReliableTransferPlugin::releaseGlobalSlot()
{
    if (m_hasGlobalSlot) {
        m_hasGlobalSlot = false;
        s_activeFileTransfers = std::max(0, s_activeFileTransfers - 1);
        if (s_activeFileTransfers == 0) {
            disableTransferStabilityProtection();
        }
    }
}

void ReliableTransferPlugin::startNextOutbound()
{
    if (m_outbound || m_sendQueue.isEmpty()) {
        return;
    }
    if (m_inbound) {
        // cleanupInbound() always wakes the queue. Polling while a 10 GB file
        // is being verified would create hundreds of unnecessary wakeups.
        return;
    }
    if (!acquireGlobalSlot()) {
        if (!m_globalSlotRetryTimer.isActive()) {
            m_globalSlotRetryTimer.start();
        }
        return;
    }
    m_globalSlotRetryTimer.stop();

    const QString taskId = m_sendQueue.dequeue();
    const QJsonObject object = readJson(outboundJournalPath(taskId));
    const QString hashText = object.value(QStringLiteral("sha256")).toString();
    const qint64 storedTotal = qint64(object.value(QStringLiteral("totalBytes")).toDouble(-1));
    const bool valid = validTaskId(taskId) && object.value(QStringLiteral("taskId")).toString() == taskId
        && object.value(QStringLiteral("deviceId")).toString() == device()->id() && storedTotal >= 0 && storedTotal <= MaximumItemBytes
        && (hashText.isEmpty() || !hexToHash(hashText).isEmpty());
    if (!valid || object.value(QStringLiteral("expiresMs")).toDouble() <= QDateTime::currentMSecsSinceEpoch()) {
        if (valid && isOwnedEphemeralSource(object)) {
            QFile::remove(object.value(QStringLiteral("sourcePath")).toString());
        }
        QFile::remove(outboundJournalPath(taskId));
        releaseGlobalSlot();
        QTimer::singleShot(0, this, &ReliableTransferPlugin::startNextOutbound);
        return;
    }

    m_outbound = std::make_unique<OutboundTask>();
    m_outbound->id = taskId;
    m_outbound->sourcePath = object.value(QStringLiteral("sourcePath")).toString();
    m_outbound->fileName = object.value(QStringLiteral("fileName")).toString();
    m_outbound->kind = object.value(QStringLiteral("kind")).toString(QStringLiteral("file"));
    m_outbound->sha256 = hexToHash(object.value(QStringLiteral("sha256")).toString());
    m_outbound->totalBytes = qint64(object.value(QStringLiteral("totalBytes")).toDouble());
    m_outbound->confirmedBytes = qint64(object.value(QStringLiteral("confirmedBytes")).toDouble());
    m_outbound->createdMs = qint64(object.value(QStringLiteral("createdMs")).toDouble());
    m_outbound->expiresMs = qint64(object.value(QStringLiteral("expiresMs")).toDouble());
    m_outbound->attempts = object.value(QStringLiteral("attempts")).toInt();

    const QFileInfo source(m_outbound->sourcePath);
    if (!source.exists() || !source.isReadable() || source.size() != m_outbound->totalBytes) {
        outboundFailed(QStringLiteral("源文件已变化或不可读"), false);
        return;
    }
    if (m_outbound->sha256.isEmpty()) {
        prepareOutboundHash();
    } else {
        startOutboundOffer();
    }
}

void ReliableTransferPlugin::prepareOutboundHash()
{
    if (!m_outbound) {
        return;
    }
    sendState(m_outbound->id, QStringLiteral("等待"), 0, m_outbound->totalBytes, QStringLiteral("正在计算 SHA-256"));
    const QString taskId = m_outbound->id;
    const QString path = m_outbound->sourcePath;
    auto watcher = new QFutureWatcher<QByteArray>(this);
    m_outboundHashWatcher = watcher;
    connect(watcher, &QFutureWatcher<QByteArray>::finished, this, [this, watcher, taskId]() {
        const QByteArray hash = watcher->result();
        watcher->deleteLater();
        if (!m_outbound || m_outbound->id != taskId) {
            return;
        }
        if (hash.isEmpty()) {
            outboundFailed(QStringLiteral("读取源文件计算校验值失败"), false);
            return;
        }
        m_outbound->sha256 = hash;
        m_outbound->expiresMs = QDateTime::currentMSecsSinceEpoch() + PendingLifetimeMs;
        saveOutboundJournal();
        startOutboundOffer();
    });
    watcher->setFuture(QtConcurrent::run(&ReliableTransferPlugin::hashFile, path));
}

void ReliableTransferPlugin::startOutboundOffer()
{
    if (!m_outbound) {
        return;
    }
    auto server = new Server(this);
    quint16 port = TransferPortFirst;
    while (port <= TransferPortLast && !server->listen(QHostAddress::Any, port)) {
        ++port;
    }
    if (port > TransferPortLast) {
        server->deleteLater();
        outboundFailed(QStringLiteral("没有可用的可靠传输端口"), true);
        return;
    }
    m_outbound->server = server;
    connect(server, &QTcpServer::newConnection, this, &ReliableTransferPlugin::acceptOutboundSocket);

    NetworkPacket offer(PACKET_TYPE_RELIABLE_OFFER);
    offer.set(QStringLiteral("taskId"), m_outbound->id);
    offer.set(QStringLiteral("senderId"), KdeConnectConfig::instance().deviceId());
    offer.set(QStringLiteral("receiverId"), device()->id());
    offer.set(QStringLiteral("senderName"), KdeConnectConfig::instance().name());
    offer.set(QStringLiteral("fileName"), m_outbound->fileName);
    offer.set(QStringLiteral("kind"), m_outbound->kind);
    offer.set(QStringLiteral("totalBytes"), m_outbound->totalBytes);
    offer.set(QStringLiteral("chunkBytes"), ChunkBytes);
    offer.set(QStringLiteral("sha256"), QString::fromLatin1(m_outbound->sha256.toHex()));
    offer.set(QStringLiteral("port"), int(port));
    offer.set(QStringLiteral("createdMs"), m_outbound->createdMs);
    offer.set(QStringLiteral("expiresMs"), m_outbound->expiresMs);
    if (!sendPacket(offer)) {
        outboundFailed(QStringLiteral("无法提交传输任务，设备可能已离线"), true);
        return;
    }
    sendState(m_outbound->id, QStringLiteral("等待"), m_outbound->confirmedBytes, m_outbound->totalBytes, QStringLiteral("等待接收端建立加密通道"));
    m_outboundTimer.start(15000);
}

void ReliableTransferPlugin::acceptOutboundSocket()
{
    if (!m_outbound || !m_outbound->server) {
        return;
    }
    QSslSocket *socket = m_outbound->server->nextPendingConnection();
    if (!socket || m_outbound->socket) {
        if (socket) {
            socket->abort();
            socket->deleteLater();
        }
        return;
    }
    m_outbound->socket = socket;
    socket->setReadBufferSize(4096);
    LanLinkProvider::configureSocket(socket);
    LanLinkProvider::configureSslSocket(socket, device()->id(), true);
    connect(socket, &QSslSocket::sslErrors, this, [this](const QList<QSslError> &errors) {
        qCWarning(KDECONNECT_PLUGIN_RELIABLETRANSFER) << "reliable_transfer direction=out sslErrors=" << errors;
        outboundFailed(QStringLiteral("可靠传输 TLS 校验失败"), true);
    });
    connect(socket, &QAbstractSocket::errorOccurred, this, [this](QAbstractSocket::SocketError) {
        if (m_outbound && !m_outbound->finishFrameQueued) {
            outboundFailed(QStringLiteral("可靠传输连接中断"), true);
        }
    });
    connect(socket, &QSslSocket::encrypted, this, [this, socket]() {
        m_outboundTimer.start(15000);
        connect(socket, &QIODevice::readyRead, this, &ReliableTransferPlugin::beginOutboundStream);
        // readyRead is not guaranteed to be emitted again for bytes that
        // arrived between the TLS encrypted signal and this connection.
        QMetaObject::invokeMethod(this, &ReliableTransferPlugin::beginOutboundStream, Qt::QueuedConnection);
    });
    socket->startServerEncryption();
}

void ReliableTransferPlugin::beginOutboundStream()
{
    if (!m_outbound || !m_outbound->socket || !m_outbound->socket->canReadLine()) {
        return;
    }
    const QByteArray line = m_outbound->socket->readLine(512).trimmed();
    const QList<QByteArray> fields = line.split('\t');
    if (fields.size() != 3 || fields[0] != "KDRT1" || QString::fromUtf8(fields[1]) != m_outbound->id) {
        outboundFailed(QStringLiteral("接收端握手无效"), true);
        return;
    }
    bool ok = false;
    const qint64 offset = fields[2].toLongLong(&ok);
    if (!ok || offset < 0 || offset > m_outbound->totalBytes) {
        outboundFailed(QStringLiteral("接收端断点位置无效"), false);
        return;
    }

    disconnect(m_outbound->socket, &QIODevice::readyRead, this, &ReliableTransferPlugin::beginOutboundStream);
    m_outbound->nextOffset = offset;
    m_outbound->confirmedBytes = offset;
    m_outbound->file = std::make_unique<QFile>(m_outbound->sourcePath);
    if (!m_outbound->file->open(QIODevice::ReadOnly) || !m_outbound->file->seek(offset)) {
        outboundFailed(QStringLiteral("无法从断点读取源文件"), false);
        return;
    }
    m_outboundTimer.start(30000);
    connect(m_outbound->socket, &QSslSocket::encryptedBytesWritten, this, [this](qint64) {
        pumpOutbound();
    });
    sendState(m_outbound->id, QStringLiteral("传输"), offset, m_outbound->totalBytes, QStringLiteral("接收端已确认，开始传输"));
    pumpOutbound();
}

void ReliableTransferPlugin::pumpOutbound()
{
    if (!m_outbound || !m_outbound->socket || !m_outbound->file || m_outbound->socket->state() != QAbstractSocket::ConnectedState) {
        return;
    }

    while (!m_outbound->finishFrameQueued && m_outbound->socket->encryptedBytesToWrite() < 4 * ChunkBytes
           && m_outbound->nextOffset < m_outbound->totalBytes) {
        const qint64 wanted = std::min<qint64>(ChunkBytes, m_outbound->totalBytes - m_outbound->nextOffset);
        const QByteArray data = m_outbound->file->read(wanted);
        if (data.size() != wanted) {
            outboundFailed(QStringLiteral("读取源文件时发生错误"), false);
            return;
        }
        const QByteArray chunkHash = QCryptographicHash::hash(data, QCryptographicHash::Sha256);
        const QByteArray frame = makeFrame(data, chunkHash);
        if (m_outbound->socket->write(frame) != frame.size()) {
            outboundFailed(QStringLiteral("写入可靠传输通道失败"), true);
            return;
        }
        m_outbound->nextOffset += data.size();
    }

    if (!m_outbound->finishFrameQueued && m_outbound->nextOffset == m_outbound->totalBytes) {
        const QByteArray frame = makeFrame({}, m_outbound->sha256);
        if (m_outbound->socket->write(frame) != frame.size()) {
            outboundFailed(QStringLiteral("提交完成帧失败"), true);
            return;
        }
        m_outbound->finishFrameQueued = true;
        m_outbound->file->close();
        m_outbound->file.reset();
        m_outboundTimer.start(30000);
    }

    if (m_outbound->finishFrameQueued && !m_outbound->completePacketSent && m_outbound->socket->encryptedBytesToWrite() == 0) {
        NetworkPacket complete(PACKET_TYPE_RELIABLE_COMPLETE);
        complete.set(QStringLiteral("taskId"), m_outbound->id);
        complete.set(QStringLiteral("totalBytes"), m_outbound->totalBytes);
        complete.set(QStringLiteral("sha256"), QString::fromLatin1(m_outbound->sha256.toHex()));
        sendPacket(complete);
        m_outbound->completePacketSent = true;
        sendState(m_outbound->id, QStringLiteral("校验"), m_outbound->confirmedBytes, m_outbound->totalBytes, QStringLiteral("数据已提交，等待接收端校验并落盘"));
    }
}

void ReliableTransferPlugin::outboundFailed(const QString &reason, bool retryable)
{
    if (!m_outbound) {
        return;
    }
    const QString taskId = m_outbound->id;
    const qint64 total = m_outbound->totalBytes;
    const qint64 expires = m_outbound->expiresMs;
    const int attempt = ++m_outbound->attempts;
    saveOutboundJournal();
    cleanupOutbound(!retryable || expires <= QDateTime::currentMSecsSinceEpoch());

    if (retryable && expires > QDateTime::currentMSecsSinceEpoch() && attempt < 3) {
        const int delay = attempt == 1 ? 1000 : 2000;
        sendState(taskId, QStringLiteral("等待"), 0, total, reason + QStringLiteral("，将有限重试"));
        QTimer::singleShot(delay, this, [this, taskId]() {
            if (!m_sendQueue.contains(taskId)) {
                m_sendQueue.prepend(taskId);
            }
            startNextOutbound();
        });
    } else {
        sendState(taskId, QStringLiteral("失败"), 0, total, reason);
        Q_EMIT transferFinished(taskId, false, reason);
        QTimer::singleShot(0, this, &ReliableTransferPlugin::startNextOutbound);
    }
}

void ReliableTransferPlugin::cleanupOutbound(bool removeJournal)
{
    m_outboundTimer.stop();
    QString taskId;
    if (m_outbound) {
        taskId = m_outbound->id;
        if (m_outbound->socket) {
            m_outbound->socket->disconnect(this);
            m_outbound->socket->abort();
            m_outbound->socket->deleteLater();
        }
        if (m_outbound->server) {
            m_outbound->server->close();
            m_outbound->server->deleteLater();
        }
        if (m_outbound->file) {
            m_outbound->file->close();
        }
        m_outbound.reset();
    }
    if (removeJournal && !taskId.isEmpty()) {
        const QJsonObject object = readJson(outboundJournalPath(taskId));
        if (isOwnedEphemeralSource(object)) {
            QFile::remove(object.value(QStringLiteral("sourcePath")).toString());
        }
        QFile::remove(outboundJournalPath(taskId));
    }
    releaseGlobalSlot();
}

void ReliableTransferPlugin::receiveOffer(const NetworkPacket &np)
{
    const QString taskId = np.get<QString>(QStringLiteral("taskId"));
    const qint64 totalBytes = np.get<qint64>(QStringLiteral("totalBytes"), -1);
    const QByteArray sha256 = hexToHash(np.get<QString>(QStringLiteral("sha256")));
    const int port = np.get<int>(QStringLiteral("port"), 0);
    const qint64 expiresMs = np.get<qint64>(QStringLiteral("expiresMs"), 0);
    const bool identitiesMatch = np.get<QString>(QStringLiteral("senderId")) == device()->id()
        && np.get<QString>(QStringLiteral("receiverId")) == KdeConnectConfig::instance().deviceId();
    if (!validTaskId(taskId) || !identitiesMatch || np.get<qint64>(QStringLiteral("chunkBytes"), -1) != ChunkBytes
        || !validOffer(totalBytes, sha256, port, expiresMs, QDateTime::currentMSecsSinceEpoch(), MaximumItemBytes)) {
        sendCancel(taskId, QStringLiteral("传输元数据无效"));
        return;
    }

    QJsonObject receipt = readJson(receiptPath(taskId));
    if (!receipt.isEmpty()) {
        const bool receiptIdentityMatches = receipt.value(QStringLiteral("taskId")).toString() == taskId
            && receipt.value(QStringLiteral("deviceId")).toString() == device()->id();
        if (receiptIdentityMatches && (qint64(receipt.value(QStringLiteral("totalBytes")).toDouble()) != totalBytes
            || hexToHash(receipt.value(QStringLiteral("sha256")).toString()) != sha256)) {
            sendCancel(taskId, QStringLiteral("任务编号与既有回执内容冲突"));
            return;
        }
        const QString persistedPath = receipt.value(QStringLiteral("path")).toString();
        const QFileInfo persistedFile(persistedPath);
        const qint64 persistedModifiedMs = receipt.value(QStringLiteral("modifiedMs")).toInteger(-1);
        if (receiptIdentityMatches && !persistedPath.isEmpty() && pathIsInside(persistedPath, receiveDirectory())
            && persistedFile.isFile() && persistedFile.size() == totalBytes
            && persistedFile.lastModified().toMSecsSinceEpoch() == persistedModifiedMs) {
            sendVerified(taskId, totalBytes, sha256, persistedPath);
            return;
        }
        // A user may delete or move a previously received file before the
        // sender replays its offer. Never acknowledge data that is no longer
        // present; discard the stale receipt and receive it again.
        QFile::remove(receiptPath(taskId));
    }
    if (m_outbound) {
        // Both peers may press a screenshot shortcut at the same instant.
        // Task-id ordering gives both sides the same winner and avoids a
        // symmetric busy/retry livelock while preserving one large transfer
        // per peer.
        if (taskId < m_outbound->id) {
            outboundFailed(QStringLiteral("对端任务按确定性顺序优先，当前任务稍后有限重试"), true);
        } else {
            sendCancel(taskId, QStringLiteral("接收端传输槽正忙"));
            return;
        }
    }
    if (m_inbound) {
        if (m_inbound->id == taskId) {
            NetworkPacket accept(PACKET_TYPE_RELIABLE_ACCEPT);
            accept.set(QStringLiteral("taskId"), taskId);
            accept.set(QStringLiteral("resumeOffset"), m_inbound->confirmedBytes);
            sendPacket(accept);
        } else {
            sendCancel(taskId, QStringLiteral("接收端正在处理另一项传输"));
        }
        return;
    }

    const QString partPath = inboundPartPath(taskId);
    QFileInfo partInfo(partPath);
    if (partInfo.exists() && (partInfo.size() < 0 || partInfo.size() > totalBytes)) {
        if (!QFile::remove(partPath)) {
            sendCancel(taskId, QStringLiteral("既有断点文件无效且无法清理"));
            return;
        }
        partInfo.refresh();
    }
    const qint64 resumeBytes = partInfo.exists() ? partInfo.size() : 0;
    if (!hasAvailableSpace(QFileInfo(partPath).absolutePath(), totalBytes - resumeBytes)) {
        sendCancel(taskId, QStringLiteral("接收磁盘空间不足，需额外保留 64 MB 可用空间"));
        sendState(taskId, QStringLiteral("失败"), resumeBytes, totalBytes, QStringLiteral("磁盘空间不足"), QStringLiteral("receive"));
        return;
    }

    if (!acquireGlobalSlot()) {
        sendCancel(taskId, QStringLiteral("全局传输槽正忙"));
        return;
    }

    m_inbound = std::make_unique<InboundTask>();
    m_inbound->id = taskId;
    m_inbound->fileName = safeName(np.get<QString>(QStringLiteral("fileName"), QStringLiteral("未命名文件")));
    m_inbound->kind = np.get<QString>(QStringLiteral("kind"), QStringLiteral("file"));
    m_inbound->sha256 = sha256;
    m_inbound->totalBytes = totalBytes;
    m_inbound->createdMs = np.get<qint64>(QStringLiteral("createdMs"), QDateTime::currentMSecsSinceEpoch());
    m_inbound->expiresMs = expiresMs;
    m_inbound->port = quint16(port);
    m_inbound->partPath = partPath;
    const QString receivedName = QStringLiteral("来自-%1-%2").arg(safeName(device()->name()), m_inbound->fileName);
    m_inbound->finalPath = uniqueDestination(receivedName);

    m_inbound->confirmedBytes = resumeBytes;
    m_inbound->lastReportedBytes = m_inbound->confirmedBytes;
    m_inbound->file = std::make_unique<QFile>(m_inbound->partPath);
    if (!m_inbound->file->open(QIODevice::WriteOnly | QIODevice::Append)) {
        inboundFailed(QStringLiteral("无法创建接收临时文件"), true);
        return;
    }
    setHiddenPartFile(m_inbound->partPath);
    m_inbound->progressClock.start();
    m_inbound->expiresMs = QDateTime::currentMSecsSinceEpoch() + PendingLifetimeMs;
    saveInboundJournal();

    NetworkPacket accept(PACKET_TYPE_RELIABLE_ACCEPT);
    accept.set(QStringLiteral("taskId"), taskId);
    accept.set(QStringLiteral("resumeOffset"), m_inbound->confirmedBytes);
    sendPacket(accept);

    auto socket = new QSslSocket(this);
    m_inbound->socket = socket;
    socket->setReadBufferSize(MaximumBufferedBytes);
    LanLinkProvider::configureSocket(socket);
    LanLinkProvider::configureSslSocket(socket, device()->id(), true);
    connect(socket, &QSslSocket::encrypted, this, [this, socket]() {
        if (!m_inbound || m_inbound->socket != socket) {
            return;
        }
        const QByteArray handshake = QByteArrayLiteral("KDRT1\t") + m_inbound->id.toUtf8() + '\t' + QByteArray::number(m_inbound->confirmedBytes) + '\n';
        socket->write(handshake);
        socket->flush();
        sendState(m_inbound->id, QStringLiteral("传输"), m_inbound->confirmedBytes, m_inbound->totalBytes, QStringLiteral("已建立加密接收通道"));
        m_inboundTimer.start(30000);
    });
    connect(socket, &QIODevice::readyRead, this, &ReliableTransferPlugin::receiveInboundData);
    connect(socket, &QSslSocket::sslErrors, this, [this](const QList<QSslError> &errors) {
        qCWarning(KDECONNECT_PLUGIN_RELIABLETRANSFER) << "reliable_transfer direction=in sslErrors=" << errors;
        inboundFailed(QStringLiteral("可靠传输 TLS 校验失败"), true);
    });
    connect(socket, &QAbstractSocket::errorOccurred, this, [this](QAbstractSocket::SocketError) {
        if (m_inbound && !m_inbound->finalizing) {
            inboundFailed(QStringLiteral("可靠传输连接中断，已保留断点"), false);
        }
    });
    socket->connectToHostEncrypted(device()->getLocalIpAddress().toString(), m_inbound->port, QIODevice::ReadWrite);
}

void ReliableTransferPlugin::receiveInboundData()
{
    if (!m_inbound || !m_inbound->socket || m_inbound->finalizing) {
        return;
    }
    const qint64 room = MaximumBufferedBytes - m_inbound->readBuffer.size();
    if (room <= 0) {
        inboundFailed(QStringLiteral("接收缓冲区超过安全上限"), true);
        return;
    }
    m_inbound->readBuffer.append(m_inbound->socket->read(room));
    m_inboundTimer.start(30000);
    processInboundFrames();
    if (m_inbound && m_inbound->readBuffer.size() > MaximumBufferedBytes) {
        inboundFailed(QStringLiteral("接收缓冲区超过安全上限"), true);
    } else if (m_inbound && m_inbound->socket && m_inbound->socket->bytesAvailable() > 0) {
        QMetaObject::invokeMethod(this, &ReliableTransferPlugin::receiveInboundData, Qt::QueuedConnection);
    }
}

void ReliableTransferPlugin::processInboundFrames()
{
    while (m_inbound && !m_inbound->finalizing) {
        QByteArray claimedHash;
        QByteArray data;
        const FrameResult result = takeFrame(m_inbound->readBuffer, ChunkBytes, &data, &claimedHash);
        if (result == FrameResult::NeedMoreData) {
            return;
        }
        if (result == FrameResult::Invalid) {
            inboundFailed(QStringLiteral("收到非法分块长度"), true);
            return;
        }

        if (result == FrameResult::Finished) {
            if (claimedHash != m_inbound->sha256 || m_inbound->confirmedBytes != m_inbound->totalBytes) {
                inboundFailed(QStringLiteral("完成帧的长度或校验值不一致"), true);
                return;
            }
            finalizeInbound();
            return;
        }
        if (m_inbound->confirmedBytes + data.size() > m_inbound->totalBytes
            || QCryptographicHash::hash(data, QCryptographicHash::Sha256) != claimedHash) {
            inboundFailed(QStringLiteral("传输分块校验失败"), true);
            return;
        }
        if (m_inbound->file->write(data) != data.size()) {
            inboundFailed(QStringLiteral("写入接收文件失败，可能是磁盘空间不足"), true);
            return;
        }
        m_inbound->confirmedBytes += data.size();
        sendProgress();
    }
}

void ReliableTransferPlugin::sendProgress(bool force)
{
    if (!m_inbound) {
        return;
    }
    const bool timeDue = m_inbound->progressClock.elapsed() >= 250;
    const bool bytesDue = m_inbound->confirmedBytes - m_inbound->lastReportedBytes >= ProgressByteInterval;
    if (!force && !timeDue && !bytesDue && m_inbound->confirmedBytes != m_inbound->totalBytes) {
        return;
    }
    if (!m_inbound->file->flush()) {
        inboundFailed(QStringLiteral("刷新接收文件失败"), true);
        return;
    }
    m_inbound->expiresMs = QDateTime::currentMSecsSinceEpoch() + PendingLifetimeMs;
    saveInboundJournal();
    NetworkPacket progress(PACKET_TYPE_RELIABLE_PROGRESS);
    progress.set(QStringLiteral("taskId"), m_inbound->id);
    progress.set(QStringLiteral("confirmedBytes"), m_inbound->confirmedBytes);
    progress.set(QStringLiteral("totalBytes"), m_inbound->totalBytes);
    sendPacket(progress);
    sendState(m_inbound->id, QStringLiteral("传输"), m_inbound->confirmedBytes, m_inbound->totalBytes, QStringLiteral("接收端已写入"));
    m_inbound->lastReportedBytes = m_inbound->confirmedBytes;
    m_inbound->progressClock.restart();
}

void ReliableTransferPlugin::finalizeInbound()
{
    if (!m_inbound || m_inbound->finalizing) {
        return;
    }
    m_inbound->finalizing = true;
    m_inboundTimer.stop();
    sendProgress(true);
    if (!m_inbound || !m_inbound->file || !flushToDisk(*m_inbound->file)) {
        inboundFailed(QStringLiteral("无法将接收文件持久化到磁盘"), true);
        return;
    }
    m_inbound->file->close();
    m_inbound->file.reset();
    sendState(m_inbound->id, QStringLiteral("校验"), m_inbound->confirmedBytes, m_inbound->totalBytes, QStringLiteral("正在执行完整 SHA-256 校验"));

    const QString taskId = m_inbound->id;
    const QString partPath = m_inbound->partPath;
    auto watcher = new QFutureWatcher<QByteArray>(this);
    m_inboundHashWatcher = watcher;
    connect(watcher, &QFutureWatcher<QByteArray>::finished, this, [this, watcher, taskId]() {
        const QByteArray hash = watcher->result();
        watcher->deleteLater();
        if (!m_inbound || m_inbound->id != taskId) {
            return;
        }
        finishInboundHash(hash);
    });
    watcher->setFuture(QtConcurrent::run(&ReliableTransferPlugin::hashFile, partPath));
}

void ReliableTransferPlugin::finishInboundHash(const QByteArray &hash)
{
    if (!m_inbound) {
        return;
    }
    if (hash.isEmpty() || hash != m_inbound->sha256) {
        const QString corruptedPart = m_inbound->partPath;
        if (QFileInfo::exists(corruptedPart) && !QFile::remove(corruptedPart)) {
            const QString taskId = m_inbound->id;
            const qint64 totalBytes = m_inbound->totalBytes;
            sendCancel(taskId, QStringLiteral("完整 SHA-256 校验失败且坏分片无法清理"));
            sendState(taskId, QStringLiteral("失败"), 0, totalBytes, QStringLiteral("坏分片无法清理"), QStringLiteral("receive"));
            Q_EMIT transferFinished(taskId, false, QStringLiteral("坏分片无法清理"));
            cleanupInbound(false);
            return;
        }
        m_inbound->confirmedBytes = 0;
        m_inbound->lastReportedBytes = 0;
        m_inbound->finalizing = false;
        inboundFailed(QStringLiteral("完整 SHA-256 校验失败"), true);
        return;
    }

    QString finalPath = m_inbound->finalPath;
    if (QFileInfo::exists(finalPath)) {
        finalPath = uniqueDestination(QFileInfo(finalPath).fileName());
    }
    if (!QFile::rename(m_inbound->partPath, finalPath)) {
        inboundFailed(QStringLiteral("校验成功，但原子改名失败"), true);
        return;
    }
#ifdef Q_OS_WIN
    const DWORD attributes = GetFileAttributesW(reinterpret_cast<LPCWSTR>(finalPath.utf16()));
    if (attributes != INVALID_FILE_ATTRIBUTES) {
        SetFileAttributesW(reinterpret_cast<LPCWSTR>(finalPath.utf16()), attributes & ~FILE_ATTRIBUTE_HIDDEN);
    }
#endif

    QString verifiedPath = finalPath;
    QString message = QStringLiteral("已校验并保存");
    if (m_inbound->kind == QLatin1String("text") && m_inbound->totalBytes <= 64LL * 1024LL * 1024LL) {
        QFile textFile(finalPath);
        if (textFile.open(QIODevice::ReadOnly)) {
            const QString text = QString::fromUtf8(textFile.readAll());
            auto mimeData = new QMimeData;
            mimeData->setText(text);
            KSystemClipboard::instance()->setMimeData(mimeData, QClipboard::Clipboard);
            if (QGuiApplication::clipboard()->text(QClipboard::Clipboard) == text) {
                textFile.close();
                // Large text is deliberately retained as a TXT as well.  It
                // gives the persisted receipt a durable target even if the
                // clipboard changes immediately after the verified reply.
                message = QStringLiteral("文字已写入剪贴板并保存为 UTF-8 TXT");
            } else {
                message = QStringLiteral("系统拒绝写入剪贴板，已保存为 UTF-8 TXT");
            }
        }
    }

    QJsonObject receipt;
    receipt.insert(QStringLiteral("taskId"), m_inbound->id);
    receipt.insert(QStringLiteral("deviceId"), device()->id());
    receipt.insert(QStringLiteral("totalBytes"), double(m_inbound->totalBytes));
    receipt.insert(QStringLiteral("sha256"), QString::fromLatin1(m_inbound->sha256.toHex()));
    receipt.insert(QStringLiteral("path"), verifiedPath);
    receipt.insert(QStringLiteral("modifiedMs"), double(QFileInfo(verifiedPath).lastModified().toMSecsSinceEpoch()));
    receipt.insert(QStringLiteral("completedMs"), double(QDateTime::currentMSecsSinceEpoch()));
    if (!writeJsonAtomically(receiptPath(m_inbound->id), receipt)) {
        // Never leave an unacknowledged final file detached from its resume
        // journal.  Roll it back to the hidden part file so a later offer can
        // continue deterministically rather than creating a duplicate.
        if (QFileInfo::exists(finalPath) && !QFileInfo::exists(m_inbound->partPath)) {
            QFile::rename(finalPath, m_inbound->partPath);
            setHiddenPartFile(m_inbound->partPath);
        }
        m_inbound->finalizing = false;
        inboundFailed(QStringLiteral("文件已完成，但无法持久化回执"), true);
        return;
    }

    const QString taskId = m_inbound->id;
    const qint64 totalBytes = m_inbound->totalBytes;
    const QByteArray expectedHash = m_inbound->sha256;
    QFile::remove(inboundJournalPath(taskId));
    sendVerified(taskId, totalBytes, expectedHash, verifiedPath);
    sendState(taskId, QStringLiteral("成功"), totalBytes, totalBytes, message);
    Q_EMIT transferFinished(taskId, true, message);
    cleanupInbound(false);
}

void ReliableTransferPlugin::receiveText(const NetworkPacket &np)
{
    const QString taskId = np.get<QString>(QStringLiteral("taskId"));
    const QString text = np.get<QString>(QStringLiteral("text"));
    const QByteArray utf8 = text.toUtf8();
    const qint64 declaredBytes = np.get<qint64>(QStringLiteral("bytes"), -1);
    const QByteArray declaredHash = hexToHash(np.get<QString>(QStringLiteral("sha256")));
    const bool identitiesMatch = np.get<QString>(QStringLiteral("senderId")) == device()->id()
        && np.get<QString>(QStringLiteral("receiverId")) == KdeConnectConfig::instance().deviceId();
    if (!validTaskId(taskId) || !identitiesMatch || declaredBytes < 0 || declaredBytes > DirectTextBytes || declaredBytes != utf8.size() || declaredHash.isEmpty()
        || QCryptographicHash::hash(utf8, QCryptographicHash::Sha256) != declaredHash) {
        sendCancel(taskId, QStringLiteral("文字长度或 SHA-256 校验失败"));
        return;
    }

    const QJsonObject existingReceipt = readJson(receiptPath(taskId));
    if (!existingReceipt.isEmpty()) {
        if (existingReceipt.value(QStringLiteral("taskId")).toString() != taskId
            || existingReceipt.value(QStringLiteral("deviceId")).toString() != device()->id()) {
            QFile::remove(receiptPath(taskId));
        } else if (qint64(existingReceipt.value(QStringLiteral("totalBytes")).toDouble()) != declaredBytes
            || hexToHash(existingReceipt.value(QStringLiteral("sha256")).toString()) != declaredHash) {
            sendCancel(taskId, QStringLiteral("文字任务编号与既有回执内容冲突"));
            return;
        } else {
            sendVerified(taskId, declaredBytes, declaredHash, existingReceipt.value(QStringLiteral("path")).toString());
            return;
        }
    }

    auto mimeData = new QMimeData;
    mimeData->setText(text);
    KSystemClipboard::instance()->setMimeData(mimeData, QClipboard::Clipboard);
    QString path;
    QString message = QStringLiteral("文字已写入剪贴板");
    if (QGuiApplication::clipboard()->text(QClipboard::Clipboard) != text) {
        path = textFallbackPath(taskId);
        QSaveFile fallback(path);
        if (!fallback.open(QIODevice::WriteOnly) || fallback.write(utf8) != utf8.size() || !fallback.commit()) {
            sendCancel(taskId, QStringLiteral("系统拒绝剪贴板且无法保存 UTF-8 TXT"));
            return;
        }
        message = QStringLiteral("系统拒绝写入剪贴板，已保存为 UTF-8 TXT");
    }

    QJsonObject receipt;
    receipt.insert(QStringLiteral("taskId"), taskId);
    receipt.insert(QStringLiteral("deviceId"), device()->id());
    receipt.insert(QStringLiteral("totalBytes"), double(declaredBytes));
    receipt.insert(QStringLiteral("sha256"), QString::fromLatin1(declaredHash.toHex()));
    receipt.insert(QStringLiteral("path"), path);
    receipt.insert(QStringLiteral("completedMs"), double(QDateTime::currentMSecsSinceEpoch()));
    if (!writeJsonAtomically(receiptPath(taskId), receipt)) {
        sendCancel(taskId, QStringLiteral("无法持久化文字回执"));
        return;
    }
    sendVerified(taskId, declaredBytes, declaredHash, path);
    sendState(taskId, QStringLiteral("成功"), declaredBytes, declaredBytes, message, QStringLiteral("receive"));
    Q_EMIT textReceived(taskId, device()->name());
}

void ReliableTransferPlugin::sendVerified(const QString &taskId, qint64 bytes, const QByteArray &sha256, const QString &path)
{
    NetworkPacket verified(PACKET_TYPE_RELIABLE_VERIFIED);
    verified.set(QStringLiteral("taskId"), taskId);
    verified.set(QStringLiteral("confirmedBytes"), bytes);
    verified.set(QStringLiteral("sha256"), QString::fromLatin1(sha256.toHex()));
    verified.set(QStringLiteral("path"), path);
    verified.set(QStringLiteral("persisted"), true);
    sendPacket(verified);
}

void ReliableTransferPlugin::sendCancel(const QString &taskId, const QString &reason)
{
    if (taskId.isEmpty()) {
        return;
    }
    NetworkPacket cancel(PACKET_TYPE_RELIABLE_CANCEL);
    cancel.set(QStringLiteral("taskId"), taskId);
    cancel.set(QStringLiteral("reason"), reason);
    sendPacket(cancel);
}

void ReliableTransferPlugin::receivePacket(const NetworkPacket &np)
{
    if (np.type() == PACKET_TYPE_RELIABLE_OFFER) {
        receiveOffer(np);
    } else if (np.type() == PACKET_TYPE_RELIABLE_TEXT) {
        receiveText(np);
    } else if (np.type() == PACKET_TYPE_RELIABLE_ACCEPT) {
        if (m_outbound && np.get<QString>(QStringLiteral("taskId")) == m_outbound->id) {
            const qint64 offset = np.get<qint64>(QStringLiteral("resumeOffset"), 0);
            m_outbound->confirmedBytes = std::clamp<qint64>(offset, 0, m_outbound->totalBytes);
            sendState(m_outbound->id, QStringLiteral("等待"), m_outbound->confirmedBytes, m_outbound->totalBytes, QStringLiteral("接收端已接受任务"));
        }
    } else if (np.type() == PACKET_TYPE_RELIABLE_PROGRESS) {
        if (m_outbound && np.get<QString>(QStringLiteral("taskId")) == m_outbound->id) {
            const qint64 confirmed = np.get<qint64>(QStringLiteral("confirmedBytes"), 0);
            if (confirmed >= m_outbound->confirmedBytes && confirmed <= m_outbound->totalBytes) {
                m_outbound->confirmedBytes = confirmed;
                m_outbound->expiresMs = QDateTime::currentMSecsSinceEpoch() + PendingLifetimeMs;
                saveOutboundJournal();
                m_outboundTimer.start(30000);
                sendState(m_outbound->id, QStringLiteral("传输"), confirmed, m_outbound->totalBytes, QStringLiteral("接收端已写入并确认"));
            }
        }
    } else if (np.type() == PACKET_TYPE_RELIABLE_VERIFIED) {
        const QString taskId = np.get<QString>(QStringLiteral("taskId"));
        if (m_pendingTexts.contains(taskId)) {
            finishTextVerified(np);
        } else if (m_outbound && taskId == m_outbound->id) {
            finishOutboundVerified(np);
        }
    } else if (np.type() == PACKET_TYPE_RELIABLE_CANCEL) {
        const QString taskId = np.get<QString>(QStringLiteral("taskId"));
        const QString reason = np.get<QString>(QStringLiteral("reason"), QStringLiteral("对方取消了任务"));
        if (m_outbound && taskId == m_outbound->id) {
            if (reason.contains(QLatin1String("SHA-256"), Qt::CaseInsensitive) || reason.contains(QStringLiteral("校验失败"))) {
                // The source may have changed without changing its length.
                // Re-hash before the bounded retry rather than resending a
                // payload that can never match the persisted offer.
                m_outbound->sha256.clear();
            }
            outboundFailed(reason, true);
        }
        if (m_inbound && taskId == m_inbound->id) {
            inboundFailed(reason, false);
        }
        const auto pendingText = m_pendingTexts.constFind(taskId);
        if (pendingText != m_pendingTexts.cend()) {
            const QJsonObject object = pendingText.value();
            m_pendingTexts.remove(taskId);
            m_textAttempts.remove(taskId);
            if (isOwnedEphemeralSource(object)) {
                QFile::remove(object.value(QStringLiteral("sourcePath")).toString());
            }
            QFile::remove(outboundJournalPath(taskId));
            sendState(taskId, QStringLiteral("失败"), 0, 0, reason);
            Q_EMIT transferFinished(taskId, false, reason);
        }
    }
}

void ReliableTransferPlugin::finishTextVerified(const NetworkPacket &np)
{
    const QString taskId = np.get<QString>(QStringLiteral("taskId"));
    const QJsonObject object = m_pendingTexts.value(taskId);
    const qint64 total = qint64(object.value(QStringLiteral("totalBytes")).toDouble());
    const QByteArray hash = hexToHash(object.value(QStringLiteral("sha256")).toString());
    if (!np.get<bool>(QStringLiteral("persisted"), false) || np.get<qint64>(QStringLiteral("confirmedBytes"), -1) != total
        || hexToHash(np.get<QString>(QStringLiteral("sha256"))) != hash) {
        sendState(taskId, QStringLiteral("失败"), 0, total, QStringLiteral("收到的文字回执无效"));
        return;
    }
    m_pendingTexts.remove(taskId);
    m_textAttempts.remove(taskId);
    if (isOwnedEphemeralSource(object)) {
        QFile::remove(object.value(QStringLiteral("sourcePath")).toString());
    }
    QFile::remove(outboundJournalPath(taskId));
    sendState(taskId, QStringLiteral("成功"), total, total, QStringLiteral("发送成功 · 接收端已写入剪贴板或保存 TXT"));
    Q_EMIT transferFinished(taskId, true, QStringLiteral("发送成功"));
}

void ReliableTransferPlugin::finishOutboundVerified(const NetworkPacket &np)
{
    if (!m_outbound) {
        return;
    }
    const bool valid = np.get<bool>(QStringLiteral("persisted"), false)
        && np.get<qint64>(QStringLiteral("confirmedBytes"), -1) == m_outbound->totalBytes
        && hexToHash(np.get<QString>(QStringLiteral("sha256"))) == m_outbound->sha256;
    if (!valid) {
        outboundFailed(QStringLiteral("接收端回执与发送内容不一致"), false);
        return;
    }
    const QString taskId = m_outbound->id;
    const qint64 total = m_outbound->totalBytes;
    cleanupOutbound(true);
    sendState(taskId, QStringLiteral("成功"), total, total, QStringLiteral("发送成功 · 100% · 接收端已校验并关闭文件"));
    Q_EMIT transferFinished(taskId, true, QStringLiteral("发送成功"));
    QTimer::singleShot(0, this, &ReliableTransferPlugin::startNextOutbound);
}

void ReliableTransferPlugin::inboundFailed(const QString &reason, bool tellPeer)
{
    if (!m_inbound) {
        return;
    }
    const QString taskId = m_inbound->id;
    const qint64 confirmed = m_inbound->confirmedBytes;
    const qint64 total = m_inbound->totalBytes;
    if (tellPeer) {
        sendCancel(taskId, reason);
    }
    saveInboundJournal();
    cleanupInbound(true);
    if (tellPeer) {
        sendState(taskId, QStringLiteral("失败"), confirmed, total, reason, QStringLiteral("receive"));
        Q_EMIT transferFinished(taskId, false, reason);
    } else {
        sendState(taskId, QStringLiteral("等待"), confirmed, total, reason, QStringLiteral("receive"));
    }
}

void ReliableTransferPlugin::cleanupInbound(bool keepPart)
{
    m_inboundTimer.stop();
    if (!m_inbound) {
        return;
    }
    const QString partPath = m_inbound->partPath;
    const QString journalPath = inboundJournalPath(m_inbound->id);
    if (m_inbound->socket) {
        m_inbound->socket->disconnect(this);
        m_inbound->socket->abort();
        m_inbound->socket->deleteLater();
    }
    if (m_inbound->file) {
        m_inbound->file->flush();
        m_inbound->file->close();
    }
    m_inbound.reset();
    if (!keepPart) {
        QFile::remove(partPath);
        QFile::remove(journalPath);
    }
    releaseGlobalSlot();
    QTimer::singleShot(0, this, &ReliableTransferPlugin::startNextOutbound);
}

void ReliableTransferPlugin::cancelTask(const QString &taskId)
{
    if (!validTaskId(taskId)) {
        return;
    }
    sendCancel(taskId, QStringLiteral("用户取消"));
    if (m_outbound && m_outbound->id == taskId) {
        cleanupOutbound(true);
        sendState(taskId, QStringLiteral("取消"), 0, 0, QStringLiteral("用户取消"), QStringLiteral("send"));
        QTimer::singleShot(0, this, &ReliableTransferPlugin::startNextOutbound);
    } else if (m_inbound && m_inbound->id == taskId) {
        cleanupInbound(false);
        sendState(taskId, QStringLiteral("取消"), 0, 0, QStringLiteral("用户取消"), QStringLiteral("receive"));
    } else if (m_pendingTexts.contains(taskId)) {
        const QJsonObject object = m_pendingTexts.take(taskId);
        if (isOwnedEphemeralSource(object)) {
            QFile::remove(object.value(QStringLiteral("sourcePath")).toString());
        }
        QFile::remove(outboundJournalPath(taskId));
        m_textAttempts.remove(taskId);
    } else {
        m_sendQueue.removeAll(taskId);
        const QJsonObject object = readJson(outboundJournalPath(taskId));
        if (isOwnedEphemeralSource(object)) {
            QFile::remove(object.value(QStringLiteral("sourcePath")).toString());
        }
        QFile::remove(outboundJournalPath(taskId));
    }
}

QVariantMap ReliableTransferPlugin::task(const QString &taskId) const
{
    QVariantMap result;
    if (!validTaskId(taskId)) {
        return result;
    }
    if (m_outbound && m_outbound->id == taskId) {
        result.insert(QStringLiteral("taskId"), taskId);
        result.insert(QStringLiteral("direction"), QStringLiteral("send"));
        result.insert(QStringLiteral("state"), m_outbound->finishFrameQueued ? QStringLiteral("校验") : QStringLiteral("传输"));
        result.insert(QStringLiteral("confirmedBytes"), m_outbound->confirmedBytes);
        result.insert(QStringLiteral("totalBytes"), m_outbound->totalBytes);
        return result;
    }
    if (m_inbound && m_inbound->id == taskId) {
        result.insert(QStringLiteral("taskId"), taskId);
        result.insert(QStringLiteral("direction"), QStringLiteral("receive"));
        result.insert(QStringLiteral("state"), m_inbound->finalizing ? QStringLiteral("校验") : QStringLiteral("传输"));
        result.insert(QStringLiteral("confirmedBytes"), m_inbound->confirmedBytes);
        result.insert(QStringLiteral("totalBytes"), m_inbound->totalBytes);
        return result;
    }
    const QJsonObject object = readJson(outboundJournalPath(taskId));
    return object.toVariantMap();
}

void ReliableTransferPlugin::sendState(const QString &taskId,
                                       const QString &state,
                                       qint64 bytes,
                                       qint64 total,
                                       const QString &message,
                                       const QString &requestedDirection)
{
    const QString direction = !requestedDirection.isEmpty() ? requestedDirection
        : taskId.isEmpty()                                 ? QStringLiteral("system")
        : (m_inbound && m_inbound->id == taskId)           ? QStringLiteral("receive")
                                                            : QStringLiteral("send");
    qCInfo(KDECONNECT_PLUGIN_RELIABLETRANSFER).noquote()
        << QStringLiteral("reliable_transfer task=%1 device=%2 direction=%3 state=%4 confirmed=%5 total=%6 message=%7")
                                            .arg(taskId, device()->id(), direction, state)
                                            .arg(bytes)
                                            .arg(total)
                                            .arg(message);
    Q_EMIT transferProgress(
        taskId, state, direction, qulonglong(std::max<qint64>(0, bytes)), qulonglong(std::max<qint64>(0, total)), message);
}

#include "reliabletransferplugin.moc"
