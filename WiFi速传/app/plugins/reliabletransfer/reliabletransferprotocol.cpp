/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#include "reliabletransferprotocol.h"

#include <cstring>
#include <limits>

#include <QFileInfo>
#include <QRegularExpression>
#include <QtEndian>

namespace KdeConnectReliableTransfer
{
QByteArray makeFrame(const QByteArray &payload, const QByteArray &hash)
{
    if (hash.size() != Sha256Bytes || payload.size() > std::numeric_limits<quint32>::max()) {
        return {};
    }
    QByteArray frame(FrameHeaderBytes + payload.size(), Qt::Uninitialized);
    qToBigEndian<quint32>(quint32(payload.size()), reinterpret_cast<uchar *>(frame.data()));
    std::memcpy(frame.data() + 4, hash.constData(), Sha256Bytes);
    if (!payload.isEmpty()) {
        std::memcpy(frame.data() + FrameHeaderBytes, payload.constData(), size_t(payload.size()));
    }
    return frame;
}

FrameResult takeFrame(QByteArray &buffer, qsizetype maximumPayloadBytes, QByteArray *payload, QByteArray *claimedHash)
{
    if (!payload || !claimedHash || maximumPayloadBytes < 0) {
        return FrameResult::Invalid;
    }
    if (buffer.size() < FrameHeaderBytes) {
        return FrameResult::NeedMoreData;
    }
    const quint32 length = qFromBigEndian<quint32>(reinterpret_cast<const uchar *>(buffer.constData()));
    if (qsizetype(length) > maximumPayloadBytes) {
        return FrameResult::Invalid;
    }
    const qsizetype frameBytes = FrameHeaderBytes + qsizetype(length);
    if (buffer.size() < frameBytes) {
        return FrameResult::NeedMoreData;
    }
    *claimedHash = buffer.mid(4, Sha256Bytes);
    *payload = buffer.mid(FrameHeaderBytes, qsizetype(length));
    buffer.remove(0, frameBytes);
    return length == 0 ? FrameResult::Finished : FrameResult::Data;
}

QString safeFileName(const QString &name)
{
    QString result = QFileInfo(name).fileName().trimmed();
    static const QString invalid = QStringLiteral("<>:\"/\\|?*");
    for (qsizetype index = 0; index < result.size(); ++index) {
        const QChar character = result.at(index);
        if (character.unicode() < 32 || invalid.contains(character)) {
            result[index] = QLatin1Char('_');
        }
    }
    while (result.endsWith(QLatin1Char('.')) || result.endsWith(QLatin1Char(' '))) {
        result.chop(1);
    }
    if (result.isEmpty() || result == QLatin1String(".") || result == QLatin1String("..")) {
        result = QStringLiteral("未命名文件");
    }
    const QString base = QFileInfo(result).completeBaseName().toUpper();
    static const QRegularExpression reserved(QStringLiteral("^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$"));
    if (reserved.match(base).hasMatch()) {
        result.prepend(QLatin1Char('_'));
    }
    constexpr qsizetype MaximumNameCharacters = 120;
    if (result.size() <= MaximumNameCharacters) {
        return result;
    }

    const QString suffix = QFileInfo(result).suffix();
    const QString extension = suffix.isEmpty() ? QString() : QLatin1Char('.') + suffix;
    if (!extension.isEmpty() && extension.size() < 40) {
        QString stem = result.left(result.size() - extension.size());
        stem.truncate(MaximumNameCharacters - extension.size());
        if (!stem.isEmpty() && stem.back().isHighSurrogate()) {
            stem.chop(1);
        }
        result = stem + extension;
    } else {
        result.truncate(MaximumNameCharacters);
        if (!result.isEmpty() && result.back().isHighSurrogate()) {
            result.chop(1);
        }
    }
    while (result.endsWith(QLatin1Char('.')) || result.endsWith(QLatin1Char(' '))) {
        result.chop(1);
    }
    return result.isEmpty() ? QStringLiteral("未命名文件") : result;
}

bool isEphemeralSource(const QString &kind)
{
    return kind.contains(QLatin1String("text")) || kind == QLatin1String("clipboard-image") || kind.startsWith(QLatin1String("screenshot-"));
}

bool validOffer(qint64 totalBytes, const QByteArray &sha256, int port, qint64 expiresMs, qint64 nowMs, qint64 maximumItemBytes)
{
    return totalBytes >= 0 && totalBytes <= maximumItemBytes && sha256.size() == Sha256Bytes && port >= TransferPortFirst
        && port <= TransferPortLast && expiresMs > nowMs;
}

bool validTaskId(const QString &taskId)
{
    static const QRegularExpression expression(
        QStringLiteral("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"));
    return expression.match(taskId).hasMatch();
}
}
