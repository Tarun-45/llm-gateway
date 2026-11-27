[CmdletBinding()]
param(
    [string]$ReportPath = (Join-Path $PSScriptRoot 'routing-live-results.json')
)

$ErrorActionPreference = 'Stop'
$pythonCommand = Get-Command python -ErrorAction Stop
$benchmarkPath = Join-Path $PSScriptRoot 'evaluate_router.py'
$benchmarkSettings = @{
    LLM_BASE_URL = 'https://api.groq.com/openai/v1'
    ROUTER_MODEL = 'openai/gpt-oss-20b'
    CHEAP_MODEL = 'openai/gpt-oss-20b'
    GREAT_MODEL = 'openai/gpt-oss-120b'
    MODEL_PRICES_JSON = '{"openai/gpt-oss-20b":[0.075,0.30],"openai/gpt-oss-120b":[0.15,0.60]}'
    LLM_API_KEY = $env:GROQ_API_KEY
}

$previousSettings = @{}
foreach ($name in $benchmarkSettings.Keys) {
    $previousSettings[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}

try {
    if ([string]::IsNullOrWhiteSpace($benchmarkSettings.LLM_API_KEY)) {
        $secret = Read-Host 'Enter your Groq API key' -AsSecureString
        try {
            $benchmarkSettings.LLM_API_KEY = [System.Net.NetworkCredential]::new('', $secret).Password
        } finally {
            $secret.Dispose()
        }
    }
    if ([string]::IsNullOrWhiteSpace($benchmarkSettings.LLM_API_KEY)) {
        throw 'A Groq API key is required for the live benchmark.'
    }

    foreach ($name in $benchmarkSettings.Keys) {
        [Environment]::SetEnvironmentVariable($name, $benchmarkSettings[$name], 'Process')
    }
    & $pythonCommand -B $benchmarkPath --live --output $ReportPath
    if ($LASTEXITCODE -ne 0) {
        throw "Live benchmark exited with code $LASTEXITCODE."
    }
} finally {
    foreach ($name in $previousSettings.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previousSettings[$name], 'Process')
    }
}
