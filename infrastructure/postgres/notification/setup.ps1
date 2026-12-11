$ErrorActionPreference = 'Stop'
$environmentFile = Join-Path $PSScriptRoot '.env'

# Keep generated passwords stable across Compose restarts.

if (Test-Path -LiteralPath $environmentFile) {
    Write-Output 'Existing notification database settings preserved.'
    return
}
$generator = [Security.Cryptography.RandomNumberGenerator]::Create()
try {
    $settings = foreach ($role in @('ADMIN', 'OWNER', 'APP')) {
        $bytes = New-Object byte[] 32
        $generator.GetBytes($bytes)
        'NOTIFICATION_DB_' + $role + '_PASSWORD=' + [Convert]::ToBase64String($bytes)
    }
    [IO.File]::WriteAllLines($environmentFile, @($settings) + 'NOTIFICATION_DB_PORT=55433')
} finally {
    $generator.Dispose()
}
Write-Output 'Local notification database settings created.'
