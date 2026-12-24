# Phase 2 build plan: AI drafts the DFMEA and test plan

**Status: approved by upstream on 22 December 2026.** Built on branch `phase2-ai-drafts`. The text below is the plan as approved.

A model running on your laptop drafts the risk list (M6) and test plan (M7) from the requirement wording. Every statement shows its source or is marked as an assumption. Code checks each line, and nothing enters a run until you approve it.

## What a yes covers

1. Code changes in `M4-M8-General` only, on a new local branch `phase2-ai-drafts`. It starts after the thin-sheet C6 work is committed, because both touch `scripts/run_project.py`.
2. Downloads of about 6.3 GB, kept in `runs/local-llm` outside Git: the llama.cpp program (30 MB) and two models to compare (2.55 GiB and 3.74 GiB). File hashes are recorded and checked. Your C: drive has about 37 GB free.
3. In step 8, a download of public US recall data (about 21 MB). Nothing about your part is sent.
4. No CalculiX solve, no push, no merge to main and no new Python package. I would ask before any of these.

The model runs on your laptop, so no part data leaves it. That is the working rule until you say otherwise.

## DFMEA in plain terms

A DFMEA (design failure mode and effects analysis) is a table of ways the design could fail, made before the part exists. Each row answers these questions:

| Column | Question it answers | Who fills it in phase 2 |
| --- | --- | --- |
| Function | What must the part do? | Copied from the requirement |
| Failure mode | How could it not do that? | AI drafts |
| Effect | What happens to the person or vehicle? | AI drafts |
| Cause | Why would the design allow it? | AI drafts |
| Prevention | What in the design makes it unlikely? | AI drafts, from existing rules and requirements |
| Detection | Which test or analysis would catch it before production? | AI picks a planned test, or asks for a new one |
| Severity, occurrence, detection (1 to 10) | How bad, how likely, how hard to catch? | **People only.** AI has no field for them |
| Action Priority | Which rows need action first? | Left open |

The test plan (M7) then says how each requirement and each risk will be checked, with a limit that someone approved.

### Example row

I wrote this row by hand to show the format. It is not AI output or an approved risk.

| Part of the row | Text | Source shown beside it |
| --- | --- | --- |
| Function | Feet cannot be fitted in the wrong place | SRB-ASM-002 |
| Failure mode | A foot can be bolted on in the wrong position | SRB-ASM-002 |
| Effect | The seat sits at the wrong height or angle | SRB-PKG-002: foot height and face angle alone set the seat position |
| Cause | The locating hole and slot also accept the wrong foot | **ASSUMPTION, no source** |
| Prevention | Locating features that are not symmetrical | SRB-ASM-002 |
| Detection | DVP-18-FITUP | Existing test, already linked to SRB-ASM-002 |
| Ratings | Not rated |  |

Today’s DFMEA has no row for this requirement.

## Your coworker’s points

| Point | Verdict | What the plan does |
| --- | --- | --- |
| FMEA depends on the plant, machines and process | Right. Most of that belongs in the **process** FMEA (PFMEA), a separate document about making the part | Every cause is tagged design or process. Process causes go on a list of questions for the supplier |
| Trust comes from years of data or experienced engineers | Right, above all for occurrence and detection ratings | AI never rates. Ratings stay open until someone with that experience gives them |
| AI may be making it up or generalising | Right, and it applies to our present table too. Its ten rows and starting ratings are judgement, without failure data | Each statement shows an exact quote, or the word ASSUMPTION |
| Connect the AI to a search engine | Partly. Live search brings in unreviewed text | Step 8 adds official recall records, which you accept one by one before the AI may cite them |

Your idea, starting from the requirements, is sound for finding **what** could fail. It cannot tell you **how often**.

**Industry basis.** The German car industry association’s March 2026 guide has a section on [AI-powered FMEA](https://vda-qmc.de/wp-content/uploads/2026/03/VDA-AI-in-QM_Yellow-Volume.pdf) (pages 116 to 121). It is a non-binding recommendation. It asks for AI entries to be labelled, for an expert to check every entry, for AI to suggest and never decide, and for tests using FMEAs with planted errors. This plan follows all four.

## Where we start

| Fact, checked 22 December 2026 | Value |
| --- | --- |
| Requirements linked to at least one failure mode | 30 of 94 |
| Not linked | 64, of which 25 are checked by document review only |
| Requirement sentences that rest on an assumption | 42 of 96 |
| Failure modes in the seat project, and in the family library | 10 and 16. No engineer has approved the library |
| Graphics card | NVIDIA RTX 4050 Laptop, 6 GB |
| Main memory | 16 GB |

Many of the 64 are paperwork and need no failure mode. Others describe real part risks with no row today, such as cracks when the steel is bent (SRB-MAT-004), squeak and rattle (SRB-PER-007) and sharp fragments after a crash (SRB-SAF-006). Finding these gaps is the AI’s most useful job here.

## How a line gets into the plan

1. **Collect.** Code gathers the only material the AI may use: requirement wording, the family library, the concept’s measured features, its interfaces and the planned tests.
2. **Draft.** The AI works through one small group of requirements at a time. It must give every requirement a failure mode or a reason why none applies.
3. **Check.** Code tests each line against the rules below. A failed line goes back to the AI at most twice. After that it stays visible as “needs fixing”.
4. **Approve.** You approve, edit or reject each line. An edited line is checked again.
5. **Use.** Approved lines go in a separate file. A run uses that file only when told to.

### Checks on every line

| Check | What it catches |
| --- | --- |
| The quote appears word for word in the named source | Invented quotes and IDs |
| Every number and unit in the line appears in its cited text | Invented loads, limits and sample counts |
| Every standard named (IS, ISO, AIS, ASTM and so on) appears in the cited text | Invented standards |
| The part has the feature the line talks about | Weld-seam failures on a part with no weld seam |
| The requirement and test IDs exist and belong together | Broken links |
| No rating, result, pass or fail | AI supplying a judgement |
| Every requirement is covered or has a reason | Silent gaps |
| No second line for the same requirement and library entry | Padding |

A line that cites a requirement marked “assumed” is marked as resting on an assumption too.

**What code cannot check** is whether a real quote supports the claim. In a [2026 medical study](https://arxiv.org/abs/2609.15964), one model gave exact quotes for 98.0% of its claims, but only 37.1% were fully backed by them. The review page therefore puts each quote beside its claim, and that judgement is yours.

### Labels

| Label | Meaning |
| --- | --- |
| Sourced | Every statement has a source that passed the checks |
| Assumption | At least one statement has no source, or rests on an assumed requirement. Approving it needs a short note, and the label stays |
| Needs fixing | A check failed. It cannot be approved |

Approval means “this belongs in our plan”. It does not mean the risk is controlled or the test has passed.

## How C5 and C6 stay the same

- **AI lines are off by default.** Without the new option, M6 and M7 read the same files as today.
- **After each step:** run the changed module’s tests, rebuild C5 and C6 without solving, and compare both with their references. The model server is off during these rebuilds.
- **Stop rule.** If C5 or C6 changes, I stop and explain why.
- **With AI lines on,** only rows are added. The existing rows, the eight simulation cases and the eight decks stay the same.
- **AI cannot add a simulation deck in phase 2.** It may ask for an analysis, which appears as planned work.
- **Saved solves stay with their own run.** A run with AI lines has a new plan file, so it starts with no solver results.
- **No shared file format changes.** AI rows fit `dvp_package` 1.1.0. Their IDs start with `AI-`, so the M9 to M13 team can see them.

## The build steps

### Step 0. Save a C6 reference

C6 has no saved reference today, so a change to it could go unnoticed.

- **Files:** create `baseline/c6/`; modify `scripts/compare_general_baseline.py` (new `--c6` option) and `tests/test_general_baseline.py`.
- **Built:** saved M4 to M7 results and file hashes for `C6_located_L_3p0`, plus a copy of its M9 report.
- **C5 and C6:** no pipeline file changes.
- **Proof:** a fresh C6 rebuild gives the same deck hashes as the solved run `runs/c6-full`. Changing one number or deck line in a copy makes the comparison fail and name it.

### Step 1. One model connection, locked to the laptop

Two separate pieces of code call a model today. One can use the OpenRouter cloud service, and the other accepts any address from a setting. Nothing enforces “local only”.

- **Files:** create `modules/agents/model_client.py` and `tests/test_model_client.py`; modify `modules/llm_client.py`, `workbench/assistant.py`, `core/project.py` (new `data_policy`, default `local_only`) and `Start-VAIPER.ps1`.
- **Built:** `ask_json(messages, schema, project) -> ModelReply` and `require_local(url, project)`. Only `127.0.0.1`, `localhost` and `::1` are allowed. An agent with no model stops and says so. It never falls back to rules.
- **Behaviour change:** workbench chat through OpenRouter stops working for local-only projects.
- **C5 and C6:** the existing calls keep their rule-based fallback, so rebuilds do not change.
- **Proof:** a cloud address, a network address and a look-alike such as `localhost.example.com` are all refused before anything is sent. A redirect to another host is not followed.

### Step 2. Draft format and checks

- **Files:** create `modules/agents/draft.py`, `sources.py`, `checks.py` and `tests/test_draft_checks.py`.
- **Built:** `Claim` (text, source kind, source ID, exact quote), `DfmeaLine`, `TestLine`, `SourceBook.from_project(project, features)` and `check_line(line, book) -> list[Finding]`. Source kinds are requirement, library, part data, planned test, public record, engineer and none.
- **C5 and C6:** new files only. Nothing in a run calls them.
- **Proof:** a set of false lines with one planted error for each check. Every one must be caught and named. Correct lines must pass, including `100,000`, `−30 °C`, `Ø11` and `5 ± 0.5`. Numbers written as words are checked too.

### Step 3. The agent runner, and a trial of two models

A 6 GB card limits the model size, so I test before building on one.

| Model | File size | Why |
| --- | --- | --- |
| [Qwen3.5-4B, 4-bit](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF) | 2.55 GiB | Leaves the most memory for the source text |
| [Qwen3.5-9B, 3-bit](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF) | 3.74 GiB | Larger model, but compressed harder |

The 4-bit 9B file is 5.29 GiB, which leaves too little of the 6 GB for the text. I have not run either model yet.

- **Files:** create `modules/agents/runner.py`, `modules/agents/roles/dfmea.yaml`, `scripts/setup_local_model.py`, `scripts/try_models.py`, `tests/test_agent_runner.py` and `tests/fixtures/agent_tasks/`.
- **Built:** `run_agent(role, book, out_dir) -> DraftFile`, with at most two retries. `ai_steps.jsonl` records the model and its hash, prompt version, source hashes, raw reply, check results, retries and time.
- **C5 and C6:** the runner writes only to its own draft folder.
- **Proof in code:** tests use scripted replies, so they need no graphics card. They cover broken JSON, a cut-off reply, a server that stops halfway, and text in a source that tries to give the AI orders.
- **Trial:** each model drafts three times with the ten existing seat failure modes hidden.

| Trial measure | Pass mark (my proposal) |
| --- | --- |
| Usable replies within two retries | All |
| Existing failure modes found again | At least 8 of 10, in every repeat |
| Clear requirements sorted correctly into part risk or paperwork | At least 10 of 12 |
| Lines that pass the checks without a retry | At least 70% |

The ten modes are a comparison, not the truth, because no expert has approved them. You would see the matches side by side.

**Stop point:** if neither model passes, I stop and bring you the results and the options. I will not lower the pass marks.

### Step 4. The DFMEA agent (M6)

- **Files:** create `scripts/draft.py` and `tests/test_dfmea_agent.py`; modify `modules/agents/roles/dfmea.yaml`.
- **Built:** `python -m scripts.draft dfmea seat_riser --run runs/<name>`. It keeps the ten existing modes and drafts only what is missing. It also lists process causes as supplier questions.
- **C5 and C6:** the command reads a finished run and does not change it.
- **Proof:** each of the 94 requirements ends with a failure mode or a stated reason. The two cost requirements show as absent from the pipeline. No draft holds a rating. The L-bracket project stops with “this project has no requirement wording”.

### Step 5. The test-plan agent (M7)

- **Files:** create `modules/agents/roles/test_plan.yaml` and `tests/test_plan_agent.py`; modify `scripts/draft.py`.
- **Built:** `scripts.draft tests`. For each new failure mode in the draft it links an existing test, or drafts a new one with purpose, set-up, measurement and limit. A limit must quote its requirement. Without one, the line says “limit not agreed”. Sample counts follow the same rule.
- **C5 and C6:** as step 4.
- **Proof:** a test with an invented limit, sample count or load is refused. A new failure mode without a test shows as open. All 94 requirements keep the tests they have today.

### Step 6. Review page and approvals

- **Files:** create `modules/agents/review.py` and `tests/test_draft_review.py`; modify `workbench/server.py`, `workbench/static/workbench.js` and `workbench.css`.
- **Built:** a page with each claim beside its quote, failed checks and assumptions first, and approve, edit or reject. There is no “approve all” button. A rejection or an approved assumption needs a note. Each decision keeps your name, the time and a hash of the line and its sources.
- **C5 and C6:** the present M6 and M7 pages and gates stay as they are.
- **Proof:** a “needs fixing” line cannot be approved, even by calling the server directly. If the wording or the line changes, its approval lapses. A second browser tab cannot overwrite a newer decision.

### Step 7. Use approved lines in a run

- **Files:** create `projects/seat_riser/approved/` and `tests/test_approved_lines.py`; modify `core/project.py`, `orchestrator.py`, `scripts/run_project.py` and `workbench/server.py`.
- **Built:** `Project.with_approved(path) -> Project` and `run_project ... --with-approved <file>`. The run records the file’s hash and writes which rows came from AI, with their sources. Reopening the run loads the same lines. A small change in `modules/m7_dvp/dvp_generator.py` lets approved analyses join the planned work.
- **C5 and C6:** both references must match with the option off. With it on, C6’s eight decks must be identical and its ten existing rows unchanged.
- **Proof:** an unapproved or lapsed line stops the run and is named. New rows show “not rated”. The M6 gate stays closed until people enter ratings and an Action Priority with its reference, as today.

### Step 8. Public failure records

- **Files:** create `scripts/fetch_recalls.py`, `knowledge/recalls.json` and `tests/test_recalls.py`; modify `modules/agents/sources.py`.
- **Built:** a filter over the US road-safety agency’s recall file for seat, seat-track and belt-anchorage records. Each keeps its campaign number, date and exact text. You accept a record before the AI may cite it.
- **C5 and C6:** no run reads this file.
- **Proof:** an unaccepted record cannot be cited. A changed record loses its acceptance.
- **Limit:** a recall shows that a failure has happened. It does not give a rate, so it cannot support an occurrence rating. The data covers US recalls, not India.

### Final check

Run the full test suite once, rebuild C5 and C6, and compare both. Then update `HANDOFF.md`, `README.md` and `CLAUDE.md`, and report what the AI drafted, what the checks refused and what you approved.

## Choices I made, for you to overrule

| Choice | Why | If it is wrong |
| --- | --- | --- |
| AI fills gaps and leaves the ten existing rows alone | C5 and C6 depend on them | The old rows stay unsourced until someone reviews them |
| No Action Priority on AI rows | Our formula is a demonstration rule. It differs from the published table in 276 of 1,000 combinations, and the official table is in a paid handbook | AI rows cannot be ranked yet |
| One small Python runner, no agent framework | Two agents with fixed steps need no more | A framework can be added later |
| No drafts for the L-bracket | It has no requirement sentences, and I must not invent them | `PLAN.md` expected drafts for both brackets, so that goal waits |
| Recall data comes last | The requirements and library are enough for a first draft | The first drafts contain more assumptions |

## Risks

- **The local model may be too weak.** That is why step 3 has a stop point. Published results are mixed: one [study](https://arxiv.org/abs/2411.05054) had models get just over half of an FMEA’s key content right.
- **Approving without reading.** Failed checks and assumptions come first, and each line needs its own decision.
- **Right source, wrong conclusion.** Only a person can catch this. Someone with seat or bracket experience should review a sample.
- **Memory.** A solve needs 6 to 7 GB, so the model and a solve should not run together.

## Still open, and not blocking

- Who gives the severity, occurrence and detection ratings. You are new to DFMEA, and industry practice is a team decision. The IITM or partner reviewer you are looking for would be the right person.
- The official Action Priority table.
- Steel stress-strain data and the real thickness tolerance. Phase 2 does not change what is known about crash strength.

## Not in phase 2

Agents for M4, M5 and M8, AI ratings, AI-made simulation decks, live web search, a process FMEA, the two cost requirements and any M9 to M13 work.

## Sources

- [VDA, Artificial Intelligence in Quality Management, 1st edition, March 2026](https://vda-qmc.de/wp-content/uploads/2026/03/VDA-AI-in-QM_Yellow-Volume.pdf), section 6.4. Read directly.
- [Verbatim quotes in clinical answers, 2026](https://arxiv.org/abs/2609.15964). Abstract read. It is about medicine, used here for the general lesson.
- [FMEA Builder, 2024](https://arxiv.org/abs/2411.05054). It covers equipment maintenance, not car parts.
- [SAE paper 2026-01-0106](https://saemobilus.sae.org/papers/ai-powered-failure-mode-effect-analysis-safety-critical-industry-2026-01-0106). Abstract read. It reports 70 to 90% accuracy for AI ratings, and says AI could not reliably create new detection measures. Both support keeping ratings and test approval with people.
- [Virginia Tech study of ChatGPT for product risk](https://vtechworks.lib.vt.edu/items/01506cca-0075-4ffe-8553-49ede6fb6d90). Abstract read. Experts found it useful for ideas, with errors and generic advice.
- [llama.cpp notes on forced JSON output](https://raw.githubusercontent.com/ggml-org/llama.cpp/HEAD/grammars/README.md). They cover only part of the JSON schema rules, so our own checks are still needed.
- [US recall data page](https://www.nhtsa.gov/nhtsa-datasets-and-apis). It refused automated reading. The file sizes come from a search extract, and I confirmed only that the newer file’s address works.
- The AIAG-VDA FMEA handbook is paid and was not read.

## Your decision

Do you approve this plan, with the AI running only on your laptop?
