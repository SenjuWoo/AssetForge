#requires -Version 5.1
<#
Updates AssetForge, then rebuilds the environment with Install.ps1 (which keeps
the previous one as .venv.prev and remembers Pillow and the Node tools).

A Git checkout is updated with --ff-only: a dirty or diverged tree stops the
update before anything is changed.

A release-zip install downloads the latest release, checks its SHA-256 against
the release's SHA256SUMS, and replaces the shipped files. Projects, .venv,
.tools and INSTALLATION.json are not touched.

  Update.ps1 -Check    report whether an update exists; change nothing
#>
[CmdletBinding()]
param([switch]$Check)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = 'SenjuWoo/AssetForge'

if (Test-Path -LiteralPath (Join-Path $Root '.git')) {
    $git = Get-Command git -ErrorAction SilentlyContinue
    if (-not $git) { throw 'git is required to update a checkout.' }

    & git -C $Root fetch --all --tags --prune --quiet
    if ($LASTEXITCODE -ne 0) { throw 'git fetch failed; nothing was changed.' }

    if ($Check) {
        & git -C $Root status -sb
        Write-Host 'Checked only. Re-run without -Check to update.'
        exit 0
    }

    $dirty = & git -C $Root status --porcelain --untracked-files=no
    if ($dirty) {
        Write-Host $dirty
        throw 'The checkout has uncommitted changes; commit or stash them first. Nothing was changed.'
    }

    & git -C $Root pull --ff-only --quiet
    if ($LASTEXITCODE -ne 0) { throw 'Update was not fast-forward; the working tree was left unchanged.' }

    & (Join-Path $Root 'Install.ps1')
    exit $LASTEXITCODE
}

# Release-zip install.
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$current = (Get-Content -LiteralPath (Join-Path $Root 'VERSION') -Raw).Trim()
$headers = @{ 'User-Agent' = 'AssetForge-Update'; 'Accept' = 'application/vnd.github+json' }
try {
    $release = Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/latest" -Headers $headers
} catch {
    throw "Could not read the latest release of $Repo ($($_.Exception.Message)). Nothing was changed."
}
$latest = ([string]$release.tag_name).TrimStart('v')
if ([version]$latest -le [version]$current) {
    Write-Host "AssetForge $current is the latest release."
    exit 0
}
Write-Host "AssetForge $current is installed; $latest is available."
if ($Check) {
    Write-Host 'Checked only. Re-run without -Check to update.'
    exit 0
}

$zipAsset = $release.assets | Where-Object { $_.name -eq "AssetForge-$latest.zip" } | Select-Object -First 1
if (-not $zipAsset) { throw "Release v$latest has no AssetForge-$latest.zip asset. Nothing was changed." }
$sumAsset = $release.assets | Where-Object { $_.name -eq 'SHA256SUMS' } | Select-Object -First 1

$work = Join-Path ([IO.Path]::GetTempPath()) ("assetforge-update-" + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $work | Out-Null
try {
    $zip = Join-Path $work $zipAsset.name
    Invoke-WebRequest -Uri $zipAsset.browser_download_url -OutFile $zip -Headers $headers -UseBasicParsing
    $actual = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
    $expected = $null
    if ($sumAsset) {
        $sums = Join-Path $work 'SHA256SUMS'
        Invoke-WebRequest -Uri $sumAsset.browser_download_url -OutFile $sums -Headers $headers -UseBasicParsing
        foreach ($line in [IO.File]::ReadAllLines($sums)) {
            $parts = $line -split '\s+', 2
            if ($parts.Count -eq 2 -and $parts[1].Trim().TrimStart('*') -eq $zipAsset.name) { $expected = $parts[0].ToLowerInvariant() }
        }
    } elseif ($zipAsset.digest) {
        # Releases before 0.11.0 have no SHA256SUMS; GitHub records the asset digest.
        $expected = ([string]$zipAsset.digest).Replace('sha256:', '').ToLowerInvariant()
    }
    if (-not $expected) { throw "No checksum is published for $($zipAsset.name). Nothing was changed." }
    if ($actual -ne $expected) { throw "Checksum mismatch for $($zipAsset.name): expected $expected, got $actual. Nothing was changed." }

    $unpacked = Join-Path $work 'unpacked'
    Expand-Archive -LiteralPath $zip -DestinationPath $unpacked
    $source = Join-Path $unpacked "AssetForge-$latest"
    if (-not (Test-Path -LiteralPath (Join-Path $source 'src\assetforge\__init__.py'))) {
        throw "The archive does not look like AssetForge (no src\assetforge). Nothing was changed."
    }
    # Shipped folders are replaced whole, so a file removed upstream does not linger.
    # Top-level files are overwritten. Nothing else in this folder is touched.
    # Everything above was read-only; from here an interruption leaves a mixed tree,
    # and running Update.ps1 again finishes it.
    Write-Host "Replacing the shipped files with $latest..."
    foreach ($entry in Get-ChildItem -LiteralPath $source -Force) {
        $target = Join-Path $Root $entry.Name
        if ($entry.PSIsContainer) {
            if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Recurse -Force }
            Copy-Item -LiteralPath $entry.FullName -Destination $target -Recurse -Force
        } else {
            Copy-Item -LiteralPath $entry.FullName -Destination $target -Force
        }
    }
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}

& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root 'Install.ps1')
exit $LASTEXITCODE
