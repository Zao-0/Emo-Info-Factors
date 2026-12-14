$ErrorActionPreference = 'Stop'
$patchDirectory = $PSScriptRoot
$repoDirectory = 'C:\works\BiliNote'
$backendEntry = Join-Path $repoDirectory 'backend\main.py'
$frontendEntry = Join-Path $repoDirectory 'BillNote_frontend\node_modules\vite\bin\vite.js'
$pythonLauncher = Join-Path $repoDirectory '.venv\Scripts\python.exe'
$expectedChildExe = 'C:\Users\mika_\AppData\Roaming\uv\python\cpython-3.11-windows-x86_64-none\python.exe'
$auditPath = Join-Path $patchDirectory 'restart.json'
if (Test-Path -LiteralPath $auditPath) { throw 'Restart audit exists; inspect previous attempt before retrying.' }
$application = Get-Content -LiteralPath (Join-Path $patchDirectory 'application.json') -Raw | ConvertFrom-Json
if ($application.status -ne 'applied_tests_passed' -or -not $application.protected_files_unchanged) { throw 'Applied patch or offline tests are not verified.' }
$sourceHash = (Get-FileHash -LiteralPath $application.source_file -Algorithm SHA256).Hash.ToLowerInvariant()
if ($sourceHash -ne $application.after_sha256) { throw 'Patched source changed after verification.' }
$activeTasks = @()
Get-ChildItem -LiteralPath (Join-Path $repoDirectory 'backend\note_results') -Filter '*.status.json' | ForEach-Object {
    if ($_.Name -match '^[0-9a-f-]{36}\.status\.json$') {
        $status = Get-Content -LiteralPath $_.FullName -Raw | ConvertFrom-Json
        if ($status.status -notin @('SUCCESS', 'FAILED')) { $activeTasks += @{ task_id = $_.Name; status = $status.status } }
    }
}
if ($activeTasks.Count -ne 0) { throw 'Backend has active tasks; stop aborted.' }
$backendListener = @(Get-NetTCPConnection -LocalPort 8483 -State Listen)
if ($backendListener.Count -ne 1 -or $backendListener[0].OwningProcess -ne 39072) { throw 'Unexpected backend port owner.' }
$backendProcess = Get-CimInstance Win32_Process -Filter 'ProcessId = 39072'
if ($backendProcess.ExecutablePath -ne $expectedChildExe -or $backendProcess.CommandLine -notlike "*$backendEntry*" -or $backendProcess.ParentProcessId -ne 32080) { throw 'Backend child identity mismatch.' }
$backendParent = Get-CimInstance Win32_Process -Filter 'ProcessId = 32080'
if ($backendParent.ExecutablePath -ne $pythonLauncher -or $backendParent.CommandLine -notlike "*$backendEntry*") { throw 'Backend launcher identity mismatch.' }
$saved = Get-Content -LiteralPath (Join-Path $repoDirectory '.local\processes.json') -Raw | ConvertFrom-Json
if ($saved.backend.id -ne 32080 -or $saved.frontend.id -ne 23484) { throw 'Launcher state changed; stop aborted.' }
$frontendListener = @(Get-NetTCPConnection -LocalPort 3015 -State Listen)
$frontendProcess = Get-CimInstance Win32_Process -Filter 'ProcessId = 23484'
if ($frontendListener.Count -ne 1 -or $frontendListener[0].OwningProcess -ne 23484 -or $frontendProcess.CommandLine -notlike "*$frontendEntry*") { throw 'Frontend identity mismatch; launcher reuse cannot be guaranteed.' }
$audit = [ordered]@{
    started_at = (Get-Date).ToString('o')
    status = 'verified_before_stop'
    source_sha256 = $sourceHash
    active_tasks_before = $activeTasks
    old_backend = $backendProcess | Select-Object ProcessId, ParentProcessId, ExecutablePath, CommandLine
    old_backend_launcher = $backendParent | Select-Object ProcessId, ParentProcessId, ExecutablePath, CommandLine
    frontend_before = $frontendProcess | Select-Object ProcessId, ExecutablePath, CommandLine
    startup_script = (Join-Path $repoDirectory 'local-start.ps1')
    startup_script_sha256 = (Get-FileHash -LiteralPath (Join-Path $repoDirectory 'local-start.ps1') -Algorithm SHA256).Hash.ToLowerInvariant()
    startup_arguments = @('-NoBrowser')
    hidden_window = $true
    model_requests = 0
    stopped_process_ids = @()
}
function Save-Audit { $audit | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $auditPath -Encoding UTF8 }
Save-Audit
try {
    Stop-Process -Id 39072 -ErrorAction Stop
    $audit.stopped_process_ids += 39072
    $remainingParent = Get-CimInstance Win32_Process -Filter 'ProcessId = 32080' -ErrorAction SilentlyContinue
    if ($remainingParent) {
        if ($remainingParent.ExecutablePath -ne $pythonLauncher -or $remainingParent.CommandLine -notlike "*$backendEntry*") { throw 'Backend launcher identity changed during stop.' }
        Stop-Process -Id 32080 -ErrorAction Stop
        $audit.stopped_process_ids += 32080
    }
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        if (-not (Get-NetTCPConnection -LocalPort 8483 -State Listen -ErrorAction SilentlyContinue)) { break }
        Start-Sleep -Milliseconds 200
    }
    if (Get-NetTCPConnection -LocalPort 8483 -State Listen -ErrorAction SilentlyContinue) { throw 'Backend port is still occupied after stop.' }
    $audit.status = 'backend_stopped'
    Save-Audit
    $startScript = Join-Path $repoDirectory 'local-start.ps1'
    $launcher = Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $startScript + '"'), '-NoBrowser') -WorkingDirectory $repoDirectory -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $patchDirectory 'restart_launcher.out.log') -RedirectStandardError (Join-Path $patchDirectory 'restart_launcher.err.log')
    $audit.restart_script_process_id = $launcher.Id
    $audit.status = 'startup_script_launched'
    Save-Audit
    $health = $null
    $deadline = (Get-Date).AddSeconds(45)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8483/api/sys_health' -TimeoutSec 2
            $candidate = $response.Content | ConvertFrom-Json
            if ($response.StatusCode -eq 200 -and $candidate.code -eq 0 -and $candidate.data.backend -eq 'ok') { $health = $candidate; break }
        } catch { }
        Start-Sleep -Milliseconds 500
    }
    if (-not $health) { throw 'Backend did not become healthy within the bounded wait.' }
    $newListener = @(Get-NetTCPConnection -LocalPort 8483 -State Listen)
    if ($newListener.Count -ne 1 -or $newListener[0].OwningProcess -eq 39072) { throw 'Backend new listener verification failed.' }
    $newBackend = Get-CimInstance Win32_Process -Filter "ProcessId = $($newListener[0].OwningProcess)"
    if ($newBackend.CommandLine -notlike "*$backendEntry*" -or $newBackend.ExecutablePath -ne $expectedChildExe) { throw 'Restarted backend identity mismatch.' }
    $newFrontend = @(Get-NetTCPConnection -LocalPort 3015 -State Listen)
    if ($newFrontend.Count -ne 1 -or $newFrontend[0].OwningProcess -ne 23484) { throw 'Frontend process changed during backend restart.' }
    $protectedAfter = [ordered]@{}
    foreach ($property in $application.protected_files_before.PSObject.Properties) {
        $protectedAfter[$property.Name] = (Get-FileHash -LiteralPath (Join-Path $repoDirectory $property.Name) -Algorithm SHA256).Hash.ToLowerInvariant()
    }
    $changed = @($application.protected_files_before.PSObject.Properties | Where-Object { $_.Value -ne $protectedAfter[$_.Name] } | ForEach-Object { $_.Name })
    $audit.new_backend = $newBackend | Select-Object ProcessId, ParentProcessId, ExecutablePath, CommandLine, CreationDate
    $audit.health = $health
    $audit.health_checked_at = (Get-Date).ToString('o')
    $audit.frontend_same_pid = $true
    $audit.protected_files_after_restart = $protectedAfter
    $audit.protected_files_changed = $changed
    $audit.protected_files_unchanged = ($changed.Count -eq 0)
    $audit.status = 'healthy'
    $audit.finished_at = (Get-Date).ToString('o')
    Save-Audit
    if ($changed.Count -ne 0) { throw 'Protected file hash changed; inspect audit before resuming model jobs.' }
    [ordered]@{ status = $audit.status; backend_pid = $newBackend.ProcessId; frontend_pid = 23484; frontend_unchanged = $true; protected_files_unchanged = $true; health = $health.data; audit = $auditPath } | ConvertTo-Json -Depth 6
} catch {
    $audit.status = 'failed'
    $audit.error = $_.Exception.Message
    $audit.finished_at = (Get-Date).ToString('o')
    Save-Audit
    throw
}
