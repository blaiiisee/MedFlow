"""Fetch and verify immutable official model assets during setup only."""

import hashlib
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(os.environ["LOCALAPPDATA"]) / "MedFlowOCR/models"
LAYOUT = ("PP-DocLayoutV3", "241f8bdfc77a7c7bee915a5057aaee58c235a8d3")
NATIVE = ("PaddleOCR-VL-1.6", "7eb299a0d1cc8368566523e2f75a2aea95033bb5")
GGUF = ("PaddleOCR-VL-1.6-GGUF", "511b09642bb324401f15f97cc23bc67e8f0a291d")


def fetch(model, folder, projector=False):
    name, revision = model
    repo = f"PaddlePaddle/{name}"
    with urllib.request.urlopen(f"https://huggingface.co/api/models/{repo}/tree/{revision}", timeout=60) as response:
        entries = json.load(response)
    folder.mkdir(parents=True, exist_ok=True)
    for entry in entries:
        path = Path(entry["path"])
        if projector:
            if not path.name.endswith("-mmproj.gguf"):
                continue
        elif path.suffix not in {".json", ".jinja", ".model", ".safetensors", ".pdiparams", ".yml"}:
            continue
        target = folder / ("vision.gguf" if projector else path.name)
        def valid(file):
            if not file.is_file() or file.stat().st_size != entry["size"]:
                return False
            with file.open("rb") as stream:
                if "lfs" in entry:
                    return hashlib.file_digest(stream, "sha256").hexdigest() == entry["lfs"]["oid"]
                digest = hashlib.sha1(f"blob {entry['size']}\0".encode())
                digest.update(stream.read())
                return digest.hexdigest() == entry["oid"]
        if valid(target):
            continue
        partial = target.with_suffix(target.suffix + ".part")
        subprocess.run(["curl.exe", "-fLsS", "--retry", "3", "--connect-timeout", "20",
                        "-o", str(partial), f"https://huggingface.co/{repo}/resolve/{revision}/{path.name}"],
                       check=True)
        if not valid(partial):
            raise ValueError(f"Model integrity check failed for {path.name}")
        partial.replace(target)


if __name__ == "__main__":
    fetch(LAYOUT, ROOT / "layout")
    if sys.argv[1] == "native":
        fetch(NATIVE, ROOT / "native")
    else:
        fetch(GGUF, ROOT / "projector", projector=True)
        weights = Path(os.getenv("OCR_GGUF") or Path(os.environ["LOCALAPPDATA"]) /
                       "hermes/models/PaddleOCR-VL-1.6-GGUF.gguf")
        with weights.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != (
                "f3ae46ec885050acf4b3d31944431e1fd90d50664fb09126af4a3c050ba14ee8"
            ):
                raise ValueError("OCR_GGUF must reference the matching official 1.6 GGUF weights")
