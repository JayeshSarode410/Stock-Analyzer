"""Document parsing: PDF (PyMuPDF), DOCX, XLSX/CSV, TXT/MD, HTML -> pages of text (+ tables)."""
from __future__ import annotations

import csv
import io
import re

from bs4 import BeautifulSoup

ALLOWED = {".pdf", ".docx", ".xlsx", ".xlsm", ".csv", ".txt", ".md", ".html", ".htm"}
MAGIC = {".pdf": b"%PDF", ".docx": b"PK", ".xlsx": b"PK", ".xlsm": b"PK"}


def validate(filename: str, data: bytes, max_mb: float) -> str:
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    if ext not in ALLOWED:
        raise ValueError(f"Unsupported file type {ext or '(none)'}; allowed: {', '.join(sorted(ALLOWED))}")
    if len(data) > max_mb * 1024 * 1024:
        raise ValueError(f"File exceeds {max_mb:.0f} MB")
    magic = MAGIC.get(ext)
    if magic and not data.startswith(magic):
        raise ValueError("File content does not match its extension")
    return ext


def parse(ext: str, data: bytes, max_pages: int = 400) -> dict:
    """Returns {"pages": [(page_no|None, text)], "tables": [rows...]}"""
    if ext == ".pdf":
        try:
            import pymupdf as fitz
        except ImportError:  # older PyMuPDF
            import fitz

        pages = []
        with fitz.open(stream=data, filetype="pdf") as doc:
            for i, page in enumerate(doc):
                if i >= max_pages:
                    break
                pages.append((i + 1, page.get_text("text")))
        ocr_needed = sum(len(t.strip()) for _, t in pages) < 50 * max(1, len(pages))
        return {"pages": pages, "tables": [], "ocr_needed": ocr_needed}
    if ext == ".docx":
        import docx

        d = docx.Document(io.BytesIO(data))
        text = "\n".join(p.text for p in d.paragraphs)
        tables = []
        for t in d.tables:
            rows = [[c.text.strip() for c in r.cells] for r in t.rows]
            tables.append(rows)
            text += "\n" + "\n".join(" | ".join(r) for r in rows)
        return {"pages": [(None, text)], "tables": tables}
    if ext in (".xlsx", ".xlsm"):
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        pages, tables = [], []
        for ws in wb.worksheets:
            rows = [[("" if v is None else str(v)) for v in row] for row in ws.iter_rows(values_only=True)]
            rows = [r for r in rows if any(c.strip() for c in r)]
            tables.append(rows)
            pages.append((None, f"Sheet {ws.title}\n" + "\n".join(" | ".join(r) for r in rows[:2000])))
        return {"pages": pages, "tables": tables}
    if ext == ".csv":
        text = data.decode("utf-8-sig", errors="replace")
        rows = list(csv.reader(io.StringIO(text)))
        return {"pages": [(None, "\n".join(" | ".join(r) for r in rows[:5000]))], "tables": [rows]}
    if ext in (".html", ".htm"):
        soup = BeautifulSoup(data, "html.parser")
        for s in soup(["script", "style"]):
            s.decompose()
        return {"pages": [(None, soup.get_text("\n"))], "tables": []}
    return {"pages": [(None, data.decode("utf-8", errors="replace"))], "tables": []}


ASSUMPTION_KEYS = {
    "revenue_growth": ["revenue growth", "sales growth", "topline growth", "revenue_growth"],
    "ebitda_margin": ["ebitda margin", "operating margin", "opm", "ebitda_margin"],
    "tax_rate": ["tax rate", "tax_rate"],
    "capex_pct_sales": ["capex % sales", "capex/sales", "capex_pct_sales", "capex to sales"],
    "wacc": ["wacc", "discount rate"],
    "terminal_growth": ["terminal growth", "terminal_growth", "stable growth"],
    "beta": ["beta"],
    "annual_dilution": ["dilution", "share dilution"],
    "price": ["price", "share price"],
}


def _to_float(v: str):
    s = str(v).strip().replace(",", "")
    pctg = s.endswith("%")
    s = s.rstrip("%")
    try:
        x = float(s)
    except ValueError:
        return None
    if pctg or (abs(x) > 1.0 and abs(x) <= 100 and not s.startswith("0.")):
        return x / 100.0
    return x


def extract_assumptions(tables: list[list[list[str]]]) -> dict:
    """Find two-column (name, value) or (name, y1..y5) rows that match known assumption names."""
    found = {}
    for rows in tables:
        for r in rows:
            if len(r) < 2 or not r[0]:
                continue
            name = r[0].strip().lower()
            for key, aliases in ASSUMPTION_KEYS.items():
                if any(name == a or name.startswith(a) for a in aliases):
                    nums = [_to_float(x) for x in r[1:] if str(x).strip()]
                    nums = [n for n in nums if n is not None]
                    if not nums:
                        continue
                    if key == "price" or key == "beta":
                        found[key] = float(str(r[1]).replace(",", "")) if _to_float(r[1]) is not None else None
                    else:
                        found[key] = nums[:5] if (key == "revenue_growth" and len(nums) > 1) else nums[0]
    return {k: v for k, v in found.items() if v is not None}
