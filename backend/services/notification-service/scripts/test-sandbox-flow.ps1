param(
    [switch]$Send,
    [switch]$LocalSMTP,
    [string]$SMTPEnvFile = ''
)

$ErrorActionPreference = 'Stop'
if ($Send -and $LocalSMTP) { throw 'Select either Send or LocalSMTP.' }
$backend = (Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
$repository = Split-Path $backend
$fixture = 'govai-flowcheck-' + [Guid]::NewGuid().ToString('N').Substring(0, 10)
$broker = "$fixture-rabbitmq"
$database = "$fixture-postgres"
$brokerCreated = $false
$databaseCreated = $false
$generator = [Security.Cryptography.RandomNumberGenerator]::Create()
$generatedTopology = Join-Path ([IO.Path]::GetTempPath()) "$fixture-definitions.json"
$names = @('NOTIFICATION_FLOW_PASSWORD', 'RABBITMQ_DEFAULT_PASS', 'POSTGRES_PASSWORD',
    'NOTIFICATION_DB_OWNER_PASSWORD', 'NOTIFICATION_DB_APP_PASSWORD')
$previous = @{}

if ($Send) {
    if ($SMTPEnvFile -eq '') {
        $SMTPEnvFile = Join-Path $backend 'services/notification-service/.env.smtp-sandbox'
    }
    $SMTPEnvFile = (Resolve-Path -LiteralPath $SMTPEnvFile).Path
}

try {
    foreach ($name in $names) {
        $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
        $bytes = New-Object byte[] 32
        $generator.GetBytes($bytes)
        [Environment]::SetEnvironmentVariable($name, [Convert]::ToBase64String($bytes), 'Process')
    }
    $env:RABBITMQ_DEFAULT_PASS = $env:NOTIFICATION_FLOW_PASSWORD
    $topology = Join-Path $repository 'infrastructure/rabbitmq/definitions.json'
    # Imported definitions suppress RabbitMQ's default-user bootstrap. Add a fixture
    # administrator with a salted hash; retain the repository topology unchanged.
    $definitions = Get-Content -LiteralPath $topology -Raw | ConvertFrom-Json
    $salt = New-Object byte[] 4
    $generator.GetBytes($salt)
    $hasher = [Security.Cryptography.SHA256]::Create()
    try {
        $passwordBytes = [Text.Encoding]::UTF8.GetBytes($env:NOTIFICATION_FLOW_PASSWORD)
        $digest = $hasher.ComputeHash([byte[]]($salt + $passwordBytes))
    } finally { $hasher.Dispose() }
    $passwordHash = [Convert]::ToBase64String([byte[]]($salt + $digest))
    $definitions | Add-Member -NotePropertyName users -NotePropertyValue @(@{
        name = 'flow_admin'; password_hash = $passwordHash
        hashing_algorithm = 'rabbit_password_hashing_sha256'; tags = 'administrator'
    })
    $definitions | Add-Member -NotePropertyName permissions -NotePropertyValue @(@{
        user = 'flow_admin'; vhost = 'govai'; configure = '.*'; write = '.*'; read = '.*'
    })
    $encodedDefinitions = $definitions | ConvertTo-Json -Depth 32
    [IO.File]::WriteAllText(
        $generatedTopology, $encodedDefinitions, [Text.UTF8Encoding]::new($false)
    )
    $topology = $generatedTopology
    $brokerConfig = Join-Path $repository 'infrastructure/rabbitmq/rabbitmq.conf'
    $bootstrap = Join-Path $repository 'infrastructure/postgres/notification/init-roles.sh'
    $bootstrapTarget = '/docker-entrypoint-initdb.d/010-notification-roles.sh'

    # No published ports or shared volumes: existing queues and databases are untouched.
    $arguments = @('run', '--detach', '--name', $broker, '--hostname', $broker,
        '--volume', '/var/lib/rabbitmq',
        '--mount', "type=bind,source=$topology,target=/etc/rabbitmq/definitions.json,readonly",
        '--mount', "type=bind,source=$brokerConfig,target=/etc/rabbitmq/rabbitmq.conf,readonly",
        '-e', 'RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS=+S 2:2 +SDcpu 1 +SDio 1',
        '-e', 'RABBITMQ_DEFAULT_USER=flow_admin', '-e', 'RABBITMQ_DEFAULT_PASS',
        'rabbitmq:4.4.0-management')
    docker @arguments | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Isolated RabbitMQ could not start.' }
    $brokerCreated = $true
    $arguments = @('run', '--detach', '--rm', '--name', $database,
        '--network', "container:$broker", '--tmpfs', '/var/lib/postgresql/data',
        '--mount', "type=bind,source=$bootstrap,target=$bootstrapTarget,readonly",
        '-e', 'POSTGRES_USER=flow_admin', '-e', 'POSTGRES_PASSWORD',
        '-e', 'POSTGRES_DB=govai_notifications',
        '-e', 'POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256',
        '-e', 'NOTIFICATION_DB_OWNER_PASSWORD', '-e', 'NOTIFICATION_DB_APP_PASSWORD',
        'postgres:16.14')
    docker @arguments | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Isolated PostgreSQL could not start.' }
    $databaseCreated = $true

    $ready = $false
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        $brokerState = docker inspect --format '{{.State.Status}}' $broker
        if ($LASTEXITCODE -ne 0 -or $brokerState -eq 'exited') { break }
        docker exec --user rabbitmq $broker rabbitmq-diagnostics -q check_running *> $null
        $brokerReady = $LASTEXITCODE -eq 0
        docker exec $database pg_isready -h 127.0.0.1 -U flow_admin -d govai_notifications *> $null
        if ($brokerReady -and $LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) {
        docker inspect --format '{{.State.Status}} exit={{.State.ExitCode}}' $broker $database
        docker logs --tail 60 $broker 2>&1 |
            Select-String -Pattern 'error|failed|Error|Failed|BOOT|permission|Permission'
        docker logs --tail 20 $database 2>&1 |
            Select-String -Pattern 'error|failed|Error|Failed|FATAL|permission|Permission'
        throw 'Isolated flow fixtures did not become ready.'
    }

    # Mount current source so the check cannot accidentally exercise an older image.
    $arguments = @('run', '--rm', '--network', "container:$broker",
        '--mount', "type=bind,source=$backend,target=/src,readonly",
        '-w', '/src/services/notification-service',
        '-e', 'NOTIFICATION_FLOW_FIXTURE=disposable', '-e', 'NOTIFICATION_FLOW_PASSWORD',
        '-e', 'NOTIFICATION_DB_OWNER_PASSWORD', '-e', 'NOTIFICATION_DB_APP_PASSWORD')
    if ($Send) {
        $arguments += @('--env-file', $SMTPEnvFile, '-e', 'NOTIFICATION_FLOW_SEND=true')
    }
    if ($LocalSMTP) { $arguments += @('-e', 'NOTIFICATION_FLOW_LOCAL_SMTP=true') }
    $arguments += @('govai-notification-checks:local', 'go', 'test', '-count=1', '-v',
        '-timeout', '2m', '-run', '^TestBackgroundRuntime$', './internal/app')
    docker @arguments
    if ($LASTEXITCODE -ne 0) {
        throw 'Connected flow failed. Inspect the inbox before repeating a send.'
    }

    # Verify the stored state independently of the Go test's assertions.
    $submitted = if ($Send -or $LocalSMTP) { 1 } else { 0 }
    $events = if ($Send -or $LocalSMTP) { 3 } else { 1 }
    $verification = @"
SELECT (SELECT count(*) FROM public.processed_events),
       (SELECT count(*) FROM public.notifications),
       (SELECT count(*) FROM public.notifications WHERE read_at IS NULL),
       (SELECT count(*) FROM public.notification_deliveries),
       (SELECT count(*) FROM public.notification_deliveries WHERE status = 'submitted'),
       (SELECT sum(attempt_count) FROM public.notification_deliveries);
"@
    $verifyArguments = @(
        'exec', $database, 'psql', '-XAt', '-v', 'ON_ERROR_STOP=1',
        '-U', 'flow_admin', '-d', 'govai_notifications', '-c', $verification
    )
    $state = docker @verifyArguments
    if ($LASTEXITCODE -ne 0 -or $state -ne "$events|$events|$events|$events|$submitted|$events") {
        throw 'Stored notifications and delivery outcomes did not match the fixture expectations.'
    }
    Write-Output (
        'PASS: stored events, inbox rows, email attempts and submitted totals match.'
    )
    if ($Send) {
        Write-Output 'Check Mailtrap for the synthetic successful sign-in email.'
    }
} finally {
    # Remove only the randomly named containers created by this invocation.
    if ($databaseCreated) { docker container rm --force $database | Out-Null }
    if ($brokerCreated) { docker container rm --force --volumes $broker | Out-Null }
    foreach ($name in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process')
    }
    if (Test-Path -LiteralPath $generatedTopology) { Remove-Item -LiteralPath $generatedTopology }
    $generator.Dispose()
}
