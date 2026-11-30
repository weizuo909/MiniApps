/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#include "hotkeymanager.h"

#include <QCoreApplication>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QSettings>

#ifdef Q_OS_WIN
#include <Windows.h>
#endif

namespace
{
constexpr int HotkeyIdBase = 0x4B44;
}

HotkeyManager::HotkeyManager(QObject *parent)
    : QObject(parent)
{
    qRegisterMetaType<HotkeyBinding>();
    QCoreApplication::instance()->installNativeEventFilter(this);
    reload();
}

HotkeyManager::~HotkeyManager()
{
    unregisterAll();
    if (QCoreApplication::instance()) {
        QCoreApplication::instance()->removeNativeEventFilter(this);
    }
}

QVector<HotkeyBinding> HotkeyManager::bindings() const
{
    return m_bindings;
}

void HotkeyManager::reload()
{
    QSettings settings(QStringLiteral("WiFiSpeedTransfer"), QStringLiteral("Hotkeys"));
    const QJsonDocument document = QJsonDocument::fromJson(settings.value(QStringLiteral("bindings")).toByteArray());
    QVector<HotkeyBinding> bindings;
    for (const QJsonValue &value : document.array()) {
        const QJsonObject object = value.toObject();
        HotkeyBinding binding;
        binding.deviceId = object.value(QStringLiteral("deviceId")).toString();
        binding.deviceName = object.value(QStringLiteral("deviceName")).toString();
        binding.action = object.value(QStringLiteral("action")).toString();
        binding.sequence = QKeySequence::fromString(object.value(QStringLiteral("sequence")).toString(), QKeySequence::PortableText);
        binding.enabled = object.value(QStringLiteral("enabled")).toBool(true);
        if (!binding.deviceId.isEmpty() && !binding.action.isEmpty() && !binding.sequence.isEmpty()) {
            bindings.append(binding);
        }
    }
    const QString error = setBindings(bindings);
    if (!error.isEmpty()) {
        Q_EMIT registrationFailed(error);
    }
}

QString HotkeyManager::setBindings(const QVector<HotkeyBinding> &bindings)
{
    unregisterAll();
    m_bindings = bindings;
    QStringList failures;
#ifdef Q_OS_WIN
    for (qsizetype index = 0; index < m_bindings.size(); ++index) {
        const HotkeyBinding &binding = m_bindings.at(index);
        if (!binding.enabled) {
            continue;
        }
        unsigned int modifiers = 0;
        unsigned int virtualKey = 0;
        if (!toNative(binding.sequence, &modifiers, &virtualKey)) {
            failures.append(QStringLiteral("无法识别快捷键：%1").arg(binding.sequence.toString(QKeySequence::NativeText)));
            continue;
        }
        const int id = HotkeyIdBase + int(index);
        if (!RegisterHotKey(nullptr, id, modifiers | MOD_NOREPEAT, virtualKey)) {
            failures.append(QStringLiteral("快捷键已被其他程序占用：%1").arg(binding.sequence.toString(QKeySequence::NativeText)));
            continue;
        }
    }
#endif

    QJsonArray array;
    for (const HotkeyBinding &binding : m_bindings) {
        QJsonObject object;
        object.insert(QStringLiteral("deviceId"), binding.deviceId);
        object.insert(QStringLiteral("deviceName"), binding.deviceName);
        object.insert(QStringLiteral("action"), binding.action);
        object.insert(QStringLiteral("sequence"), binding.sequence.toString(QKeySequence::PortableText));
        object.insert(QStringLiteral("enabled"), binding.enabled);
        array.append(object);
    }
    QSettings settings(QStringLiteral("WiFiSpeedTransfer"), QStringLiteral("Hotkeys"));
    settings.setValue(QStringLiteral("bindings"), QJsonDocument(array).toJson(QJsonDocument::Compact));
    settings.sync();
    return failures.join(QLatin1Char('\n'));
}

void HotkeyManager::unregisterAll()
{
#ifdef Q_OS_WIN
    for (qsizetype index = 0; index < m_bindings.size(); ++index) {
        if (m_bindings.at(index).enabled) {
            UnregisterHotKey(nullptr, HotkeyIdBase + int(index));
        }
    }
#endif
}

bool HotkeyManager::nativeEventFilter(const QByteArray &eventType, void *message, qintptr *result)
{
    Q_UNUSED(eventType)
    Q_UNUSED(result)
#ifdef Q_OS_WIN
    const MSG *nativeMessage = static_cast<MSG *>(message);
    if (nativeMessage && nativeMessage->message == WM_HOTKEY) {
        const int index = int(nativeMessage->wParam) - HotkeyIdBase;
        if (index >= 0 && index < m_bindings.size()) {
            Q_EMIT activated(m_bindings.at(index));
            return true;
        }
    }
#else
    Q_UNUSED(message)
#endif
    return false;
}

bool HotkeyManager::toNative(const QKeySequence &sequence, unsigned int *modifiers, unsigned int *virtualKey)
{
#ifndef Q_OS_WIN
    Q_UNUSED(sequence)
    Q_UNUSED(modifiers)
    Q_UNUSED(virtualKey)
    return false;
#else
    if (sequence.count() != 1) {
        return false;
    }
    const QKeyCombination combination = sequence[0];
    const Qt::KeyboardModifiers qtModifiers = combination.keyboardModifiers();
    unsigned int nativeModifiers = 0;
    if (qtModifiers.testFlag(Qt::ControlModifier)) {
        nativeModifiers |= MOD_CONTROL;
    }
    if (qtModifiers.testFlag(Qt::AltModifier)) {
        nativeModifiers |= MOD_ALT;
    }
    if (qtModifiers.testFlag(Qt::ShiftModifier)) {
        nativeModifiers |= MOD_SHIFT;
    }
    if (qtModifiers.testFlag(Qt::MetaModifier)) {
        nativeModifiers |= MOD_WIN;
    }
    if (nativeModifiers == 0) {
        return false;
    }

    const int key = combination.key();
    unsigned int vk = 0;
    if (key >= Qt::Key_A && key <= Qt::Key_Z) {
        vk = unsigned(key);
    } else if (key >= Qt::Key_0 && key <= Qt::Key_9) {
        vk = unsigned(key);
    } else if (key >= Qt::Key_F1 && key <= Qt::Key_F24) {
        vk = VK_F1 + unsigned(key - Qt::Key_F1);
    } else {
        switch (key) {
        case Qt::Key_Space:
            vk = VK_SPACE;
            break;
        case Qt::Key_Insert:
            vk = VK_INSERT;
            break;
        case Qt::Key_Delete:
            vk = VK_DELETE;
            break;
        case Qt::Key_Home:
            vk = VK_HOME;
            break;
        case Qt::Key_End:
            vk = VK_END;
            break;
        case Qt::Key_PageUp:
            vk = VK_PRIOR;
            break;
        case Qt::Key_PageDown:
            vk = VK_NEXT;
            break;
        default:
            break;
        }
    }
    if (vk == 0) {
        return false;
    }
    *modifiers = nativeModifiers;
    *virtualKey = vk;
    return true;
#endif
}
