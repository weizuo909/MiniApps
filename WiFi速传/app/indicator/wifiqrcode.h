/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#pragma once

#include <QImage>
#include <QString>

namespace WifiQrCode
{
QImage create(const QString &payload, int requestedPixels = 320, QString *error = nullptr);
QString escapeField(const QString &text);
}
