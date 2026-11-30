/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#include <QTest>

#include "customconnectionstate.h"
#include "testdaemon.h"
#include "testdevice.h"

class CustomConnectionStateTest : public QObject
{
    Q_OBJECT

private Q_SLOTS:
    void exposesOnlyTwoStates();
    void requiresReachablePairedCompatible();
    void doesNotTreatOfflineCapabilitiesAsIncompatible();
};

void CustomConnectionStateTest::exposesOnlyTwoStates()
{
    TestDaemon daemon;
    Device offline(&daemon, QStringLiteral("offline-device"));
    TestDevice reachableButNotCompatible(&daemon, QStringLiteral("reachable-device"));
    QCOMPARE(offline.connectionState(), QStringLiteral("Offline"));
    QCOMPARE(reachableButNotCompatible.connectionState(), QStringLiteral("Offline"));
    QCOMPARE(QString::fromLatin1(CustomConnectionState::name(true, true, true)), QStringLiteral("Connected"));
    QCOMPARE(QString::fromLatin1(CustomConnectionState::name(true, true, false)), QStringLiteral("Offline"));
}

void CustomConnectionStateTest::requiresReachablePairedCompatible()
{
    for (int reachable = 0; reachable <= 1; ++reachable) {
        for (int paired = 0; paired <= 1; ++paired) {
            for (int compatible = 0; compatible <= 1; ++compatible) {
                const bool expected = reachable && paired && compatible;
                QCOMPARE(CustomConnectionState::isConnected(reachable, paired, compatible), expected);
            }
        }
    }
}

void CustomConnectionStateTest::doesNotTreatOfflineCapabilitiesAsIncompatible()
{
    // A trusted device restored while offline has no advertised capabilities.
    // That is an unknown compatibility state, not proof that the peer is old.
    QVERIFY(!CustomConnectionState::requiresPairRepair(false, true, false));
    QVERIFY(!CustomConnectionState::requiresPairRepair(false, true, true));
    QVERIFY(CustomConnectionState::requiresPairRepair(true, true, false));
    QVERIFY(!CustomConnectionState::requiresPairRepair(true, true, true));
    QVERIFY(!CustomConnectionState::requiresPairRepair(true, false, false));
}

QTEST_MAIN(CustomConnectionStateTest)

#include "customconnectionstatetest.moc"
