Option Explicit

Dim fso, WshShell, strDir, strVenvPyw, strVenvPy, strPython, strLauncher, strCmd

Set fso = CreateObject("Scripting.FileSystemObject")
Set WshShell = CreateObject("WScript.Shell")

strDir = fso.GetParentFolderName(WScript.ScriptFullName)
WshShell.CurrentDirectory = strDir

strVenvPyw = strDir & "\.venv\Scripts\pythonw.exe"
strVenvPy = strDir & "\.venv\Scripts\python.exe"
strLauncher = strDir & "\scripts\lanzar_app.py"

If fso.FileExists(strVenvPyw) Then
    strPython = """" & strVenvPyw & """"
ElseIf fso.FileExists(strVenvPy) Then
    strPython = """" & strVenvPy & """"
Else
    strPython = "python"
End If

' Arranque inteligente 100 % silencioso (detecta puerto 8501, evita duplicados y dispara Radar si >15 días)
strCmd = strPython & " """ & strLauncher & """"
WshShell.Run strCmd, 0, False
