/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#pragma once

#include <QWidget>

class QLabel;
class QParallelAnimationGroup;
class QProgressBar;
class QPropertyAnimation;
class QTimer;

class TransferOverlay : public QWidget
{
    Q_OBJECT
public:
    explicit TransferOverlay(QWidget *parent = nullptr);

public Q_SLOTS:
    void updateTransfer(const QString &taskId,
                        const QString &state,
                        const QString &direction,
                        qulonglong confirmedBytes,
                        qulonglong totalBytes,
                        const QString &message);

protected:
    bool nativeEvent(const QByteArray &eventType, void *message, qintptr *result) override;

private:
    void showWithoutActivation();
    void animateHide();
    void finishHide();
    static QString bytesText(qulonglong value);

    QLabel *m_stateIcon;
    QLabel *m_title;
    QLabel *m_detail;
    QLabel *m_status;
    QProgressBar *m_progress;
    QTimer *m_hideTimer;
    QParallelAnimationGroup *m_animation;
    QPropertyAnimation *m_positionAnimation;
};
