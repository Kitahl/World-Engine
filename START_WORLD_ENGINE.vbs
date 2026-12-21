Option Explicit
Dim shell, fso, root, dataRoot, pythonExe, pythonw, script, batch, command, probe, result
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
If shell.ExpandEnvironmentStrings("%WORLD_ENGINE_VBS_SYNTAX_ONLY%") = "1" Then WScript.Quit 0
root = fso.GetParentFolderName(WScript.ScriptFullName)
dataRoot = shell.ExpandEnvironmentStrings("%LOCALAPPDATA%\WorldEngine")
pythonExe = fso.BuildPath(root, ".venv\Scripts\python.exe")
pythonw = fso.BuildPath(root, ".venv\Scripts\pythonw.exe")
batch = fso.BuildPath(root, "START_WORLD_ENGINE.bat")

' A missing or incomplete private runtime needs a visible bootstrap window so
' dependency progress and failures cannot disappear behind pythonw.exe.
If Not fso.FileExists(pythonExe) Or Not fso.FileExists(pythonw) Then
    shell.Run Chr(34) & batch & Chr(34), 1, False
    WScript.Quit 0
End If

probe = shell.Run(Chr(34) & pythonExe & Chr(34) & _
                  " -c " & Chr(34) & "import fastapi,pydantic,uvicorn,webview" & Chr(34), 0, True)
If probe <> 0 Then
    shell.Run Chr(34) & batch & Chr(34), 1, False
    WScript.Quit 0
End If

script = fso.BuildPath(root, "world_engine_startup.py")
command = Chr(34) & pythonw & Chr(34) & " " & _
          Chr(34) & script & Chr(34) & " --root " & _
          Chr(34) & root & Chr(34)
' Healthy repeat starts stay hidden. If startup itself fails, show a useful
' message instead of appearing to do nothing.
result = shell.Run(command, 0, True)
If result <> 0 Then
    MsgBox "World Engine startup failed. Run START_WORLD_ENGINE.bat for details. " & _
           "The full startup receipt and dependency log are in " & dataRoot & ".", _
           16, "World Engine 5.7.0 startup failed"
End If
