/*
 * SPDX-FileCopyrightText: 2019 Weixuan XIAO <veyx.shaw@gmail.com>
 *
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#include <QApplication>
#include <QDebug>
#include <QDir>
#include <QIcon>
#include <QSettings>
#include <QTimer>

#include <iostream>
#include <iterator>

#include <Windows.h>
#include <tlhelp32.h>
#include "indicator_debug.h"
#include "indicatorhelper.h"

IndicatorHelper::IndicatorHelper()
    : m_indicatorUrl(QUrl::fromLocalFile(QApplication::applicationDirPath()))
{
}

IndicatorHelper::~IndicatorHelper()
{
#ifdef KDECONNECT_WINDOWS_CUSTOM
    // The tray's Exit action asks the daemon to quit over D-Bus first. Only
    // the two processes shipped by this edition need the bounded fallback.
    this->terminateProcess(processes::kdeconnect_daemon, m_indicatorUrl);
    this->terminateProcess(processes::dbus_daemon, m_indicatorUrl);
#else
    this->terminateProcess(processes::dbus_daemon, m_indicatorUrl);
    this->terminateProcess(processes::kdeconnect_app, m_indicatorUrl);
    this->terminateProcess(processes::kdeconnect_handler, m_indicatorUrl);
    this->terminateProcess(processes::kdeconnect_sms, m_indicatorUrl);
    this->terminateProcess(processes::kdeconnect_daemon, m_indicatorUrl);
#endif
}

void IndicatorHelper::iconPathHook()
{
}

int IndicatorHelper::startDaemon()
{
    kdeconnectd.start(processes::kdeconnect_daemon, QStringList());
    return 0;
}

void onThemeChanged(QSystemTrayIcon &systray)
{
    // Since this is a system tray icon,  we care about the system theme and not the app theme
    QSettings registry(QStringLiteral("HKEY_CURRENT_USER\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize"), QSettings::Registry64Format);
    bool isLightTheme = registry.value(QStringLiteral("SystemUsesLightTheme")).toBool();
    const QString resourcePath = isLightTheme ? QStringLiteral(":/icons/wifispeedtransfer/wifispeedtransferindicator.svg")
                                              : QStringLiteral(":/icons/wifispeedtransfer/wifispeedtransferindicatordark.svg");
    systray.setIcon(QIcon(resourcePath));
}

void IndicatorHelper::systrayIconHook(QSystemTrayIcon &systray)
{
    // UISettings::ColorValuesChanged is delivered from a WinRT worker thread.
    // Mutating QSystemTrayIcon there corrupts Qt's GUI heap intermittently on a
    // cold start. Poll the tiny registry value on the GUI thread instead.
    onThemeChanged(systray);
    auto themeTimer = new QTimer(&systray);
    themeTimer->setInterval(5000);
    themeTimer->setTimerType(Qt::VeryCoarseTimer);
    QObject::connect(themeTimer, &QTimer::timeout, &systray, [&systray]() { onThemeChanged(systray); });
    themeTimer->start();
}

bool IndicatorHelper::terminateProcess(const QString &processName, const QUrl &indicatorUrl) const
{
    HANDLE hProcessSnap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (hProcessSnap == INVALID_HANDLE_VALUE) {
        qCWarning(KDECONNECT_INDICATOR) << "Failed to get snapshot of processes.";
        return FALSE;
    }

    PROCESSENTRY32 pe32;
    pe32.dwSize = sizeof(PROCESSENTRY32);

    if (!Process32First(hProcessSnap, &pe32)) {
        qCWarning(KDECONNECT_INDICATOR) << "Failed to get handle for the first process.";
        CloseHandle(hProcessSnap);
        return FALSE;
    }

    do {
        if (QString::fromWCharArray((wchar_t *)pe32.szExeFile) == processName) {
            HANDLE hProcess = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE | PROCESS_TERMINATE, FALSE, pe32.th32ProcessID);

            if (hProcess == NULL) {
                qCWarning(KDECONNECT_INDICATOR) << "Failed to get handle for the process:" << processName;
                continue;
            } else {
                wchar_t processPathString[32768]{};
                DWORD processPathSize = DWORD(std::size(processPathString));
                const BOOL gotProcessPath = QueryFullProcessImageNameW(hProcess, 0, processPathString, &processPathSize);

                if (gotProcessPath) {
                    QString applicationDirectory = QDir::cleanPath(indicatorUrl.toLocalFile());
                    if (!applicationDirectory.endsWith(QDir::separator())) {
                        applicationDirectory += QDir::separator();
                    }
                    const QString processPath = QDir::cleanPath(QString::fromWCharArray(processPathString, int(processPathSize)));
                    if (processPath.startsWith(applicationDirectory, Qt::CaseInsensitive)) {
                        // Give the preceding D-Bus quit request time to close
                        // journals and sockets. Force termination is a bounded
                        // fallback, never an open-ended wait.
                        if (WaitForSingleObject(hProcess, 1500) == WAIT_TIMEOUT && !TerminateProcess(hProcess, 0)) {
                            qCWarning(KDECONNECT_INDICATOR) << "Failed to terminate process:" << processName;
                        }
                    }
                }
                CloseHandle(hProcess);
            }
        }
    } while (Process32Next(hProcessSnap, &pe32));

    CloseHandle(hProcessSnap);
    return TRUE;
}
