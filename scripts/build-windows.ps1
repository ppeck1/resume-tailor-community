param(
    [string] $Python = ".\.venv\Scripts\python.exe",
    [string] $DistPath = "dist"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $root
try {
    $dist = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($DistPath)
    $work = Join-Path $root "build\windows-app"
    New-Item -ItemType Directory -Path $dist, $work -Force | Out-Null
    $options = @(
        "-m", "PyInstaller", "--noconfirm", "--onefile", "--console", "--noupx",
        "--name", "ResumeTailor", "--distpath", $dist, "--workpath", $work, "--specpath", $work,
        "--paths", (Join-Path $root "src"), "--collect-data", "resume_tailor",
        "--copy-metadata", "pypdf", "--copy-metadata", "python-docx", "--copy-metadata", "reportlab",
        (Join-Path $PSScriptRoot "windows_entry.py")
    )
    & $Python @options
    if ($LASTEXITCODE -ne 0) { throw "The Windows build failed." }

    & $Python (Join-Path $PSScriptRoot "third_party_notices.py") (Join-Path $dist "THIRD-PARTY-NOTICES.txt")
    if ($LASTEXITCODE -ne 0) { throw "Could not collect the third-party notices." }
    Copy-Item -LiteralPath (Join-Path $root "LICENSE") -Destination (Join-Path $dist "LICENSE.txt")

    Get-Item -LiteralPath (Join-Path $dist "ResumeTailor.exe"), (Join-Path $dist "LICENSE.txt"), (Join-Path $dist "THIRD-PARTY-NOTICES.txt") |
        Select-Object Name, Length
} finally {
    Pop-Location
}
