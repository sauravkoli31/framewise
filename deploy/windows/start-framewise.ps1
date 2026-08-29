$ErrorActionPreference = "Stop"

$Root = "F:\Framewise"
$Backend = Join-Path $Root "app\backend"
$Python = Join-Path $Root "venv\Scripts\python.exe"
$Caddy = Join-Path $Root "bin\caddy.exe"
$Caddyfile = Join-Path $Root "Caddyfile"
$Logs = Join-Path $Root "logs"
$Run = Join-Path $Root "run"
$Temp = Join-Path $Root "tmp"
$Cache = Join-Path $Root "cache"
$PgBin = Join-Path $Root "postgres\17\bin"
$PgData = Join-Path $Root "postgres\data"

New-Item -ItemType Directory -Force -Path $Logs, $Run, $Temp, $Cache | Out-Null

& (Join-Path $Root "stop-framewise.ps1")

# Export backend/.env into this process because worker tuning settings are read
# directly from the environment rather than by pydantic-settings.
Get-Content (Join-Path $Backend ".env") | ForEach-Object {
    $line = $_.Trim()
    if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
        $pair = $line.Split("=", 2)
        [Environment]::SetEnvironmentVariable($pair[0], $pair[1], "Process")
    }
}

# Keep process-generated caches/temp files on F:. Model weights use the
# application-scoped FRAMEWISE_MODEL_ROOT setting from backend/.env.
$env:TEMP = $Temp
$env:TMP = $Temp
$env:MPLCONFIGDIR = Join-Path $Cache "matplotlib"
New-Item -ItemType Directory -Force -Path $env:MPLCONFIGDIR | Out-Null

# Start the loopback-only database first and migrate before application startup.
& (Join-Path $PgBin "pg_ctl.exe") -D $PgData -l (Join-Path $Logs "postgres.log") start 2>$null
for ($attempt = 0; $attempt -lt 60; $attempt++) {
    & (Join-Path $PgBin "pg_isready.exe") -h 127.0.0.1 -p 5432 | Out-Null
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep -Seconds 1
}
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL did not become ready within 60 seconds" }
& $Python -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw "Database migration failed" }

# Reuse the CUDA/cuDNN runtime already proven by the previous Windows ML
# service while the application itself runs from the isolated F: environment.
$NvidiaRoot = "C:\Users\Nasas\anaconda3\envs\framewise-ml\Lib\site-packages\nvidia"
$env:PATH = @(
    (Join-Path $NvidiaRoot "cudnn\bin")
    (Join-Path $NvidiaRoot "cublas\bin")
    (Join-Path $NvidiaRoot "cuda_nvrtc\bin")
    (Join-Path $env:CUDA_PATH "bin")
    $env:PATH
) -join ";"

function Start-FramewiseProcess {
    param(
        [string]$Name,
        [string]$FilePath,
        [string[]]$ArgumentList,
        [string]$WorkingDirectory
    )

    $process = Start-Process `
        -FilePath $FilePath `
        -ArgumentList $ArgumentList `
        -WorkingDirectory $WorkingDirectory `
        -RedirectStandardOutput (Join-Path $Logs "$Name.out.log") `
        -RedirectStandardError (Join-Path $Logs "$Name.err.log") `
        -WindowStyle Hidden `
        -PassThru
    Set-Content -Path (Join-Path $Run "$Name.pid") -Value $process.Id
    return $process
}

$ApiProcess = Start-FramewiseProcess `
    -Name "api" `
    -FilePath $Python `
    -ArgumentList @("-m", "uvicorn", "framewise.api.app:create_app", "--factory", "--host", "127.0.0.1", "--port", "8000") `
    -WorkingDirectory $Backend

$WorkerProcess = Start-FramewiseProcess `
    -Name "worker" `
    -FilePath $Python `
    -ArgumentList @("-m", "framewise.worker") `
    -WorkingDirectory $Backend

# Scope Windows profile redirection to Caddy only, after the API and worker
# have already inherited the real user profile. This keeps Caddy's internal CA,
# certificates, and state on F: without affecting application credentials.
$env:APPDATA = Join-Path $Root "caddy\appdata"
$env:LOCALAPPDATA = Join-Path $Root "caddy\localappdata"
New-Item -ItemType Directory -Force -Path $env:APPDATA, $env:LOCALAPPDATA | Out-Null

$CaddyProcess = Start-FramewiseProcess `
    -Name "caddy" `
    -FilePath $Caddy `
    -ArgumentList @("run", "--config", $Caddyfile) `
    -WorkingDirectory $Root

# Keep the scheduled task alive. Launching this script directly through an SSH
# session allows Windows to tear down detached children when that session ends;
# the persistent task owns them until logoff/shutdown or an explicit stop.
Wait-Process -Id $ApiProcess.Id, $WorkerProcess.Id, $CaddyProcess.Id
