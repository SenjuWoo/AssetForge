#requires -Version 5.1
<#
Creates a repo-local virtual environment and verifies the CLI. It writes only
inside this folder, uses a .pth file instead of a network install, and keeps the
previous environment if the new one fails its self-check.

  Install.ps1                  build or rebuild .venv (keeps what the last install chose)
  Install.ps1 -WithImages      also install Pillow and numpy into .venv
  Install.ps1 -WithNodeTools   also install the pinned glTF-Transform and Khronos validator into .tools (npm ci)
  Install.ps1 -AddToPath       also put this checkout's bin folder on the user PATH (cmd, PowerShell and
                               Git Bash then find `assetforge`); kept by later installs, removed by -Uninstall
  Install.ps1 -Rollback        swap .venv with .venv.prev (the environment before the last install)
  Install.ps1 -Uninstall       remove what this installer created inside this folder (and its PATH entry)
  Install.ps1 -Python PATH     build .venv from this interpreter's base Python instead of the one found on PATH
  Install.ps1 -DryRun          print the interpreter and choices an install would use; change nothing
#>
[CmdletBinding()]
param(
    [switch]$Force,
    [switch]$WithImages,
    [switch]$WithNodeTools,
    [switch]$AddToPath,
    [switch]$Rollback,
    [switch]$Uninstall,
    [string]$Python,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Version = (Get-Content -LiteralPath (Join-Path $Root 'VERSION') -Raw).Trim()
$Utf8 = New-Object Text.UTF8Encoding($false)
$venv = Join-Path $Root '.venv'
$stage = Join-Path $Root '.venv.new'
$previous = Join-Path $Root '.venv.prev'
$stateFile = Join-Path $Root 'INSTALLATION.json'
$binDir = Join-Path $Root 'bin'
Write-Host "AssetForge $Version installer"

function Get-UserPathEntries {
    $current = [Environment]::GetEnvironmentVariable('Path', 'User')
    if (-not $current) { return @() }
    return @($current -split ';' | Where-Object { $_ })
}

function Test-SamePath([string]$a, [string]$b) {
    return $a.TrimEnd('\').Equals($b.TrimEnd('\'), [StringComparison]::OrdinalIgnoreCase)
}
Write-Host "root: $Root"

# A Windows program that runs from a folder (an MCP server an AI app keeps open) locks its files, not the folder's name:
# rename first, then delete what can be deleted. What is still in use goes at the next install, or with -Uninstall.
function Remove-Environment([string]$path) {
    if (-not (Test-Path -LiteralPath $path)) { return }
    $aside = Join-Path $Root ('.venv.old-{0}' -f [Guid]::NewGuid().ToString('N').Substring(0, 8))
    if ((Split-Path -Leaf $path) -like '.venv.old-*') { $aside = $path } else { Rename-Item -LiteralPath $path -NewName (Split-Path -Leaf $aside) }
    try { Remove-Item -LiteralPath $aside -Recurse -Force }
    catch { Write-Host ("note: {0} is still used by a running program; the next install removes it." -f (Split-Path -Leaf $aside)) }
}

function Remove-OldEnvironments {
    Get-ChildItem -LiteralPath $Root -Directory -Force -Filter '.venv.old-*' | ForEach-Object { Remove-Environment $_.FullName }
}

if ($Uninstall) {
    # Only what this installer makes. Projects, the audio home and the source stay.
    foreach ($item in $venv, $stage, $previous) {
        if (Test-Path -LiteralPath $item) {
            Remove-Environment $item
            Write-Host "removed $item"
        }
    }
    if (Test-Path -LiteralPath $stateFile) {
        Remove-Item -LiteralPath $stateFile -Force
        Write-Host "removed $stateFile"
    }
    Remove-OldEnvironments
    # .tools also holds folders other installers put there (MCP server venvs
    # registered elsewhere); only the Node tools -WithNodeTools made are removed.
    $tools = Join-Path $Root '.tools'
    if (Test-Path -LiteralPath $tools) {
        foreach ($name in 'node_modules', 'package.json', 'package-lock.json') {
            $item = Join-Path $tools $name
            if (Test-Path -LiteralPath $item) {
                Remove-Item -LiteralPath $item -Recurse -Force
                Write-Host "removed $item"
            }
        }
        $left = @(Get-ChildItem -LiteralPath $tools -Force)
        if ($left.Count -eq 0) {
            Remove-Item -LiteralPath $tools -Force
        } else {
            Write-Host ("kept: {0} (not made by this installer: {1})" -f $tools, (($left | ForEach-Object Name) -join ', '))
        }
    }
    $audio = if ($env:ASSETFORGE_AUDIO_HOME) { $env:ASSETFORGE_AUDIO_HOME } else { Join-Path $HOME '.assetforge' }
    if (Test-Path -LiteralPath $audio) {
        Write-Host "kept: audio runtimes and models in $audio (delete that folder to free the space)"
    }
    $entries = Get-UserPathEntries
    $kept = @($entries | Where-Object { -not (Test-SamePath $_ $binDir) })
    if ($kept.Count -ne $entries.Count) {
        [Environment]::SetEnvironmentVariable('Path', ($kept -join ';'), 'User')
        Write-Host "removed $binDir from the user PATH"
    }
    Write-Host 'Uninstalled. Delete this folder to remove the rest.'
    exit 0
}

if ($Rollback) {
    if (-not (Test-Path -LiteralPath (Join-Path $previous 'Scripts\python.exe'))) {
        throw "No previous environment to roll back to: $previous does not exist."
    }
    $swap = Join-Path $Root '.venv.swap'
    Remove-Environment $swap
    if (Test-Path -LiteralPath $venv) { Rename-Item -LiteralPath $venv -NewName '.venv.swap' }
    Rename-Item -LiteralPath $previous -NewName '.venv'
    if (Test-Path -LiteralPath $swap) { Rename-Item -LiteralPath $swap -NewName '.venv.prev' }
    & (Join-Path $venv 'Scripts\python.exe') -P -m assetforge --version
    if ($LASTEXITCODE -ne 0) { throw 'The restored environment does not start; run Install.ps1 to rebuild it.' }
    Write-Host 'Rolled back to the previous environment (the other one is now .venv.prev).'
    exit 0
}

# What the last install chose is kept, so an update never drops Pillow or the Node tools.
if (Test-Path -LiteralPath $stateFile) {
    try {
        $old = [IO.File]::ReadAllText($stateFile) | ConvertFrom-Json
        if ($old.with_images) { $WithImages = $true }
        if ($old.with_node_tools) { $WithNodeTools = $true }
        if ($old.on_path) { $AddToPath = $true }
    } catch {
        Write-Host "note: $stateFile could not be read; using the switches given."
    }
}
if (-not $WithImages -and (Test-Path -LiteralPath (Join-Path $venv 'Lib\site-packages\PIL'))) {
    $WithImages = $true
}

# Python 3.11+: -Python, then `python`, the `py` launcher and `python3`. The Windows
# Store alias passes Get-Command and then fails to run, so each candidate is run, not
# just found. The venv is built from the candidate's BASE interpreter
# (sys._base_executable), never from another tool's private venv: an agent session
# (Hermes, a conda env, another forge's .venv) can put its own Python first on PATH,
# and a .venv built on top of it breaks when that tool updates or prunes itself.
# Such a private base is used only when no other 3.11+ Python is found.
$minimum = '3.11'
$probeCode = "import os, sys; base = getattr(sys, '_base_executable', '') or sys.executable; base = base if os.path.isfile(base) else sys.executable; print('%d.%d.%d' % sys.version_info[:3]); print(base); print(sys.base_prefix); print(int(os.path.isdir(os.path.join(sys.base_prefix, 'conda-meta')))); raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
$privateMarkers = @('\hermes\', '\.venv', '\venv\', '\envs\', '\environments\', '\.tools\')
$found = @()
$tried = @()
$candidates = @()
if ($Python) { $candidates += , @($Python) }
$candidates += @(@('python'), @('py', '-3'), @('python3'))
foreach ($candidate in $candidates) {
    if (-not (Get-Command $candidate[0] -ErrorAction SilentlyContinue)) { continue }
    $extra = @($candidate | Select-Object -Skip 1)
    $out = $null
    try {
        $out = @(& $candidate[0] @extra -c $probeCode 2>$null)
    } catch { }
    if ($LASTEXITCODE -eq 0 -and $out.Count -ge 4) {
        $base = $out[1].Trim()
        $prefix = $out[2].Trim() + '\'
        $private = ($out[3].Trim() -eq '1') -or [bool]($privateMarkers | Where-Object { $prefix.IndexOf($_, [StringComparison]::OrdinalIgnoreCase) -ge 0 })
        $found += [pscustomobject]@{ Name = ($candidate -join ' '); Version = $out[0].Trim(); Base = $base; Private = $private; Explicit = [bool]($Python -and $candidate[0] -eq $Python) }
        continue
    }
    $tried += ("{0}: {1}" -f ($candidate -join ' '), $(if ($out) { "Python $($out[0]) is older than $minimum" } else { "did not run (exit $LASTEXITCODE)" }))
}
if (-not $found) {
    $detail = if ($tried) { ' Tried: ' + ($tried -join '; ') + '.' } else { ' Neither python nor py is on PATH.' }
    throw "Python $minimum or newer is required.$detail Install it from https://www.python.org/downloads/ and run Install.ps1 again."
}
$chosen = @($found | Where-Object { $_.Explicit }) + @($found | Where-Object { -not $_.Explicit -and -not $_.Private }) + @($found | Where-Object { -not $_.Explicit -and $_.Private }) | Select-Object -First 1
foreach ($item in $found) {
    if ($item.Private -and $item -ne $chosen) { Write-Host ("skipped: {0} -> {1} (a tool's private Python)" -f $item.Name, $item.Base) }
}
if ($chosen.Private -and -not $chosen.Explicit) {
    Write-Host ("note: the only Python 3.11+ found is a tool's private one ({0}); .venv breaks if that tool removes it. Install Python from python.org or pass -Python <path>." -f $chosen.Base)
}
Write-Host ("python: {0} {1} (from {2})" -f $chosen.Base, $chosen.Version, $chosen.Name)
$basePython = $chosen.Base
if ($DryRun) {
    Write-Host ("dry run: would build {0} from {1} (images: {2}, node tools: {3}, PATH: {4}); nothing was changed." -f $venv, $basePython, [bool]$WithImages, [bool]$WithNodeTools, [bool]$AddToPath)
    exit 0
}

Remove-OldEnvironments
Remove-Environment $stage

# No pip of its own: a venv's pip.exe records the folder it was made in, and
# this one is made in .venv.new and renamed. pip still runs as `python -m pip`
# through the system site packages.
& $basePython -m venv $stage --system-site-packages --without-pip
if ($LASTEXITCODE -ne 0) { throw 'Could not create the virtual environment.' }

$stagePython = Join-Path $stage 'Scripts\python.exe'
$pth = Join-Path $stage 'Lib\site-packages\assetforge-src.pth'
# UTF-8 without a byte order mark: Python reads .pth files as UTF-8, and an ASCII
# write would turn a non-English letter in the install path into '?'.
[IO.File]::WriteAllText($pth, (Join-Path $Root 'src') + "`n", $Utf8)

if ($WithImages) {
    # The `images` extra: 10.3 is the oldest Pillow the cut-out and texture
    # recipes work with; numpy drives the bicubic image-lattice warp (without
    # it that recipe falls back to the mesh warp that combs hard ink edges).
    # --ignore-installed: the venv sees the system site packages, and a copy
    # found there would otherwise satisfy pip and leave .venv borrowing it.
    & $stagePython -m pip install --disable-pip-version-check --quiet --ignore-installed "Pillow>=10.3" "numpy>=1.26"
    if ($LASTEXITCODE -ne 0) { throw 'Pillow/numpy installation failed; the previous environment was kept.' }
}

# The gate is the install's own self-check. `doctor` also reads the project around the
# caller's folder, so a broken project there must not fail an install.
$check = & $stagePython -P -m assetforge verify --quick --json
if ($LASTEXITCODE -ne 0) {
    Write-Host $check
    throw 'The staged environment failed its self-check (assetforge verify --quick); the previous environment was kept.'
}
$pythonVersion = (& $stagePython -c "import sys; print(sys.version.split()[0])").Trim()

if (Test-Path -LiteralPath $venv) {
    Remove-Environment $previous
    Rename-Item -LiteralPath $venv -NewName '.venv.prev'
}
try {
    Rename-Item -LiteralPath $stage -NewName '.venv'
} catch {
    if ((Test-Path -LiteralPath $previous) -and -not (Test-Path -LiteralPath $venv)) {
        Rename-Item -LiteralPath $previous -NewName '.venv'
    }
    throw 'Could not activate the staged environment; the previous environment was restored.'
}
# The activate scripts and pyvenv.cfg were written for .venv.new; point them at .venv.
foreach ($name in 'pyvenv.cfg', 'Scripts\activate', 'Scripts\activate.bat', 'Scripts\activate.fish') {
    $file = Join-Path $venv $name
    if (Test-Path -LiteralPath $file) {
        $text = [IO.File]::ReadAllText($file).Replace($stage, $venv).Replace('.venv.new', '.venv')
        [IO.File]::WriteAllText($file, $text, $Utf8)
    }
}

if ($WithNodeTools) {
    # Exact versions with integrity hashes from node-tools/package-lock.json.
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        throw 'Node.js (npm) is required for -WithNodeTools: install Node.js 20 or newer. The Python environment is installed.'
    }
    $tools = Join-Path $Root '.tools'
    New-Item -ItemType Directory -Force -Path $tools | Out-Null
    foreach ($name in 'package.json', 'package-lock.json') {
        Copy-Item -LiteralPath (Join-Path $Root "node-tools\$name") -Destination (Join-Path $tools $name) -Force
    }
    & npm ci --prefix $tools --no-audit --no-fund --loglevel=error
    if ($LASTEXITCODE -ne 0) { throw 'npm ci failed for .tools; the Python environment is installed.' }
}

if ($AddToPath) {
    if (-not (Test-Path -LiteralPath (Join-Path $binDir 'assetforge.cmd'))) {
        throw "-AddToPath: $binDir\assetforge.cmd is missing from this checkout; the Python environment is installed."
    }
    $entries = Get-UserPathEntries
    if (-not ($entries | Where-Object { Test-SamePath $_ $binDir })) {
        [Environment]::SetEnvironmentVariable('Path', ((@($entries) + $binDir) -join ';'), 'User')
        Write-Host "added $binDir to the user PATH (new terminals see it; this one does not)"
    } else {
        Write-Host "PATH: $binDir is already on the user PATH"
    }
    # Verify the launcher this PATH entry exposes, not just the venv.
    $probe = & (Join-Path $binDir 'assetforge.cmd') --version
    if ($LASTEXITCODE -ne 0) { throw "bin\assetforge.cmd --version failed (exit $LASTEXITCODE)" }
    Write-Host "PATH launcher: $probe"
}

$state = [ordered]@{
    version         = $Version
    python          = $pythonVersion
    python_path     = $basePython
    installed       = (Get-Date).ToString('o')
    with_images     = [bool]$WithImages
    with_node_tools = [bool]$WithNodeTools
    on_path         = [bool]$AddToPath
}
[IO.File]::WriteAllText($stateFile, ($state | ConvertTo-Json) + "`n", $Utf8)

Write-Host "Installed AssetForge $Version."
Write-Host "Run: $Root\assetforge.cmd doctor"
