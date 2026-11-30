/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#include "transferoverlay.h"

#include <algorithm>

#include <QCursor>
#include <QEasingCurve>
#include <QFont>
#include <QGuiApplication>
#include <QLabel>
#include <QParallelAnimationGroup>
#include <QProgressBar>
#include <QPropertyAnimation>
#include <QScreen>
#include <QTimer>
#include <QHBoxLayout>
#include <QVBoxLayout>

#ifdef Q_OS_WIN
#include <Windows.h>
#endif

TransferOverlay::TransferOverlay(QWidget *parent)
    : QWidget(parent, Qt::Tool | Qt::FramelessWindowHint | Qt::WindowStaysOnTopHint | Qt::WindowDoesNotAcceptFocus)
    , m_stateIcon(new QLabel(this))
    , m_title(new QLabel(this))
    , m_detail(new QLabel(this))
    , m_status(new QLabel(this))
    , m_progress(new QProgressBar(this))
    , m_hideTimer(new QTimer(this))
    , m_animation(new QParallelAnimationGroup(this))
    , m_positionAnimation(new QPropertyAnimation(this, "pos", m_animation))
{
    setObjectName(QStringLiteral("transferOverlay"));
    setAttribute(Qt::WA_ShowWithoutActivating);
    setAttribute(Qt::WA_TranslucentBackground);
    setAttribute(Qt::WA_TransparentForMouseEvents);
    setFocusPolicy(Qt::NoFocus);
    setMinimumWidth(380);
    setMaximumWidth(520);

    auto layout = new QVBoxLayout(this);
    layout->setContentsMargins(20, 17, 20, 17);
    layout->setSpacing(6);

    auto headerLayout = new QHBoxLayout;
    headerLayout->setSpacing(10);
    m_stateIcon->setObjectName(QStringLiteral("stateIcon"));
    m_stateIcon->setFixedSize(30, 30);
    m_stateIcon->setAlignment(Qt::AlignCenter);

    QFont titleFont = font();
    titleFont.setPointSizeF(std::max(12.0, titleFont.pointSizeF() + 2.0));
    titleFont.setBold(true);
    m_title->setFont(titleFont);
    m_title->setAlignment(Qt::AlignVCenter | Qt::AlignLeft);
    m_title->setWordWrap(true);
    m_detail->setObjectName(QStringLiteral("transferDetail"));
    m_detail->setAlignment(Qt::AlignLeft);
    m_detail->setWordWrap(true);
    m_status->setObjectName(QStringLiteral("transferStatus"));
    m_status->setAlignment(Qt::AlignLeft);
    m_status->setWordWrap(true);
    m_progress->setTextVisible(true);
    m_progress->setMinimumHeight(14);
    m_progress->setMaximumHeight(14);

    headerLayout->addWidget(m_stateIcon);
    headerLayout->addWidget(m_title, 1);
    layout->addLayout(headerLayout);
    layout->addWidget(m_detail);
    layout->addWidget(m_status);
    layout->addSpacing(3);
    layout->addWidget(m_progress);

    setStyleSheet(QStringLiteral(
        "TransferOverlay { background-color: rgba(15, 23, 42, 248); border: 1px solid rgba(148, 163, 184, 120); border-radius: 15px; }"
        "QLabel { color: #F8FAFC; background: transparent; font-family: 'Microsoft YaHei UI'; }"
        "#stateIcon { color: #FFFFFF; background: #2563EB; border-radius: 15px; font-size: 17px; font-weight: 700; }"
        "#transferDetail { color: #CBD5E1; }"
        "#transferStatus { color: #94A3B8; }"
        "QProgressBar { color: transparent; background: #334155; border: 0; border-radius: 7px; text-align: center; }"
        "QProgressBar::chunk { background: #3B82F6; border-radius: 7px; }"));

    m_hideTimer->setSingleShot(true);
    connect(m_hideTimer, &QTimer::timeout, this, &TransferOverlay::animateHide);
    m_animation->addAnimation(m_positionAnimation);
    connect(m_animation, &QParallelAnimationGroup::finished, this, [this]() {
        if (property("hideAfterAnimation").toBool()) {
            finishHide();
        }
    });
}

QString TransferOverlay::bytesText(qulonglong value)
{
    static const QStringList units = {QStringLiteral("B"), QStringLiteral("KB"), QStringLiteral("MB"), QStringLiteral("GB")};
    double scaled = double(value);
    int unit = 0;
    while (scaled >= 1024.0 && unit + 1 < units.size()) {
        scaled /= 1024.0;
        ++unit;
    }
    return unit == 0 ? QStringLiteral("%1 %2").arg(value).arg(units.at(unit)) : QStringLiteral("%1 %2").arg(scaled, 0, 'f', 1).arg(units.at(unit));
}

void TransferOverlay::updateTransfer(const QString &taskId,
                                     const QString &state,
                                     const QString &direction,
                                     qulonglong confirmedBytes,
                                     qulonglong totalBytes,
                                     const QString &message)
{
    Q_UNUSED(taskId)
    if (state == QStringLiteral("成功")) {
        m_stateIcon->setText(QStringLiteral("✓"));
        m_stateIcon->setStyleSheet(QStringLiteral("background: #059669;"));
    } else if (state == QStringLiteral("失败") || state == QStringLiteral("取消")) {
        m_stateIcon->setText(QStringLiteral("!"));
        m_stateIcon->setStyleSheet(QStringLiteral("background: #DC2626;"));
    } else if (state == QStringLiteral("等待") || state == QStringLiteral("离线")) {
        m_stateIcon->setText(QStringLiteral("…"));
        m_stateIcon->setStyleSheet(QStringLiteral("background: #D97706;"));
    } else if (direction == QLatin1String("receive")) {
        m_stateIcon->setText(QStringLiteral("↓"));
        m_stateIcon->setStyleSheet(QStringLiteral("background: #2563EB;"));
    } else if (direction == QLatin1String("send")) {
        m_stateIcon->setText(QStringLiteral("↑"));
        m_stateIcon->setStyleSheet(QStringLiteral("background: #2563EB;"));
    } else {
        m_stateIcon->setText(QStringLiteral("•"));
        m_stateIcon->setStyleSheet(QStringLiteral("background: #475569;"));
    }
    if (taskId.isEmpty() && state == QStringLiteral("成功")) {
        m_title->setText(message == QStringLiteral("已恢复连接") ? QStringLiteral("已恢复连接") : QStringLiteral("操作成功"));
    } else if (taskId.isEmpty() && state == QStringLiteral("等待")) {
        m_title->setText(QStringLiteral("设备离线"));
    } else if (taskId.isEmpty() && state == QStringLiteral("失败")) {
        m_title->setText(QStringLiteral("操作失败"));
    } else if (taskId.isEmpty() && state == QStringLiteral("离线")) {
        m_title->setText(QStringLiteral("设备已离线"));
    } else if (state == QStringLiteral("成功")) {
        m_title->setText(direction == QLatin1String("receive") ? QStringLiteral("接收完成") : QStringLiteral("发送完成"));
    } else if (state == QStringLiteral("失败")) {
        m_title->setText(direction == QLatin1String("receive") ? QStringLiteral("接收失败") : QStringLiteral("发送失败"));
    } else if (state == QStringLiteral("取消")) {
        m_title->setText(direction == QLatin1String("receive") ? QStringLiteral("接收已取消") : QStringLiteral("发送已取消"));
    } else if (state == QStringLiteral("校验")) {
        m_title->setText(direction == QLatin1String("receive") ? QStringLiteral("正在校验接收内容") : QStringLiteral("正在校验接收结果"));
    } else if (state == QStringLiteral("等待")) {
        m_title->setText(direction == QLatin1String("receive") ? QStringLiteral("正在准备接收") : QStringLiteral("正在准备传输"));
    } else {
        m_title->setText(direction == QLatin1String("receive") ? QStringLiteral("正在接收") : QStringLiteral("正在传输"));
    }

    m_detail->setText(totalBytes > 0 ? QStringLiteral("%1 / %2").arg(bytesText(confirmedBytes), bytesText(totalBytes)) : QString());
    m_status->setText(message);
    if (totalBytes == 0 && state != QStringLiteral("成功")) {
        m_progress->setRange(0, 0);
        m_progress->setFormat(QStringLiteral("处理中"));
    } else {
        m_progress->setRange(0, 1000);
        const int value = totalBytes == 0 ? 1000 : int(std::min<qulonglong>(1000, confirmedBytes * 1000 / totalBytes));
        m_progress->setValue(value);
        m_progress->setFormat(QStringLiteral("%1%").arg(value / 10.0, 0, 'f', 1));
    }

    adjustSize();
    resize(std::clamp(width(), 400, 520), std::max(height(), 132));
    showWithoutActivation();
    if (state == QStringLiteral("成功") || state == QStringLiteral("失败") || state == QStringLiteral("取消")) {
        m_hideTimer->start(2600);
    } else if (state == QStringLiteral("等待") || state == QStringLiteral("校验") || state == QStringLiteral("离线")) {
        // A stalled peer must never leave an always-on-top card occupying the
        // screen indefinitely. Later progress/success/failure events show it
        // again without taking focus.
        m_hideTimer->start(taskId.isEmpty() ? 4500 : 8000);
    } else {
        m_hideTimer->stop();
    }
}

void TransferOverlay::showWithoutActivation()
{
    QScreen *screen = QGuiApplication::screenAt(QCursor::pos());
    if (!screen) {
        screen = QGuiApplication::primaryScreen();
    }
    const QRect workArea = screen->availableGeometry();
    const int availableWidth = std::max(320, workArea.width() - 32);
    if (width() > availableWidth) {
        setMinimumWidth(std::min(360, availableWidth));
        resize(availableWidth, heightForWidth(availableWidth) > 0 ? heightForWidth(availableWidth) : height());
        adjustSize();
        resize(availableWidth, std::max(height(), 132));
    }
    const int margin = 20;
    const QPoint targetPosition(workArea.right() - width() - margin + 1, workArea.bottom() - height() - margin + 1);
    const bool animateEntrance = !isVisible();
    m_animation->stop();
    setProperty("hideAfterAnimation", false);
    if (animateEntrance) {
        move(targetPosition + QPoint(26, 0));
    } else {
        move(targetPosition);
    }
    setWindowOpacity(1.0);
#ifdef Q_OS_WIN
    // Keep Qt's visibility state in sync with the native window. Calling only
    // ShowWindow() makes QWidget::isVisible() unreliable, which can leave an
    // invisible top-most window behind after the exit animation.
    show();
    const HWND handle = reinterpret_cast<HWND>(winId());
    const LONG_PTR style = GetWindowLongPtrW(handle, GWL_EXSTYLE);
    SetWindowLongPtrW(handle, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT);
    ShowWindow(handle, SW_SHOWNOACTIVATE);
    // Qt has already mapped the logical, per-monitor-DPI geometry to native
    // pixels. Passing QWidget coordinates to Win32 here would apply the scale
    // twice and move the card away from the true work-area centre.
    SetWindowPos(handle, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_NOMOVE | SWP_NOSIZE);
#else
    show();
#endif
    if (animateEntrance) {
        m_positionAnimation->setDuration(190);
        m_positionAnimation->setStartValue(targetPosition + QPoint(26, 0));
        m_positionAnimation->setEndValue(targetPosition);
        m_positionAnimation->setEasingCurve(QEasingCurve::OutCubic);
        m_animation->start();
    }
}

void TransferOverlay::animateHide()
{
    if (!isVisible()) {
        return;
    }
    m_animation->stop();
    setProperty("hideAfterAnimation", true);
    m_positionAnimation->setDuration(150);
    m_positionAnimation->setStartValue(pos());
    m_positionAnimation->setEndValue(pos() + QPoint(18, 0));
    m_positionAnimation->setEasingCurve(QEasingCurve::InCubic);
    m_animation->start();

    // Native window managers may occasionally miss the animation group's
    // finished signal. This guarded fallback makes the toast disappear while
    // allowing a newer notification to cancel the pending hide.
    QTimer::singleShot(180, this, [this]() {
        if (property("hideAfterAnimation").toBool()) {
            finishHide();
        }
    });
}

void TransferOverlay::finishHide()
{
    setProperty("hideAfterAnimation", false);
    m_animation->stop();
#ifdef Q_OS_WIN
    if (const HWND handle = reinterpret_cast<HWND>(winId())) {
        ShowWindow(handle, SW_HIDE);
    }
#endif
    hide();
}

bool TransferOverlay::nativeEvent(const QByteArray &eventType, void *message, qintptr *result)
{
    Q_UNUSED(eventType)
    Q_UNUSED(result)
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
#endif
    return false;
}
