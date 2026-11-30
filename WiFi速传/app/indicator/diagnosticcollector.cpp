/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#include "diagnosticcollector.h"

#include <QCoreApplication>
#include <QDateTime>
#include <QDBusPendingReply>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QNetworkAddressEntry>
#include <QNetworkInterface>
#include <QRandomGenerator>
#include <QSaveFile>
#include <QSettings>
#include <QStandardPaths>
#include <QSysInfo>

#include "dbusinterfaces/dbusinterfaces.h"
#include "indicator_debug.h"

#ifdef Q_OS_WIN
#include <Windows.h>
#include <Psapi.h>
#endif

namespace
{
QJsonArray networkInterfaces()
{
    QJsonArray result;
    const auto interfaces = QNetworkInterface::allInterfaces();
    for (const QNetworkInterface &interface : interfaces) {
        QJsonObject item;
        item.insert(QStringLiteral("name"), interface.humanReadableName());
        item.insert(QStringLiteral("index"), int(interface.index()));
        item.insert(QStringLiteral("flags"), int(interface.flags()));
        QJsonArray addresses;
        for (const QNetworkAddressEntry &entry : interface.addressEntries()) {
            if (!entry.ip().isNull()) {
                addresses.append(entry.ip().toString());
            }
        }
        item.insert(QStringLiteral("addresses"), addresses);
        result.append(item);
    }
    return result;
}

QJsonObject processMetrics()
{
    QJsonObject metrics;
    metrics.insert(QStringLiteral("pid"), qint64(QCoreApplication::applicationPid()));
#ifdef Q_OS_WIN
    HANDLE process = GetCurrentProcess();
    PROCESS_MEMORY_COUNTERS_EX memory{};
    memory.cb = sizeof(memory);
    if (GetProcessMemoryInfo(process, reinterpret_cast<PROCESS_MEMORY_COUNTERS *>(&memory), sizeof(memory))) {
        metrics.insert(QStringLiteral("workingSetBytes"), qint64(memory.WorkingSetSize));
        metrics.insert(QStringLiteral("privateBytes"), qint64(memory.PrivateUsage));
    }
    DWORD handles = 0;
    if (GetProcessHandleCount(process, &handles)) {
        metrics.insert(QStringLiteral("handles"), int(handles));
    }
    metrics.insert(QStringLiteral("gdiObjects"), int(GetGuiResources(process, GR_GDIOBJECTS)));
    metrics.insert(QStringLiteral("userObjects"), int(GetGuiResources(process, GR_USEROBJECTS)));
#endif
    return metrics;
}

bool writeJson(const QString &path, const QJsonObject &object)
{
    QSaveFile file(path);
    return file.open(QIODevice::WriteOnly) && file.write(QJsonDocument(object).toJson(QJsonDocument::Indented)) >= 0 && file.commit();
}
}

DiagnosticCollector::DiagnosticCollector(QObject *parent)
    : QObject(parent)
{
    m_timer.setInterval(5000);
    m_timer.setTimerType(Qt::CoarseTimer);
    connect(&m_timer, &QTimer::timeout, this, &DiagnosticCollector::collectSample);
    QSettings settings(QStringLiteral("WiFiSpeedTransfer"), QStringLiteral("General"));
    setEnabled(settings.value(QStringLiteral("diagnosticsEnabled"), false).toBool());
}

bool DiagnosticCollector::isEnabled() const
{
    return m_enabled;
}

void DiagnosticCollector::setEnabled(bool enabled)
{
    if (m_enabled == enabled) {
        return;
    }
    m_enabled = enabled;
    if (enabled) {
        collectSample();
        m_timer.start();
        qCInfo(KDECONNECT_INDICATOR) << "diagnostics enabled intervalMs=5000";
    } else {
        m_timer.stop();
        qCInfo(KDECONNECT_INDICATOR) << "diagnostics disabled";
    }
}

void DiagnosticCollector::collectSample()
{
    const QJsonObject metrics = processMetrics();
    int usableInterfaces = 0;
    for (const QNetworkInterface &interface : QNetworkInterface::allInterfaces()) {
        const auto flags = interface.flags();
        if (flags.testFlag(QNetworkInterface::IsUp) && flags.testFlag(QNetworkInterface::IsRunning)
            && !flags.testFlag(QNetworkInterface::IsLoopBack)) {
            ++usableInterfaces;
        }
    }
    qCInfo(KDECONNECT_INDICATOR).noquote()
        << QStringLiteral("diagnostic_sample pid=%1 workingSet=%2 private=%3 handles=%4 gdi=%5 user=%6 networkInterfaces=%7")
               .arg(metrics.value(QStringLiteral("pid")).toInteger())
               .arg(metrics.value(QStringLiteral("workingSetBytes")).toInteger())
               .arg(metrics.value(QStringLiteral("privateBytes")).toInteger())
               .arg(metrics.value(QStringLiteral("handles")).toInt())
               .arg(metrics.value(QStringLiteral("gdiObjects")).toInt())
               .arg(metrics.value(QStringLiteral("userObjects")).toInt())
               .arg(usableInterfaces);
}

QString DiagnosticCollector::exportBundle()
{
    const QString documents = QStandardPaths::writableLocation(QStandardPaths::DocumentsLocation);
    const QString suffix = QStringLiteral("%1-%2")
                               .arg(QDateTime::currentDateTime().toString(QStringLiteral("yyyyMMdd-HHmmss")))
                               .arg(QRandomGenerator::global()->generate(), 8, 16, QLatin1Char('0'));
    const QString root = QDir(documents).filePath(QStringLiteral("WiFi速传-诊断-%1").arg(suffix));
    const QString logsTarget = QDir(root).filePath(QStringLiteral("logs"));
    if (!QDir().mkpath(logsTarget)) {
        Q_EMIT bundleFailed(QStringLiteral("无法创建诊断目录：%1").arg(root));
        return {};
    }

    const QString logsSource = QStandardPaths::writableLocation(QStandardPaths::GenericDataLocation) + QStringLiteral("/wifispeedtransfer/logs");
    const QDir logDir(logsSource);
    for (const QFileInfo &file : logDir.entryInfoList(QDir::Files | QDir::Readable, QDir::Name)) {
        QFile::copy(file.absoluteFilePath(), QDir(logsTarget).filePath(file.fileName()));
    }

    QJsonObject summary;
    summary.insert(QStringLiteral("created"), QDateTime::currentDateTime().toString(Qt::ISODateWithMs));
    summary.insert(QStringLiteral("application"), QCoreApplication::applicationName());
    summary.insert(QStringLiteral("version"), QCoreApplication::applicationVersion());
    summary.insert(QStringLiteral("os"), QSysInfo::prettyProductName());
    summary.insert(QStringLiteral("kernel"), QStringLiteral("%1 %2").arg(QSysInfo::kernelType(), QSysInfo::kernelVersion()));
    summary.insert(QStringLiteral("cpu"), QSysInfo::currentCpuArchitecture());
    summary.insert(QStringLiteral("diagnosticsEnabled"), m_enabled);
    summary.insert(QStringLiteral("process"), processMetrics());
    summary.insert(QStringLiteral("networkInterfaces"), networkInterfaces());

    QJsonArray devices;
    DaemonDbusInterface daemon;
    QDBusPendingReply<QStringList> reply = daemon.devices(false, false);
    reply.waitForFinished();
    if (!reply.isError()) {
        for (const QString &id : reply.value()) {
            DeviceDbusInterface device(id);
            QJsonObject item;
            item.insert(QStringLiteral("id"), id);
            item.insert(QStringLiteral("name"), device.name());
            item.insert(QStringLiteral("state"), device.isReachable() ? QStringLiteral("Connected") : QStringLiteral("Offline"));
            const bool paired = device.isPaired();
            item.insert(QStringLiteral("paired"), paired);
            item.insert(QStringLiteral("reliableTransferCompatible"),
                        device.supportedPlugins().contains(QStringLiteral("reliabletransfer")));
            devices.append(item);
        }
    }
    summary.insert(QStringLiteral("devices"), devices);

    QSettings settings(QStringLiteral("WiFiSpeedTransfer"), QStringLiteral("General"));
    QJsonObject publicSettings;
    publicSettings.insert(QStringLiteral("autoStart"), settings.value(QStringLiteral("autoStart"), true).toBool());
    publicSettings.insert(QStringLiteral("receiveDirectory"), settings.value(QStringLiteral("receiveDirectory")).toString());
    publicSettings.insert(QStringLiteral("diagnosticsEnabled"), settings.value(QStringLiteral("diagnosticsEnabled"), false).toBool());
    summary.insert(QStringLiteral("settings"), publicSettings);

    if (!writeJson(QDir(root).filePath(QStringLiteral("summary.json")), summary)) {
        Q_EMIT bundleFailed(QStringLiteral("无法写入诊断摘要"));
        return {};
    }

    Q_EMIT bundleReady(root);
    return root;
}
