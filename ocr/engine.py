"""Local page decoding and the PaddleOCR-VL 1.6 GPU pipeline."""

import math
import os
from contextlib import closing
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
from fastapi import HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError


def initialize():
    import paddle
    from paddleocr import PaddleOCRVL

    if not paddle.is_compiled_with_cuda() or not paddle.device.cuda.device_count():
        raise RuntimeError("Paddle CUDA device 0 is required")
    paddle.set_device("gpu:0")
    paddle.ones([1]).numpy()  # Force a CUDA kernel before reporting readiness.
    root = Path(os.environ["LOCALAPPDATA"]) / "MedFlowOCR" / "models"
    backend = os.environ.get("OCR_BACKEND", "native")
    options = {}
    if backend == "llama-cpp-server":
        options.update(vl_rec_server_url="http://127.0.0.1:8111/v1",
                       vl_rec_api_model_name="medflow-ocr", vl_rec_max_concurrency=1,
                       vl_rec_api_key=os.environ["LLAMA_API_KEY"])
    elif backend == "native":
        options["vl_rec_model_dir"] = str(root / "native")
    else:
        raise ValueError("Unknown OCR_BACKEND")
    pipeline = PaddleOCRVL(
        pipeline_version="v1.6", device="gpu:0", vl_rec_backend=backend,
        layout_detection_model_dir=str(root / "layout"), use_layout_detection=True,
        use_chart_recognition=True, use_queues=False, **options,
    )
    # Exercise layout and recognition before accepting documents, including the loopback VLM.
    with Path(__file__).with_name("fixtures").joinpath("listing.pdf").open("rb") as fixture:
        probe = extract(pipeline, fixture, ".pdf", 1)
    if "cedar" not in probe["markdown"].lower():
        raise RuntimeError("GPU pipeline failed its startup document check.")
    return pipeline


def check_dimensions(width, height):
    if min(width, height) <= 0 or width * height > 20_000_000 or max(width, height) > 16000:
        raise HTTPException(413, "Page dimensions exceed the raster limit.")


def images(file, suffix, max_pages):
    if suffix == ".pdf":
        if file.read(5) != b"%PDF-":
            raise HTTPException(415, "Expected a PDF.")
        file.seek(0)
        try:
            with closing(pdfium.PdfDocument(file)) as doc:
                count = len(doc)
                if count > max_pages:
                    raise HTTPException(413, "Page limit exceeded.")
                if not count:
                    raise HTTPException(422, "Empty PDF.")
                for index in range(count):
                    with closing(doc[index]) as page:
                        width, height = page.get_size()
                        check_dimensions(math.ceil(width * 2), math.ceil(height * 2))
                        with closing(page.render(scale=2)) as bitmap:
                            yield bitmap.to_pil().convert("RGB"), count
        except pdfium.PdfiumError:
            raise HTTPException(422, "Unreadable or encrypted PDF.") from None
    else:
        try:
            with Image.open(file, formats=["PNG", "JPEG"]) as img:
                if img.format != ("PNG" if suffix == ".png" else "JPEG"):
                    raise HTTPException(415, "Image type does not match filename.")
                check_dimensions(*img.size)
                if getattr(img, "n_frames", 1) != 1:
                    raise HTTPException(415, "Multi-frame images are unsupported.")
                yield ImageOps.exif_transpose(img).convert("RGB"), 1
        except (OSError, UnidentifiedImageError, Image.DecompressionBombError):
            raise HTTPException(422, "Unreadable or oversized image.") from None


def extract(pipeline, file, suffix, max_pages):
    pages, warnings = [], []
    with closing(images(file, suffix, max_pages)) as decoded:
        for index, (img, count) in enumerate(decoded):
            # PaddleX accepts BGR ndarrays. No user-supplied paths reach its input loader.
            with img:
                pixels = np.ascontiguousarray(np.asarray(img)[:, :, ::-1])
            result, = pipeline.predict(pixels)
            result["page_index"] = index
            result["page_count"] = count
            markdown = result.markdown["markdown_texts"]
            if not markdown.strip():
                warnings.append(f"No readable Markdown on page {index + 1}.")
            pages.append({"page": index + 1, "markdown": markdown, "result": result.json["res"]})
    return {"page_count": len(pages), "pages": pages, "warnings": warnings,
            "markdown": "\n\n".join(p["markdown"] for p in pages)}
