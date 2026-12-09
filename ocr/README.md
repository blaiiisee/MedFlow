# MedFlow document extraction

This Windows service converts PDF, PNG and JPEG uploads to page-labelled Markdown and PaddleOCR JSON. The deployed API listens on `127.0.0.1:8001` and `192.168.1.95:8001`. The office backend at `192.168.1.78` is the authorized LAN client. The office operator confirmed HTTP 200 from the LAN health check on December 10, 2026. Use the local [upload tester](http://127.0.0.1:8001/docs) or the [office upload tester](http://192.168.1.95:8001/docs).

## Operate the installed service

Run from the MedFlow repository root in PowerShell. Startup loads one layout model, launches the private recognition server and parses a bundled synthetic PDF before reporting ready. After a reboot, run the same startup command.

```powershell
.\ocr\start.ps1
```

In another PowerShell window, check readiness, test the API or request a graceful shutdown. Allow active extraction to finish and the startup console to return before restarting.

```powershell
Invoke-RestMethod http://127.0.0.1:8001/health
.\ocr\.venv\Scripts\python.exe .\ocr\smoke.py
.\ocr\stop.ps1
```

For a manual upload in PowerShell 7 on the inference machine, read the locally generated key without displaying it. On the office backend use its configured secret and LAN base URL.

```powershell
$keyLine = Get-Content .\ocr\.env | Where-Object { $_ -like 'PADDLEOCR_API_KEY=*' }
$headers = @{ Authorization = 'Bearer ' + $keyLine.Substring('PADDLEOCR_API_KEY='.Length) }
$result = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8001/extract' `
    -Headers $headers -Form @{ file = Get-Item .\ocr\fixtures\table.pdf }
$result.markdown
$result.pages[0].result.parsing_res_list
```

## Reproduce the runtime

Prerequisites for this workstation are 64-bit Windows, the NVIDIA driver, `uv`, `curl.exe`, and the installed CUDA llama.cpp executable and 1.6 GGUF. Setup uses a dedicated CPython 3.12.16 environment and verifies the pinned model downloads. Internet access is needed for initial acquisition. The installed service starts and extracts with local assets.

```powershell
.\ocr\setup.ps1
# To install the alternative Paddle-native recognition weights
.\ocr\setup.ps1 -Backend native
```

The setup script generates `ocr/.env` with a random key on first use. Existing configuration is preserved. Choose the runtime by setting `OCR_BACKEND=llama-cpp-server` or `OCR_BACKEND=native` in that file and restarting. The template defaults to loopback access. For this deployment set `OCR_LAN_BIND=192.168.1.95` and `OCR_ALLOWED_CLIENTS=192.168.1.78`. Multiple authorized source addresses are comma-separated. Incoming forwarded-IP headers are ignored.

| Component | Version or location |
|---|---|
| PaddlePaddle GPU | 3.4.0, official Windows CPython 3.12 cu129 wheel, SHA-256 pinned in `requirements.lock` |
| PaddleOCR / PaddleX | 3.8.0 / 3.8.0, pipeline explicitly set to `v1.6` |
| Layout weights | `%LOCALAPPDATA%\MedFlowOCR\models\layout`, PP-DocLayoutV3 |
| Selected recognizer | `%LOCALAPPDATA%\hermes\models\PaddleOCR-VL-1.6-GGUF.gguf`; set `OCR_GGUF` for another location |
| Official vision projector | `%LOCALAPPDATA%\MedFlowOCR\models\projector\vision.gguf` |
| Alternative native recognizer | `%LOCALAPPDATA%\MedFlowOCR\models\native` |
| CUDA llama.cpp executable | `%LOCALAPPDATA%\hermes\tools\llamacpp-cuda-12144-win32-x64\llama-server.exe`; set `OCR_LLAMA_EXE` for another location |
| Machine-specific environment | `ocr/.env` for extraction, repository-root `.env` for MedFlow |

The official Blackwell guide specifies the cu129 family. The tested host reported compute capability 12.0, driver 621.47 and driver CUDA API 13.5. Python loaded CUDA runtime 12.9. The 1.6 model card pairs the GGUF with its matching projector and a separate GPU layout pipeline. WSL was uninstalled and Docker unavailable at inspection. Both native Windows configurations passed the extraction tests. [Blackwell installation guide](https://www.paddleocr.ai/main/en/version3.x/pipeline_usage/PaddleOCR-VL-NVIDIA-Blackwell.html) · [Paddle Windows wheel index](https://www.paddlepaddle.org.cn/packages/stable/cu129/paddlepaddle-gpu/) · [Official 1.6 model card](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6-GGUF)

## Request processing

1. MedFlow sends one authenticated file. The API checks the source address, headers, upload size, actual file format, page count and dimensions.
2. PDFium rasterizes one physical page at a time. Pillow decodes images. Paddle runs PP-DocLayoutV3 on GPU 0. The 1.6 pipeline sends local image regions to the CUDA recognizer at `127.0.0.1:8111`. Its random process-local token, single slot and disabled prompt cache are independent of Hermes.
3. PaddleOCR assembles reading order, text, titles, tables and recognized document elements. Chart recognition is enabled. The API serializes each official result through `result.json` and `result.markdown`. Page numbers in the envelope are one-based. Native results use zero-based page indices. Markdown may reference figures; this API returns text and structured elements, without a binary figure-asset endpoint.
4. MedFlow assembles the three page-labelled sources and passes them to its existing preparation or evaluation endpoint. Hermes handles reasoning on port 8642. Its own model router and active selection are independent of OCR.

The official self-hosted service exposes `/layout-parsing` with JSON/base64 or URL inputs. This wrapper uses the official prediction pipeline while providing the required multipart contract, exact client allowlist, authentication and bounded uploads. [Official pipeline and serving reference](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PaddleOCR-VL.html)

## HTTP contract

Every endpoint requires an allowed source IP. `GET /docs` serves a self-contained browser upload form. `GET /health` returns HTTP 200 after the startup document check succeeds. During an extraction it reports `ready: false`. The following example shows the selected backend.

```json
{"available":true,"initialized":true,"device":"gpu:0","model":"PaddleOCR-VL","version":"1.6","ready":true,"backend":"llama-cpp-server","initialization_s":26.41}
```

`POST /extract` requires `Authorization: Bearer <key>`, fixed `Content-Length` and `multipart/form-data` with exactly one binary field named `file`. Defaults are 16 MiB per file, 20 physical pages, 20 million pixels per raster and 16,000 pixels per side. Set `OCR_MAX_BYTES` and `OCR_MAX_PAGES` to adjust upload limits. Images must be single-frame. Paths and remote URLs have no input fields. Uploaded files are closed on success and error. Larger multipart bodies spool to a service-owned directory under `%LOCALAPPDATA%\MedFlowOCR` while in use.

| HTTP 200 field | Type and meaning |
|---|---|
| `filename`, `status` | Original basename and literal `"ok"` |
| `page_count`, `processing_ms` | Integer physical pages and server processing time in milliseconds, including multipart parsing and decoding |
| `markdown` | Page Markdown joined in input order |
| `pages[]` | Objects with `page` (integer), `markdown` (string), `result` (official page JSON object) |
| `pages[].result.parsing_res_list[]` | Official block objects including available labels, content, bounds and order; a recognized table can contain HTML cells in `block_content` |
| `warnings` | Array of strings, including pages with empty Markdown |

Errors return `{"detail":"…"}`. Status codes include 400 for malformed multipart, 401 for invalid credentials, 403 for unauthorized source, 411 for missing fixed length, 413 for limits, 415 for unsupported media, and 422 for unreadable input. One active upload occupies the worker. A second receives 429 and `Retry-After: 2`. Memory exhaustion returns 503 and other inference failures return 500. Retry a busy request after the specified delay. Retrying after a client timeout may repeat work.

## MedFlow and NestJS

Use these server-side settings on the **office backend**. Supply the generated API key through the office secret configuration. The key belongs on the backend. Configure Hermes separately using the application's existing `HERMES_*` settings.

```dotenv
PADDLEOCR_BASE_URL=http://192.168.1.95:8001
PADDLEOCR_API_KEY=
PADDLEOCR_TIMEOUT_MS=180000
```

In the checked-out FastAPI backend, `POST /recruitment/documents/context` accepts the multipart fields `job_listing`, `recruitment_flow` and `resume`. It extracts them sequentially and returns the existing `CallContext` JSON. Submit that response to `POST /recruitment/evaluate-preparedness` and/or `POST /recruitment/prepare-ai-tool`. Keep the returned session ID for live calls. The configured checkout was tested with real OCR output and the local Hermes service.

For NestJS, register the [example provider](examples/paddle-ocr.service.ts) in the existing module's `providers` array and inject `PaddleOcrService` into the preparation service. The example uses Node's built-in fetch, Blob and FormData and was compiled and exercised under Node 24. Use the application's existing upload guards, size limits and secret configuration. Build the context once for both downstream endpoints.

```typescript
const context: Record<string, string> = {};
for (const [field, label] of [
  ['job_listing', 'Job Listing'], ['recruitment_flow', 'Recruitment Flow'], ['resume', 'Resume'],
] as const) {
  const file = uploads[field]; // validated in-memory upload from the office controller
  const parsed = await this.ocr.extract(file.originalname, file.buffer);
  context[field] = parsed.pages.map(p =>
    `[${label}, page ${p.page}]\n${p.markdown.trim() || '[No readable text on this page]'}`
  ).join('\n\n');
}
// Pass context to the existing MedFlow preparedness or preparation client.
```

## Measured results

The comparison used six small synthetic documents, seven physical pages, one active request and one warm pass per configuration. Values below are server-reported milliseconds. Whole-machine NVML VRAM and Windows physical RAM were sampled approximately every 200 ms. They include the desktop and background processes. The hybrid benchmark used disabled prompt caching. The Gemma trial used the existing Hermes router and Q6_K 65,536-context preset, with Gemma resident during OCR. Simultaneous reasoning throughput was outside this measurement.

| Warm document | Standalone Paddle | Selected hybrid | Hybrid with Gemma |
|---|---:|---:|---:|
| Text PDF | 563 | 156 | 390 |
| Scanned PDF | 379 | 164 | 403 |
| Two-page résumé | 699 | 303 | 334 |
| Table PDF | 547 | 178 | 189 |
| PNG | 437 | 154 | 158 |
| JPEG | 485 | 151 | 157 |
| **Average ms per page** | **444** | **158** | **233** |
| **Sampled peak VRAM, MiB, warm pass** | **10,169** | **5,109** | **16,198** |
| **Sampled peak RAM, MiB, warm pass** | **17,264** | **17,996** | **21,058** |

Before the selected hybrid launch the system used 2,264 MiB VRAM. Initialization including the startup PDF took 24.42 s inside the worker, and the process was observed ready after 27.26 s. At readiness the system used 5,064 MiB VRAM and 17,870 MiB RAM. The subsequent restart measured 26.41 s inside the worker. The earlier standalone build initialized in 27.61 s and took another 3.22 s on its first PDF before startup warmup was added. Its cold test peaked at 10,191 MiB VRAM.

Windows per-process GPU counters during repeated synthetic PDF extraction recorded peak engine activity of 31.49% in the Paddle layout process and 44.34% in the llama.cpp recognition process. The initial standalone tensor check also reported `Place(gpu:0)`. Both configurations returned the résumé heading and body in order and reconstructed the staffing table. An additional hybrid test recovered the chart values Cedar 12, Harbor 7 and Lake 15 and recognized E = mc² as a display formula. Accuracy on representative office documents still needs validation.

## Troubleshooting and deployment limits

- **Service fails to start.** Check `nvidia-smi`, `uv pip check --python ocr/.venv/Scripts/python.exe`, and the startup console. Confirm ports 8001 and 8111 are available. The runner uses exclusive socket binds and requests CUDA explicitly. Run setup to verify pinned models and dependencies when paths have changed.
- **LAN connection fails.** From the authorized workstation run `curl.exe --max-time 5 http://192.168.1.95:8001/health`. A 403 means the application received a disallowed source address. On the inference host use loopback for local tests. A timeout from the office can indicate routing or Windows firewall policy. The Wi-Fi profile was Public at inspection. Any inbound firewall change requires separate approval.
- **Little free VRAM or a 503.** The combined benchmark approached the 16 GiB limit. For large packets, finish extraction and retain the page-labelled context, stop OCR with `stop.ps1`, then run Hermes reasoning. Restart OCR for the next packet. This order releases both OCR processes. Avoid increasing the worker count.
- **Request times out.** Check `/health`, page dimensions and the office timeout. A 429 indicates another upload is still being processed. Model cold start occurs before the API begins listening.
- **Privacy boundary.** The current LAN listener uses HTTP. Use synthetic documents on this POC network. Real healthcare documents require an approved encrypted transport, access and retention controls, and deployment review. Access logging is disabled, extracted content is returned to the caller, and the browser tester loads all assets locally. Reasoning sessions follow the separate Hermes retention policy.
- **Recheck locally.** Run `ocr/.venv/Scripts/python.exe ocr/test_failures.py` for injected-error recovery, `uv run pytest` for MedFlow, and `ocr/.venv/Scripts/python.exe ocr/measure.py` in a separate console for live workstation resource samples. Stop the sampler with Ctrl+C. Fixtures can be rebuilt with `ocr/.venv/Scripts/python.exe ocr/fixtures.py`. The persistent [checkpoint](PROGRESS.md) records the deployment state and verification history.
