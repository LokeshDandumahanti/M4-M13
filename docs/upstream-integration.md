# Integration of the PDF implementation

The PDF's original implementation was located in
[upstream's M4-M8-General repository, branch m10-m13](source-reference-omitted
at commit `4aa683a59baa1ef6e5ec4018007e17da556cc9b3`.

The public profile uses the same full name as the PDF, and the branch's new commits
are attributed to `A upstream`. Its study files and module guide describe
the same design and findings. This is substantially stronger provenance than the
separate synthetic VAIPER demonstrator previously compared.

The canonical source packages, study YAMLs, source tests, checked AI narration and
requirement-status collector are included here. Original file hashes and attribution
are recorded in `upstream-source-manifest.json`; local integration changes are kept
in the working tree.

## Two connected views

- **PDF study workflow**, `/verify`: the source implementation's module reports,
  study configurations, 40-point optimisation, 19/26 feature checks, Gardiner
  springback estimate, rigid tool checks, wrong-hand checks, 200,000-sample
  bend-aware tolerance study, coplanarity, draft drawings and checked AI summaries.
- **M9–M13**, `/downstream`: configurable workflows with source/study/algorithm
  hashes, archived stage revisions, explicit review and release gates, optional
  exact source-method tolerance replay, and additional independent model options.

The M13 source replay uses the actual study file, seed 11 and 200,000 samples.
Its C7b result reproduces approximately 99.97% floor-hole positional acceptance,
69.7% track-hole acceptance and a 0.528 mm mating-nut position budget. These are
model calculations under the study's stated assumptions, not physical measurements.

The source springback formula reproduces approximately 0.31 degrees for C8. Its
Gardiner estimate is selectable alongside a different elastic-perfectly-plastic
pure-bending estimate and measured shop allowances; the models are labelled.

## What these implementations do not establish

The source study itself leaves the optimum's full CalculiX confirmation unfinished.
Real mating CAD, shop capability, coupon data, calibrated springback, fixed stocked
sheet gauges, STEP AP242 PMI, and engineer approval remain engineering inputs or
validation work. Running the software cannot manufacture those missing inputs.

AI may reword computed facts; every draft passes source-quantity, code, negation
and pass/fail checks. Rejected or unavailable drafts use deterministic text.
Approvals and calculation values never come from a model.
