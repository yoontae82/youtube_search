Set objShell = CreateObject("WScript.Shell")
strPath = Left(WScript.ScriptFullName, InStrRev(WScript.ScriptFullName, "\"))
objShell.CurrentDirectory = strPath
objShell.Run "cmd /c python app.py", 0, False
WScript.Sleep 1800
CreateObject("WScript.Shell").Run "http://127.0.0.1:5050", 1, False
