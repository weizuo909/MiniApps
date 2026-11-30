Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = root

localUnpacked = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\SubTracker-dist\win-unpacked\SubTracker.exe"
unpacked = root & "\release\win-unpacked\SubTracker.exe"
portable = root & "\release\SubTracker-portable.exe"
electronExe = root & "\node_modules\electron\dist\electron.exe"

If fso.FileExists(localUnpacked) Then
  sh.Run """" & localUnpacked & """", 1, False
ElseIf fso.FileExists(unpacked) Then
  sh.Run """" & unpacked & """", 1, False
ElseIf fso.FileExists(portable) Then
  sh.Run """" & portable & """", 1, False
ElseIf fso.FileExists(electronExe) Then
  sh.Run """" & electronExe & """ """ & root & """", 1, False
Else
  sh.Run "cmd /c npm install && """ & electronExe & """ """ & root & """", 1, False
End If
