$ErrorActionPreference = 'Stop'
$patchDirectory = $PSScriptRoot
$repoDirectory = 'C:\works\BiliNote'
$backendEntry = Join-Path $repoDirectory 'backend\main.py'
$frontendEntry = Join-Path $repoDirectory 'BillNote_frontend\node_modules\vite\bin\vite.js'
$pythonLauncher = Join-Path $repoDirectory '.venv\Scripts\python.exe'
$expectedChildExe = 'C:\Users\mika_\AppData\Roaming\uv\python\cpython-3.11-windows-x86_64-none\python.exe'
$auditPath = Join-Path $patchDirectory 'restart.json'
if (Test-Path -LiteralPath $auditPath) { throw 'Restart already recorded; inspect before retrying.' }
$application = Get-Content -LiteralPath (Join-Path $patchDirectory 'application.json') -Raw | ConvertFrom-Json
if ($application.status -ne 'applied_tests_passed' -or -not $application.protected_files_unchanged) { throw 'Patch and tests are not verified.' }
foreach ($entry in $application.source_files) {
    $actualHash = (Get-FileHash -LiteralPath $entry.source_path -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualHash -ne $entry.applied_sha256) { throw 'Applied source changed after tests.' }
}
$activeTasks = @()
Get-ChildItem -LiteralPath (Join-Path $repoDirectory 'backend\note_results') -Filter '*.status.json' | ForEach-Object {
    if ($_.Name -match '^[0-9a-f-]{36}\.status\.json$') {
        $status = Get-Content -LiteralPath $_.FullName -Raw | ConvertFrom-Json
        if ($status.status -notin @('SUCCESS', 'FAILED')) { $activeTasks += @{task_id = $_.Name; status = $status.status} }
    }
}
if ($activeTasks.Count -ne 0) { throw 'Backend has active tasks; stop aborted.' }
$backendListener = @(Get-NetTCPConnection -LocalPort 8483 -State Listen)
if ($backendListener.Count -ne 1 -or $backendListener[0].OwningProcess -ne 37716) { throw 'Unexpected backend port owner.' }
$backendProcess = Get-CimInstance Win32_Process -Filter 'ProcessId = 37716'
$backendParent = Get-CimInstance Win32_Process -Filter 'ProcessId = 35196'
if ($backendProcess.ExecutablePath -ne $expectedChildExe -or $backendProcess.CommandLine -notlike "*$backendEntry*" -or $backendProcess.ParentProcessId -ne 35196) { throw 'Backend child identity mismatch.' }
if ($backendParent.ExecutablePath -ne $pythonLauncher -or $backendParent.CommandLine -notlike "*$backendEntry*") { throw 'Backend launcher identity mismatch.' }
$saved = Get-Content -LiteralPath (Join-Path $repoDirectory '.local\processes.json') -Raw | ConvertFrom-Json
if ($saved.backend.id -ne 35196 -or $saved.frontend.id -ne 23484) { throw 'Saved launcher identities changed.' }
$frontendListener = @(Get-NetTCPConnection -LocalPort 3015 -State Listen)
$frontendProcess = Get-CimInstance Win32_Process -Filter 'ProcessId = 23484'
if ($frontendListener.Count -ne 1 -or $frontendListener[0].OwningProcess -ne 23484 -or $frontendProcess.CommandLine -notlike "*$frontendEntry*") { throw 'Frontend identity mismatch.' }
$audit = [ordered]@{
    started_at = (Get-Date).ToString('o')
    status = 'verified_before_stop'
    active_tasks_before = $activeTasks
    old_backend = $backendProcess | Select-Object ProcessId,ParentProcessId,ExecutablePath,CommandLine,CreationDate
    old_backend_launcher = $backendParent | Select-Object ProcessId,ParentProcessId,ExecutablePath,CommandLine,CreationDate
    frontend_before = $frontendProcess | Select-Object ProcessId,ExecutablePath,CommandLine,CreationDate
    startup_script = (Join-Path $repoDirectory 'local-start.ps1')
    startup_script_sha256 = (Get-FileHash -LiteralPath (Join-Path $repoDirectory 'local-start.ps1') -Algorithm SHA256).Hash.ToLowerInvariant()
    startup_arguments = @('-NoBrowser')
    hidden_window = $true
    stopped_process_ids = @()
    model_requests = 0
}
function Save-Audit { $audit | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $auditPath -Encoding UTF8 }
Save-Audit
try {
    Stop-Process -Id 37716 -ErrorAction Stop
    $audit.stopped_process_ids += 37716
    $remainingParent = Get-CimInstance Win32_Process -Filter 'ProcessId = 35196' -ErrorAction SilentlyContinue
    if ($remainingParent) {
        if ($remainingParent.ExecutablePath -ne $pythonLauncher -or $remainingParent.CommandLine -notlike "*$backendEntry*") { throw 'Backend launcher identity changed while stopping.' }
        Stop-Process -Id 35196 -ErrorAction Stop
        $audit.stopped_process_ids += 35196
    }
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        if (-not (Get-NetTCPConnection -LocalPort 8483 -State Listen -ErrorAction SilentlyContinue)) { break }
        Start-Sleep -Milliseconds 200
    }
    if (Get-NetTCPConnection -LocalPort 8483 -State Listen -ErrorAction SilentlyContinue) { throw 'Backend port still occupied.' }
    $audit.status = 'backend_stopped'
    Save-Audit
    $startScript = Join-Path $repoDirectory 'local-start.ps1'
    $launcher = Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',('"' + $startScript + '"'),'-NoBrowser') -WorkingDirectory $repoDirectory -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $patchDirectory 'restart_launcher.out.log') -RedirectStandardError (Join-Path $patchDirectory 'restart_launcher.err.log')
    $audit.restart_script_process_id = $launcher.Id
    $audit.status = 'startup_script_launched'
    Save-Audit
    $health = $null
    $deadline = (Get-Date).AddSeconds(45)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8483/api/sys_health' -TimeoutSec 2
            $candidate = $response.Content | ConvertFrom-Json
            if ($response.StatusCode -eq 200 -and $candidate.code -eq 0 -and $candidate.data.backend -eq 'ok' -and $candidate.data.db -eq 'ok' -and $candidate.data.ffmpeg -eq 'ok') { $health = $candidate; break }
        } catch { }
        Start-Sleep -Milliseconds 500
    }
    if (-not $health) { throw 'Backend health timeout.' }
    if ($health.data.whisper_model.size -ne 'small' -or $health.data.whisper_model.type -ne 'fast-whisper') { throw 'Unexpected ASR configuration after restart.' }
    $newListener = @(Get-NetTCPConnection -LocalPort 8483 -State Listen)
    if ($newListener.Count -ne 1 -or $newListener[0].OwningProcess -eq 37716) { throw 'New backend listener verification failed.' }
    $newBackend = Get-CimInstance Win32_Process -Filter "ProcessId = $($newListener[0].OwningProcess)"
    if ($newBackend.ExecutablePath -ne $expectedChildExe -or $newBackend.CommandLine -notlike "*$backendEntry*") { throw 'New backend identity mismatch.' }
    $newFrontendListener = @(Get-NetTCPConnection -LocalPort 3015 -State Listen)
    $newFrontend = Get-CimInstance Win32_Process -Filter 'ProcessId = 23484'
    if ($newFrontendListener.Count -ne 1 -or $newFrontendListener[0].OwningProcess -ne 23484 -or $newFrontend.CreationDate -ne $frontendProcess.CreationDate -or $newFrontend.CommandLine -ne $frontendProcess.CommandLine) { throw 'Frontend changed during restart.' }
    $hashResult = & $pythonLauncher -B -X utf8 (Join-Path $patchDirectory 'verify_after_restart.py')
    if ($LASTEXITCODE -ne 0) { throw 'Protected hash verification failed; see protected_files_after_restart.json.' }
    $audit.new_backend = $newBackend | Select-Object ProcessId,ParentProcessId,ExecutablePath,CommandLine,CreationDate
    $audit.health_http_status = 200
    $audit.health = $health
    $audit.frontend_same_pid_and_creation_time = $true
    $audit.frontend_pid = 23484
    $audit.hash_verification = $hashResult | ConvertFrom-Json
    $audit.protected_files_unchanged = $true
    $audit.status = 'healthy'
    $audit.finished_at = (Get-Date).ToString('o')
    Save-Audit
    [ordered]@{status='healthy'; backend_pid=$newBackend.ProcessId; frontend_pid=23484; frontend_unchanged=$true; protected_files_unchanged=$true; whisper_model=$health.data.whisper_model; audit=$auditPath} | ConvertTo-Json -Depth 5
} catch {
    $audit.status = 'failed'
    $audit.error = $_.Exception.Message
    $audit.finished_at = (Get-Date).ToString('o')
    Save-Audit
    throw
}
