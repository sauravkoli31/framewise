$ErrorActionPreference = "Continue"

$Run = "F:\Framewise\run"
foreach ($name in @("caddy", "worker", "api")) {
    $pidFile = Join-Path $Run "$name.pid"
    if (Test-Path $pidFile) {
        $processId = Get-Content $pidFile -ErrorAction SilentlyContinue
        if ($processId) {
            Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
        }
        Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
    }
}

$PgCtl = "F:\Framewise\postgres\17\bin\pg_ctl.exe"
$PgData = "F:\Framewise\postgres\data"
if ((Test-Path $PgCtl) -and (Test-Path (Join-Path $PgData "PG_VERSION"))) {
    & $PgCtl -D $PgData stop -m fast 2>$null
}
