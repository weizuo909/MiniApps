/**
 * SPDX-FileCopyrightText: 2026 WiFi速传 contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#include "reliabletransferstorage.h"

#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonDocument>
#include <QSaveFile>
#include <QStorageInfo>

namespace KdeConnectReliableTransfer
{
bool writeJsonAtomically(const QString &path, const QJsonObject &object)
{
    if (path.isEmpty() || !QDir().mkpath(QFileInfo(path).absolutePath())) {
        return false;
    }
    const QByteArray contents = QJsonDocument(object).toJson(QJsonDocument::Compact);
    if (contents.size() > MaximumJournalBytes) {
        return false;
    }
    QSaveFile file(path);
    if (!file.open(QIODevice::WriteOnly) || file.write(contents) != contents.size()) {
        file.cancelWriting();
        return false;
    }
    return file.commit();
}

QJsonObject readJsonBounded(const QString &path, qint64 maximumBytes)
{
    QFile file(path);
    if (path.isEmpty() || maximumBytes <= 0 || maximumBytes > MaximumJournalBytes || !file.open(QIODevice::ReadOnly)) {
        return {};
    }
    const qint64 size = file.size();
    if (size <= 0 || size > maximumBytes) {
        return {};
    }
    const QByteArray contents = file.read(maximumBytes + 1);
    if (contents.size() != size) {
        return {};
    }
    QJsonParseError error;
    const QJsonDocument document = QJsonDocument::fromJson(contents, &error);
    return error.error == QJsonParseError::NoError && document.isObject() ? document.object() : QJsonObject();
}

bool hasAvailableSpace(const QString &directory, qint64 requiredBytes, qint64 reserveBytes)
{
    if (requiredBytes < 0 || reserveBytes < 0) {
        return false;
    }
    QStorageInfo storage(directory);
    storage.refresh();
    if (!storage.isValid() || !storage.isReady() || storage.bytesAvailable() < 0) {
        // Some network filesystems cannot report capacity. The write path still
        // detects and safely preserves partial transfers if the device fills.
        return true;
    }
    const qint64 available = storage.bytesAvailable();
    return requiredBytes <= available && reserveBytes <= available - requiredBytes;
}
}
