<#
  run.ps1 - pintu masuk Studio Konten Otomatis di Windows.

  Contoh:
    .\run.ps1 -Mode demo
    .\run.ps1 -Mode render -Job 2026-12-09-abc123 -Format 9:16
    .\run.ps1 -Mode schedule
    .\run.ps1 -Mode bot
    .\run.ps1 -Mode doctor
#>
param(
    [ValidateSet("demo", "render", "schedule", "bot", "doctor", "status", "selftest")]
    [string]$Mode = "status",
    [string]$Job = "",
    [ValidateSet("9:16", "16:9", "both")]
    [string]$Format = "both",
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
$env:STUDIO_HOME = $Root

$LogDir = Join-Path $Root "logs"
if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir | Out-Null }
$Stamp = Get-Date -Format "yyyyMMdd"
$LogFile = Join-Path $LogDir ("run-" + $Stamp + ".log")

# Cari Python: py launcher dulu, lalu python.
$Python = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    $Python = @("py", "-3")
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $Python = @("python")
} else {
    Write-Error "Python 3.11+ tidak ditemukan. Pasang dari https://www.python.org/downloads/"
    exit 1
}

$ArgsList = @("-m", "studio")
switch ($Mode) {
    "demo"     { $ArgsList += @("demo") }
    "render"   {
        if (-not $Job) { Write-Error "Mode render butuh -Job <id>"; exit 1 }
        $ArgsList += @("render", "--job", $Job, "--format", $Format)
        if ($Force) { $ArgsList += "--force" }
    }
    "schedule" { $ArgsList += @("schedule") }
    "bot"      { $ArgsList += @("bot") }
    "doctor"   { $ArgsList += @("doctor") }
    "selftest" { $ArgsList += @("doctor") }
    default    { $ArgsList += @("status") }
}

"=== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') mode=$Mode ===" | Tee-Object -FilePath $LogFile -Append
$first, $rest = $Python[0], $Python[1..($Python.Count - 1)]
& $first @rest @ArgsList 2>&1 | Tee-Object -FilePath $LogFile -Append
$code = $LASTEXITCODE
"=== selesai exit=$code ===" | Tee-Object -FilePath $LogFile -Append
exit $code
