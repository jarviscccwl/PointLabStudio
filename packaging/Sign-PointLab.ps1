param(
    [Parameter(Mandatory)][string]$Path,
    [string]$CertificatePath = (Join-Path $PSScriptRoot 'wenlin.cer')
)

$ErrorActionPreference = 'Stop'
$file = Get-Item -LiteralPath $Path
$certificate = [Security.Cryptography.X509Certificates.X509Certificate2]::new((Resolve-Path -LiteralPath $CertificatePath).Path)
$key = Get-Item -LiteralPath "Cert:\CurrentUser\My\$($certificate.Thumbprint)"
if (-not $key.HasPrivateKey -or $key.Subject -ne 'CN=wenlin' -or $key.NotAfter -lt (Get-Date)) {
    throw 'A valid wenlin signing key is required in CurrentUser\My.'
}
$kits = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows Kits\Installed Roots').KitsRoot10
$tool = Get-ChildItem -Path (Join-Path $kits 'bin\*\x64\signtool.exe') |
    Sort-Object { [version]$_.Directory.Parent.Name } -Descending | Select-Object -First 1
if (-not $tool) { throw 'Install the Windows SDK signing tools.' }
& $tool.FullName sign /sha1 $certificate.Thumbprint /fd SHA256 /d 'PointLab Studio' $file.FullName
if ($LASTEXITCODE) { throw "Signing failed for $($file.Name)." }
$signed = Get-AuthenticodeSignature -LiteralPath $file.FullName
if ($signed.SignerCertificate.Thumbprint -ne $certificate.Thumbprint -or $signed.Status -eq 'HashMismatch') {
    throw "Invalid signature for $($file.Name)."
}
