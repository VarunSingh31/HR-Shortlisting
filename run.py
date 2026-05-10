"""CLI runner for the HR Shortlisting Agent.

Usage:
    python run.py --jd path/to/jd.pdf --resumes path/to/resumes_dir
    python run.py --jd jd.txt --resumes resume1.pdf resume2.pdf resume3.docx
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from agents.pipeline import run_pipeline  # noqa: E402
from utils.parsers import extract_text  # noqa: E402
from utils.report_generator import write_report  # noqa: E402


def _gather_resumes(paths: list[str]) -> list[str]:
    out: list[str] = []
    for p in paths:
        path = Path(p)
        if path.is_dir():
            for f in sorted(path.iterdir()):
                if f.suffix.lower() in {".pdf", ".docx", ".doc", ".txt", ".md"}:
                    out.append(str(f))
        elif path.is_file():
            out.append(str(path))
        else:
            print(f"warning: skipping missing path: {p}", file=sys.stderr)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="HR Resume Shortlisting Agent — CLI")
    parser.add_argument("--jd", required=True, help="Path to JD file (PDF/DOCX/TXT)")
    parser.add_argument(
        "--resumes",
        required=True,
        nargs="+",
        help="One or more resume files, or a directory of resumes",
    )
    args = parser.parse_args()

    jd_path = Path(args.jd)
    if not jd_path.exists():
        print(f"error: JD file not found: {jd_path}", file=sys.stderr)
        return 2

    jd_text = extract_text(jd_path)
    resume_files = _gather_resumes(args.resumes)
    if not resume_files:
        print("error: no resume files found", file=sys.stderr)
        return 2

    print(f"→ JD: {jd_path.name} ({len(jd_text)} chars)")
    print(f"→ Resumes: {len(resume_files)} file(s)")
    print(f"→ Running pipeline (this calls Claude — temperature=0)…")

    final_state = run_pipeline(jd_text, resume_files)
    report = final_state.get("report")
    errors = final_state.get("errors", [])

    if report is None:
        print("error: pipeline did not produce a report.", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    paths = write_report(report, final_state.get("run_id", "cli"))
    print()
    print(f"✓ Evaluated {report.total_candidates_evaluated} candidate(s); "
          f"shortlisted {report.shortlisted_count}.")
    print(f"✓ HTML report: {paths['html_path']}")
    print(f"✓ JSON report: {paths['json_path']}")
    if errors:
        print(f"\n{len(errors)} non-fatal issue(s):")
        for e in errors:
            print(f"  - {e}")

    print("\nTop candidates:")
    for i, c in enumerate(report.ranked_candidates[:5], 1):
        print(f"  {i}. {c.full_name:<30}  {c.total_weighted_score:>5.2f}  [{c.recommendation}]")

    return 0


if __name__ == "__main__":
    sys.exit(main())
