/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#include "capturecontroller.h"

#include <algorithm>

#include <QCursor>
#include <QDateTime>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QGuiApplication>
#include <QMouseEvent>
#include <QPainter>
#include <QSaveFile>
#include <QScreen>
#include <QStandardPaths>
#include <QWidget>

#ifdef Q_OS_WIN
#include <Windows.h>
#endif

class CaptureScreenOverlay : public QWidget
{
public:
    CaptureScreenOverlay(CaptureController *controller, QScreen *screen)
        : QWidget(nullptr, Qt::Tool | Qt::FramelessWindowHint | Qt::WindowStaysOnTopHint | Qt::WindowDoesNotAcceptFocus)
        , m_controller(controller)
        , m_screen(screen)
        , m_capture(screen->grabWindow(0))
    {
        setAttribute(Qt::WA_ShowWithoutActivating);
        setAttribute(Qt::WA_OpaquePaintEvent);
        setFocusPolicy(Qt::NoFocus);
        setMouseTracking(true);
        setCursor(Qt::CrossCursor);
        setGeometry(screen->geometry());
    }

    QScreen *captureScreen() const
    {
        return m_screen;
    }

    const QPixmap &capture() const
    {
        return m_capture;
    }

    void showNoActivate()
    {
#ifdef Q_OS_WIN
        const HWND handle = reinterpret_cast<HWND>(winId());
        const LONG_PTR style = GetWindowLongPtrW(handle, GWL_EXSTYLE);
        SetWindowLongPtrW(handle, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW);
        ShowWindow(handle, SW_SHOWNOACTIVATE);
        SetWindowPos(handle,
                     HWND_TOPMOST,
                     0,
                     0,
                     0,
                     0,
                     SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_NOMOVE | SWP_NOSIZE);
#else
        show();
#endif
    }

protected:
    void paintEvent(QPaintEvent *event) override
    {
        Q_UNUSED(event)
        QPainter painter(this);
        painter.setRenderHint(QPainter::Antialiasing, false);
        painter.drawPixmap(rect(), m_capture);
        painter.fillRect(rect(), QColor(0, 0, 0, 105));

        const QRect globalSelection = m_controller->selection();
        const QRect localSelection = globalSelection.translated(-geometry().topLeft()).intersected(rect());
        if (!localSelection.isEmpty()) {
            const qreal dpr = m_capture.devicePixelRatio();
            const QRectF source(localSelection.x() * dpr, localSelection.y() * dpr, localSelection.width() * dpr, localSelection.height() * dpr);
            painter.drawPixmap(localSelection, m_capture, source);
            QPen border(QColor(QStringLiteral("#22C7A9")), 2.0);
            border.setCosmetic(true);
            painter.setPen(border);
            painter.setBrush(Qt::NoBrush);
            painter.drawRect(localSelection.adjusted(1, 1, -1, -1));
        }
    }

    void mousePressEvent(QMouseEvent *event) override
    {
        if (event->button() == Qt::RightButton) {
            m_controller->cancelRegionCapture();
            return;
        }
        if (event->button() == Qt::LeftButton) {
#ifdef Q_OS_WIN
            SetCapture(reinterpret_cast<HWND>(winId()));
#endif
            m_controller->beginSelection(event->globalPosition().toPoint());
        }
    }

    void mouseMoveEvent(QMouseEvent *event) override
    {
        if (event->buttons().testFlag(Qt::LeftButton)) {
            m_controller->updateSelection(event->globalPosition().toPoint());
        }
    }

    void mouseReleaseEvent(QMouseEvent *event) override
    {
        if (event->button() == Qt::LeftButton) {
#ifdef Q_OS_WIN
            ReleaseCapture();
#endif
            m_controller->finishSelection(event->globalPosition().toPoint());
        }
    }

    bool nativeEvent(const QByteArray &eventType, void *message, qintptr *result) override
    {
        Q_UNUSED(eventType)
#ifdef Q_OS_WIN
        const MSG *nativeMessage = static_cast<MSG *>(message);
        if (nativeMessage && nativeMessage->message == WM_MOUSEACTIVATE) {
            if (result) {
                *result = MA_NOACTIVATE;
            }
            return true;
        }
#else
        Q_UNUSED(message)
        Q_UNUSED(result)
#endif
        return false;
    }

private:
    CaptureController *m_controller;
    QPointer<QScreen> m_screen;
    QPixmap m_capture;
};

CaptureController::CaptureController(QObject *parent)
    : QObject(parent)
{
    const QDir cache(QStandardPaths::writableLocation(QStandardPaths::GenericCacheLocation) + QStringLiteral("/wifispeedtransfer/screenshots"));
    const QDateTime cutoff = QDateTime::currentDateTime().addDays(-1);
    for (const QFileInfo &file : cache.entryInfoList({QStringLiteral("*.png")}, QDir::Files)) {
        if (file.lastModified() < cutoff) {
            QFile::remove(file.absoluteFilePath());
        }
    }
}

bool CaptureController::isSelecting() const
{
    return !m_overlays.isEmpty();
}

QString CaptureController::saveImage(const QImage &image, const QString &kind) const
{
    if (image.isNull()) {
        return {};
    }
    const QString directory = QStandardPaths::writableLocation(QStandardPaths::GenericCacheLocation) + QStringLiteral("/wifispeedtransfer/screenshots");
    if (!QDir().mkpath(directory)) {
        return {};
    }
    const QString path = QDir(directory).filePath(QStringLiteral("%1-%2.png").arg(kind, QDateTime::currentDateTime().toString(QStringLiteral("yyyyMMdd-HHmmss-zzz"))));
    QSaveFile file(path);
    if (!file.open(QIODevice::WriteOnly) || !image.save(&file, "PNG") || !file.commit()) {
        return {};
    }
    return path;
}

QString CaptureController::captureFullScreen()
{
    QScreen *screen = QGuiApplication::screenAt(QCursor::pos());
    if (!screen) {
        screen = QGuiApplication::primaryScreen();
    }
    if (!screen) {
        Q_EMIT captureFailed(QStringLiteral("没有可用的显示器"));
        return {};
    }
    const QString path = saveImage(screen->grabWindow(0).toImage(), QStringLiteral("整屏截图"));
    if (path.isEmpty()) {
        Q_EMIT captureFailed(QStringLiteral("整屏截图保存失败"));
    }
    return path;
}

void CaptureController::beginRegionCapture()
{
    if (isSelecting()) {
        cancelRegionCapture();
        return;
    }
#ifdef Q_OS_WIN
    m_previousForeground = GetForegroundWindow();
#endif
    m_dragging = false;
    m_anchor = {};
    m_current = {};
    for (QScreen *screen : QGuiApplication::screens()) {
        auto overlay = new CaptureScreenOverlay(this, screen);
        m_overlays.append(overlay);
    }
    for (CaptureScreenOverlay *overlay : std::as_const(m_overlays)) {
        if (overlay) {
            overlay->showNoActivate();
        }
    }
}

void CaptureController::cancelRegionCapture()
{
    if (!isSelecting()) {
        return;
    }
    destroyOverlays();
    Q_EMIT captureCancelled();
}

void CaptureController::beginSelection(const QPoint &globalPoint)
{
    m_anchor = globalPoint;
    m_current = globalPoint;
    m_dragging = true;
    for (CaptureScreenOverlay *overlay : std::as_const(m_overlays)) {
        if (overlay) {
            overlay->update();
        }
    }
}

void CaptureController::updateSelection(const QPoint &globalPoint)
{
    if (!m_dragging) {
        return;
    }
    m_current = globalPoint;
    for (CaptureScreenOverlay *overlay : std::as_const(m_overlays)) {
        if (overlay) {
            overlay->update();
        }
    }
}

QRect CaptureController::selection() const
{
    if (!m_dragging) {
        return {};
    }
    return QRect(m_anchor, m_current).normalized();
}

void CaptureController::finishSelection(const QPoint &globalPoint)
{
    if (!m_dragging) {
        return;
    }
    m_current = globalPoint;
    const QRect selected = selection();
    if (selected.width() < 2 || selected.height() < 2) {
        cancelRegionCapture();
        return;
    }

    qreal outputDpr = 1.0;
    for (CaptureScreenOverlay *overlay : std::as_const(m_overlays)) {
        if (overlay && overlay->captureScreen()->geometry().intersects(selected)) {
            outputDpr = std::max(outputDpr, overlay->capture().devicePixelRatio());
        }
    }
    QImage result(QSize(qRound(selected.width() * outputDpr), qRound(selected.height() * outputDpr)), QImage::Format_ARGB32_Premultiplied);
    result.fill(Qt::transparent);
    QPainter painter(&result);
    painter.setRenderHint(QPainter::SmoothPixmapTransform, true);
    for (CaptureScreenOverlay *overlay : std::as_const(m_overlays)) {
        if (!overlay) {
            continue;
        }
        const QRect screenGeometry = overlay->captureScreen()->geometry();
        const QRect intersection = selected.intersected(screenGeometry);
        if (intersection.isEmpty()) {
            continue;
        }
        const qreal sourceDpr = overlay->capture().devicePixelRatio();
        const QRectF source((intersection.x() - screenGeometry.x()) * sourceDpr,
                            (intersection.y() - screenGeometry.y()) * sourceDpr,
                            intersection.width() * sourceDpr,
                            intersection.height() * sourceDpr);
        const QRectF target((intersection.x() - selected.x()) * outputDpr,
                            (intersection.y() - selected.y()) * outputDpr,
                            intersection.width() * outputDpr,
                            intersection.height() * outputDpr);
        painter.drawImage(target, overlay->capture().toImage(), source);
    }
    painter.end();

    destroyOverlays();
    const QString path = saveImage(result, QStringLiteral("区域截图"));
    if (path.isEmpty()) {
        Q_EMIT captureFailed(QStringLiteral("区域截图保存失败"));
    } else {
        Q_EMIT regionCaptured(path);
    }
}

void CaptureController::destroyOverlays()
{
#ifdef Q_OS_WIN
    ReleaseCapture();
#endif
    for (CaptureScreenOverlay *overlay : std::as_const(m_overlays)) {
        if (overlay) {
            overlay->hide();
            overlay->deleteLater();
        }
    }
    m_overlays.clear();
    m_dragging = false;
#ifdef Q_OS_WIN
    // We intentionally do not call SetForegroundWindow here. If our no-activate
    // contract is working, the original browser/application is still foreground.
    m_previousForeground = nullptr;
#endif
}
