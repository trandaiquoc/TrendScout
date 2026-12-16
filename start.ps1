param(
    [ValidateSet('Start', 'Stop', 'Restart', 'Status')]
    [string]$Action = 'Start',
    [ValidateSet('LocalWorkspace', 'LegacyDemo')]
    [string]$Runtime = 'LocalWorkspace',
    [int]$Port = 8001,
    [switch]$FirestoreSharedLive
)

# LocalWorkspace is the default. LegacyDemo remains an explicit opt-in so a
# routine local start cannot accidentally launch the database-backed runner.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $PSScriptRoot).Path
$backend = Join-Path $root 'Backend'
$venvPython = Join-Path $backend '.venv\Scripts\python.exe'

if ($Port -lt 1 -or $Port -gt 65535) { throw 'Port must be between 1 and 65535.' }
if ($Runtime -eq 'LegacyDemo') {
    if ($Action -ne 'Start') { throw 'LegacyDemo supports Start only; use its existing runner controls explicitly.' }
    if (-not $PSBoundParameters.ContainsKey('Port')) {
        $legacyPort = 8000
        if ($env:TREND_SCOUT_DEMO_PORT -and
            (-not [int]::TryParse($env:TREND_SCOUT_DEMO_PORT, [ref]$legacyPort) -or
             $legacyPort -lt 1 -or $legacyPort -gt 65535)) {
            throw 'TREND_SCOUT_DEMO_PORT must be an integer from 1 to 65535.'
        }
        $Port = $legacyPort
    }
}

function Ensure-BackendRuntime {
    if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
        & (Join-Path $root 'setup.ps1')
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
            throw 'Windows setup failed; see setup.ps1 output.'
        }
    }
    & $venvPython -c 'import sys, fastapi, uvicorn; assert sys.version_info[:2] == (3, 12)'
    if ($LASTEXITCODE -ne 0) { throw 'Backend/.venv needs Python 3.12, FastAPI and Uvicorn. Run .\setup.ps1.' }
}

if ($Runtime -eq 'LegacyDemo') {
    $legacyArguments = @('--root-env-file', (Join-Path $root '.env'), '--port', [string]$Port)
    if ($FirestoreSharedLive) { $legacyArguments += '--firestore-shared-live' }
    Push-Location $backend
    try {
        Write-Output "Starting explicit legacy database-backed demo at http://127.0.0.1:$Port/dashboard/."
        & $venvPython -m scripts.run_google_live_local @legacyArguments
        if ($LASTEXITCODE -ne 0) { throw "Legacy demo runtime exited with code $LASTEXITCODE." }
    } finally { Pop-Location }
    exit
}

if (-not $env:LOCALAPPDATA) { throw 'LOCALAPPDATA is unavailable; the local runtime state directory cannot be secured.' }
$runtimeDirectory = Join-Path $env:LOCALAPPDATA 'TrendScout\Runtime'
New-Item -ItemType Directory -Path $runtimeDirectory -Force | Out-Null
$stateFile = Join-Path $runtimeDirectory "local-workspace-$Port.json"
$stdoutLog = Join-Path $runtimeDirectory "local-workspace-$Port.stdout.log"
$stderrLog = Join-Path $runtimeDirectory "local-workspace-$Port.stderr.log"
$baseUrl = "http://127.0.0.1:$Port"

function Get-ListenerRecords {
    @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
}

function Get-ProcessRecord([int]$ProcessId) {
    Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessId" -ErrorAction SilentlyContinue
}

function Test-LocalWorkspaceIdentity($ProcessRecord) {
    if (-not $ProcessRecord -or $ProcessRecord.Name -notin @('python.exe', 'pythonw.exe')) { return $false }
    $command = [string]$ProcessRecord.CommandLine
    $normalized = $command.Replace('"', '')
    return $normalized -match '(?:^|\s)-m\s+uvicorn\s+app\.local_workspace_main:app(?:\s|$)' `
        -and $normalized -match '(?:^|\s)--host\s+127\.0\.0\.1(?:\s|$)' `
        -and $normalized -match "(?:^|\s)--port\s+$Port(?:\s|$)" `
        -and $normalized -match '(?:^|\s)--workers\s+1(?:\s|$)'
}

function Get-ManagedListener {
    $listeners = Get-ListenerRecords
    if ($listeners.Count -eq 0) { return $null }
    $owners = @($listeners | Select-Object -ExpandProperty OwningProcess -Unique)
    if ($owners.Count -ne 1 -or @($listeners | Where-Object { $_.LocalAddress -ne '127.0.0.1' }).Count -gt 0) {
        throw "Port $Port is occupied by a non-loopback or ambiguous listener; no process was stopped."
    }
    Ensure-BackendRuntime
    $processRecord = Get-ProcessRecord ([int]$owners[0])
    if (-not (Test-LocalWorkspaceIdentity $processRecord)) {
        throw "Port $Port is occupied by PID $($owners[0]), which does not match the local workspace backend; no process was stopped."
    }
    return $processRecord
}

function Save-ManagedState([int]$ProcessId) {
    $state = @{ pid = $ProcessId; port = $Port; runtime = 'LocalWorkspace'; root = $root }
    $temporary = "$stateFile.$PID.tmp"
    $state | ConvertTo-Json | Set-Content -LiteralPath $temporary -Encoding UTF8
    Move-Item -LiteralPath $temporary -Destination $stateFile -Force
}

function Stop-ManagedBackend {
    $processRecord = Get-ManagedListener
    if (-not $processRecord) {
        Remove-Item -LiteralPath $stateFile -Force -ErrorAction SilentlyContinue
        Write-Output "Local workspace backend is not running on port $Port."
        return
    }
    $processId = [int]$processRecord.ProcessId
    try {
        Stop-Process -Id $processId -ErrorAction Stop
    } catch {
        throw "Policy or OS permissions blocked stopping verified PID $processId. Owner command: Stop-Process -Id $processId -Force"
    }
    for ($attempt = 0; $attempt -lt 50; $attempt++) {
        if ((Get-ListenerRecords).Count -eq 0) {
            Remove-Item -LiteralPath $stateFile -Force -ErrorAction SilentlyContinue
            Write-Output "Stopped verified local workspace backend PID $processId on port $Port."
            return
        }
        Start-Sleep -Milliseconds 200
    }
    throw "Verified PID $processId received a stop request but still owns port $Port. Owner command: Stop-Process -Id $processId -Force"
}

function Start-ManagedBackend {
    Ensure-BackendRuntime
    $existing = Get-ManagedListener
    if ($existing) {
        Save-ManagedState ([int]$existing.ProcessId)
        Write-Output "Local workspace backend is already running at $baseUrl (PID $($existing.ProcessId))."
        return
    }

    $arguments = @('-m', 'uvicorn', 'app.local_workspace_main:app', '--app-dir', $backend,
        '--host', '127.0.0.1', '--port', [string]$Port, '--workers', '1')
    $argumentLine = ($arguments | ForEach-Object { '"' + ([string]$_).Replace('"', '\"') + '"' }) -join ' '
    $process = Start-Process -FilePath $venvPython -ArgumentList $argumentLine -WorkingDirectory $backend `
        -WindowStyle Hidden -RedirectStandardOutput $stdoutLog -RedirectStandardError $stderrLog -PassThru

    for ($attempt = 0; $attempt -lt 40; $attempt++) {
        $current = Get-ManagedListener
        if ($current) {
            try {
                $null = Invoke-RestMethod -Uri "$baseUrl/api/v1/local-workspace/storage/config" `
                    -Headers @{ Origin = $baseUrl } -TimeoutSec 2
                Save-ManagedState ([int]$current.ProcessId)
                Write-Output "Local workspace backend ready at $baseUrl (PID $($current.ProcessId))."
                Write-Output "Private runtime logs: $stdoutLog and $stderrLog"
                return
            } catch { }
        }
        if ($process.HasExited) { break }
        Start-Sleep -Milliseconds 250
    }
    $listener = Get-ListenerRecords
    if ($listener.Count -gt 0 -and [int]$listener[0].OwningProcess -eq $process.Id) {
        Stop-Process -Id $process.Id -ErrorAction SilentlyContinue
    }
    throw "Local workspace backend did not become ready. Review private runtime logs: $stdoutLog and $stderrLog"
}

switch ($Action) {
    'Status' {
        $running = Get-ManagedListener
        if ($running) {
            Write-Output "Local workspace backend is running at $baseUrl (PID $($running.ProcessId))."
        } else {
            Write-Output "Local workspace backend is not running on port $Port."
        }
    }
    'Stop' { Stop-ManagedBackend }
    'Restart' { Stop-ManagedBackend; Start-ManagedBackend }
    'Start' { Start-ManagedBackend }
}
