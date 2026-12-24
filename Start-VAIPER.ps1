$ErrorActionPreference = 'Stop'
$project = $PSScriptRoot
$python = Join-Path $project '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Install project dependencies with uv sync as described in ENGINEERING-UPDATE.md.' }
$example = Join-Path $project 'examples/locator-tolerance-proposal'
$run = Join-Path $project 'runs/c7b-locator-tolerance-proposal'
if (-not (Test-Path -LiteralPath $run)) { New-Item -ItemType Directory -Path (Split-Path $run) -Force | Out-Null; Copy-Item -LiteralPath $example -Destination $run -Recurse }
$env:VAIPER_DISABLE_LOCAL_AI = '1'
$url = 'http://127.0.0.1:8876/'
try { $ready = (Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3).Content -match 'VAIPER' } catch { $ready = $false }
if (-not $ready) {
    $logs = Join-Path $project 'runs/local-server'
    New-Item -ItemType Directory -Path $logs -Force | Out-Null
    Start-Process -FilePath $python -ArgumentList '-u','-m','workbench.server' -WorkingDirectory $project -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logs 'server.log') -RedirectStandardError (Join-Path $logs 'server-error.log')
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        try { if ((Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200) { $ready=$true; break } } catch {}
        Start-Sleep -Seconds 1
    }
}
if (-not $ready) { throw 'Workbench did not become ready. Check runs/local-server logs.' }
Start-Process ($url+'?run=c7b-locator-tolerance-proposal&stage=M13')

