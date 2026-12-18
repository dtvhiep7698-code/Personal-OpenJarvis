# Start Jarvis: reload saved settings, make sure LM Studio is serving the model, then run jarvis.
# Usage:  .\start-jarvis.ps1                 -> voice chat
#         .\start-jarvis.ps1 chat            -> text chat
#         .\start-jarvis.ps1 ask "Câu hỏi"   -> one question

# Reload user environment variables (PATH, ELEVENLABS_*) so old terminals see them too.
$env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
foreach ($name in "ELEVENLABS_API_KEY", "ELEVENLABS_MODEL") {
    Set-Item -Path "env:$name" -Value ([Environment]::GetEnvironmentVariable($name, "User"))
}
$env:PYTHONUTF8 = "1"
$env:JARVIS_MIC = "Bose QC45;USB PnP"   # preferred mics in order (part of their names, separated by ;)
$env:JARVIS_SKIP_MODEL_PICK = "1"
[Console]::OutputEncoding = [Text.Encoding]::UTF8

$lms = "$env:USERPROFILE\.lmstudio\bin\lms.exe"
$model = "google/gemma-4-e4b"

& $lms server start | Out-Null
$loaded = & $lms ps 2>&1 | Out-String
if ($loaded -notmatch [regex]::Escape($model)) {
    Write-Host "Loading $model ..."
    & $lms load $model --context-length 8192 --gpu max -y
}

$jarvis = "$env:USERPROFILE\OpenJarvis\.venv\Scripts\jarvis.exe"
if ($args.Count -gt 0 -and $args[0] -eq "ui") {
    # Sci-fi HUD: start the local web server once, then open it as an app window.
    $url = "http://127.0.0.1:8765"
    $up = $false
    try { Invoke-WebRequest "$url/api/status" -UseBasicParsing -TimeoutSec 2 | Out-Null; $up = $true } catch {}
    if (-not $up) {
        $pyw = "$env:USERPROFILE\OpenJarvis\.venv\Scripts\pythonw.exe"
        Start-Process $pyw -ArgumentList "`"$env:USERPROFILE\OpenJarvis\addons\ui\server.py`"" -WorkingDirectory $env:USERPROFILE -WindowStyle Hidden
        for ($i = 0; $i -lt 40 -and -not $up; $i++) {
            Start-Sleep -Milliseconds 500
            try { Invoke-WebRequest "$url/api/status" -UseBasicParsing -TimeoutSec 2 | Out-Null; $up = $true } catch {}
        }
    }
    $edge = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe", "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($edge) { Start-Process $edge "--app=$url --window-size=1600,900" } else { Start-Process $url }
    return
}
if ($args.Count -eq 0) { & $jarvis chat --voice } else { & $jarvis @args }
