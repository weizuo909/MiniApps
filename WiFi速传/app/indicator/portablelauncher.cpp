/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <Windows.h>
#include <Shellapi.h>

#include <string>
#include <vector>

namespace
{
std::wstring executablePath()
{
    std::vector<wchar_t> buffer(32768);
    const DWORD length = GetModuleFileNameW(nullptr, buffer.data(), DWORD(buffer.size()));
    return length > 0 && length < buffer.size() ? std::wstring(buffer.data(), length) : std::wstring();
}

std::wstring directoryOf(const std::wstring &path)
{
    const size_t separator = path.find_last_of(L"\\/");
    return separator == std::wstring::npos ? std::wstring() : path.substr(0, separator);
}

void showError(const wchar_t *message)
{
    MessageBoxW(nullptr, message, L"WiFi速传", MB_OK | MB_ICONERROR | MB_SETFOREGROUND);
}

bool hasCommandLineArgument(const wchar_t *expected)
{
    int count = 0;
    wchar_t **arguments = CommandLineToArgvW(GetCommandLineW(), &count);
    if (!arguments) {
        return false;
    }
    bool found = false;
    for (int index = 1; index < count; ++index) {
        if (_wcsicmp(arguments[index], expected) == 0) {
            found = true;
            break;
        }
    }
    LocalFree(arguments);
    return found;
}

bool useRunningIndicator(bool showMainWindow)
{
    constexpr wchar_t ShowMainEventName[] = L"Local\\WiFiSpeedTransfer.ShowMainWindow";
    HANDLE event = OpenEventW(EVENT_MODIFY_STATE, FALSE, ShowMainEventName);
    if (!event) {
        return false;
    }
    const bool succeeded = !showMainWindow || SetEvent(event) != FALSE;
    CloseHandle(event);
    return succeeded;
}
}

int WINAPI wWinMain(HINSTANCE, HINSTANCE, PWSTR, int)
{
    const std::wstring launcherPath = executablePath();
    const std::wstring root = directoryOf(launcherPath);
    if (root.empty()) {
        showError(L"无法确定程序所在目录。请重新解压完整的免安装包。");
        return 2;
    }

    const std::wstring binDirectory = root + L"\\bin";
    const std::wstring indicatorPath = binDirectory + L"\\kdeconnect-indicator.exe";
    if (GetFileAttributesW(indicatorPath.c_str()) == INVALID_FILE_ATTRIBUTES) {
        showError(L"未找到 bin\\kdeconnect-indicator.exe。请完整解压 ZIP，不要单独移动启动器。");
        return 4;
    }

    // Package validation must exercise the launcher's loader and root layout
    // without starting a second KDE Connect instance or showing a window.
    if (hasCommandLineArgument(L"--probe")) {
        return 0;
    }

    const bool backgroundLaunch = hasCommandLineArgument(L"--background");
    // Only activate another WiFi速传 instance. Official KDE Connect uses its
    // own service, configuration and identity and may run at the same time.
    if (useRunningIndicator(!backgroundLaunch)) {
        return 0;
    }

    std::wstring commandLine = L"\"" + indicatorPath + L"\" ";
    commandLine += backgroundLaunch ? L"--background" : L"--show-main";
    STARTUPINFOW startup{};
    startup.cb = sizeof(startup);
    PROCESS_INFORMATION process{};
    const BOOL started = CreateProcessW(indicatorPath.c_str(),
                                        commandLine.data(),
                                        nullptr,
                                        nullptr,
                                        FALSE,
                                        CREATE_UNICODE_ENVIRONMENT | CREATE_NO_WINDOW,
                                        nullptr,
                                        binDirectory.c_str(),
                                        &startup,
                                        &process);
    if (!started) {
        showError(L"启动失败。请确认文件已完整解压，并查看 Windows 安全中心是否拦截了程序。");
        return 5;
    }
    CloseHandle(process.hThread);

    // A successful CreateProcess call only proves that the PE loader ran. Keep
    // the process handle briefly so configuration failures (for example a
    // missing D-Bus session) are reported instead of looking like a no-op.
    if (WaitForSingleObject(process.hProcess, 3000) == WAIT_OBJECT_0) {
        DWORD exitCode = 0;
        GetExitCodeProcess(process.hProcess, &exitCode);
        CloseHandle(process.hProcess);
        if (exitCode == 0) {
            return 0;
        }
        const std::wstring message = L"托盘程序启动后立即退出（代码 " + std::to_wstring(exitCode)
            + L"）。请打开日志目录：%LOCALAPPDATA%\\wifispeedtransfer\\logs";
        showError(message.c_str());
        return 6;
    }
    CloseHandle(process.hProcess);
    return 0;
}
