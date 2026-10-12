# Run setup commands in README.md once, then start the local jury demo here.
param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$demoRoot = $PSScriptRoot
$pythonExe = Join-Path $demoRoot 'backend\.venv\Scripts\python.exe'
$nextScript = Join-Path $demoRoot 'frontend\node_modules\next\dist\bin\next'
if (-not (Test-Path -LiteralPath $pythonExe)) { throw 'Backend dependencies are missing. Complete the first-time setup in README.md.' }
if (-not (Test-Path -LiteralPath (Join-Path $demoRoot 'frontend\.next\BUILD_ID'))) { throw 'Build the frontend first with npm ci and npm run build, as shown in README.md.' }
$nodeExe = (Get-Command node -ErrorAction Stop).Source
foreach ($port in @(8000,3000)) {
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) { throw "Port $port is already in use. Stop the existing demo or use its current browser URL." }
}
$logDir = Join-Path $demoRoot '.runtime'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$backendArgs = @('-m','uvicorn','app.main:app','--app-dir',('"' + (Join-Path $demoRoot 'backend') + '"'),'--host','127.0.0.1','--port','8000')
$api = Start-Process -FilePath $pythonExe -ArgumentList $backendArgs -WorkingDirectory (Join-Path $demoRoot 'backend') -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logDir 'api.log') -RedirectStandardError (Join-Path $logDir 'api-error.log') -PassThru
$statePath = Join-Path $logDir 'processes.json'
$state = @{root=$demoRoot;backend=$api.Id;backendStarted=$api.StartTime.ToUniversalTime().ToString('o')}
$state | ConvertTo-Json | Set-Content -LiteralPath $statePath
try {
    $web = Start-Process -FilePath $nodeExe -ArgumentList @(('"' + $nextScript + '"'),'start','--hostname','127.0.0.1','--port','3000') -WorkingDirectory (Join-Path $demoRoot 'frontend') -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logDir 'web.log') -RedirectStandardError (Join-Path $logDir 'web-error.log') -PassThru
    $state.frontend = $web.Id
    $state.frontendStarted = $web.StartTime.ToUniversalTime().ToString('o')
    $state | ConvertTo-Json | Set-Content -LiteralPath $statePath
    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        try {
            $health = Invoke-RestMethod 'http://127.0.0.1:3000/api/health' -TimeoutSec 2
            if ($health.status -eq 'ok') { $ready = $true; break }
        } catch { Start-Sleep -Seconds 1 }
    }
    if (-not $ready) { throw 'The demo did not become ready. Inspect the .runtime logs before retrying.' }
    # A Windows virtual-environment launcher can have a separate Python server
    # child. Record the actual listener PIDs as well, so they can be stopped even
    # if their launcher has already exited.
    foreach ($entry in @(@{service='backend';port=8000},@{service='frontend';port=3000})) {
        $listenerId = (Get-NetTCPConnection -LocalPort $entry.port -State Listen -ErrorAction Stop | Select-Object -First 1).OwningProcess
        $listener = Get-Process -Id $listenerId -ErrorAction Stop
        $state[($entry.service + 'Listener')] = $listener.Id
        $state[($entry.service + 'ListenerStarted')] = $listener.StartTime.ToUniversalTime().ToString('o')
    }
    $state | ConvertTo-Json | Set-Content -LiteralPath $statePath
    Write-Host 'Smart Store Optimizer is ready at http://localhost:3000'
    Write-Host 'Stop both services with .\stop-demo.ps1. Inventory remains saved.'
    if (-not $NoBrowser) { Start-Process 'http://localhost:3000' }
} catch {
    $startFailure = $_
    # Remove only processes recorded by this startup attempt, including children.
    & (Join-Path $demoRoot 'stop-demo.ps1')
    throw $startFailure
}
