/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#include <QCryptographicHash>
#include <QFile>
#include <QJsonObject>
#include <QTemporaryDir>
#include <QTest>

#include <algorithm>
#include <limits>

#include "reliabletransferprotocol.h"
#include "reliabletransferstorage.h"

using namespace KdeConnectReliableTransfer;

class ReliableTransferProtocolTest : public QObject
{
    Q_OBJECT

private Q_SLOTS:
    void parsesFragmentedFrame();
    void roundTripsManyFrames();
    void supportsZeroByteCompletion();
    void rejectsOversizedFrame();
    void validatesOfferBounds();
    void sanitizesWindowsNames();
    void streamsLargeLogicalTransferWithBoundedMemory();
    void boundsAndAtomicallyWritesJournals();
    void checksDiskCapacityWithoutOverflow();
};

void ReliableTransferProtocolTest::parsesFragmentedFrame()
{
    const QByteArray payload(1024 * 1024, 'x');
    const QByteArray hash = QCryptographicHash::hash(payload, QCryptographicHash::Sha256);
    const QByteArray frame = makeFrame(payload, hash);
    QVERIFY(!frame.isEmpty());

    QByteArray buffer = frame.left(17);
    QByteArray parsed;
    QByteArray claimed;
    QVERIFY(takeFrame(buffer, payload.size(), &parsed, &claimed) == FrameResult::NeedMoreData);
    QCOMPARE(buffer.size(), 17);
    buffer.append(frame.mid(17));
    QVERIFY(takeFrame(buffer, payload.size(), &parsed, &claimed) == FrameResult::Data);
    QCOMPARE(parsed, payload);
    QCOMPARE(claimed, hash);
    QVERIFY(buffer.isEmpty());
}

void ReliableTransferProtocolTest::roundTripsManyFrames()
{
    QList<QByteArray> expected;
    QByteArray wire;
    expected.reserve(1000);
    for (int index = 0; index < 1000; ++index) {
        QByteArray payload(1 + ((index * 7919) % 8192), char('A' + (index % 26)));
        expected.append(payload);
        wire.append(makeFrame(payload, QCryptographicHash::hash(payload, QCryptographicHash::Sha256)));
    }
    const QByteArray finalHash = QCryptographicHash::hash(QByteArrayLiteral("whole-file"), QCryptographicHash::Sha256);
    wire.append(makeFrame({}, finalHash));

    QByteArray buffer;
    int parsedFrames = 0;
    bool finished = false;
    for (qsizetype offset = 0; offset < wire.size();) {
        const qsizetype count = std::min<qsizetype>(1 + ((offset * 31) % 4096), wire.size() - offset);
        buffer.append(wire.sliced(offset, count));
        offset += count;
        while (true) {
            QByteArray payload;
            QByteArray claimed;
            const FrameResult result = takeFrame(buffer, 1024 * 1024, &payload, &claimed);
            if (result == FrameResult::NeedMoreData) {
                break;
            }
            QVERIFY(result != FrameResult::Invalid);
            if (result == FrameResult::Finished) {
                QCOMPARE(claimed, finalHash);
                finished = true;
                break;
            }
            QVERIFY(parsedFrames < expected.size());
            QCOMPARE(payload, expected.at(parsedFrames));
            QCOMPARE(claimed, QCryptographicHash::hash(payload, QCryptographicHash::Sha256));
            ++parsedFrames;
        }
    }
    QCOMPARE(parsedFrames, expected.size());
    QVERIFY(finished);
    QVERIFY(buffer.isEmpty());
}

void ReliableTransferProtocolTest::supportsZeroByteCompletion()
{
    const QByteArray finalHash = QCryptographicHash::hash(QByteArray(), QCryptographicHash::Sha256);
    QByteArray buffer = makeFrame({}, finalHash);
    QByteArray payload;
    QByteArray claimed;
    QVERIFY(takeFrame(buffer, 1024 * 1024, &payload, &claimed) == FrameResult::Finished);
    QVERIFY(payload.isEmpty());
    QCOMPARE(claimed, finalHash);
}

void ReliableTransferProtocolTest::rejectsOversizedFrame()
{
    const QByteArray data(64, 'a');
    const QByteArray hash = QCryptographicHash::hash(data, QCryptographicHash::Sha256);
    QByteArray buffer = makeFrame(data, hash);
    QByteArray payload;
    QByteArray claimed;
    QVERIFY(takeFrame(buffer, 32, &payload, &claimed) == FrameResult::Invalid);

    buffer = makeFrame(data, hash);
    QVERIFY(takeFrame(buffer, -1, &payload, &claimed) == FrameResult::Invalid);
}

void ReliableTransferProtocolTest::validatesOfferBounds()
{
    const QByteArray hash(Sha256Bytes, 'h');
    const qint64 now = 1000;
    QVERIFY(validOffer(0, hash, TransferPortFirst, now + 1, now, 10LL * 1024 * 1024 * 1024));
    QVERIFY(!validOffer(-1, hash, TransferPortFirst, now + 1, now, 10));
    QVERIFY(!validOffer(11, hash, TransferPortFirst, now + 1, now, 10));
    QVERIFY(!validOffer(1, QByteArray(31, 'h'), TransferPortFirst, now + 1, now, 10));
    QVERIFY(!validOffer(1, hash, TransferPortFirst - 1, now + 1, now, 10));
    QVERIFY(!validOffer(1, hash, TransferPortFirst, now, now, 10));
    QVERIFY(validTaskId(QStringLiteral("01234567-89ab-cdef-0123-456789abcdef")));
    QVERIFY(!validTaskId(QStringLiteral("../../escape")));
}

void ReliableTransferProtocolTest::sanitizesWindowsNames()
{
    QCOMPARE(safeFileName(QStringLiteral("../CON.txt")), QStringLiteral("_CON.txt"));
    QCOMPARE(safeFileName(QStringLiteral("bad<name>.png")), QStringLiteral("bad_name_.png"));
    QCOMPARE(safeFileName(QStringLiteral("...")), QStringLiteral("未命名文件"));
    const QString longName = QString(118, QLatin1Char('a')) + QString::fromUtf8("😀") + QStringLiteral(".png");
    const QString cleaned = safeFileName(longName);
    QVERIFY(cleaned.size() <= 120);
    QVERIFY(cleaned.endsWith(QStringLiteral(".png")));
    QVERIFY(!cleaned.at(cleaned.size() - 5).isHighSurrogate());
    QVERIFY(isEphemeralSource(QStringLiteral("screenshot-region")));
    QVERIFY(!isEphemeralSource(QStringLiteral("file")));
    QCOMPARE(safeFileName(QStringLiteral("LPT9")), QStringLiteral("_LPT9"));
    QCOMPARE(safeFileName(QStringLiteral("report. ")), QStringLiteral("report"));
    QVERIFY(!validTaskId(QStringLiteral("../../escape")));
    QVERIFY(!validTaskId(QStringLiteral("01234567-89ab-cdef-0123-456789abcde/")));
}

void ReliableTransferProtocolTest::streamsLargeLogicalTransferWithBoundedMemory()
{
    constexpr qint64 LogicalBytes = 1024LL * 1024LL * 1024LL;
    constexpr qsizetype ChunkSize = 1024 * 1024;
    const QByteArray chunk(ChunkSize, 'L');
    const QByteArray hash = QCryptographicHash::hash(chunk, QCryptographicHash::Sha256);
    qint64 parsedBytes = 0;
    QByteArray buffer;
    for (qint64 offset = 0; offset < LogicalBytes; offset += ChunkSize) {
        const QByteArray frame = makeFrame(chunk, hash);
        buffer.append(frame.left(37));
        QByteArray payload;
        QByteArray claimed;
        QCOMPARE(takeFrame(buffer, ChunkSize, &payload, &claimed), FrameResult::NeedMoreData);
        buffer.append(frame.sliced(37));
        QCOMPARE(takeFrame(buffer, ChunkSize, &payload, &claimed), FrameResult::Data);
        QCOMPARE(payload.size(), ChunkSize);
        QCOMPARE(claimed, hash);
        parsedBytes += payload.size();
        QVERIFY(buffer.isEmpty());
    }
    QCOMPARE(parsedBytes, LogicalBytes);
    const QByteArray maximumHash(Sha256Bytes, 'h');
    QVERIFY(validOffer(10LL * 1024LL * 1024LL * 1024LL,
                       maximumHash,
                       TransferPortLast,
                       2,
                       1,
                       10LL * 1024LL * 1024LL * 1024LL));
}

void ReliableTransferProtocolTest::boundsAndAtomicallyWritesJournals()
{
    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    const QString path = directory.filePath(QStringLiteral("task.json"));
    const QJsonObject expected{{QStringLiteral("taskId"), QStringLiteral("01234567-89ab-cdef-0123-456789abcdef")},
                               {QStringLiteral("totalBytes"), double(10LL * 1024LL * 1024LL * 1024LL)}};
    QVERIFY(writeJsonAtomically(path, expected));
    QCOMPARE(readJsonBounded(path), expected);

    QFile oversized(path);
    QVERIFY(oversized.open(QIODevice::WriteOnly | QIODevice::Truncate));
    QCOMPARE(oversized.write(QByteArray(MaximumJournalBytes + 1, 'x')), MaximumJournalBytes + 1);
    oversized.close();
    QVERIFY(readJsonBounded(path).isEmpty());
    QVERIFY(readJsonBounded(path, std::numeric_limits<qint64>::max()).isEmpty());
}

void ReliableTransferProtocolTest::checksDiskCapacityWithoutOverflow()
{
    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    QVERIFY(!hasAvailableSpace(directory.path(), -1));
    QVERIFY(!hasAvailableSpace(directory.path(), std::numeric_limits<qint64>::max()));
    QVERIFY(hasAvailableSpace(directory.path(), 0, 0));
}

QTEST_MAIN(ReliableTransferProtocolTest)

#include "reliabletransferprotocoltest.moc"
