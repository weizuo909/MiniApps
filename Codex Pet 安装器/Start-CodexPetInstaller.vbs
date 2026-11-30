Option Explicit

If WScript.Arguments.Named.Exists("check") Then
    WScript.Echo "Start-CodexPetInstaller.vbs syntax check passed"
    WScript.Quit 0
End If

Dim shell, fso, baseDir, ps1, pwsh, cmd

Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
ps1 = fso.BuildPath(baseDir, "Install-CodexPetFromCodexPetOrg.ps1")
pwsh = fso.BuildPath(shell.ExpandEnvironmentStrings("%ProgramFiles%"), "PowerShell\7\pwsh.exe")

If Not fso.FileExists(pwsh) Then
    MsgBox "Managed PowerShell 7 was not found:" & vbCrLf & pwsh, vbCritical, "Codex Pet Installer"
    WScript.Quit 1
End If

cmd = Chr(34) & pwsh & Chr(34) & " -NoProfile -ExecutionPolicy Bypass -STA -WindowStyle Hidden -File " & Chr(34) & ps1 & Chr(34)

shell.Run cmd, 0, False

Set fso = Nothing
Set shell = Nothing
