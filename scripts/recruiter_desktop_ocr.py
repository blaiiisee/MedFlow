"""Choose the configured PaddleOCR service or a loopback replay OCR adapter."""

from contextlib import contextmanager
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

from dotenv import dotenv_values
import httpx2


@contextmanager
def replay_ocr(address, scan, *, force_local=False):
    settings = dotenv_values(".env") | os.environ
    key = settings.get("PADDLEOCR_API_KEY")
    probe = "local adapter requested" if force_local else "remote health check"
    selected = False
    with httpx2.Client(timeout=5, trust_env=False) as client:
        if not force_local:
            try:
                health = client.get(f"{address}/health")
                probe = f"health HTTP {health.status_code}"
                if health.is_success and key:
                    with scan.open("rb") as pdf:
                        extracted = client.post(f"{address}/extract", files={"file": (scan.name, pdf, "application/pdf")},
                                                headers={"Authorization": f"Bearer {key}"}, timeout=45)
                    probe += f", scanned PDF HTTP {extracted.status_code}"
                    if extracted.is_success:
                        response = extracted.json()
                        if response["status"] == "ok" and any(page["markdown"].strip() for page in response["pages"]):
                            selected = True
                elif health.is_success:
                    probe += ", no configured key"
            except (httpx2.RequestError, ValueError, KeyError) as error:
                probe += f", {type(error).__name__}" if not isinstance(error, httpx2.TimeoutException) else ", timed out"
    if selected:
        with patch.dict(os.environ, {"PADDLEOCR_BASE_URL": address, "PADDLEOCR_API_KEY": key}):
            yield {"engine": "PaddleOCR", "probe": probe, "address": address}
        return

    from rapidocr_onnxruntime import RapidOCR

    engine = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
    token = uuid4().hex

    class Adapter(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/extract" or self.headers.get("Authorization") != f"Bearer {token}":
                self.send_error(403)
                return
            try:
                headers = f"Content-Type: {self.headers['Content-Type']}\r\nMIME-Version: 1.0\r\n\r\n"
                multipart = BytesParser(policy=policy.default).parsebytes(
                    headers.encode() + self.rfile.read(int(self.headers["Content-Length"])))
                part = next(item for item in multipart.iter_parts() if item.get_param("name", header="content-disposition") == "file")
                with TemporaryDirectory(prefix="medflow-replay-ocr-") as directory:
                    pdf = Path(directory) / "page.pdf"
                    pdf.write_bytes(part.get_payload(decode=True))
                    native = subprocess.check_output(["pdftotext", "-layout", str(pdf), "-"], encoding="utf-8")
                    pages = []
                    for number, text in enumerate(native.split("\f")[:-1], 1):
                        if not text.strip():
                            prefix = str(Path(directory) / "raster")
                            subprocess.run(["pdftoppm", "-f", str(number), "-l", str(number), "-r", "165",
                                            "-singlefile", "-png", str(pdf), prefix], check=True, timeout=30)
                            lines, _ = engine(prefix + ".png")
                            text = "\n".join(line[1] for line in (lines or []))
                        pages.append({"page": number, "markdown": text.strip()})
                result = json.dumps({"status": "ok", "page_count": len(pages), "pages": pages}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(result)))
                self.end_headers()
                self.wfile.write(result)
            except Exception as error:
                self.send_error(500, type(error).__name__)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Adapter) as server:
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            with patch.dict(os.environ, {"PADDLEOCR_BASE_URL": f"http://127.0.0.1:{server.server_port}",
                                        "PADDLEOCR_API_KEY": token}):
                yield {"engine": "RapidOCR (scanned pages) and Poppler (native text)", "probe": probe,
                       "address": address}
        finally:
            server.shutdown()
            worker.join()
