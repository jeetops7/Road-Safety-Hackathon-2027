# Build dist/Road-Safety-Hackathon-2027.zip from the committed HEAD (tracked files only).
# git archive never includes .venv, .cache, .env or anything untracked, so uncommitted work is NOT in the ZIP.
#
#   powershell -ExecutionPolicy Bypass -File scripts\package.ps1
#
$ErrorActionPreference = 'Stop'
$root = (git rev-parse --show-toplevel).Trim()
Set-Location $root
$name = 'Road-Safety-Hackathon-2027'
$dist = Join-Path $root 'dist'
$zip = Join-Path $dist "$name.zip"
New-Item -ItemType Directory -Force -Path $dist | Out-Null
if (Test-Path $zip) { Remove-Item $zip -Force }

$dirty = git status --porcelain
if ($dirty) { Write-Warning 'There are uncommitted changes; they are NOT in the ZIP (it is built from HEAD).' }

git archive --format=zip --prefix="$name/" -o $zip HEAD
if ($LASTEXITCODE -ne 0) { throw 'git archive failed' }

$commit = (git rev-parse --short HEAD).Trim()
$branch = (git rev-parse --abbrev-ref HEAD).Trim()
$sizeMB = [math]::Round((Get-Item $zip).Length / 1MB, 2)
Write-Output "ZIP: $zip"
Write-Output "Built from $branch @ $commit, size $sizeMB MB"

Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [System.IO.Compression.ZipFile]::OpenRead($zip)
try {
    $top = $archive.Entries | ForEach-Object {
        $rest = $_.FullName.Substring($name.Length + 1)
        if ($rest) { ($rest -split '/')[0] + $(if ($rest.Contains('/')) { '/' } else { '' }) }
    } | Where-Object { $_ } | Sort-Object -Unique
    Write-Output "Top-level contents of $name/ ($($archive.Entries.Count) entries):"
    $top | ForEach-Object { Write-Output "  $_" }
    $bad = $archive.Entries | Where-Object { $_.FullName -match '/(\.venv|\.cache|\.pytest_cache|__pycache__)/|/\.env$' }
    if ($bad) { throw "ZIP contains files that must not ship: $($bad[0].FullName)" }
} finally { $archive.Dispose() }
