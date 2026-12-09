"""Exercise the real localhost HTTP API with synthetic fixtures."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from threading import Barrier

import httpx
from dotenv import load_dotenv
from reportlab.pdfgen import canvas

HERE = Path(__file__).resolve().parent


def main():
    load_dotenv(HERE / ".env")
    token = os.environ["PADDLEOCR_API_KEY"]
    cases = {
        "listing.pdf": ("operations coordinator", "cedar"),
        "scan.pdf": ("operations coordinator", "cedar"),
        "resume.pdf": ("robin cedar", "harbor"),
        "table.pdf": ("cedar", "harbor", "12"),
        "listing.png": ("operations coordinator", "cedar"),
        "listing.jpg": ("operations coordinator", "cedar"),
    }
    with httpx.Client(base_url="http://127.0.0.1:8001", timeout=240, trust_env=False,
                      headers={"Authorization": f"Bearer {token}"}) as client:
        health = client.get("/health").raise_for_status().json()
        assert health["ready"] and health["device"] == "gpu:0", health
        print(json.dumps(health), flush=True)
        def send(name, contents=None, **kwargs):
            if contents is None:
                contents = (HERE / "fixtures" / name).read_bytes()
            return client.post("/extract", files={"file": (name, contents)}, **kwargs)
        assert send("invalid.txt", b"synthetic").status_code == 415
        assert send("invalid.pdf", b"invalid").status_code == 415
        assert send("listing.pdf", headers={"Authorization": "Bearer invalid"}).status_code == 401
        out = BytesIO()
        pages = canvas.Canvas(out)
        for _ in range(int(os.getenv("OCR_MAX_PAGES", "20")) + 1):
            pages.showPage()
        pages.save()
        assert send("oversize.pdf", out.getvalue()).status_code == 413
        assert send("big.png", b"x" * (int(os.getenv("OCR_MAX_BYTES", "16777216")) + 1)).status_code == 413
        # Oversized invalid PNG forces Starlette's disk spool on the error path.
        assert send("spool.png", b"x" * (2 * 1024**2)).status_code == 422
        for name, terms in cases.items():
            data = send(name).raise_for_status().json()
            count = 2 if name == "resume.pdf" else 1
            assert data["filename"] == name and data["status"] == "ok"
            assert len(data["pages"]) == data["page_count"] == count
            assert all(term in data["markdown"].lower() for term in terms), (name, data["markdown"])
            for index, page in enumerate(data["pages"]):
                assert page["result"]["page_index"] == index and page["result"]["parsing_res_list"]
            if name == "resume.pdf":
                assert "education" in data["pages"][1]["markdown"].lower()
                assert data["markdown"].index("Robin Cedar") < data["markdown"].index("Education")
                assert data["pages"][0]["markdown"].startswith("#")
            if name == "table.pdf":
                assert any(b["block_label"] == "table" and "<td" in b["block_content"]
                           for b in data["pages"][0]["result"]["parsing_res_list"])
            print(json.dumps({"fixture": name, "pages": count, "ms": data["processing_ms"]}), flush=True)
        chart = send("chart-formula.pdf").raise_for_status().json()
        blocks = {b["block_label"]: b["block_content"] for b in chart["pages"][0]["result"]["parsing_res_list"]}
        assert all(row in blocks["chart"] for row in ("Cedar | 12", "Harbor | 7", "Lake | 15"))
        assert "E=mc^{2}" in blocks["display_formula"].replace(" ", "")
        barrier = Barrier(2)
        def concurrent(_):
            barrier.wait()
            return send("listing.pdf").status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(concurrent, range(2))) == [200, 429]
        assert client.get("/health").json()["ready"]
        # Force the success path to spool as well. PNG allows trailing bytes.
        padded = (HERE / "fixtures/listing.png").read_bytes() + bytes(2 * 1024**2)
        assert send("spool.png", padded).raise_for_status().json()["page_count"] == 1
        spool_dirs = list((Path(os.environ["LOCALAPPDATA"]) / "MedFlowOCR").glob("uploads-*"))
        assert spool_dirs and all(not list(folder.glob("*")) for folder in spool_dirs)
        print("Upload validation, authentication, page structure and concurrency passed.")


if __name__ == "__main__":
    main()
