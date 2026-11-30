/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#include "filelogger.h"

#include <cstdlib>

#include <QCoreApplication>
#include <QDateTime>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QMutex>
#include <QStandardPaths>
#include <QTextStream>
#include <QThread>

namespace
{
QMutex s_logMutex;
QString s_processName;
QtMessageHandler s_previousHandler = nullptr;
constexpr qint64 MaximumLogBytes = 10LL * 1024LL * 1024LL;
constexpr int RetainedLogFiles = 5;

QString logDirectory()
{
#ifdef KDECONNECT_WINDOWS_CUSTOM
    return QStandardPaths::writableLocation(QStandardPaths::GenericDataLocation) + QStringLiteral("/wifispeedtransfer/logs");
#else
    return QStandardPaths::writableLocation(QStandardPaths::GenericDataLocation) + QStringLiteral("/kdeconnect/logs");
#endif
}

QString logPath()
{
    return QDir(logDirectory()).filePath(s_processName + QStringLiteral(".log"));
}

void rotateLogs(const QString &path)
{
    if (QFileInfo(path).size() < MaximumLogBytes) {
        return;
    }
    QFile::remove(path + QStringLiteral(".%1").arg(RetainedLogFiles));
    for (int index = RetainedLogFiles - 1; index >= 1; --index) {
        const QString source = path + QStringLiteral(".%1").arg(index);
        const QString destination = path + QStringLiteral(".%1").arg(index + 1);
        if (QFileInfo::exists(source)) {
            QFile::rename(source, destination);
        }
    }
    QFile::rename(path, path + QStringLiteral(".1"));
}

QString typeName(QtMsgType type)
{
    switch (type) {
    case QtDebugMsg:
        return QStringLiteral("DEBUG");
    case QtInfoMsg:
        return QStringLiteral("INFO");
    case QtWarningMsg:
        return QStringLiteral("WARN");
    case QtCriticalMsg:
        return QStringLiteral("ERROR");
    case QtFatalMsg:
        return QStringLiteral("FATAL");
    }
    return QStringLiteral("UNKNOWN");
}

void fileMessageHandler(QtMsgType type, const QMessageLogContext &context, const QString &message)
{
    {
        QMutexLocker locker(&s_logMutex);
        QDir().mkpath(logDirectory());
        const QString path = logPath();
        rotateLogs(path);
        QFile file(path);
        if (file.open(QIODevice::WriteOnly | QIODevice::Append | QIODevice::Text)) {
            QTextStream stream(&file);
            stream << QDateTime::currentDateTime().toString(Qt::ISODateWithMs) << ' ' << typeName(type) << " pid="
                   << QCoreApplication::applicationPid() << " thread=" << reinterpret_cast<quintptr>(QThread::currentThread()) << " category="
                   << (context.category ? context.category : "default") << ' ' << message << '\n';
            stream.flush();
        }
    }
    if (s_previousHandler) {
        s_previousHandler(type, context, message);
    }
    if (type == QtFatalMsg) {
        abort();
    }
}
}

void installKdeConnectFileLogger(const QString &processName)
{
    QMutexLocker locker(&s_logMutex);
    if (!s_processName.isEmpty()) {
        return;
    }
    s_processName = processName;
    s_previousHandler = qInstallMessageHandler(fileMessageHandler);
}
