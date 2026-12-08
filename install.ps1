# principal-engineer installer for Windows PowerShell 5.1+ and PowerShell 7.
#
#   irm https://raw.githubusercontent.com/thfallentwo/principal-engineer-kit/main/install.ps1 | iex
#
# What it does: finds Python 3.10+, installs pipx for the current user if missing, installs or
# upgrades principal-engineer with pipx, then runs `principal install`, which lists every file it
# will change and asks before writing. Nothing needs administrator rights.
# Options (set before running): $env:PRINCIPAL_INSTALL_ARGS = "--scope project" passes flags to
# `principal install`, for example "--scope project --yes".

# Native tools write warnings to stderr; with "Stop" Windows PowerShell 5.1 would turn those into
# terminating errors, so every native call checks $LASTEXITCODE instead.
$ErrorActionPreference = "Continue"

function Write-Step([string]$text) { Write-Host "==> $text" -ForegroundColor Cyan }

function Stop-Install([string]$text) {
    Write-Host "error: $text" -ForegroundColor Red
    # `exit` would close the window of a user who ran this through `irm | iex`.
    throw "principal-engineer install stopped."
}

function Find-Python {
    # `py` is the Python launcher; `python` may be the Microsoft Store stub, which prints nothing useful.
    foreach ($spec in @("py -3", "python", "python3")) {
        $candidate = [string[]]($spec -split " ")
        $exe = $candidate[0]
        if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
        $pyArgs = @($candidate | Select-Object -Skip 1)
        try {
            $ver = & $exe @pyArgs -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        } catch { continue }
        if ($LASTEXITCODE -ne 0 -or -not $ver) { continue }
        $parts = "$ver".Trim().Split(".")
        if ([int]$parts[0] -gt 3 -or ([int]$parts[0] -eq 3 -and [int]$parts[1] -ge 10)) {
            return ,$candidate
        }
    }
    return $null
}

function Invoke-Python([string[]]$py, [string[]]$rest) {
    $exe = $py[0]
    $pre = @($py | Select-Object -Skip 1)
    & $exe @pre @rest
    if ($LASTEXITCODE -ne 0) { Stop-Install "command failed: $exe $($pre + $rest -join ' ')" }
}

Write-Step "Looking for Python 3.10 or newer"
$py = Find-Python
if (-not $py) {
    Stop-Install "Python 3.10+ was not found. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), open a new PowerShell window and run this command again."
}
Write-Host "    using: $($py -join ' ')"

$pre = @($py | Select-Object -Skip 1)
& $py[0] @pre -m pipx --version *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Step "Installing pipx for the current user"
    Invoke-Python $py @("-m", "pip", "install", "--user", "--quiet", "--disable-pip-version-check", "pipx")
}

Write-Step "Installing principal-engineer"
$listed = & $py[0] @pre -m pipx list --short 2>$null
if ($LASTEXITCODE -eq 0 -and ($listed -match "^principal-engineer ")) {
    Invoke-Python $py @("-m", "pipx", "upgrade", "principal-engineer")
} else {
    Invoke-Python $py @("-m", "pipx", "install", "principal-engineer")
}
Invoke-Python $py @("-m", "pipx", "ensurepath")

$binDir = (& $py[0] @pre -m pipx environment --value PIPX_BIN_DIR).Trim()
$principal = Join-Path $binDir "principal.exe"
if (-not (Test-Path $principal)) { Stop-Install "principal.exe not found in $binDir" }

Write-Step "Running principal install (it shows the changes and asks before writing)"
$extra = @()
if ($env:PRINCIPAL_INSTALL_ARGS) { $extra = $env:PRINCIPAL_INSTALL_ARGS -split "\s+" | Where-Object { $_ } }
if ([Console]::IsInputRedirected -and -not ($extra | Where-Object { $_ -in @("--yes", "-y", "--dry-run") })) {
    # `principal install` only asks when it has a console; never write configs unasked.
    Stop-Install "no console to ask for confirmation; set `$env:PRINCIPAL_INSTALL_ARGS = '--yes' (or '--dry-run') to run unattended."
}
& $principal install @extra
if ($LASTEXITCODE -ne 0) { Stop-Install "principal install failed" }

Write-Host ""
Write-Host "Done. Open a new terminal to use the 'principal' command (try: principal doctor)." -ForegroundColor Green
Write-Host "Codex users: start codex, open /hooks and trust the principal hooks once; until then Codex skips them."
