$ErrorActionPreference = 'Stop'

# Isolate the test server from project databases, ports and persistent volumes.

$fixture = 'govai-notification-dbcheck-' + [Guid]::NewGuid().ToString('N').Substring(0, 10)
$backend = (Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
$mount = "type=bind,source=$backend,target=/src,readonly"
$previousPassword = $env:POSTGRES_PASSWORD
$previousTestPassword = $env:NOTIFICATION_TEST_DB_PASSWORD
$bootstrap = Join-Path (Split-Path $backend) 'infrastructure/postgres/notification/init-roles.sh'
$bootstrapTarget = '/docker-entrypoint-initdb.d/010-notification-roles.sh'
$roleVariables = @(
    'NOTIFICATION_DB_OWNER_PASSWORD', 'NOTIFICATION_DB_APP_PASSWORD',
    'NOTIFICATION_TEST_OWNER_PASSWORD', 'NOTIFICATION_TEST_APP_PASSWORD'
)
$savedRoles = @{}
foreach ($name in $roleVariables) {
    $savedRoles[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
$created = $false
$generator = [Security.Cryptography.RandomNumberGenerator]::Create()

try {
    $bytes = New-Object byte[] 32
    $generator.GetBytes($bytes)
    $env:POSTGRES_PASSWORD = [Convert]::ToBase64String($bytes)
    $env:NOTIFICATION_TEST_DB_PASSWORD = $env:POSTGRES_PASSWORD
    $generator.GetBytes($bytes)
    $env:NOTIFICATION_DB_OWNER_PASSWORD = [Convert]::ToBase64String($bytes)
    $env:NOTIFICATION_TEST_OWNER_PASSWORD = $env:NOTIFICATION_DB_OWNER_PASSWORD
    $generator.GetBytes($bytes)
    $env:NOTIFICATION_DB_APP_PASSWORD = [Convert]::ToBase64String($bytes)
    $env:NOTIFICATION_TEST_APP_PASSWORD = $env:NOTIFICATION_DB_APP_PASSWORD
    $arguments = @(
        'run', '--detach', '--rm', '--name', $fixture,
        '--tmpfs', '/var/lib/postgresql/data',
        '--mount', "type=bind,source=$bootstrap,target=$bootstrapTarget,readonly",
        '-e', 'NOTIFICATION_DB_OWNER_PASSWORD', '-e', 'NOTIFICATION_DB_APP_PASSWORD',
        '-e', 'POSTGRES_PASSWORD',
        '-e', 'POSTGRES_USER=notification_test',
        '-e', 'POSTGRES_DB=govai_notifications',
        '-e', 'POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256',
        'postgres:16.14'
    )
    docker @arguments | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw 'Disposable database could not start.'
    }
    $created = $true

    # Host authentication must reject wrong passwords, including on loopback.

    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        $probe = @(
            'exec', $fixture, 'pg_isready', '-h', '127.0.0.1',
            '-U', 'notification_test', '-d', 'govai_notifications'
        )
        docker @probe *> $null
        if ($LASTEXITCODE -eq 0) {
            $ready = $true
            break
        }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) {
        throw 'Disposable database did not become ready.'
    }
    $checks = @(
        'run', '--rm', '--network', "container:$fixture", '--mount', $mount,
        '-w', '/src/services/notification-service',
        '-e', 'NOTIFICATION_TEST_DB_PASSWORD', '-e', 'NOTIFICATION_TEST_OWNER_PASSWORD',
        '-e', 'NOTIFICATION_TEST_APP_PASSWORD', 'govai-notification-checks:local',
        'go', 'test', '-count=1', '-v', './internal/external/postgres'
    )
    docker @checks
    if ($LASTEXITCODE -ne 0) {
        throw 'Notification database integration tests failed.'
    }

    # Restore a custom-format dump into a fresh database in the disposable server.

    $backupArguments = @(
        'exec', $fixture, 'pg_dump', '-U', 'notification_test', '-Fc',
        '-f', '/tmp/notifications.dump', 'govai_notifications'
    )
    docker @backupArguments
    if ($LASTEXITCODE -ne 0) { throw 'Notification backup failed.' }
    docker exec $fixture createdb -U notification_test govai_notifications_restore
    if ($LASTEXITCODE -ne 0) { throw 'Restore destination creation failed.' }
    $restoreArguments = @(
        'exec', $fixture, 'pg_restore', '-U', 'notification_test', '--exit-on-error',
        '-d', 'govai_notifications_restore', '/tmp/notifications.dump'
    )
    docker @restoreArguments
    if ($LASTEXITCODE -ne 0) { throw 'Notification restore failed.' }
    $verification = @"
SELECT (SELECT count(*) FROM public.notification_schema_migrations),
       (SELECT count(*) FROM public.processed_events),
       (SELECT count(*) FROM public.notifications),
       (SELECT count(*) FROM public.notifications WHERE in_app_visible AND read_at IS NOT NULL),
       (SELECT count(*) FROM public.notification_preferences
           WHERE email_enabled AND NOT in_app_enabled),
       (SELECT count(*) FROM public.notification_deliveries
           WHERE status = 'submitted' AND attempt_count = 1 AND submitted_at IS NOT NULL),
       (SELECT count(*) FROM public.notification_deliveries
           WHERE status = 'unknown' AND last_error_code = 'attempt_interrupted');
"@
    $restoreCheck = @(
        'exec', $fixture, 'psql', '-XAt', '-v', 'ON_ERROR_STOP=1',
        '-U', 'notification_test', '-d', 'govai_notifications_restore', '-c', $verification
    )
    $restored = docker @restoreCheck
    if ($LASTEXITCODE -ne 0 -or $restored -ne '3|3|3|1|1|1|1') {
        throw ('Restored data did not match the expected migration, inbox, ' +
            'preference, event and delivery state.')
    }
    Write-Output ('PASS: backup restored notification history, read state, ' +
        'preferences, events and deliveries.')
} finally {

    # Remove only this script's container; restore the caller's environment.

    if ($created) {
        docker container rm --force $fixture | Out-Null
    }
    $env:POSTGRES_PASSWORD = $previousPassword
    $env:NOTIFICATION_TEST_DB_PASSWORD = $previousTestPassword
    foreach ($name in $roleVariables) {
        [Environment]::SetEnvironmentVariable($name, $savedRoles[$name], 'Process')
    }
    $generator.Dispose()
}
