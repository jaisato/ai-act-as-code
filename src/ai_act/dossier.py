"""Render evidence-backed dossiers and sign the PDF with embedded C2PA provenance."""

import html
import io
import json
from importlib.resources import files
from pathlib import Path
from typing import Any

from jinja2 import Environment, select_autoescape

from ai_act.contracts import ControlStatus, EvidenceKind
from ai_act.dataset import canonical, digest
from ai_act.evidence import EvidenceError, ReleaseEvidence
from ai_act.object_store import bytes_digest

ASSERTION = "org.ai-act-as-code.dossier"
SECTIONS = (
    ("Purpose and instructions", ("USE-13", "TRANS-50")),
    ("Design and version history", ("DOC-11",)),
    ("Data and lineage", ("DATA-10",)),
    ("Testing and performance", ("EVAL-15",)),
    ("Human oversight", ("HUMAN-14",)),
    ("Risk management", ("RISK-09",)),
    ("Logging and retention", ("LOG-12", "KEEP-19")),
    ("Deployment and monitoring", ("DEPLOY-26", "MON-72")),
)


def document(body: ReleaseEvidence, seal_digest: str) -> dict[str, Any]:
    controls = {control.control_id: control for control in body.controls}
    sections = []
    for title, codes in SECTIONS:
        rows = []
        for code in codes:
            result = controls.get(code)
            rows.append(
                {
                    "id": code,
                    "status": result.status.value if result else ControlStatus.UNAVAILABLE.value,
                    "reason": result.reason
                    if result
                    else "Awaiting evidence or responsible reviewer.",
                    "citations": [str(ref) for ref in result.evidence_refs] if result else [],
                }
            )
        sections.append({"title": title, "rows": rows})
    return {
        "schema_version": 1,
        "scope": body.scope,
        "subject": body.subject.model_dump(mode="json"),
        "descriptor": body.descriptor.model_dump(mode="json"),
        "pending_reviews": body.pending_reviews,
        "evidence_seal_digest": seal_digest,
        "sections": sections,
        "evidence": [item.model_dump(mode="json") for item in body.evidence],
        "standards_review": "pending",
        "publication_status": "technical_draft_for_human_review",
    }


def structured_metrics(body: ReleaseEvidence, folder: Path) -> list[dict[str, Any]]:
    """Include numeric fields from known, version-matched evaluation reports."""
    definitions = {
        "classifier_on_synthetic_reference_features": (
            "macro_f1",
            "accuracy",
            "holdout_base_cases",
        ),
        "paired_real_inferagate_layout_perturbation": (
            "original_field_f1",
            "perturbed_field_f1",
            "macro_f1_loss",
            "cases",
        ),
    }
    measurements = []
    for envelope in body.evidence:
        if envelope.kind != EvidenceKind.TEST_REPORT:
            continue
        data = (folder / envelope.artifact_locator).read_bytes()
        if bytes_digest(data) != envelope.artifact_digest:
            raise EvidenceError("citation_changed_during_dossier_generation")
        try:
            report = json.loads(data)
        except (UnicodeDecodeError, ValueError):
            continue
        if not isinstance(report, dict) or report.get("scope") not in definitions:
            continue
        if (
            report.get("dataset_digest") != body.subject.dataset_digest
            or report.get("model_digest") != body.subject.model_digest
            or ("prompt_digest" in report and report["prompt_digest"] != body.subject.prompt_digest)
        ):
            raise EvidenceError("evaluation_subject_mismatch")
        metrics = {}
        for field in definitions[report["scope"]]:
            value = report.get(field)
            if type(value) in {int, float}:
                metrics[field] = value
        measurements.append(
            {"evidence_id": str(envelope.evidence_id), "scope": report["scope"], "metrics": metrics}
        )
    return measurements


def pdf_bytes(doc: dict[str, Any]) -> bytes:
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    styles = getSampleStyleSheet()
    story = []

    def add(value: str, style: str) -> None:
        story.append(Paragraph(html.escape(value).replace("\n", "<br/>"), styles[style]))

    add("AI Act as Code · Technical dossier", "Title")
    add("Annex IV working draft · Synthetic assessment system · Human review pending", "Normal")
    for label, value in doc["descriptor"].items():
        if label != "schema_version":
            add(f"{label.replace('_', ' ').capitalize()}: {value}", "BodyText")
    add("Release identity", "Heading2")
    for key, value in doc["subject"].items():
        add(f"{key}: {value}", "BodyText")
    add(f"Pending assessment reviews: {doc['pending_reviews']}", "BodyText")
    for section in doc["sections"]:
        add(section["title"], "Heading2")
        for row in section["rows"]:
            add(f"{row['id']} · {row['status']} · {row['reason']}", "BodyText")
            if row["citations"]:
                add(", ".join(row["citations"]), "BodyText")
        story.append(Spacer(1, 6))
    for measurement in doc["measurements"]:
        add(f"Measurement · {measurement['scope']}", "Heading3")
        add(str(measurement["evidence_id"]), "BodyText")
        for metric, value in measurement["metrics"].items():
            add(f"{metric}: {value}", "BodyText")
    add("Standards applicability and legal assessment require human review.", "BodyText")
    add("Citations", "Heading2")
    for item in doc["evidence"]:
        add(f"{item['evidence_id']} · {item['kind']} · {item['artifact_digest']}", "BodyText")
    out = io.BytesIO()
    SimpleDocTemplate(out, title="AI Act as Code technical dossier").build(story)
    return out.getvalue()


def context_options(anchors: str) -> dict[str, Any]:
    return {
        "builder": {"thumbnail": {"enabled": False}},
        "verify": {
            "verify_trust": True,
            "remote_manifest_fetch": False,
            "check_ocsp": False,
            "certificate_status_fetch": False,
        },
        "trust": {"user_anchors": anchors, "trust_anchors": anchors},
    }


def verify_pdf(path: Path, doc: bytes, webpage: bytes, anchors: str) -> dict[str, Any]:
    import c2pa

    expected = {"json_digest": bytes_digest(doc), "html_digest": bytes_digest(webpage)}
    with (
        c2pa.Context.from_dict(context_options(anchors)) as ctx,
        c2pa.Reader(path, context=ctx) as reader,
    ):
        state = reader.get_validation_state()
        active = reader.get_active_manifest()
        if state != "Trusted" or not active:
            raise EvidenceError("c2pa_pdf_not_trusted")
        assertions = [
            item["data"] for item in active.get("assertions", []) if item["label"] == ASSERTION
        ]
        if assertions != [expected]:
            raise EvidenceError("c2pa_document_digest_mismatch")
    return {"verified": True, "c2pa_state": state, "pdf_digest": bytes_digest(path.read_bytes())}


def build_dossier(
    body: ReleaseEvidence,
    seal_digest: str,
    output: Path,
    certs_pem: bytes,
    key_pem: bytes,
    anchors: str,
    measurements: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    import c2pa

    doc = document(body, seal_digest) | {"measurements": measurements or []}
    raw = canonical(doc)
    env = Environment(autoescape=select_autoescape(default_for_string=True))
    template = (files("ai_act") / "templates/dossier.html").read_text()
    webpage = env.from_string(template).render(doc=doc).encode("utf-8")
    definition = {
        "title": "AI Act as Code technical dossier",
        "assertions": [
            {
                "label": ASSERTION,
                "data": {
                    "json_digest": bytes_digest(raw),
                    "html_digest": bytes_digest(webpage),
                },
            }
        ],
    }
    output.mkdir(mode=0o700)
    unsigned, signed = output / ".unsigned.pdf", output / "dossier.pdf"
    unsigned.write_bytes(pdf_bytes(doc))
    try:
        with c2pa.Context.from_dict(context_options(anchors)) as ctx:
            info = c2pa.C2paSignerInfo(b"es256", certs_pem, key_pem, None)
            with c2pa.Signer.from_info(info) as signer, c2pa.Builder(definition, ctx) as builder:
                builder.set_intent(
                    c2pa.C2paBuilderIntent.CREATE, c2pa.C2paDigitalSourceType.DATA_DRIVEN_MEDIA
                )
                builder.sign_file(unsigned, signed, signer)
        verified = verify_pdf(signed, raw, webpage, anchors)
    finally:
        unsigned.unlink()
    (output / "dossier.json").write_bytes(raw)
    (output / "dossier.html").write_bytes(webpage)
    return verified | {"subject_digest": digest(doc["subject"]), "json_digest": bytes_digest(raw)}


def inspect_dossier(
    directory: Path, expected_subject: dict[str, Any], anchors: str
) -> dict[str, Any]:
    raw = (directory / "dossier.json").read_bytes()
    webpage = (directory / "dossier.html").read_bytes()
    if json.loads(raw)["subject"] != expected_subject:
        raise EvidenceError("dossier_release_subject_mismatch")
    return verify_pdf(directory / "dossier.pdf", raw, webpage, anchors)
