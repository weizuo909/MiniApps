/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#pragma once

#include <QObject>
#include <QTimer>

class DiagnosticCollector : public QObject
{
    Q_OBJECT

public:
    explicit DiagnosticCollector(QObject *parent = nullptr);

    bool isEnabled() const;

public Q_SLOTS:
    void setEnabled(bool enabled);
    QString exportBundle();

Q_SIGNALS:
    void bundleReady(const QString &path);
    void bundleFailed(const QString &reason);

private:
    void collectSample();

    QTimer m_timer;
    bool m_enabled = false;
};
