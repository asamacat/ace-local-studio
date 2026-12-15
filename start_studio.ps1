# ACE Local Studio launcher (Windows lightweight Edge app mode)
$root = $PSScriptRoot
$py = "$root\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }
$url = "http://127.0.0.1:23766"

$running = $false
try {
    $null = Invoke-WebRequest -Uri "$url/api/custom/status" -UseBasicParsing -TimeoutSec 2
    $running = $true
} catch {}

if (-not $running) {
    Start-Process -FilePath $py -ArgumentList "`"$root\studio\server.py`"" -WorkingDirectory $root -WindowStyle Hidden
    for ($i = 0; $i -lt 15; $i++) {
        Start-Sleep -Milliseconds 300
        try {
            $null = Invoke-WebRequest -Uri "$url/api/custom/status" -UseBasicParsing -TimeoutSec 1
            break
        } catch {}
    }
}

$edge = @(
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1

if ($edge) {
    $profileDir = "$root\.edge_app_profile"
    Start-Process -FilePath $edge -ArgumentList @(
        "--app=$url",
        "--user-data-dir=`"$profileDir`"",
        "--disable-extensions",
        "--disable-sync",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-mode",
        "--window-size=1260,860"
    )
} else {
    Start-Process $url
}
