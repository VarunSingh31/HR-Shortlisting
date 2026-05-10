"use strict";

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

const state = {
  runId: null,
  report: null,
  overrideTarget: null,
};

const REC_CLASS = { "HIRE": "hire", "MAYBE": "maybe", "NO HIRE": "no-hire" };

function escapeHtml(str) {
  if (str == null) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

async function checkHealth() {
  const pill = $("#health-pill");
  const tracePill = $("#trace-pill");
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    if (data.anthropic_key_present) {
      pill.textContent = "API key OK";
      pill.className = "pill pill-ok";
    } else {
      pill.textContent = "ANTHROPIC_API_KEY missing";
      pill.className = "pill pill-warn";
    }
    if (data.langsmith_tracing) {
      tracePill.textContent = `LangSmith: ${data.langsmith_project || "on"}`;
      tracePill.className = "pill pill-ok";
      tracePill.classList.remove("hidden");
    } else {
      tracePill.classList.add("hidden");
    }
  } catch {
    pill.textContent = "server unreachable";
    pill.className = "pill pill-warn";
  }
}

function renderResumeList() {
  const input = $("#resume-files");
  const list = $("#resume-list");
  list.innerHTML = "";
  Array.from(input.files || []).forEach((f) => {
    const li = document.createElement("li");
    li.textContent = `${f.name}  (${(f.size / 1024).toFixed(1)} KB)`;
    list.appendChild(li);
  });
}

function setStatus(text, busy = false) {
  const el = $("#status-text");
  el.innerHTML = busy ? `<span class="spinner"></span>&nbsp;${escapeHtml(text)}` : escapeHtml(text);
}

function showError(title, detail, hint) {
  const el = $("#error-banner");
  el.innerHTML =
    `<strong>${escapeHtml(title)}</strong><div>${escapeHtml(detail)}</div>` +
    (hint ? `<span class="err-hint">${escapeHtml(hint)}</span>` : "");
  el.classList.remove("hidden");
}

function clearError() {
  const el = $("#error-banner");
  el.innerHTML = "";
  el.classList.add("hidden");
}

function describeStatus(status) {
  if (status === 401) return ["Authentication failed", "Anthropic rejected your API key. Update ANTHROPIC_API_KEY in your .env file and restart the server."];
  if (status === 429) return ["Rate limited", "Anthropic is rate-limiting your account. Wait a moment and retry."];
  if (status === 400) return ["Bad request", null];
  if (status === 413) return ["File too large", "One of the uploaded files exceeds the 10 MB limit."];
  if (status >= 500) return ["Server error", null];
  return [`Request failed (HTTP ${status})`, null];
}

async function runShortlisting() {
  const jdText = $("#jd-text").value.trim();
  const jdFile = $("#jd-file").files[0] || null;
  const resumes = Array.from($("#resume-files").files || []);

  if (!jdText && !jdFile) {
    alert("Please paste a job description or upload a JD file.");
    return;
  }
  if (resumes.length === 0) {
    alert("Please upload at least one resume.");
    return;
  }

  const btn = $("#run-btn");
  btn.disabled = true;
  clearError();
  setStatus(`Parsing JD and ${resumes.length} resume${resumes.length > 1 ? "s" : ""}…`, true);
  $("#results-panel").classList.add("hidden");

  const fd = new FormData();
  if (jdText) fd.append("jd_text", jdText);
  if (jdFile) fd.append("jd_file", jdFile);
  resumes.forEach((r) => fd.append("resumes", r));

  let res;
  try {
    res = await fetch("/api/run", { method: "POST", body: fd });
  } catch (networkErr) {
    setStatus("Network error");
    showError("Cannot reach the server", networkErr.message, "Is the FastAPI server still running on port 8000?");
    btn.disabled = false;
    return;
  }

  let data = {};
  try { data = await res.json(); } catch { /* non-JSON error body */ }

  if (!res.ok) {
    const [title, fallbackHint] = describeStatus(res.status);
    const detail = data.detail || `HTTP ${res.status}`;
    showError(title, detail, fallbackHint);
    setStatus(`Error: ${title}`);
    btn.disabled = false;
    return;
  }

  state.runId = data.run_id;
  state.report = data.report;
  renderReport(data.report, data.errors || [], data.files || {});
  setStatus(`Done · run ${data.run_id}`);
  btn.disabled = false;
}

function renderReport(report, errors, files) {
  $("#results-panel").classList.remove("hidden");
  $("#result-title").textContent = report.job_title || "Results";
  $("#result-meta").textContent =
    `Generated ${report.generated_at} · Model: ${report.model_used} · Framework: ${report.agent_framework}`;

  $("#download-html").href = `/api/runs/${state.runId}/report.html`;
  $("#download-json").href = `/api/runs/${state.runId}/report.json`;

  const top = report.ranked_candidates[0];
  $("#stats").innerHTML = `
    <div class="stat-card"><div class="stat-label">Evaluated</div><div class="stat-value">${report.total_candidates_evaluated}</div></div>
    <div class="stat-card"><div class="stat-label">Shortlisted</div><div class="stat-value">${report.shortlisted_count}</div></div>
    <div class="stat-card"><div class="stat-label">Top score</div><div class="stat-value">${top ? top.total_weighted_score.toFixed(2) : "—"}</div></div>
    <div class="stat-card"><div class="stat-label">Domain</div><div class="stat-value" style="font-size:15px">${escapeHtml(report.job_requirements.domain || "—")}</div></div>
  `;

  const errBlock = $("#errors-block");
  if (errors && errors.length) {
    errBlock.classList.remove("hidden");
    errBlock.innerHTML = `<strong>${errors.length} non-fatal issue(s):</strong><ul>${errors.map(e => `<li>${escapeHtml(e)}</li>`).join("")}</ul>`;
  } else {
    errBlock.classList.add("hidden");
    errBlock.innerHTML = "";
  }

  $("#candidates").innerHTML = report.ranked_candidates.map((c, i) => candidateCard(c, i + 1)).join("");
  $$(".override-btn").forEach((btn) => {
    btn.addEventListener("click", () => openOverrideModal(btn.dataset.candidateId));
  });

  $("#results-panel").scrollIntoView({ behavior: "smooth", block: "start" });
}

function candidateCard(c, rank) {
  const dims = [c.skills_match, c.experience_relevance, c.education_certs, c.project_portfolio, c.communication_quality];
  const recClass = REC_CLASS[c.recommendation] || "maybe";
  const displayScore = (c.hr_override_score != null ? c.hr_override_score : c.total_weighted_score).toFixed(2);
  const overridden = c.hr_override_score != null;

  const dimsHtml = dims.map((d) => `
    <tr>
      <td class="dim-name">${escapeHtml(d.dimension.replace(/_/g, " "))}</td>
      <td>
        ${d.score.toFixed(1)}
        <span class="dim-score-bar"><span class="dim-score-fill" style="width:${(d.score * 10).toFixed(0)}%"></span></span>
      </td>
      <td>${d.weight.toFixed(2)}</td>
      <td>${d.weighted_score.toFixed(2)}</td>
      <td>${escapeHtml(d.justification)}</td>
    </tr>`).join("");

  const overrideBanner = c.hr_override
    ? `<div class="override-banner"><strong>HR override:</strong> ${escapeHtml(c.hr_override)}${overridden ? ` · adjusted to <strong>${c.hr_override_score.toFixed(2)}</strong>` : ""}</div>`
    : "";

  return `
    <div class="candidate" data-candidate-id="${escapeHtml(c.candidate_id)}">
      <div class="candidate-head">
        <div class="candidate-title">
          <span class="rank">#${rank}</span>
          <span class="candidate-name">${escapeHtml(c.full_name)}</span>
          <span class="badge ${recClass}">${escapeHtml(c.recommendation)}</span>
        </div>
        <div class="score-block">
          ${overridden ? `<div class="score-original">${c.total_weighted_score.toFixed(2)}</div>` : ""}
          <div class="total-score">${displayScore}<span class="score-of"> / 10</span></div>
        </div>
      </div>
      <div class="summary-text">${escapeHtml(c.overall_summary)}</div>
      <table class="dims-table">
        <thead><tr><th>Dimension</th><th>Score</th><th>Weight</th><th>Weighted</th><th>Justification</th></tr></thead>
        <tbody>${dimsHtml}</tbody>
      </table>
      ${overrideBanner}
      <div class="candidate-actions">
        <button class="btn btn-ghost btn-small override-btn" data-candidate-id="${escapeHtml(c.candidate_id)}">
          ${c.hr_override ? "Edit HR override" : "Add HR override"}
        </button>
      </div>
    </div>`;
}

function openOverrideModal(candidateId) {
  const c = state.report.ranked_candidates.find((x) => x.candidate_id === candidateId);
  if (!c) return;
  state.overrideTarget = candidateId;
  $("#modal-candidate-name").textContent = `${c.full_name} · current score ${c.total_weighted_score.toFixed(2)}`;
  $("#override-reason").value = c.hr_override || "";
  $("#override-score").value = c.hr_override_score != null ? c.hr_override_score : "";
  $("#override-user").value = "";
  $("#modal-backdrop").classList.remove("hidden");
  $("#override-reason").focus();
}

function closeModal() {
  $("#modal-backdrop").classList.add("hidden");
  state.overrideTarget = null;
}

async function saveOverride() {
  const reason = $("#override-reason").value.trim();
  const scoreRaw = $("#override-score").value.trim();
  const user = $("#override-user").value.trim() || "anonymous";

  if (reason.length < 3) {
    alert("Please provide a reason (at least 3 characters).");
    return;
  }
  let scoreVal = null;
  if (scoreRaw !== "") {
    const n = parseFloat(scoreRaw);
    if (Number.isNaN(n) || n < 0 || n > 10) {
      alert("Adjusted score must be between 0 and 10.");
      return;
    }
    scoreVal = n;
  }

  const body = {
    candidate_id: state.overrideTarget,
    reason,
    override_score: scoreVal,
    user,
  };

  try {
    const res = await fetch(`/api/runs/${state.runId}/override`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    state.report = data.report;
    closeModal();
    renderReport(data.report, [], data.files || {});
  } catch (err) {
    alert(`Override failed: ${err.message}`);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  checkHealth();
  $("#resume-files").addEventListener("change", renderResumeList);
  $("#run-btn").addEventListener("click", runShortlisting);
  $("#modal-cancel").addEventListener("click", closeModal);
  $("#modal-save").addEventListener("click", saveOverride);
  $("#modal-backdrop").addEventListener("click", (e) => {
    if (e.target.id === "modal-backdrop") closeModal();
  });
});
