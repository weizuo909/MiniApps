/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#pragma once

namespace CustomConnectionState
{
constexpr bool isConnected(bool reachable, bool paired, bool reliableTransferCompatible)
{
    return reachable && paired && reliableTransferCompatible;
}

constexpr const char *name(bool reachable, bool paired, bool reliableTransferCompatible)
{
    return isConnected(reachable, paired, reliableTransferCompatible) ? "Connected" : "Offline";
}

constexpr bool requiresPairRepair(bool reachable, bool paired, bool reliableTransferCompatible)
{
    // Offline devices restored from trusted_devices do not have capability
    // data until they reconnect. An empty plugin list is therefore unknown,
    // not evidence that the peer is running an incompatible build.
    return reachable && paired && !reliableTransferCompatible;
}
}
