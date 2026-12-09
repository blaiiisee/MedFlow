param([ValidateSet('native','llama-cpp-server')][string]$Backend = 'llama-cpp-server')
$ErrorActionPreference = 'Stop'
$python = "$PSScriptRoot\.venv\Scripts\python.exe"
if (!(Test-Path -LiteralPath $python)) {
    uv venv --python 3.12.16 "$PSScriptRoot\.venv"
    if ($LASTEXITCODE) { throw 'Python environment creation failed' }
}
$lock = Get-Content "$PSScriptRoot\requirements.lock"
$wheel = "$env:LOCALAPPDATA\MedFlowOCR\wheel\paddlepaddle_gpu-3.4.0-cp312-cp312-win_amd64.whl"
if (Test-Path -LiteralPath $wheel) {
    $gpu = $lock | Where-Object { $_ -like 'paddlepaddle-gpu @ *' }
    $digest = ($gpu -split '#sha256=')[-1]
    if ((Get-FileHash -LiteralPath $wheel).Hash -eq $digest) {
        $lock = $lock -replace '^paddlepaddle-gpu @ .*$', "paddlepaddle-gpu @ $(([uri]$wheel).AbsoluteUri)"
    }
}
$lock | uv pip sync --python $python -
if ($LASTEXITCODE) { throw 'GPU dependency installation failed' }
& $python "$PSScriptRoot\download_models.py" $Backend
if ($LASTEXITCODE) { throw 'Model download or validation failed' }
if (!(Test-Path -LiteralPath "$PSScriptRoot\.env")) {
    $token = & $python -c "import secrets; print(secrets.token_urlsafe(48))"
    $config = (Get-Content -Raw "$PSScriptRoot\.env.example").Replace(
        'PADDLEOCR_API_KEY=', "PADDLEOCR_API_KEY=$token").Replace('OCR_BACKEND=llama-cpp-server', "OCR_BACKEND=$Backend")
    [IO.File]::WriteAllText("$PSScriptRoot\.env", $config)
}
