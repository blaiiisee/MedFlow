"""Own both listeners, optional recognition child, and graceful shutdown."""

import asyncio
import os
import secrets
import socket
import subprocess
import tempfile
import urllib.request
from contextlib import ExitStack
from ipaddress import IPv4Address
from pathlib import Path
from time import monotonic, sleep

import uvicorn
from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
STATE = Path(os.environ["LOCALAPPDATA"]) / "MedFlowOCR"
STOP = STATE / "stop.request"


def recognition(stack):
    # llama.cpp uses the same immutable weights as Hermes but owns a different port and context.
    exe = os.environ.get("OCR_LLAMA_EXE") or Path(os.environ["LOCALAPPDATA"]) / (
        "hermes/tools/llamacpp-cuda-12144-win32-x64/llama-server.exe")
    weights = os.environ.get("OCR_GGUF") or Path(os.environ["LOCALAPPDATA"]) / (
        "hermes/models/PaddleOCR-VL-1.6-GGUF.gguf")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 8111))
    devices = subprocess.check_output([str(exe), "--list-devices"], stderr=subprocess.STDOUT)
    if b"CUDA0:" not in devices:
        raise RuntimeError("CUDA0 unavailable in llama.cpp")
    os.environ["LLAMA_API_KEY"] = secrets.token_urlsafe(32)
    process = subprocess.Popen([str(exe), "-m", str(weights), "--mmproj",
        str(STATE / "models/projector/vision.gguf"), "--host", "127.0.0.1", "--port", "8111",
        "--alias", "medflow-ocr", "--device", "CUDA0", "-ngl", "all", "--mmproj-offload", "--fit", "off",
        "-c", "8192", "-np", "1", "--temp", "0", "--no-webui",
        "--no-cache-prompt", "--cache-ram", "0"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    def stop_child():
        if process.poll() is None:
            process.terminate()
            process.wait()
    stack.callback(stop_child)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = monotonic() + 90
    while monotonic() < deadline and process.poll() is None:
        try:
            with opener.open("http://127.0.0.1:8111/health", timeout=1):
                return process
        except OSError:
            sleep(.25)
    raise RuntimeError("Dedicated CUDA llama.cpp failed to start.")


async def serve():
    load_dotenv(HERE / ".env")
    for name in ("HF_HUB_OFFLINE", "HF_HUB_DISABLE_TELEMETRY", "DO_NOT_TRACK",
                 "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "PADDLE_PDX_DISABLE_DEVICE_FALLBACK"):
        os.environ[name] = "1"
    os.environ["NO_PROXY"] = "127.0.0.1,localhost"
    os.environ["FLAGS_allocator_strategy"] = "auto_growth"
    hosts = ["127.0.0.1"]
    lan = os.getenv("OCR_LAN_BIND")
    if lan:
        if not IPv4Address(lan).is_private or IPv4Address(lan).is_unspecified or not os.getenv("OCR_ALLOWED_CLIENTS"):
            raise ValueError("Set a specific LAN interface and authorized client.")
        hosts.append(lan)
    with ExitStack() as stack:
        sockets = []
        for host in hosts:
            sock = stack.enter_context(socket.socket())
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind((host, 8001))
            sockets.append(sock)
        STOP.unlink(missing_ok=True)
        # Windows deletes closed spooled uploads. Use a service-owned location for verification.
        tempfile.tempdir = stack.enter_context(tempfile.TemporaryDirectory(prefix="uploads-", dir=STATE))
        child = recognition(stack) if os.getenv("OCR_BACKEND") == "llama-cpp-server" else None
        server = uvicorn.Server(uvicorn.Config("service:app", access_log=False, proxy_headers=False))
        async def watch():
            while not server.should_exit:
                if STOP.exists() or (child and child.poll() is not None):
                    server.should_exit = True
                    return
                await asyncio.sleep(.25)
        watcher = asyncio.create_task(watch())
        try:
            await server.serve(sockets=sockets)
            if not server.started:
                raise SystemExit(1)
        finally:
            watcher.cancel()
            STOP.unlink(missing_ok=True)


if __name__ == "__main__":
    asyncio.run(serve())
