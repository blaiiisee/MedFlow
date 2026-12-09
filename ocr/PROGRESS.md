# MedFlow OCR deployment checkpoint

## Recovery audit, December 10, 2026

| Work | Status at recovery | Evidence |
|---|---|---|
| Windows and GPU inventory | Completed | Windows 11 Home build 26300, RTX 5070 Ti, compute capability 12.0, 16,303 MiB, driver 621.47, CUDA driver API 13.5. About 31.1 GiB usable RAM and 288 GiB free disk at initial inspection. |
| Isolated installation | Completed | Existing `ocr/.venv`, Python 3.12.16, 118 compatible packages. PaddlePaddle GPU 3.4.0 cu129 executed a CUDA tensor operation. PaddleOCR and PaddleX 3.8.0, FastAPI 0.166.0, Uvicorn 0.56.0. Full versions in `requirements.lock`. |
| Model acquisition | Completed | Verified pinned layout, native weights and projector. Existing Hermes GGUF matched the upstream SHA-256. No partial downloads remain in the model directory. A slow streaming wheel download was replaced with a verified ranged download of the same wheel. |
| Pipeline and API | Completed | `engine.py`, `service.py` and `run.py`. The live health check reported v1.6, GPU 0 and ready. API listening on loopback and 192.168.1.95 port 8001. Independent recognition child on loopback port 8111. |
| Setup and operational scripts | Completed | `setup.ps1`, `start.ps1`, `stop.ps1`, `.env.example`, `download_models.py`. Manual startup. Secrets in ignored environment files. |
| HTTP extraction and benchmark | Completed | Native and hybrid passed PDFs, scan, two-page résumé, table, PNG, JPEG, authentication, size and page rejection, and concurrent uploads. Hybrid also passed both disk-spool cleanup paths. |
| MedFlow integration | Completed for checked-out FastAPI backend | `src/medflow/ocr_client.py`, router registration, environment sample, dependency lock, client tests. Synthetic uploads produced page-labelled context. Local Hermes returned 200 through both existing preparation endpoints. 90 backend tests passed. |
| Interactive API tester and NestJS example | Not started at recovery | No NestJS project found in this checkout. Add a local-only tester and an example for the separate application. |
| Deployment documentation and targeted failure tests | Partially completed | Benchmark samples and phase times recovered from the local state directory. Finish the operator README, per-process GPU activity check, injected failure recovery and LAN checks. |

Selected configuration uses PP-DocLayoutV3 on Paddle CUDA with an authenticated CUDA llama.cpp child using the official 1.6 projector. Native warm extraction averaged 444 ms/page across seven synthetic pages. Hybrid with prompt caching disabled averaged 158 ms/page. With Gemma loaded it averaged 233 ms/page. Total workstation peak VRAM in these runs was 10,169, 5,109 and 16,198 MiB respectively.

The runtime assets are in `%LOCALAPPDATA%\MedFlowOCR\models\{layout,native,projector}`. The GGUF and read-only executable come from `%LOCALAPPDATA%\hermes\models` and `%LOCALAPPDATA%\hermes\tools\llamacpp-cuda-12144-win32-x64`. Hermes uses its own router on 18434 and API on 8642. No Hermes configuration or system firewall changes were made. The authorized office client is 192.168.1.78.

Resume with the unfinished verification and documentation rows above. Check `GET /health` before starting another process. Raw resource samples in `%LOCALAPPDATA%\MedFlowOCR\metrics.csv` contain system utilization only.

## GPU activity verification

Completed 40 alternating synthetic PDF requests while sampling Windows GPU Engine counters. The Paddle layout process reached 31.49% engine utilization and the dedicated recognition process reached 44.34% on the same adapter. Both also produced GPU copy-engine activity. These measurements supplement the CUDA build check and dedicated memory counters.

Added the self-contained API tester and the NestJS provider example. Pending verification includes restarting the OCR service, testing the browser upload and example client, failure-path checks and finishing the operator README. The office-side LAN probe requires the separate workstation.

## Restart, testing interface and client verification

Completed a graceful stop and manual restart of the selected service. Its startup document check passed in a 26.41 s model initialization. Headless Edge submitted the scanned PDF through `/docs` and extracted Cedar with only localhost traffic. Compiled the NestJS provider and used it to extract the synthetic table. Injected memory exhaustion and generic inference errors returned sanitized 503 and 500 responses, followed by a successful request. All 90 MedFlow backend tests passed again. The workstation LAN interface responded with the expected 403 for a source outside the allowlist. Pending items are the office-origin probe and final documentation and setup checks.

## Handoff, December 10, 2026

**Completed.** The office operator confirmed HTTP 200 and ready on `192.168.1.78` using the LAN health URL. Authenticated uploads were tested on the inference host through PowerShell, Python, Edge and the compiled NestJS provider. Re-ran `setup.ps1` against the installed environment. All 118 dependencies matched, both model sets passed integrity checks, and the existing key and configuration were preserved. Added a synthetic chart and formula PDF; its three bar values and display formula passed the expanded smoke test. The workstation resource sampler has stopped. The OCR service is running independently in a background process; its private recognition child and the separate Hermes API are healthy.

All implementation, verification and documentation rows from the recovery audit are now complete for this checkout. The actual office NestJS application is outside the checkout. Its provider is supplied as a tested integration example. Remote office verification covered health; the first authenticated upload from that application remains a deployment acceptance check. The operator README contains the contract, commands, measurements and troubleshooting. No outstanding extraction blocker. To resume after a reboot, run `.\ocr\start.ps1` at the repository root, then `.\ocr\.venv\Scripts\python.exe .\ocr\smoke.py` in a second console.
