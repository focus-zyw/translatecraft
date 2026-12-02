Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
appDir = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = appDir

venvPyw = fso.BuildPath(appDir, ".venv\Scripts\pythonw.exe")
cmd = ""

If fso.FileExists(venvPyw) Then
    cmd = """" & venvPyw & """ -m translatecraft"
ElseIf sh.Run("cmd /c where pyw >nul 2>&1", 0, True) = 0 Then
    cmd = "pyw -3 -m translatecraft"
ElseIf sh.Run("cmd /c where pythonw >nul 2>&1", 0, True) = 0 Then
    cmd = "pythonw -m translatecraft"
End If

If cmd = "" Then
    MsgBox "Python 3.10+ was not found. Please install Python 3.10+ and run setup.cmd first.", vbExclamation, "TranslateCraft"
    WScript.Quit 1
End If

sh.Run cmd, 0, False
