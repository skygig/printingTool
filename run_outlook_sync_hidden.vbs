Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptFolder = fso.GetParentFolderName(WScript.ScriptFullName)
WshShell.Run """" & scriptFolder & "\run_outlook_sync.bat""", 0, False
