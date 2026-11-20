# Candidate promotion

The release gate checks externally trusted evidence and the embedded C2PA
claim. Its inputs include the candidate's immutable registry digest, Git source,
model, dataset, extraction recipe and the digest of the bundled policy and
control catalogue. Configure the separate release evidence authority and project
C2PA trust out of band. Its authority includes review of evidence meaning and
whether the underlying checks support each status.

For an approved candidate build, label the runtime image with
`org.opencontainers.image.revision` and
`org.ai-act-as-code.source.digest`. The source digest is SHA-256 over
`git archive --format=tar COMMIT`. Record the resulting private registry digest
in the release subject. The verifier checks the revision is an ancestor of the
trusted checkout, computes the archive digest and compares both OCI labels and
the pulled repository digest.

Build `release-tools` using the pinned Dockerfile. `aac policy-digest` in this
image reports the exact policy and catalogue identity. Prepare a directory for
that candidate containing:

- `subject.json`, the expected release manifest
- `evidence.json`, the authority-signed evidence index
- `artifacts/`, the files cited by evidence UUID
- `dossier/`, the verified PDF and companion JSON/HTML

The manual GitHub workflow expects this directory under
`release/evidence/<64-hex-digest>/` on main. Set up the
`production-promotion` environment with required reviewers and restrict it to
main before use. Configure `AAC_EVIDENCE_TRUST` and `AAC_C2PA_ANCHORS` there
and give that workflow access to the private GHCR package.

The harness runs the synthetic reference evaluation inside the pulled immutable
runtime image with networking disabled and only the subject mounted. It passes
that process's result to the separate verifier. Pending reviews, missing
mandatory controls or evidence kinds, expired or mismatched evidence, invalid
signatures, unsuccessful model evaluation and policy errors block promotion.
The approved tag, if explicitly requested, is an additional name for the same
manifest digest. Deploy with the digest itself in the production Compose overlay.

`make test-policy` exercises Rego and the complete verification path with
ephemeral fixture keys and evidence. The actual production workflow requires
independent approval, registry access and valid production evidence. The local
demo is scoped `local_synthetic` and is rejected by the production gate.
