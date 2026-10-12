$ErrorActionPreference = 'Stop'
$demoRoot = $PSScriptRoot
$statePath = Join-Path $demoRoot '.runtime\processes.json'
if (-not (Test-Path -LiteralPath $statePath)) { Write-Host 'No services started by start-demo.ps1 were recorded.'; exit }
$state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
if ($state.root -ne $demoRoot) { throw 'Recorded services belong to another project directory.' }
$stoppedIds = [System.Collections.Generic.HashSet[int]]::new()
$skipped = $false
function Stop-OwnedProcessTree([int]$serviceId, [object]$startedAt, [string]$service) {
    if ($serviceId -le 0 -or $stoppedIds.Contains($serviceId)) { return }
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$serviceId" -ErrorAction SilentlyContinue
    if (-not $process) { return }
    # Verify project identity and creation time before acting on recorded PIDs.
    # This prevents a reused process ID from stopping an unrelated application.
    $owned = $process.CommandLine -and $process.CommandLine.Contains($demoRoot) -and $process.Name -match '^(python(w)?|node)\.exe$'
    if ($startedAt) {
        $created = ([datetime]$process.CreationDate).ToUniversalTime()
        # PowerShell 7 may deserialize ISO JSON timestamps as DateTime already.
        # Keep that timezone information instead of coercing through a string.
        $recorded = ([datetime]$startedAt).ToUniversalTime()
        $owned = $owned -and [Math]::Abs(($created - $recorded).TotalSeconds) -lt 1
    }
    if (-not $owned) {
        Write-Warning "Skipped PID $serviceId because project ownership could not be verified."
        $script:skipped = $true
        return
    }
    # Stop verified children first; Python's Windows venv launcher can otherwise
    # exit while its base-interpreter child continues serving the API.
    foreach ($child in @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$serviceId" -ErrorAction SilentlyContinue)) {
        if ($child.CommandLine -and $child.CommandLine.Contains($demoRoot) -and $child.Name -match '^(python(w)?|node)\.exe$') {
            Stop-OwnedProcessTree -serviceId $child.ProcessId -startedAt '' -service $service
        }
    }
    Stop-Process -Id $serviceId -ErrorAction SilentlyContinue
    [void]$stoppedIds.Add($serviceId)
    Write-Host "Stopped $service process $serviceId."
}
foreach ($service in @('backend','frontend','backendListener','frontendListener')) {
    Stop-OwnedProcessTree -serviceId ([int]$state.$service) -startedAt $state.($service + 'Started') -service $service
}
if (-not $skipped) { Remove-Item -LiteralPath $statePath }
Write-Host 'Saved inventory remains in backend/data/inventory.db.'
