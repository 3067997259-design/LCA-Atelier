# One preflight and one isolated process per explicit shot. No automatic retries.
param(
    [Parameter(Mandatory=$true)][ValidatePattern('^[A-Za-z]+_(1729|2718|3141)$')][string]$Shot,
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9]{8}T[0-9]{6}Z-02c-encode-[a-f0-9]{10}$')][string]$Cache,
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9]{8}T[0-9]{6}Z-02c-guides-[a-f0-9]{10}$')][string]$Guides,
    [switch]$Execute
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$worker = Join-Path $root '.local/comfy-env/Scripts/python.exe'
Push-Location -LiteralPath $root
try {
    $params = @('-s','-B','-X','utf8','-u','-m','atelier.c_runner','paint','--cache',$Cache,'--guides',$Guides,'--headroom','4.5','--minutes','16','--jobs',$Shot)
    $os = Get-CimInstance -ClassName Win32_OperatingSystem
    $ready = ($os.FreeVirtualMemory -ge 7040000 -and $os.FreePhysicalMemory -ge 5170000)
    [PSCustomObject]@{
        Shot=$Shot
        FreeCommitMiB=[Math]::Round($os.FreeVirtualMemory/1024)
        AvailableMiB=[Math]::Round($os.FreePhysicalMemory/1024)
        ReadyForIsolatedShot=$ready
    } | Format-List
    if ($Execute) {
        if (!$ready) { throw 'Insufficient free Windows commit or physical memory for the isolated trial' }
        $params += '--execute'
    }
    & $worker @params
    if ($LASTEXITCODE) { throw 'Process stopped. Inspect the run before considering another trial.' }
} finally { Pop-Location }

