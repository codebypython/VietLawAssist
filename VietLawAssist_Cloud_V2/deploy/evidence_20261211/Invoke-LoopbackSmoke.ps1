#requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $CorpusFile,
    [Parameter(Mandatory)] [string] $Python,
    [string] $Image = 'vietlaw-cloud-v2-demo:ops-20261211',
    [int] $HttpPort = 28080,
    [int] $TlsPort = 28443,
    [switch] $Persistent
)
$ErrorActionPreference = 'Stop'
$deploy = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$source = (Resolve-Path -LiteralPath $CorpusFile).Path
$fixture = Join-Path $PSScriptRoot 'smoke_demo.py'
$project = 'vietlaw-ops-' + [guid]::NewGuid().ToString('N').Substring(0, 10)
$work = Join-Path ([IO.Path]::GetTempPath()) $project
New-Item -Path $work -ItemType Directory | Out-Null

$env:VIETLAW_DEMO_HOST = "localhost:$TlsPort"
$env:VIETLAW_DEMO_BIND_IP = '127.0.0.1'
$env:VIETLAW_DEMO_MODEL_URL = 'http://model-fixture:8000/v1'
$env:VIETLAW_DEMO_MODEL = 'vietlaw-ops-fixture'
$env:VIETLAW_DEMO_CORPUS_FILE = Join-Path $work 'corpus.db'
$env:VIETLAW_DEMO_MODEL_KEY_FILE = Join-Path $work 'model-key'
$env:VIETLAW_DEMO_AUTH_FILE = Join-Path $work 'demo-users'
$env:VIETLAW_OPS_IMAGE = $Image
$env:VIETLAW_OPS_PROBE_FILE = $fixture
$env:VIETLAW_OPS_HTTP = $HttpPort.ToString()
$env:VIETLAW_OPS_TLS = $TlsPort.ToString()
$origin = "https://$env:VIETLAW_DEMO_HOST"
$passwordFile = Join-Path $work 'probe-password'
$caFile = Join-Path $work 'root.crt'
$overrides = Join-Path $work 'compose-smoke.yaml'
$emptyEnv = Join-Path $work 'compose.env'
$secretFiles = @($env:VIETLAW_DEMO_MODEL_KEY_FILE, $env:VIETLAW_DEMO_AUTH_FILE, $passwordFile)

function Invoke-Checked {
    param([string] $Program, [string[]] $Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed with exit code $LASTEXITCODE" }
}

@'
services:
  api:
    image: ${VIETLAW_OPS_IMAGE:?}
    depends_on:
      model-fixture:
        condition: service_started
  proxy:
    ports: !override
      - "127.0.0.1:${VIETLAW_OPS_HTTP}:80"
      - "127.0.0.1:${VIETLAW_OPS_TLS}:${VIETLAW_OPS_TLS}"
  model-fixture:
    image: ${VIETLAW_OPS_IMAGE:?}
    command: ["python", "/fixtures/smoke_demo.py", "fixture", "--bind", "0.0.0.0", "--key-file", "/run/secrets/model_key"]
    healthcheck:
      disable: true
    volumes:
      - type: bind
        source: ${VIETLAW_OPS_PROBE_FILE:?}
        target: /fixtures/smoke_demo.py
        read_only: true
      - type: bind
        source: ${VIETLAW_DEMO_MODEL_KEY_FILE:?}
        target: /run/secrets/model_key
        read_only: true
'@ | Set-Content -LiteralPath $overrides -Encoding utf8NoBOM
New-Item -Path $emptyEnv -ItemType File | Out-Null
$compose = @('compose', '--env-file', $emptyEnv, '-p', $project, '-f', (Join-Path $deploy 'compose.demo.yaml'))
if ($Persistent) { $compose += @('-f', (Join-Path $deploy 'compose.demo.persistent.yaml')) }
$compose += @('-f', $overrides)

function Invoke-Stack {
    Invoke-Checked docker ($compose + $args)
}

function Invoke-Probe($Phase) {
    Invoke-Checked $Python @($fixture, 'probe', '--url', $origin, '--ca-file', $caFile, '--password-file', $passwordFile, '--phase', $Phase)
}

function Read-SessionCount {
    $code = 'import sqlite3; db = sqlite3.connect("file:/data/sessions/sessions.db?mode=ro", uri=True); print(db.execute("SELECT COUNT(*) FROM turns").fetchone()[0])'
    [int](Invoke-Stack exec -T api python -c $code)
}

try {
    Copy-Item -LiteralPath $source -Destination $env:VIETLAW_DEMO_CORPUS_FILE
    "input_file_sha256=$((Get-FileHash -LiteralPath $env:VIETLAW_DEMO_CORPUS_FILE).Hash.ToLowerInvariant())"
    [guid]::NewGuid().ToString('N') | Set-Content -LiteralPath $env:VIETLAW_DEMO_MODEL_KEY_FILE -Encoding utf8NoBOM -NoNewline
    $password = [guid]::NewGuid().ToString('N')
    $password | Set-Content -LiteralPath $passwordFile -Encoding utf8NoBOM -NoNewline
    $passwordMount = "type=bind,source=$passwordFile,target=/run/secrets/password,readonly"
    $hash = docker run --rm --network none --mount $passwordMount --entrypoint /bin/sh caddy:2.10.2-alpine -ec 'printf "%s\n" "$(cat /run/secrets/password)" | caddy hash-password'
    if ($LASTEXITCODE -ne 0 -or $hash -notmatch '^\$2[aby]\$\d\d\$') { throw 'Could not generate fixture bcrypt hash' }
    "ops-demo $hash" | Set-Content -LiteralPath $env:VIETLAW_DEMO_AUTH_FILE -Encoding utf8NoBOM

    "project=$project persistent=$Persistent"
    Invoke-Stack config --quiet
    'compose_config_exit=0'
    Invoke-Stack up -d --no-build --wait --wait-timeout 90
    'compose_up_exit=0'
    Invoke-Stack exec -T proxy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
    'caddy_validate_exit=0'
    Invoke-Stack cp 'proxy:/data/caddy/pki/authorities/local/root.crt' $caFile
    Invoke-Stack ps
    $redirect = Invoke-Checked curl.exe @('--noproxy', '*', '-fsS', '-o', 'NUL', '-w', 'redirect=%{http_code} location=%{redirect_url}', "http://localhost:$HttpPort/")
    if ($redirect -ne "redirect=308 location=$origin/") { throw "Unexpected redirect: $redirect" }
    $redirect
    if ((Read-SessionCount) -ne 0) { throw 'Expected an empty fixture session DB' }
    Invoke-Probe online
    Invoke-Stack stop model-fixture
    Invoke-Probe offline
    Invoke-Stack start model-fixture
    Invoke-Probe recovered

    $before = Read-SessionCount
    if ($before -ne 6) { throw "Expected 6 fixture turns, got $before" }
    Invoke-Stack restart api
    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        & docker @compose exec -T api curl -fsS -o /dev/null 'http://127.0.0.1:8012/health/live' 2>$null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) { throw 'API did not become live after restart' }
    $after = Read-SessionCount
    $expected = if ($Persistent) { $before } else { 0 }
    if ($after -ne $expected) { throw "Session count after restart was $after, expected $expected" }
    "restart_session_check=pass before=$before after=$after"
    $services = @((Invoke-Stack ps -q api), (Invoke-Stack ps -q proxy))
    Invoke-Checked docker (@('stats', '--no-stream', '--format', '{{.Name}} CPU={{.CPUPerc}} Memory={{.MemUsage}}') + $services)
} finally {
    try { Invoke-Stack down --volumes } finally {
        foreach ($file in $secretFiles) {
            Remove-Item -ErrorAction SilentlyContinue -LiteralPath $file
        }
    }
}
