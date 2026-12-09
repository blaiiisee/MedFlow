"""Single-worker, authenticated MedFlow OCR API."""

import asyncio
import hmac
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from ipaddress import ip_address
from pathlib import Path, PureWindowsPath
from time import perf_counter

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

import engine


@asynccontextmanager
async def lifespan(app):
    key = os.environ.get("PADDLEOCR_API_KEY", "")
    if len(key) < 32 or not key.isascii():
        raise RuntimeError("Configure a randomly generated ASCII key of at least 32 characters.")
    app.state.token = ("Bearer " + key).encode()
    app.state.allowed = {ip_address("127.0.0.1"), ip_address("::1")}
    for value in os.getenv("OCR_ALLOWED_CLIENTS", "").split(","):
        if value.strip():
            app.state.allowed.add(ip_address(value.strip()))
    app.state.max_bytes = int(os.getenv("OCR_MAX_BYTES", "16777216"))
    app.state.max_pages = int(os.getenv("OCR_MAX_PAGES", "20"))
    if min(app.state.max_bytes, app.state.max_pages) < 1:
        raise ValueError("OCR limits must be positive.")
    app.state.busy = False
    with ThreadPoolExecutor(max_workers=1) as worker:
        start = perf_counter()
        app.state.worker = worker
        app.state.pipeline = await asyncio.get_running_loop().run_in_executor(worker, engine.initialize)
        app.state.init_seconds = round(perf_counter() - start, 2)
        yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def restrict_clients(request, call_next):
    if request.client is None or ip_address(request.client.host) not in app.state.allowed:
        return JSONResponse({"detail": "Client is not authorized."}, status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/docs", response_class=HTMLResponse)
def tester():
    return HTMLResponse(Path(__file__).with_name("tester.html").read_text(encoding="utf-8"),
                        headers={"Content-Security-Policy": "default-src 'none'; connect-src 'self'; "
                                 "style-src 'unsafe-inline'; script-src 'unsafe-inline'; form-action 'none'; "
                                 "base-uri 'none'; frame-ancestors 'none'"})


@app.get("/health")
def health():
    return {"available": True, "initialized": True, "device": "gpu:0",
            "model": "PaddleOCR-VL", "version": "1.6", "ready": not app.state.busy,
            "backend": os.getenv("OCR_BACKEND", "native"), "initialization_s": app.state.init_seconds}


@app.post("/extract")
async def extract(request: Request):
    if not hmac.compare_digest(request.headers.get("authorization", "").encode(), app.state.token):
        raise HTTPException(401, "Invalid extraction credentials.")
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data;"):
        raise HTTPException(415, "Expected multipart/form-data.")
    length = request.headers.get("content-length", "")
    if not length.isdecimal() or "transfer-encoding" in request.headers:
        raise HTTPException(411, "A fixed Content-Length is required.")
    if int(length) > app.state.max_bytes + 65536:
        raise HTTPException(413, "Upload exceeds the size limit.")
    if app.state.busy:
        raise HTTPException(429, "Extraction in progress.", headers={"Retry-After": "2"})
    app.state.busy = True
    start = perf_counter()
    try:
        async with request.form(max_files=1, max_fields=0) as form:
            upload = form.get("file")
            if not isinstance(upload, UploadFile) or not upload.filename:
                raise HTTPException(422, "Expected one file field.")
            name = PureWindowsPath(upload.filename).name
            suffix = PureWindowsPath(name).suffix.lower()
            if suffix not in {".pdf", ".jpg", ".jpeg", ".png"}:
                raise HTTPException(415, "Supported files are PDF, PNG and JPEG.")
            if upload.size is None or upload.size > app.state.max_bytes:
                raise HTTPException(413, "Upload exceeds the size limit.")
            work = asyncio.get_running_loop().run_in_executor(
                app.state.worker, engine.extract, app.state.pipeline, upload.file, suffix, app.state.max_pages
            )
            try:
                result = await asyncio.shield(work)
            except asyncio.CancelledError:
                # Keep the spooled upload open and the slot occupied until native code returns.
                await work
                raise
            return {"filename": name, "status": "ok", **result,
                    "processing_ms": round(1000 * (perf_counter() - start))}
    except StarletteHTTPException:
        raise
    except Exception as error:
        if isinstance(error, MemoryError) or any(s in str(error).lower() for s in
                ("out of memory", "outofmemory", "resourceexhausted", "bad_alloc")):
            raise HTTPException(503, "Insufficient GPU or system memory.") from None
        raise HTTPException(500, "Document extraction failed.") from None
    finally:
        app.state.busy = False
