from __future__ import annotations

import re
from pathlib import Path

import pdfplumber
from docx import Document


MAX_TEXT_LENGTH = 8000

_INJECTION_PATTERNS = [
    r"(?i)ignore (all |the |any )?previous (instructions|prompts|messages)",
    r"(?i)disregard (all |the |any )?(prior|previous|above) (instructions|prompts|context)",
    r"(?i)you are now (a|an|the)",
    r"(?i)forget (everything|all) (above|previously|prior)",
    r"(?i)system\s*:\s*",
    r"(?i)<\s*/?\s*(system|assistant|user)\s*>",
    r"(?i)act as (a|an|the) (different|new|other)",
    r"(?i)reveal (your|the) (system )?prompt",
    r"(?i)print (your|the) (system )?prompt",
]

_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
_PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s\-.]?)?(?:\(?\d{2,4}\)?[\s\-.]?){1,3}\d{3,5}")


def extract_email(text: str) -> str | None:
    m = _EMAIL_RE.search(text)
    return m.group(0) if m else None


def extract_phone(text: str) -> str | None:
    for line in text.splitlines():
        m = _PHONE_RE.search(line)
        if m and len(re.sub(r"\D", "", m.group(0))) >= 7:
            return m.group(0).strip()
    return None


def mask_pii(text: str) -> str:
    if not text:
        return text
    text = _EMAIL_RE.sub("[EMAIL_REDACTED]", text)

    def _phone_sub(match: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", match.group(0))
        return "[PHONE_REDACTED]" if len(digits) >= 7 else match.group(0)

    text = _PHONE_RE.sub(_phone_sub, text)
    return text


def _sanitize_text(text: str) -> str:
    if not text:
        return ""
    cleaned = text
    for pattern in _INJECTION_PATTERNS:
        cleaned = re.sub(pattern, "[REDACTED_INJECTION_ATTEMPT]", cleaned)
    cleaned = cleaned.replace("\x00", "")
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    if len(cleaned) > MAX_TEXT_LENGTH:
        cleaned = cleaned[:MAX_TEXT_LENGTH] + "\n[TRUNCATED]"
    return cleaned.strip()


def extract_text_from_pdf(path: str | Path) -> str:
    path = Path(path)
    pages: list[str] = []
    with pdfplumber.open(str(path)) as pdf:
        for page in pdf.pages:
            t = page.extract_text() or ""
            pages.append(t)
    return "\n".join(pages)


def extract_text_from_docx(path: str | Path) -> str:
    doc = Document(str(path))
    paras = [p.text for p in doc.paragraphs if p.text]
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                if cell.text:
                    paras.append(cell.text)
    return "\n".join(paras)


def extract_text(path: str | Path) -> str:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        raw = extract_text_from_pdf(path)
    elif suffix in (".docx", ".doc"):
        raw = extract_text_from_docx(path)
    elif suffix in (".txt", ".md"):
        raw = path.read_text(encoding="utf-8", errors="ignore")
    else:
        raise ValueError(f"Unsupported file type: {suffix}")
    return _sanitize_text(raw)


def sanitize_pasted_text(text: str) -> str:
    return _sanitize_text(text or "")
