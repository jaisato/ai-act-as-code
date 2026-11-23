from collections import Counter

from ai_act.dataset import LANGUAGES, cases
from ai_act.quality import GROUPS, MIN_GROUP, MIN_PER_CLASS, planned_review_cases


def test_campaign_assigns_all_holdout_identities_one_balanced_translation() -> None:
    selected = planned_review_cases()
    holdout = {case.base_id for case in cases() if case.split == "test"}
    assert {case.base_id for case in selected} == holdout
    assert len(selected) == len(holdout)
    assert all(case.split == "test" for case in selected)

    groups = [
        [case for case in selected if getattr(case, name) == value]
        for name, values in (GROUPS | {"language": LANGUAGES}).items()
        for value in values
    ]
    for group in groups:
        labels = Counter(case.label for case in group)
        assert len(group) >= MIN_GROUP and min(labels[0], labels[1]) >= MIN_PER_CLASS
    for label in (0, 1):
        counts = Counter(case.language for case in selected if case.label == label)
        assert max(counts.values()) - min(counts.values()) <= 1
