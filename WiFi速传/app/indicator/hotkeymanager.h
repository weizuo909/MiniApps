/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#pragma once

#include <QAbstractNativeEventFilter>
#include <QKeySequence>
#include <QObject>
#include <QVector>

struct HotkeyBinding
{
    QString deviceId;
    QString deviceName;
    QString action;
    QKeySequence sequence;
    bool enabled = true;
};

class HotkeyManager : public QObject, public QAbstractNativeEventFilter
{
    Q_OBJECT
public:
    explicit HotkeyManager(QObject *parent = nullptr);
    ~HotkeyManager() override;

    QVector<HotkeyBinding> bindings() const;
    QString setBindings(const QVector<HotkeyBinding> &bindings);
    void reload();
    bool nativeEventFilter(const QByteArray &eventType, void *message, qintptr *result) override;

Q_SIGNALS:
    void activated(const HotkeyBinding &binding);
    void registrationFailed(const QString &message);

private:
    static bool toNative(const QKeySequence &sequence, unsigned int *modifiers, unsigned int *virtualKey);
    void unregisterAll();

    QVector<HotkeyBinding> m_bindings;
};

Q_DECLARE_METATYPE(HotkeyBinding)
