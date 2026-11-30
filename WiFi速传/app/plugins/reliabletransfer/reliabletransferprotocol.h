/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#pragma once

#include <QByteArray>
#include <QString>
#include <QtGlobal>

namespace KdeConnectReliableTransfer
{
inline constexpr quint16 TransferPortFirst = 1739;
inline constexpr quint16 TransferPortLast = 1764;
inline constexpr qsizetype Sha256Bytes = 32;
inline constexpr qsizetype FrameHeaderBytes = 4 + Sha256Bytes;

enum class FrameResult {
    NeedMoreData,
    Data,
    Finished,
    Invalid,
};

QByteArray makeFrame(const QByteArray &payload, const QByteArray &hash);
FrameResult takeFrame(QByteArray &buffer, qsizetype maximumPayloadBytes, QByteArray *payload, QByteArray *claimedHash);
QString safeFileName(const QString &name);
bool isEphemeralSource(const QString &kind);
bool validOffer(qint64 totalBytes, const QByteArray &sha256, int port, qint64 expiresMs, qint64 nowMs, qint64 maximumItemBytes);
bool validTaskId(const QString &taskId);
}
