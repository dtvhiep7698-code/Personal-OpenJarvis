# Create Jarvis shortcuts in the Start menu (with hotkeys) and on the Desktop.
#   Ctrl+Alt+J -> Jarvis HUD (sci-fi interface)
#   Ctrl+Alt+V -> Jarvis voice chat in PowerShell
$sh = New-Object -ComObject WScript.Shell
$desk = [Environment]::GetFolderPath('Desktop')
$start = Join-Path ([Environment]::GetFolderPath('Programs')) "Jarvis"
New-Item -ItemType Directory -Force $start | Out-Null
$ps1 = "$env:USERPROFILE\OpenJarvis\start-jarvis.ps1"

function New-JarvisLink($path, $arguments, $hotkey, $style, $desc) {
    $l = $sh.CreateShortcut($path)
    $l.TargetPath = "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe"
    $l.Arguments = $arguments
    $l.WorkingDirectory = "$env:USERPROFILE\OpenJarvis"
    $l.WindowStyle = $style
    $l.Description = $desc
    if ($hotkey) { $l.Hotkey = $hotkey }
    $l.Save()
}

New-JarvisLink "$start\Jarvis HUD.lnk" "-WindowStyle Hidden -ExecutionPolicy Bypass -File `"$ps1`" ui" "Ctrl+Alt+J" 7 "Jarvis sci-fi interface"
New-JarvisLink "$start\Jarvis (giong noi).lnk" "-NoExit -ExecutionPolicy Bypass -File `"$ps1`"" "Ctrl+Alt+V" 1 "Jarvis voice chat"
New-JarvisLink "$desk\Jarvis HUD.lnk" "-WindowStyle Hidden -ExecutionPolicy Bypass -File `"$ps1`" ui" "" 7 "Jarvis sci-fi interface"
Get-ChildItem $start, $desk -Filter "Jarvis*.lnk" | ForEach-Object { "{0}  [{1}]" -f $_.Name, $sh.CreateShortcut($_.FullName).Hotkey }
