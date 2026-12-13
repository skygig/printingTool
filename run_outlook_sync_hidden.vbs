Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

batPath = "C:\printingTool-main\run_outlook_sync.bat"
If Not fso.FileExists(batPath) Then
    scriptFolder = fso.GetParentFolderName(WScript.ScriptFullName)
    batPath = scriptFolder & "\run_outlook_sync.bat"
End If

WshShell.Run """" & batPath & """", 0, False
