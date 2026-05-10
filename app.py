from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

load_dotenv()

from agents.pipeline import LLMAuthError, LLMRateLimitError, run_pipeline  # noqa: E402
from schemas.models import ShortlistReport  # noqa: E402
from utils.logger import list_overrides, log_event, log_hr_override  # noqa: E402
from utils.parsers import sanitize_pasted_text  # noqa: E402
from utils.report_generator import render_html, report_dir, write_report  # noqa: E402


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR", "./output")).resolve()
UPLOAD_DIR = OUTPUT_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

MAX_RESUMES = int(os.getenv("MAX_RESUMES_PER_RUN", "20"))
ALLOWED_EXTS = {".pdf", ".docx", ".doc", ".txt", ".md"}
MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB


app = FastAPI(title="HR Shortlisting Agent", version="1.0.0")

# Cache reports in memory by run_id so HR overrides can re-render without re-running the LLM.
_REPORTS: dict[str, ShortlistReport] = {}


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    index_path = STATIC_DIR / "index.html"
    return HTMLResponse(index_path.read_text(encoding="utf-8"))


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/api/health")
def health() -> dict[str, Any]:
    has_key = bool(os.getenv("ANTHROPIC_API_KEY", "").strip())
    tracing_on = (
        os.getenv("LANGCHAIN_TRACING_V2", "").lower() == "true"
        and bool(os.getenv("LANGCHAIN_API_KEY", "").strip())
    )
    return {
        "ok": True,
        "anthropic_key_present": has_key,
        "langsmith_tracing": tracing_on,
        "langsmith_project": os.getenv("LANGCHAIN_PROJECT") if tracing_on else None,
        "output_dir": str(OUTPUT_DIR),
    }


def _safe_save_upload(file: UploadFile, dest_dir: Path) -> Path:
    raw_name = Path(file.filename or "upload").name  # strip any path components
    suffix = Path(raw_name).suffix.lower()
    if suffix not in ALLOWED_EXTS:
        raise HTTPException(status_code=400, detail=f"Unsupported file type: {suffix}")
    dest = dest_dir / f"{uuid.uuid4().hex[:8]}-{raw_name}"
    size = 0
    with dest.open("wb") as out:
        while True:
            chunk = file.file.read(1024 * 64)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_FILE_BYTES:
                out.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail=f"File too large: {raw_name}")
            out.write(chunk)
    return dest


@app.post("/api/run")
async def api_run(
    jd_text: str = Form(default=""),
    jd_file: UploadFile | None = File(default=None),
    resumes: list[UploadFile] = File(default=[]),
) -> JSONResponse:
    if not os.getenv("ANTHROPIC_API_KEY", "").strip():
        raise HTTPException(status_code=400, detail="ANTHROPIC_API_KEY not set on the server.")

    if not resumes:
        raise HTTPException(status_code=400, detail="Upload at least one resume.")
    if len(resumes) > MAX_RESUMES:
        raise HTTPException(status_code=400, detail=f"Too many resumes (max {MAX_RESUMES}).")

    run_id = uuid.uuid4().hex[:12]
    run_dir = UPLOAD_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    log_event("upload_received", {"resume_count": len(resumes)}, run_id=run_id)

    # JD: file takes precedence if both provided
    final_jd_text = ""
    if jd_file is not None and jd_file.filename:
        jd_path = _safe_save_upload(jd_file, run_dir)
        from utils.parsers import extract_text
        final_jd_text = extract_text(jd_path)
    if not final_jd_text and jd_text.strip():
        final_jd_text = sanitize_pasted_text(jd_text)
    if not final_jd_text:
        raise HTTPException(status_code=400, detail="Provide a job description (paste or file).")

    resume_paths: list[str] = []
    for r in resumes:
        if not r.filename:
            continue
        path = _safe_save_upload(r, run_dir)
        resume_paths.append(str(path))

    if not resume_paths:
        raise HTTPException(status_code=400, detail="No valid resumes uploaded.")

    try:
        final_state = run_pipeline(final_jd_text, resume_paths, run_id=run_id)
    except EnvironmentError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except LLMAuthError as e:
        log_event("run_failed_auth", {}, run_id=run_id)
        raise HTTPException(status_code=401, detail=str(e))
    except LLMRateLimitError as e:
        log_event("run_failed_rate_limit", {}, run_id=run_id)
        raise HTTPException(status_code=429, detail=str(e))
    except Exception as e:
        log_event("run_failed", {"error": str(e)[:500]}, run_id=run_id)
        raise HTTPException(status_code=500, detail=f"Pipeline failed: {e}")

    report = final_state.get("report")
    if report is None:
        raise HTTPException(status_code=500, detail="Pipeline did not produce a report. Check JD parsing.")

    _REPORTS[run_id] = report
    paths = write_report(report, run_id)

    return JSONResponse(
        {
            "run_id": run_id,
            "report": report.model_dump(),
            "errors": final_state.get("errors", []),
            "files": paths,
        }
    )


class OverrideRequest(BaseModel):
    candidate_id: str
    reason: str = Field(min_length=3, max_length=2000)
    override_score: float | None = Field(default=None, ge=0.0, le=10.0)
    user: str = "anonymous"


@app.post("/api/runs/{run_id}/override")
def api_override(run_id: str, body: OverrideRequest) -> JSONResponse:
    report = _REPORTS.get(run_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Run not found or expired.")
    target = next((c for c in report.ranked_candidates if c.candidate_id == body.candidate_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail="Candidate not found in this run.")

    original = target.total_weighted_score
    target.hr_override = body.reason.strip()
    target.hr_override_score = body.override_score

    log_hr_override(
        run_id=run_id,
        candidate_id=body.candidate_id,
        original_score=original,
        override_score=body.override_score,
        reason=body.reason,
        user=body.user,
    )

    if body.override_score is not None:
        report.ranked_candidates.sort(
            key=lambda c: (c.hr_override_score if c.hr_override_score is not None else c.total_weighted_score),
            reverse=True,
        )

    paths = write_report(report, run_id)
    return JSONResponse({"ok": True, "report": report.model_dump(), "files": paths})


@app.get("/api/runs/{run_id}/report.html", response_class=HTMLResponse)
def api_report_html(run_id: str) -> HTMLResponse:
    report = _REPORTS.get(run_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Run not found or expired.")
    return HTMLResponse(render_html(report))


@app.get("/api/runs/{run_id}/report.json")
def api_report_json(run_id: str) -> JSONResponse:
    report = _REPORTS.get(run_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Run not found or expired.")
    return JSONResponse(report.model_dump())


@app.get("/api/runs/{run_id}/overrides")
def api_run_overrides(run_id: str) -> JSONResponse:
    return JSONResponse({"overrides": list_overrides(run_id)})


@app.get("/api/reports/{filename}")
def api_download_report(filename: str) -> FileResponse:
    safe = Path(filename).name
    target = report_dir() / safe
    if not target.exists():
        raise HTTPException(status_code=404, detail="Report file not found.")
    return FileResponse(target, filename=safe)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=False)
