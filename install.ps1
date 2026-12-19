# Install Jarvis-VI on a Windows PC (also used to set up a second machine, e.g. a laptop).
#
#   powershell -ExecutionPolicy Bypass -File .\install.ps1
#
# What it does:
#   1. Installs uv (Python package manager) if missing.
#   2. Clones OpenJarvis into %USERPROFILE%\OpenJarvis and installs it with Python 3.12.
#   3. Copies the Jarvis-VI add-ons, launcher and Whisper patch into place.
#   4. Writes ~/.openjarvis/config.toml (only if you don't have one) and mcp_servers.json.
#   5. Creates shortcuts: Ctrl+Alt+J (HUD) and Ctrl+Alt+V (voice).
#   6. Scheduled tasks: voice window at logon, morning briefing at 07:00.
# Secrets (ElevenLabs key, Gmail app passwords, Google/Zalo tokens) are NOT copied:
# enter them again on each machine.
$ErrorActionPreference = "Stop"
$repo = $PSScriptRoot
$oj = "$env:USERPROFILE\OpenJarvis"
$cfgDir = "$env:USERPROFILE\.openjarvis"

Write-Host "== 1/6 uv" -ForegroundColor Yellow
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    powershell -ExecutionPolicy Bypass -c "irm https://astral.sh/uv/install.ps1 | iex"
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}

Write-Host "== 2/6 OpenJarvis" -ForegroundColor Yellow
if (-not (Test-Path "$oj\.git")) { git clone https://github.com/open-jarvis/OpenJarvis.git $oj }
$env:UV_PYTHON_INSTALL_DIR = "$env:USERPROFILE\.uv\python"
Push-Location $oj
uv python install 3.12
uv sync --python 3.12 --extra desktop
uv pip install --python .venv\Scripts\python.exe psutil nvidia-ml-py edge-tts
Pop-Location

Write-Host "== 3/6 Add-ons" -ForegroundColor Yellow
Copy-Item "$repo\addons" "$oj" -Recurse -Force
Copy-Item "$repo\start-jarvis.ps1", "$repo\make-shortcuts.ps1" $oj -Force
Copy-Item "$repo\patches\sitecustomize.py" "$oj\.venv\Lib\site-packages\" -Force

Write-Host "== 4/6 Config" -ForegroundColor Yellow
New-Item -ItemType Directory -Force $cfgDir | Out-Null
$utf8 = New-Object System.Text.UTF8Encoding($false)
if (-not (Test-Path "$cfgDir\config.toml")) {
    [IO.File]::WriteAllText("$cfgDir\config.toml", (Get-Content "$repo\config\config.example.toml" -Raw -Encoding UTF8), $utf8)
}
$py = ("$oj\.venv\Scripts\python.exe" -replace '\\', '/')
$srv = ("$oj\addons\reminders\server.py" -replace '\\', '/')
[IO.File]::WriteAllText("$cfgDir\mcp_servers.json", "[{`"name`": `"reminders`", `"command`": `"$py`", `"args`": [`"$srv`"]}]", $utf8)
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($userPath -notlike "*OpenJarvis\.venv\Scripts*") {
    [Environment]::SetEnvironmentVariable("Path", "$userPath;$oj\.venv\Scripts", "User")
}

Write-Host "== 5/6 Shortcuts" -ForegroundColor Yellow
& "$oj\make-shortcuts.ps1"

Write-Host "== 6/6 Auto-start" -ForegroundColor Yellow
$user = "$env:USERDOMAIN\$env:USERNAME"
$set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero)
$a = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoExit -ExecutionPolicy Bypass -File `"$oj\start-jarvis.ps1`"" -WorkingDirectory $oj
$t = New-ScheduledTaskTrigger -AtLogOn -User $user; $t.Delay = "PT30S"
Register-ScheduledTask -TaskName "Jarvis Assistant" -Action $a -Trigger $t -Settings $set -Force | Out-Null
$a = New-ScheduledTaskAction -Execute "$oj\.venv\Scripts\pythonw.exe" -Argument "`"$oj\addons\briefing.py`"" -WorkingDirectory $oj
$t = New-ScheduledTaskTrigger -Daily -At 7:00
Register-ScheduledTask -TaskName "Jarvis Morning Briefing" -Action $a -Trigger $t -Settings $set -Force | Out-Null

Write-Host ""
Write-Host "Done. Next steps:" -ForegroundColor Green
Write-Host " - Install LM Studio, download google/gemma-4-e4b (or point engine.lmstudio.host at another PC)."
Write-Host " - Voice: free Microsoft Edge voices work out of the box (HUD > Voices). ElevenLabs is optional."
Write-Host " - Connect accounts: addons\connect_gmail.py, connect_calendar.py, connect_zalo.py"
Write-Host " - Zalo offline mailbox (needs Node.js: winget install OpenJS.NodeJS.LTS): addons\connect_relay.py"
Write-Host " - Press Ctrl+Alt+J to open the Jarvis HUD."
