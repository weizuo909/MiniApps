/**
 * SPDX-FileCopyrightText: 2026 WiFi速传 contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#pragma once

#include <QJsonObject>
#include <QString>
#include <QtGlobal>

namespace KdeConnectReliableTransfer
{
inline constexpr qint64 MaximumJournalBytes = 1024 * 1024;
inline constexpr qint64 MinimumFreeSpaceReserve = 64LL * 1024LL * 1024LL;

bool writeJsonAtomically(const QString &path, const QJsonObject &object);
QJsonObject readJsonBounded(const QString &path, qint64 maximumBytes = MaximumJournalBytes);
bool hasAvailableSpace(const QString &directory, qint64 requiredBytes, qint64 reserveBytes = MinimumFreeSpaceReserve);
}
