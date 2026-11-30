/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#pragma once

#include <QObject>
#include <QPointer>
#include <QRect>
#include <QVector>

class CaptureScreenOverlay;

class CaptureController : public QObject
{
    Q_OBJECT
public:
    explicit CaptureController(QObject *parent = nullptr);

    bool isSelecting() const;
    QString captureFullScreen();
    void beginRegionCapture();
    void cancelRegionCapture();

    void beginSelection(const QPoint &globalPoint);
    void updateSelection(const QPoint &globalPoint);
    void finishSelection(const QPoint &globalPoint);
    QRect selection() const;

Q_SIGNALS:
    void regionCaptured(const QString &path);
    void captureFailed(const QString &message);
    void captureCancelled();

private:
    QString saveImage(const QImage &image, const QString &kind) const;
    void destroyOverlays();

    QVector<QPointer<CaptureScreenOverlay>> m_overlays;
    QPoint m_anchor;
    QPoint m_current;
    bool m_dragging = false;
#ifdef Q_OS_WIN
    void *m_previousForeground = nullptr;
#endif
};
