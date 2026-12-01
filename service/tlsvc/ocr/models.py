"""MeikiOCR model files: the same pinned Hugging Face revisions and SHA-256 as DanteTL 0.1.7
(src/dantetl/ocr/models.py). Downloaded once (46 MB) with the app's resumable, verified download."""
from .. import models
from ..models import Model

ASSETS = (
    Model("meiki-detect", "MeikiOCR detection", "", "rtr46/meiki.text.detect.v0",
          "a9cffa4f60cbf72ddb87edf19c6f98a01cd042e6", "meiki.text.detect.v0.1.960x544.onnx", 14_503_825,
          "40b6a016667745cae7d3055929ae3b8b1e7716aac795f5904cd3c2c7c3b8404b", "ocr", "ocr-meiki"),
    Model("meiki-rec", "MeikiOCR recognition", "", "rtr46/meiki.txt.recognition.v0",
          "a28cf5874dc2438ebb1c86336be26bcec51e3375", "meiki.text.rec.v0.960x32.onnx", 18_593_254,
          "3e96bc772fbee9717e536a6353032bb944c3382dd2f6960ef4890decda43b000", "ocr", "ocr-meiki"),
    Model("meiki-rec-vertical", "MeikiOCR vertical recognition", "", "rtr46/meiki.txt.recognition.v0",
          "a28cf5874dc2438ebb1c86336be26bcec51e3375", "meiki.text.rec.v0.vertical.32x480.onnx", 12_872_961,
          "2c2a83a23bc3b7e6c63962175f507ecc6c5e85cc174f17bdec37d9bbd0bf895a", "ocr", "ocr-meiki"),
)
SIZE = sum(a.size for a in ASSETS)


def ready() -> bool:
    return all(models.status(a) == "installed" for a in ASSETS)


def ensure(progress=None, cancel=None):
    """Download and verify whatever is missing (resumable). Raises on failure or cancel."""
    for a in ASSETS:
        st = models.status(a)
        if st == "installed":
            continue
        if st == "unverified":
            if models.verify(a, progress, cancel):
                continue
            models.delete(a)
        models.download(a, progress, cancel)


def paths():
    return tuple(a.path for a in ASSETS)
