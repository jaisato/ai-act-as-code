# Phase 4 evaluation

The frozen classifier was evaluated on all 417 test identities using reference
features. The 1,251 translations were evaluated by language. Demographic
statistics use one record per identity to avoid counting translations as
independent observations. All six fixed age/gender groups met the minimum of
100 identities and 30 examples of each class.

Macro-F1 was 1.00 overall and in each language. Equalized odds difference was
0.00 for both dimensions. Selection rates and demographic parity differences
are reported separately. The report includes 95% percentile bootstrap intervals
using 500 resamples of identities within each cohort. Calibration bins, Brier
score (0.00024) and distances from the recommendation threshold describe
uncertainty on this generator. With a simple synthetic rubric and zero observed
errors, bootstrap intervals for error rates can be degenerate.

A labelled faulty-decision fixture flips recommendations for one protected group.
The evaluator rejected it on macro-F1 and equalized odds. Protected attributes
remain confined to evaluation, and this fixture has no path into model inference.

The real local InferaGate pilot used 36 test identities with IDs at or above
00300, disjoint from the phase 2 reports, whose largest evaluated ID was 00249.
The pilot kept the frozen recipe and balanced the six profile/language strata
and both labels. It scored 36/36 records with field F1 and classifier macro-F1
of 1.00. A paired repeat reordered fields and added blank lines. It also scored
36/36 with both F1 scores of 1.00, a measured loss of 0.00 against the 0.05 limit.

The measured groups come from the synthetic generator. The live sample is small
and tests one layout perturbation. Group metrics after human decisions require
enough actual reviews and remain unavailable. The original phase 2 pilot failure
remains in the evidence record.

Reproduce the reference evaluation and faulty fixture with `make eval-quality`.
The real pilot uses `aac eval-live --split test --limit 36 --fresh`; add
`--layout` for its paired repeat. Run `aac eval-layout` on the two JSON reports.
See the [reports and checksums](evaluations/phase4/manifest.json) and the
[Fairlearn metric definitions](https://fairlearn.org/main/user_guide/assessment/common_fairness_metrics.html).

## Comparing actual reviewers with original proposals

In the native trainer image, `aac eval-reviews` accepts a recovered audit
chain, an independently held signed checkpoint, public checkpoint trust,
an expected system and the inference source. It verifies the complete chain,
binds each reviewed decision to its original result digest and uses the first
resolution per holdout identity. It reports abstentions and repeated identities
separately and compares the same scored cases before and after review. The same
cohort-size rules apply to the paired subset, including language strata.

The current integration fixtures exercise the comparison and rejection of a
small sample. The required numbers of independent actual reviews have yet to
be collected. No post-review fairness outcome is asserted.
