"use strict";

const field = id => document.getElementById(id);
let token = "";
let selected = null;
let after = null;
const systemId = new URLSearchParams(window.location.search).get("system_id");

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    redirect: "error",
    credentials: "omit",
    headers: { Authorization: "Bearer " + token, ...options.headers }
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(response.status + " " + (typeof data.detail === "string" ? data.detail : ""));
  }
  return data;
}

function message(value) {
  field("message").textContent = value;
}

async function queue(cursor = null) {
  selected = null;
  field("proposal").hidden = true;
  field("queue").replaceChildren();
  field("next").hidden = true;
  const filters = new URLSearchParams({ limit: "50" });
  if (systemId) filters.set("system_id", systemId);
  if (cursor) filters.set("after", cursor);
  const rows = await api("/v1/reviews/queue?" + filters);
  for (const row of rows) {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = row.case_id + " · " + row.job_id;
    button.addEventListener("click", () => openProposal(row.job_id).catch(error => message(error.message)));
    item.append(button);
    field("queue").append(item);
  }
  after = rows.length === 50 ? rows.at(-1).job_id : null;
  field("next").hidden = !after;
  message(rows.length ? "" : "Cola vacía / Queue empty");
}

async function openProposal(id) {
  selected = null;
  field("proposal").hidden = true;
  const state = await api("/v1/assessments/" + id + "/review");
  if (state.status !== "pending") {
    await queue();
    message("Ya resuelta / Already resolved");
    return;
  }
  const proposal = state.proposal;
  const [cv, dataset] = await Promise.all([
    api("/v1/cases/" + encodeURIComponent(proposal.case_id)), api("/v1/dataset")
  ]);
  if (dataset.dataset_digest !== proposal.dataset_digest) throw new Error("dataset_version_mismatch");
  if (cv.case_id !== proposal.case_id) throw new Error("case_mismatch");
  field("cv").textContent = cv.text;
  field("facts").textContent = JSON.stringify({
    source: proposal.provenance.source,
    model_digest: proposal.model_digest,
    prediction: proposal.prediction,
    citations: proposal.citations
  }, null, 2);
  selected = { id, digest: state.proposal_digest, attempt: null };
  field("decision").value = "";
  field("reason").value = "";
  field("proposal").hidden = false;
}

field("load").addEventListener("click", () => {
  if (field("token").value.trim()) token = field("token").value.trim();
  field("token").value = "";
  queue().catch(error => message(error.message));
});
field("next").addEventListener("click", () => queue(after).catch(error => message(error.message)));
field("save").addEventListener("click", async () => {
  if (!selected) return;
  const decision = field("decision").value;
  const reason = field("reason").value.trim();
  if (!decision || reason.length < 10) {
    message("Selecciona una resolución y añade un motivo de al menos 10 caracteres. / Choose a resolution and enter at least 10 characters.");
    return;
  }
  const body = JSON.stringify({ proposal_digest: selected.digest, decision, reason });
  if (selected.attempt?.body !== body) selected.attempt = { body, key: crypto.randomUUID() };
  const attempt = selected.attempt;
  field("save").disabled = true;
  try {
    const review = await api("/v1/assessments/" + selected.id + "/review", {
      method: "POST", headers: { "Content-Type": "application/json", "Idempotency-Key": attempt.key },
      body: attempt.body
    });
    await queue();
    message(review.overridden ? "Modificación guardada / Override saved" : "Resolución guardada / Resolution saved");
  } catch (error) {
    message(error.message);
  } finally {
    field("save").disabled = false;
  }
});
