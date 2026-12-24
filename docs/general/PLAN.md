> Copy of the plan document, exported 22 December 2026 (https://claude.ai/artifact/4GmikwQv5wcbjpwqbRNgLo).
> Status: PROPOSED. upstream chose to start with phase 1 (general core). He has not approved the whole plan or a detailed build plan.
> It was written before the starting point was finished. Where it differs from HANDOFF.md, HANDOFF.md wins.

# VAIPER: from one bracket to a generalised agentic pipeline

Dec 21, 2026 · @upstream

This plan covers **M4 to M8**: concepts, screening, DFMEA, test plan and CAE set-up. Split them into a core that knows nothing about any part, and a versioned **family pack** that holds everything specific to a kind of part. Then run one agent loop in each module: AI drafts, tools compute, checks decide, an engineer approves. The first step is to turn C5 into the first family pack and prove the core on a second bracket.

## What ties the code to C5 today

The bracket is written into every module from M4 to M8, mostly as Python rather than data. This is from the working copy on 21 December 2026, read without running it.

| Area | What is fixed to the bracket | Where it should live |
| --- | --- | --- |
| Data model (`schemas/pipeline.py`) | Four templates, four foot positions, sheet of 2.0 to 3.2 mm, six result metrics | Family pack, plus an open metric register |
| Run control (`orchestrator.py`) | One requirements file, load case LC4, assumption A17, five rear-inboard concepts | Project file |
| M4 geometry (`templates.py`, `topo_opt.py`) | Four hand-written shapes. The L shapes put their bolts at ±19 mm. The load-path study assumes floor pads below and a load at top centre | Feature-based templates in the family pack |
| M4 rules (`dfm_check.py`) | Three named holes, and limits looked up by assumption number | Rule file applied to every hole, bend and flange found |
| M5 screening (`coarse_fea.py`) | One floor hole, one track hole, a 12 mm clamp radius, a quarter of the seat mass | Interface roles and load cases |
| M6 DFMEA (`dfmea_generator.py`, `review.py`) | Ten failure modes typed into the code, with starting ratings keyed to those ten | Failure-mode library, selected by function and feature |
| M7 test plan (`dvp_generator.py`) | Eight CAE cases and six physical tests typed into the code. LC1 to LC7 must exist | Load case and test templates |
| M8 decks (`mesher.py`, `deck_builder.py`) | Floor is always fixed and track always loaded. Any other interface is refused | CAE recipe built from interface roles |
| Results (`ccx_runner.py`, `evidence.py`) | Stiffness is read along X and Z at the track. DVP-04-WORK has its own rules | Named result probes and per-case rules |
| Workbench (`server.py`, `assistant.py`) | Stages M4 to M8, bracket sliders, a seat-riser prompt | Generated from the family pack |

**Already reusable:** versioned schemas, run manifests with file hashes, the gated run, evidence that goes stale when inputs change, the solve queue, mesh quality checks, and M9’s separation of solver, acceptance and validity status.

Three findings change the plan:

- **There is little AI in the pipeline yet.** A model is called for dimension edits, the chat assistant and mesh deviation notes. `ai_log.jsonl` records ordinary code steps, with no model, prompt or tool calls.
- **The requirements have no wording.** The input file holds 94 requirement IDs with priority and method, but no requirement sentences. The M6 and M7 agents need that text to judge what a requirement means.
- **C5’s gussets are not modelled as bent sheet.** They are boxes fused to the profile with no bend at the join, so C5 has no true flat pattern. M4 to M8 can use the shape as drawn, so this does not block the plan.

## Target architecture

*Diagram: Every module runs the same loop and stops at an engineer (Target architecture: three inputs, one loop, one record)*

Project file · This part: requirements, · loads, material, interfaces\
Family pack · This kind of part: shapes, · rules, failure modes, tests\
Knowledge base · Shop capability, past parts, · lessons, standards summaries\
Orchestrator: runs modules M4 to M8 in dependency order\
Agent proposes · LLM drafts a typed · plan or change\
Tools compute · CAD, mesh, solver, · DFM, preflight\
Checks decide · schema, units, rules, · coverage, limits\
Engineer gate · approve, edit, or · send back\
a check fails: fix and retry, up to a set limit\
the engineer asks for changes\
approved\
an input changed: rerun only what is stale\
Record store · Versioned outputs with file hashes, requirement links, every AI step, every approval. · The run folder stays the source of truth.

The model proposes inputs and wording. It never supplies a result: every mass, stress, cost and pass or fail comes from a tool, and every limit comes from an approved requirement.

Three ways to generalise were considered:

- **Family packs with agents (recommended).** AI chooses and fills tested templates. A new part in a known family needs data only. A new family needs an engineer to approve its pack once.
- **AI writes CAD and decks from scratch for each part.** It covers more shapes, but each output is new code to verify. The module plan already names this as a risk and a stretch goal.
- **Configuration files without agents.** Simplest to verify, but an engineer still writes every DFMEA, test plan and report by hand.

## Part families

A family is a set of parts that share shapes, interfaces, failure modes and tests. The first is **formed bolted brackets**: constant-thickness sheet, straight bends, bolted or weld-nut joints. It covers the current L, gusseted L, U and hat shapes. Deep-drawn parts, tubes and castings stay out of scope.

| Pack file | What it holds | C5 example |
| --- | --- | --- |
| `family.yaml` | Name, version, scope limits, parameters with units and ranges, approver | Thickness 2.0 to 3.2 mm |
| `interfaces.yaml` | Each interface’s role (fixed, loaded, datum, contact, keep-out), joint type and clamp size | Floor hole is fixed, track hole is loaded |
| `templates/` | Shapes built from sheet features: base, flange, bend, hole, slot, rib | Gusseted L |
| `dfm_rules.yaml` | Rule, formula, limit, source | Hole to bend at least 2.5t + R |
| `load_cases.yaml` | Load case templates and the probes that read results | Vertical stiffness at the track |
| `failure_modes.yaml` | Failure modes tied to a function, feature or joint | Weld nut pushes out |
| `verification.yaml` | Test templates and acceptance forms | Push-out test, five samples |
| `cae_recipe.yaml` | Element type, mesh rules, joint idealisation | C3D10, rigid coupling |
| `golden/` | A reference part with expected results | C5 |

A **project file** then describes one part: requirement text and sources, load values, material, chosen family and version.

Four design rules make this work:

1. **Roles replace names.** M8 fixes every interface marked fixed and loads every one marked loaded. Two or six bolts then need no new code.
2. **Features carry their own tags.** A hole feature reports its face, axis and diameter, so rules and mesh sets apply to any number of holes.
3. **New templates are bent by construction.** Each flange belongs to a bend with a radius, so the bend rules in M4 always apply. It also lets M11 unfold the part later.
4. **No part names in the core.** An automated test fails if a core module mentions a seat, a track, C5 or an `SRB-` ID.

When no family fits, the pipeline stops and says so. An agent may draft a new pack from an existing one, and an engineer approves it after its reference part passes.

## Module contracts

Each module reads and writes named, versioned JSON, so modules can be built and replaced separately. `dvp_package` and `deck_manifest` already exist at version 1.0.0. The M4, M5 and M6 outputs exist as files but still need a version.

| Module | Output contract | AI first pass | Tools that compute or check | Engineer decides |
| --- | --- | --- | --- | --- |
| M4 Concepts | `concept_set` | Picks templates and parameters | CAD build, DFM rules, load path | Edits and shortlist |
| M5 Screening | `screening_result` | Explains the trade-offs | Coarse FEA, scoring | Concept choice |
| M6 DFMEA | `dfmea` | Selects and adapts failure modes, cites the source | Requirement links, gap check | Ratings and actions |
| M7 Test plan | `dvp_package` | Drafts cases and procedures | Every requirement has a test | The plan |
| M8 CAE model | `deck_manifest` | Explains set-up deviations | Mesher, deck writer, preflight | Set-up and idealisation |

**What comes in.** M1 to M3 are represented by the project file: requirement text, targets, load values, material and interfaces. A person fills it in for now. If M1 to M3 are built later, they write the same file.

**What goes out.** M9 to M13 read the run folder through the versioned contracts and `run_manifest.json`, as they do today.

**M9 gets one small change.** It must read results by probe name instead of the fixed track node and X and Z stiffness, because a second bracket’s results would otherwise be unreadable. It gets no agent and no new reports.

## Agents, tools and engineer gates

Build one agent runtime with a role file per module, instead of five separate agents. A role file names the module’s instructions, the inputs it may read, the tools it may call, its output contract, its checks and its retry limit.

**Tools** wrap code that mostly exists: build CAD, check DFM, screen, mesh, write decks, run preflight, solve, assess, search the knowledge base. Each has typed inputs, writes only to the run folder and returns file hashes. Agents get no open shell and cannot edit requirements, limits or approvals.

**Long solves** go to the existing solve queue. The agent stops and resumes when results land, because a full set of eight C5 decks is estimated at about an hour on eight cores.

**Every gate shows the same review page:**

- the proposal, and what changed since the last approved version
- check results, with missing results shown as open and never as passed
- sources behind each AI statement, and the assumptions it made
- approve, edit, or send back with a comment

An approval covers the exact file hashes on that page. If any of them changes, the gate reopens. In a gated run, no module starts until the gates before it are approved. The current demo mode can continue past pending gates, so its outputs should stay marked as unapproved.

**Workflow engine:** start with plain Python and keep the run folder as the saved state. The module plan allows this or LangGraph. LangGraph can pause for a person, but it needs its own saved state and [reruns a paused step from the start](https://docs.langchain.com/oss/python/langgraph/interrupts), which is awkward around meshing and solving. The role files and tools would carry over if you switch later.

## Traceability and reruns

Every output lists the IDs and hashes of what it was made from. Within M4 to M8 those links form one chain: requirement, parameter, concept, failure mode, test, load case, deck, solver result.

- **AI step record.** Module, model and version, prompt version, inputs and sources with hashes, tool calls, output, checks, retries, and the engineer’s decision and edits. This replaces the current `ai_log.jsonl` entries.
- **Partial rerun.** When an input changes, everything downstream of it is marked stale. Only stale modules rerun, and their gates reopen. If a rerun gives the same output hash, the modules after it stay valid.
- **Storage.** Files in the run folder remain the source of truth. A small SQLite index makes the links searchable and can be rebuilt from the files.

The links need to be right from the first phase, because adding them later means reworking every module.

## Local LLM option

Keep one model interface with a local and a cloud setting, chosen per project. A project marked **local only** must refuse cloud calls in code, because part data can be confidential. The workbench already talks to llama.cpp, Ollama and OpenRouter, so this extends existing code.

The start script expects Qwen2.5 3B with an 8,192-token context. That suits chat and dimension edits, but is likely too small for drafting a DFMEA or test plan. Its folder, `runs/local-llm`, is not on the laptop at present.

| Graphics memory | Candidate to test | Model file |
| --- | --- | --- |
| 8 GB | Qwen3.5-9B, 4-bit | 5.6 GB |
| 16 GB | gpt-oss-20b | 12.1 GB |
| 24 GB | Qwen3.6-35B-A3B, 4-bit | 20.4 GB |

Sizes come from an October 2026 [comparison by memory](https://vdf.ai/blog/best-local-llm-by-vram/). Its [tool-use scores](https://vdf.ai/blog/best-local-llm-for-agents-tool-calling/) are reported by each vendor and cannot be ranked against each other. Choose by running about 20 VAIPER tasks with known answers, such as finding C5’s known failure modes and test links.

llama.cpp can force output into a JSON schema, but it [does not enforce minimum and maximum on decimal numbers](https://raw.githubusercontent.com/ggml-org/llama.cpp/HEAD/grammars/README.md). Range checks must therefore stay in Pydantic. If the model is unavailable, the module should stop and say so. Today some calls silently fall back to rules.

## Roadmap

Three phases cover M4 to M8, and each ends with a test that can be shown. None needs partner data. Durations are left out because they depend on team size.

| Phase | Build | Done when |
| --- | --- | --- |
| **1. General core** | Formed-bracket family pack, project file, interface roles, feature-based templates, dependency links, result probes for M9 | C5 gives the same mass, check outcomes and eight decks from its pack. A second bracket with two fixed bolts reaches decks that pass preflight, and one solved case is read correctly, with no core code change |
| **2. Agents for M6 and M7** | Agent runtime, AI step record, review page, local and cloud models | Both brackets get a DFMEA and test plan drafted by AI, checked by tools and approved line by line. A local-only run makes no cloud call |
| **3. Agents for M4, M5 and M8** | Template and parameter proposals, trade-off notes, set-up review | An engineer takes a third bracket from project file to checked decks by reviewing five gates |

M6 and M7 come first for agents because most of their content is written text, which is where AI saves the most typing. M4, M5 and M8 are mostly computation.

**Start with phase 1.** Agents built on today’s code would inherit the bracket assumptions and need rewriting. Phase 1 should branch after the current C5 solve work is merged, because both touch the schemas and M8.

A good second part is a plain L-shaped equipment bracket with two fixed bolts and one loaded face. It breaks the one-hole assumption while staying in the same family.

C5 keeps its current fused-gusset shape, so its results can be compared like for like. Whether the gussets are bent or welded matters only when someone needs a flat pattern in M11.

## Risks and open questions

- **Refactoring changes C5 results.** Save the current C5 outputs as the reference before touching the code, and compare after each step.
- **Plausible but wrong AI text.** Every statement needs a source or is marked as an assumption. The DFMEA draws on a reviewed library and shows gaps where the library has nothing.
- **Engineers approve without reading.** Show changes and failed checks first, and ask for a reason on overrides.

Questions for the team:

- [ ] Which real part should be the second bracket? (phase 1)
- [ ] Who can supply the full SRB-REQ-001 Rev B wording? (phase 2)
- [ ] What graphics card will run the local model? (phase 2)
- [ ] Must all part data stay local, or only partner data? (phase 2)
