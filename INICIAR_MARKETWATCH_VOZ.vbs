Option Explicit

Dim fso, WshShell, objShell, strDir, strVenvPython, strPython, strCmd

Set fso = CreateObject("Scripting.FileSystemObject")
Set WshShell = CreateObject("WScript.Shell")
Set objShell = CreateObject("Shell.Application")

strDir = fso.GetParentFolderName(WScript.ScriptFullName)
WshShell.CurrentDirectory = strDir

strVenvPython = strDir & "\.venv\Scripts\python.exe"
If fso.FileExists(strVenvPython) Then
    strPython = """" & strVenvPython & """"
Else
    strPython = "python"
End If

strCmd = strPython & " -m streamlit run """ & strDir & "\05_app_marketwatch.py"" --server.port 8501 --server.headless true"

' Ejecutar Streamlit 100 % oculto (0 = sin ventana CMD, False = no bloquear)
WshShell.Run strCmd, 0, False

' Esperar 4 segundos a que el puerto 8501 levante
WScript.Sleep 4000

' Abrir directamente la interfaz en el navegador predeterminado
objShell.ShellExecute "http://localhost:8501", "", "", "open", 1
