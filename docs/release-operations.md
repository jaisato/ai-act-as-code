# Candidate promotion

The release gate checks externally trusted evidence and the embedded C2PA
claim. Its inputs include the candidate's immutable registry digest, Git source,
model, dataset, extraction recipe and the digest of the bundled policy and
control catalogue. Configure the separate release evidence authority and project
C2PA trust out of band. Its authority includes review of evidence meaning and
whether the underlying checks support each status.

## Build the private candidate

Run the **Build private release candidate** workflow on main with the target
system UUID. The runner builds from a clean Git archive, attaches the exact
source labels, evaluates the image offline, and publishes a private candidate
tag. It then pulls the manifest by digest, checks the Docker image ID against the
evaluated build and reruns the same evaluation offline. Download the
candidate-evidence workflow artifact. It contains the subject, the test result
and the registry reference. Share the artifact only with the release team.

On a development machine, the same build can be exercised without a registry.

    python3 scripts/build_candidate.py --system-id SYSTEM_UUID --output .local/candidate-test

The local subject uses the ID reported by the local Docker engine. Use the GHCR subject for
promotion. The workflow builds linux/amd64. Confirm the destination architecture
before selecting the image.

The source digest is SHA-256 over git archive --format=tar COMMIT. The verifier
checks the revision is an ancestor of the trusted checkout, computes the archive
digest and compares both OCI labels and the pulled repository digest.

## Authorize and promote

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
main before use. This repository was private until 2026-12-05. GitHub Free, Pro and Team
do not provide the required-reviewers protection for private repositories.
See [GitHub deployment environment availability](https://docs.github.com/en/actions/deployment/targeting-different-environments/managing-environments-for-deployment).
On a plan without that protection, the independently authorized release operator
can run the same native gate manually with the evidence packet and independently
supplied trust. Keep the workflow for promotion unused until the protection is available.

For the protected workflow, configure `AAC_EVIDENCE_TRUST` and `AAC_C2PA_ANCHORS` there
and give that workflow access to the private GHCR package.

For independently authorized manual promotion, use a clean trusted main checkout
and an existing GHCR credential with package access. Build release-tools and run
the verifier first without --promote. Review the outcome and have the release
operator rerun it with --promote after approval. The approval and evidence must
bind the exact subject and manifest digest.

    docker build --target release-tools -t ai-act-as-code:release-tools .
    python3 scripts/promote_candidate.py --digest SHA256_DIGEST --bundle BUNDLE_DIR --trust TRUST_DIR

The evidence packet directory and its files must be readable inside the
non-root verifier mount. Keep them in an operator-owned location. Keep the
authority and C2PA signing keys in their independent custody.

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
