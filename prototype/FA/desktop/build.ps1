param(
    [Parameter(Mandatory = $true)] [string] $Python,
    [Parameter(Mandatory = $true)] [string] $Destination
)

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$destinationFull = [System.IO.Path]::GetFullPath($Destination)
if (Test-Path -LiteralPath $destinationFull) {
    throw "Choose a new build directory: $destinationFull"
}
New-Item -ItemType Directory -Path $destinationFull | Out-Null
$compiler = Join-Path $framework 'csc.exe'
$sources = Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs' -File | Select-Object -ExpandProperty FullName
$references = 'System.dll','System.Core.dll','System.Windows.Forms.dll','System.Drawing.dll','System.Web.Extensions.dll' |
    ForEach-Object { '/reference:' + (Join-Path $framework $_) }
& $compiler '/nologo' '/codepage:65001' '/target:winexe' '/platform:x64' '/optimize+' ('/win32manifest:' + (Join-Path $PSScriptRoot 'app.manifest')) ('/out:' + (Join-Path $destinationFull 'DrHouse.exe')) @references @sources
if ($LASTEXITCODE -ne 0) { throw 'Desktop compilation failed' }
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'app.config') -Destination (Join-Path $destinationFull 'DrHouse.exe.config')

foreach ($name in 'dr_house','demo') {
    $target = Join-Path $destinationFull $name
    New-Item -ItemType Directory -Path $target | Out-Null
    Get-ChildItem -LiteralPath (Join-Path $project $name) -File |
        Copy-Item -Destination $target
}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'WINDOWS.txt') -Destination (Join-Path $destinationFull 'README-Windows.txt')
$runtime = Join-Path $destinationFull 'runtime'
& $Python -B (Join-Path $PSScriptRoot 'bundle_python.py') $runtime
if ($LASTEXITCODE -ne 0) { throw 'Python runtime bundle failed' }
Write-Output $destinationFull
