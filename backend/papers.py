"""PDF metadata and visual fallback only. No body text extraction."""

import io
from threading import Lock

import pypdfium2 as pdfium

# PDFium calls must be serialized across FastAPI worker threads.
_lock = Lock()


def inspect_pdf(path):
    try:
        with _lock, pdfium.PdfDocument(str(path)) as pdf:
            if not len(pdf):
                raise ValueError
            meta = pdf.get_metadata_dict()
            return {
                "title": meta.get("Title", ""),
                "authors": meta.get("Author", ""),
                "pages": len(pdf),
            }
    except Exception as exc:
        raise ValueError("PDF 无法打开，请检查文件是否完整或受密码保护") from exc


def image_bytes(path, page):
    with _lock, pdfium.PdfDocument(str(path)) as pdf:
        if not 1 <= page <= len(pdf):
            raise ValueError("页码超出范围")
        sheet = pdf[page - 1]
        scale = min(2.5, 1900 / max(sheet.get_size()))
        bitmap = sheet.render(scale=scale)
        buf = io.BytesIO()
        bitmap.to_pil().save(buf, "PNG")
        return buf.getvalue()
