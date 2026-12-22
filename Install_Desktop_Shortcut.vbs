Set WshShell = CreateObject("WScript.Shell")
Set FSO = CreateObject("Scripting.FileSystemObject")
strDesktop = WshShell.SpecialFolders("Desktop")
Set objShortcut = WshShell.CreateShortcut(strDesktop & "\VyaparSetu.lnk")

strExePath = WshShell.CurrentDirectory & "\dist\VyaparSetu\VyaparSetu.exe"
If FSO.FileExists(strExePath) Then
    strAppPath = strExePath
    strWorkDir = WshShell.CurrentDirectory & "\dist\VyaparSetu"
Else
    strAppPath = WshShell.CurrentDirectory & "\Launch_ISBMS.vbs"
    strWorkDir = WshShell.CurrentDirectory
End If
strIconPath = WshShell.CurrentDirectory & "\inventory\static\images\vyaparsetu_app.ico"

objShortcut.TargetPath = strAppPath
objShortcut.WorkingDirectory = strWorkDir
objShortcut.Description = "VyaparSetu Offline Desktop POS & ERP"
objShortcut.IconLocation = strIconPath
objShortcut.Save

WScript.Echo "Success! Desktop Shortcut 'VyaparSetu' created on your Windows Desktop."
