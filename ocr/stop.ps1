$ErrorActionPreference = 'Stop'
# Only this application's runner consumes this marker. Active uploads can finish.
New-Item -ItemType File -Force -Path "$env:LOCALAPPDATA\MedFlowOCR\stop.request" | Out-Null
