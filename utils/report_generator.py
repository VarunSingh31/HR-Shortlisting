from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from schemas.models import ShortlistReport


_TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
_OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR", "./output")) / "reports"
_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

_env = Environment(
    loader=FileSystemLoader(str(_TEMPLATES)),
    autoescape=select_autoescape(["html", "xml"]),
)


def _recommendation_class(rec: str) -> str:
    return {"HIRE": "hire", "MAYBE": "maybe", "NO HIRE": "no-hire"}.get(rec, "maybe")


_env.filters["rec_class"] = _recommendation_class


def render_html(report: ShortlistReport) -> str:
    template = _env.get_template("report.html")
    return template.render(report=report, generated_at=report.generated_at)


def write_report(report: ShortlistReport, run_id: str) -> dict[str, str]:
    ts = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    base = f"report-{run_id}-{ts}"
    html_path = _OUTPUT_DIR / f"{base}.html"
    json_path = _OUTPUT_DIR / f"{base}.json"

    html_path.write_text(render_html(report), encoding="utf-8")
    json_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    return {
        "html_path": str(html_path),
        "json_path": str(json_path),
        "html_filename": html_path.name,
        "json_filename": json_path.name,
    }


def report_dir() -> Path:
    return _OUTPUT_DIR
