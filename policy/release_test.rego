package aac.release

import rego.v1

nominal := {
    "cryptographically_verified": true,
    "scope": "production",
    "pending_reviews": 0,
    "candidate_evaluation_passed": true,
    "required": {"DOC-11": ["document", "source_snapshot"]},
    "controls": {"DOC-11": {"status": "pass", "kinds": ["document", "source_snapshot"]}},
}

test_fully_verified_passes if {
    decision.allow with input as nominal
}

test_empty_controls_denied if {
    checked := decision with input as nominal with input.controls as {}
    not checked.allow
    "missing_control:DOC-11" in checked.reasons
}

test_missing_kind_denied if {
    changes := {"controls": {"DOC-11": {"status": "pass", "kinds": ["document"]}}}
    checked := decision with input as object.union(nominal, changes)
    not checked.allow
    "evidence_kind_missing:DOC-11:source_snapshot" in checked.reasons
}

test_failed_control_denied if {
    changes := {"controls": {"DOC-11": {"status": "fail", "kinds": ["document"]}}}
    checked := decision with input as object.union(nominal, changes)
    not checked.allow
    "control_not_passing:DOC-11" in checked.reasons
}

test_pending_review_denied if {
    checked := decision with input as object.union(nominal, {"pending_reviews": 1})
    not checked.allow
    "required_reviews_pending" in checked.reasons
}

test_local_evidence_denied if {
    checked := decision with input as object.union(nominal, {"scope": "local_synthetic"})
    not checked.allow
    "scope_not_production" in checked.reasons
}

test_invalid_signature_denied if {
    checked := decision with input as object.union(nominal, {"cryptographically_verified": false})
    not checked.allow
}

test_candidate_eval_failure_denied if {
    checked := decision with input as object.union(nominal, {"candidate_evaluation_passed": false})
    not checked.allow
    "candidate_evaluation_failed" in checked.reasons
}

test_empty_requirements_denied if {
    checked := decision with input as nominal with input.required as {}
    not checked.allow
}
