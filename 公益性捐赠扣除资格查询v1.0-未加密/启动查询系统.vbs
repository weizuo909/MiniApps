Set WshShell = CreateObject("WScript.Shell")
Set FSO = CreateObject("Scripting.FileSystemObject")

scriptDir = FSO.GetParentFolderName(WScript.ScriptFullName)
apiPath = FSO.BuildPath(scriptDir, "scripts\manage_api.py")
pythonExe = "python"

On Error Resume Next
Set procList = GetObject("winmgmts:").ExecQuery( _
    "SELECT ProcessId,CommandLine FROM Win32_Process WHERE Name='python.exe'")
For Each proc In procList
    cmdLine = proc.CommandLine
    If InStr(cmdLine, "manage_api") > 0 Or InStr(cmdLine, "app.py") > 0 Then
        WshShell.Run "taskkill /PID " & proc.ProcessId & " /F", 0, True
    End If
Next
On Error Goto 0

WScript.Sleep 1000

WshShell.Run "cmd /c chcp 936 >nul & " & pythonExe & " " & Chr(34) & apiPath & Chr(34), 0, False

apiReady = False
For i = 1 To 15
    WScript.Sleep 1000
    On Error Resume Next
    Set http = CreateObject("MSXML2.XMLHTTP")
    http.Open "GET", "http://127.0.0.1:5679/api/stats", False
    http.Send ""
    If http.Status = 200 Then
        apiReady = True
        Exit For
    End If
    On Error Goto 0
Next

If Not apiReady Then
    MsgBox "Service start failed." & vbCrLf & vbCrLf & _
           "Run manually:" & vbCrLf & _
           "cd " & scriptDir & vbCrLf & _
           "python scripts/manage_api.py", vbCritical, "Error"
    WScript.Quit
End If

WshShell.Run "http://127.0.0.1:5679"

WScript.Quit
