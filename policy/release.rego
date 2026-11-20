package aac.release

import rego.v1

default allow := false

allow if {
    input.cryptographically_verified == true
    input.scope == "production"
    input.pending_reviews == 0
    input.candidate_evaluation_passed == true
    count(input.required) > 0
    count(deny) == 0
}

deny contains "scope_not_production" if {
    input.scope != "production"
}

deny contains "required_reviews_pending" if {
    input.pending_reviews != 0
}

deny contains "candidate_evaluation_failed" if {
    input.candidate_evaluation_passed != true
}

deny contains message if {
    some id in object.keys(input.required)
    not input.controls[id]
    message := sprintf("missing_control:%s", [id])
}

deny contains message if {
    some id in object.keys(input.required)
    result := input.controls[id]
    result.status != "pass"
    message := sprintf("control_not_passing:%s", [id])
}

deny contains message if {
    some id in object.keys(input.required)
    result := input.controls[id]
    some kind in input.required[id]
    not kind in result.kinds
    message := sprintf("evidence_kind_missing:%s:%s", [id, kind])
}

decision := {"allow": allow, "reasons": sort([reason | some reason in deny])}
