# AI Act as Code portfolio walkthrough

## Article draft

A model score is only one artifact in an AI decision process. This project
starts with a synthetic CV, extracts professional facts with citations, and
calculates a priority from the frozen classifier. A reviewer sees the score
and citations and records a reason for their own decision. The original
proposal stays available and the audit chain records the review and any override.

On the synthetic holdout, the classifier reached macro-F1 1.00 across 417
independent identities. The first LLM pilot failed two cases with invented
skills, and the grounding check rejected both results. The later pilot used
36 different test identities with the corrected recipe. It completed every
case in the original and reordered layouts, with extraction F1 1.00 in each.
That sample measures one type of formatting change on a generated corpus.

The archivist signs each event batch, saves the exact bytes before delivery
and verifies the stored objects on read-back. A local outage test retained
the same bytes on retry. Recovery verifies the chain through a separately
held checkpoint. The rebuildable Iceberg table has independent storage
authority, and the drill confirmed its snapshot expiration left the original
objects intact.

The dossier binds the JSON and HTML to a PDF with embedded C2PA provenance.
OPA checks the signed evidence and release identities before promotion.
The verified local packet is denied for production. The source-bound local
candidate result and the denial reasons are recorded in the
[gate report](evaluations/operations/gate-local.json). The remaining work is
external custody, a destination recovery exercise and completed human
outcomes at the required cohort sizes.

## Four-minute recording outline

| Time | Screen | Narration |
|---|---|---|
| 0:00–0:35 | Static demo | Introduce the synthetic CV system and the difference between an extraction and a reviewer decision. |
| 0:35–1:25 | Local review queue | Show one proposal, its citations, the reason and the saved human override. Keep credentials outside the recording. |
| 1:25–2:15 | Audit and archive report | Explain recovering events up to a pinned checkpoint and rebuilding Iceberg independently. |
| 2:15–3:05 | Evaluation reports | Show the first failed pilot, fixed-cohort metrics and the disjoint paired-format pilot. |
| 3:05–4:00 | Dossier and OPA output | Verify the C2PA PDF and show why an incomplete local packet is denied for production. |
