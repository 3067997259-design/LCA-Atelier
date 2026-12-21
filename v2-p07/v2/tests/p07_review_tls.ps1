using namespace System.Security.Cryptography
using namespace System.Security.Cryptography.X509Certificates

# Called over a private pipe by p07_review_peer.py. No certificate store access.
$ErrorActionPreference = 'Stop'
if ($env:P07_LAB_CHILD -ne 'ephemeral-tls' -or $PSVersionTable.PSVersion.Major -lt 7) {
    throw 'This is the P07 loopback fixture helper. Start the Python probe.'
}
$issuer = [ECDsa]::Create([ECCurve+NamedCurves]::nistP256)
$server = [ECDsa]::Create([ECCurve+NamedCurves]::nistP256)
$start = [DateTimeOffset]::UtcNow.AddMinutes(-2)
$end = $start.AddHours(4)
try {
    $root = [CertificateRequest]::new('CN=Atelier P07 isolated fixture', $issuer, [HashAlgorithmName]::SHA256)
    $ski = [X509SubjectKeyIdentifierExtension]::new($root.PublicKey, $false)
    $root.CertificateExtensions.Add([X509BasicConstraintsExtension]::new($true,$true,0,$true))
    $root.CertificateExtensions.Add([X509KeyUsageExtension]::new(
        [X509KeyUsageFlags]::KeyCertSign -bor [X509KeyUsageFlags]::CrlSign, $true))
    $root.CertificateExtensions.Add($ski)
    $ca = $root.CreateSelfSigned($start,$end)
    $leaf = [CertificateRequest]::new('CN=127.0.0.1', $server, [HashAlgorithmName]::SHA256)
    $leaf.CertificateExtensions.Add([X509BasicConstraintsExtension]::new($false,$false,0,$true))
    $leaf.CertificateExtensions.Add([X509KeyUsageExtension]::new([X509KeyUsageFlags]::DigitalSignature,$true))
    $leaf.CertificateExtensions.Add([X509SubjectKeyIdentifierExtension]::new($leaf.PublicKey, $false))
    $leaf.CertificateExtensions.Add([X509AuthorityKeyIdentifierExtension]::CreateFromSubjectKeyIdentifier($ski))
    $san = [SubjectAlternativeNameBuilder]::new()
    $san.AddIpAddress([System.Net.IPAddress]::Loopback)
    $leaf.CertificateExtensions.Add($san.Build())
    $oids = [OidCollection]::new()
    [void]$oids.Add([Oid]::new('1.3.6.1.5.5.7.3.1'))
    $leaf.CertificateExtensions.Add([X509EnhancedKeyUsageExtension]::new($oids,$false))
    $cert = $leaf.Create($ca, $start, $end.AddMinutes(-1), [RandomNumberGenerator]::GetBytes(16))
    [Console]::Out.Write((ConvertTo-Json -Compress -InputObject @{
        ca=$ca.ExportCertificatePem()
        cert=$cert.ExportCertificatePem()
        key=$server.ExportPkcs8PrivateKeyPem()
    }))
} finally {
    $issuer.Dispose()
    $server.Dispose()
    if ($ca) { $ca.Dispose() }
    if ($cert) { $cert.Dispose() }
}
