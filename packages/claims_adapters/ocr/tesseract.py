"""Local OCR: rasterize PDF pages with poppler, read them with Tesseract. Nothing leaves the host."""
from __future__ import annotations

import io

import pytesseract
from pdf2image import convert_from_bytes
from PIL import Image

from claims_core.ports import OcrPage, OcrPort


class TesseractOcr(OcrPort):
    def __init__(self, dpi: int = 300, lang: str = "eng"):
        self.dpi = dpi
        self.lang = lang

    def extract(self, data: bytes, content_type: str) -> list[OcrPage]:
        if content_type == "application/pdf" or data[:4] == b"%PDF":
            images = convert_from_bytes(data, dpi=self.dpi)
        elif content_type.startswith("image/"):
            images = [Image.open(io.BytesIO(data))]
        elif content_type.startswith("text/"):
            return [OcrPage(page=1, text=data.decode("utf-8", errors="replace"))]
        else:
            raise ValueError(f"unsupported content type {content_type}")
        return [OcrPage(page=i + 1, text=pytesseract.image_to_string(img, lang=self.lang)) for i, img in enumerate(images)]
