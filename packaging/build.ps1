param(
    [string]$CertificatePath,
    [string]$PayloadPath,
    [string]$WorkPath,
    [string]$DistPath,
    [switch]$Unsigned
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$work = if ($WorkPath) { $WorkPath } else { Join-Path $root 'build' }
$dist = if ($DistPath) { $DistPath } else { Join-Path $root 'dist' }
if (-not [IO.Path]::IsPathRooted($work)) { $work = Join-Path $root $work }
if (-not [IO.Path]::IsPathRooted($dist)) { $dist = Join-Path $root $dist }
$work = [IO.Path]::GetFullPath($work)
$dist = [IO.Path]::GetFullPath($dist)
$staging = Join-Path $work 'installer'
$python = Join-Path $root '.venv\Scripts\python.exe'
if ($Unsigned) { $CertificatePath = $null }
elseif (-not $CertificatePath) {
    $localCertificate = Join-Path $root 'PointLabStudio-Signing\wenlin.cer'
    if (Test-Path -LiteralPath $localCertificate) { $CertificatePath = $localCertificate }
}
if ($CertificatePath) { $CertificatePath = (Resolve-Path -LiteralPath $CertificatePath).Path }
New-Item -ItemType Directory -Path $work,(Join-Path $work 'temp') -Force | Out-Null
$oldTemp, $oldTmp, $oldConfig, $oldGpu = $env:TEMP, $env:TMP, $env:PYINSTALLER_CONFIG_DIR, $env:PYGFX_DATA_DIR
Push-Location $root
try {
    $env:TEMP = $env:TMP = Join-Path $work 'temp'
    $env:PYINSTALLER_CONFIG_DIR = Join-Path $work 'pyinstaller-cache'
    $env:PYGFX_DATA_DIR = Join-Path $work 'pygfx'
    New-Item -ItemType Directory -Path $env:PYGFX_DATA_DIR -Force | Out-Null
    if (-not $PayloadPath) {
        & $python -B -m PyInstaller --noconfirm --clean --workpath (Join-Path $work 'pyinstaller') --distpath (Join-Path $work 'payload') (Join-Path $PSScriptRoot 'PointLabStudio.spec')
        if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }
        $PayloadPath = Join-Path $work 'payload\PointLabStudio'
    }
    $payload = (Resolve-Path -LiteralPath $PayloadPath).Path
    $version = (Get-Item -LiteralPath (Join-Path $payload 'PointLabStudio.exe')).VersionInfo.FileVersion
    if ($version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid application version.' }
    New-Item -ItemType Directory -Path $dist,$staging -Force | Out-Null
    $icon = Join-Path $work 'pyinstaller\PointLabStudio\app.ico'
    $framework = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319'
    $compiler = Join-Path $framework 'csc.exe'
    $prepare = Join-Path $PSScriptRoot 'windows_files.py'
    $sign = Join-Path $PSScriptRoot 'Sign-PointLab.ps1'
    $options = @('/nologo','/codepage:65001','/target:winexe','/platform:x64','/optimize+',
        "/lib:$framework\WPF", '/r:WindowsBase.dll,PresentationCore.dll,PresentationFramework.dll,System.Xaml.dll',
        '/r:System.Windows.Forms.dll,System.Drawing.dll,System.IO.Compression.dll', "/win32icon:$icon",
        "/resource:$work\Header.bmp,Header.bmp", "/resource:$work\Files.txt,Files.txt",
        "$work\Version.cs", "$PSScriptRoot\InstallerWindow.cs", "$PSScriptRoot\WindowsSetup.cs")
    & $python -B $prepare $payload $work $version
    if ($LASTEXITCODE) { throw 'Setup resources failed.' }
    $uninstaller = Join-Path $work 'Uninstall.exe'
    & $compiler "/out:$uninstaller" @options
    if ($LASTEXITCODE) { throw 'Uninstaller compilation failed.' }
    if ($CertificatePath) {
        & $sign -Path (Join-Path $payload 'PointLabStudio.exe') -CertificatePath $CertificatePath
        & $sign -Path $uninstaller -CertificatePath $CertificatePath
    }
    & $python -B $prepare $payload $work
    if ($LASTEXITCODE) { throw 'Application archive failed.' }
    $name = "PointLabStudio-v$version-Windows-x64-Setup.exe"
    $setup = Join-Path $staging $name
    & $compiler "/out:$setup" "/resource:$work\Payload.zip,Payload.zip" @options
    if ($LASTEXITCODE) { throw 'Installer compilation failed.' }
    if ($CertificatePath) { & $sign -Path $setup -CertificatePath $CertificatePath }
    $output = Join-Path $dist $name
    if ($setup -ne $output) { Move-Item -LiteralPath $setup -Destination $output -Force }
    $installer = Get-Item -LiteralPath $output
    & $installer.FullName /quiet /check | Out-Host
    if ($LASTEXITCODE -eq 3) {
        Write-Warning 'Windows did not grant uninstall registration here. The installer offers extraction without registration.'
    } elseif ($LASTEXITCODE -ne 0) { throw 'Installer registration check failed.' }
    & $installer.FullName /quiet /check /portable | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'Installer payload verification failed.' }
    $packages = $name, "PointLabStudio-v$version-macOS-arm64.dmg", "PointLabStudio-v$version-Ubuntu-amd64.deb"
    $checksums = foreach ($package in $packages) {
        $file = Join-Path $dist $package
        if (Test-Path -LiteralPath $file -PathType Leaf) {
            $hash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()
            "$hash  $package"
        }
    }
    # Linux sha256sum treats a CR in the manifest as part of the file name.
    [IO.File]::WriteAllText((Join-Path $dist 'SHA256SUMS.txt'), ($checksums -join "`n") + "`n", [Text.Encoding]::ASCII)
    Write-Output "Built: $($installer.FullName)"
} finally {
    $env:TEMP, $env:TMP, $env:PYINSTALLER_CONFIG_DIR, $env:PYGFX_DATA_DIR = $oldTemp, $oldTmp, $oldConfig, $oldGpu
    Pop-Location
}
