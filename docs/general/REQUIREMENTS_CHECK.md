# The seat requirements document against the pipeline

Compared on 22 December 2026: SRB-REQ-001 Rev B (Word document, dated 2 December 2026, "draft for review") with `inputs/srb_req_001.json` and a C5 run. No CalculiX solve was run.

## What matches

- The document has 96 requirements. The pipeline has 94 of them, and each matches in section, source, method, priority and assumption numbers.
- All 7 load cases, the 7 forming limits and the 19 planned checks in section 15 are in the pipeline.
- The wording, sources and all 25 assumptions are now in `projects/seat_riser/requirement_wording.json`. The project will not load if they disagree with the requirements file. The workbench shows them beside each requirement. No number is read from this file.

## What does not match

| Item | Document | Pipeline |
|---|---|---|
| SRB-CST-002, SRB-CST-003, A24 | Price at most ₹50 a foot, tooling paid back over 3 years | Absent. Adding them changes the plan that M9 reads |
| SRB-INT-008 (must) | One 8 mm hole and one 8 x 10 mm slot on every foot | C5 and C3 have none, so they now fail M4. C6 has both, in a draft layout |
| SRB-MAT-008 (must), SRB-SAF-007 (should) | Analyse at minimum thickness and minimum yield, with capacity at least 1.2 x load | Minimum yield is used. Thickness is nominal, and no 1.2 check is run |
| SRB-SAF-003 (must) | 13 kN belt share plus the seat's inertia share | 13 kN only, split equally forward and up. The split is a demo assumption |
| SRB-PER-004 (must) | 1,500 N and 600 N misuse, set at most 1 mm | Rig test and system analysis only. The share per foot is missing |
| SRB-PER-002 (must) | 100,000 cycles, 0 to 500 N with ±250 N | Rig test and planned analysis only. No fatigue data |
| SRB-SAF-009 (should) | At most 5 mm after LC1 | Sled test. LC1 is screening only until there is approved plasticity data |

**The three simulation limits all rest on assumptions:** 0.1 mm residual (SRB-PER-001), 5 and 2 kN/mm (SRB-PER-005, "assumed starting targets") and 20 Hz (A15). The 355 MPa yield is assumption A19. The document says the OEM must confirm or replace them.

## What the document's rules do to C5

Quick M5 screen, one foot, coarse mesh. The locating hole and slot use the existing draft layout, because the vehicle positions are not known.

| C5 variant | Mass (max 300 g) | Vertical (min 5 kN/mm) | Fore-aft (min 2 kN/mm) | First mode (min 20 Hz) |
|---|---|---|---|---|
| 2.8 mm, as now | 263.6 g | 10.4 | 4.2 | 22.3 Hz |
| 2.57 mm | 244.7 g | 8.4 | 3.3 | 20.01 Hz |
| 2.8 mm with hole and slot | 261.1 g | 9.1 | 3.2 | 20.6 Hz |
| **2.57 mm with hole and slot** | 242.4 g | 7.3 | 2.6 | **18.5 Hz, fails** |
| 3.0 mm with hole and slot | 276.9 g | 10.9 | 4.0 | 22.7 Hz |
| 2.77 mm with hole and slot | 258.6 g | 8.8 | 3.1 | 20.4 Hz |

2.57 and 2.77 mm are 0.23 mm below nominal. HNP Steel's table, based on EN 10051:2024, gives 0.20 mm for 2.5 to 3.0 mm strip up to 1,200 mm wide, plus 15% for steel above 300 MPa yield. Both 2.8 and 3.0 mm fall in that row. For strip over 1,500 mm the same sum gives 0.28 mm. This was read as a search extract, not in the standard, and the IS tolerance was not checked. One voestalpine table shows 0.34 mm.

## C6, added on 22 December 2026

upstream approved C6 the same day. It is C5 in 3.0 mm sheet with the hole and slot. The bolts sit 20.5 mm from the web centre instead of 19 mm, and the locators 31 mm along and 13 mm to each side. The base is 3 mm longer, the top flange 4 mm shorter and the foot 2 mm narrower. Hole distances run from the true start of the bend.

| C6 thickness | Mass (max 300 g) | Vertical (min 5 kN/mm) | Fore-aft (min 2 kN/mm) | First mode (min 20 Hz) |
|---|---|---|---|---|
| 3.0 mm, nominal | 281.2 g | 10.1 | 5.0 | 23.8 Hz |
| 2.77 mm | 262.7 g | 8.3 | 4.1 | 21.3 Hz |
| 2.72 mm | 258.6 g | 8.0 | 3.9 | 21.0 Hz |

These are M5 screens of one foot. All 8 decks pass preflight at 3.0 mm. An M10 weld nut adds about 9 g (a stainless catalogue weight), so the foot is near 291 g before coating. Bend radius and floor bolt distance sit exactly on their limits. The gussets are still fused blocks, as in C5.

**Gate.** upstream decided on 22 December 2026 that a seat concept without the hole and slot fails M4. In a run of all six concepts, C3 and C5 fail this gate, C2 and C4 fail hole-to-bend, C1 is flagged in M5, and C6 is the only eligible one (score 72.7). The rebuild of the saved C5 results still reports a warning, so it can be compared.

**Solves.** All 8 C6 decks were solved at 3.0 mm the same day and read by M9. All completed, on the current model.

| Check | C6 | C5, saved | Limit | Outcome |
|---|---|---|---|---|
| Working-load stress | 58.3 MPa | 59.2 MPa | below 355 MPa | Pass |
| Permanent set | - | - | at most 0.1 mm | Not evaluated: the model is elastic |
| Vertical stiffness | 10.25 kN/mm | 10.60 kN/mm | at least 5 | Pass |
| Fore-aft stiffness | 5.16 kN/mm | 4.21 kN/mm | at least 2 | Pass |
| First mode, one foot | 23.86 Hz | 22.43 Hz | at least 20 Hz | Pass, screening only |
| LC1, LC2, LC4, LC7 | Solved | Solved | None | Screening only. The stresses are not strength results |

**Thin sheet.** upstream agreed on 22 December 2026 to solve C6 at 2.72 mm as a stated assumption. It is not an approved tolerance. All 8 decks completed.

| Check | C6 at 2.72 mm | C6 at 3.0 mm | Limit | Outcome at 2.72 mm |
|---|---|---|---|---|
| Bare foot mass | 258.6 g | 281.2 g | at most 300 g | Pass |
| Working-load stress | 79.1 MPa | 58.3 MPa | below 355 MPa | Pass |
| Permanent set | - | - | at most 0.1 mm | Not evaluated |
| Vertical stiffness | 7.92 kN/mm | 10.25 kN/mm | at least 5 | Pass |
| Fore-aft stiffness | 3.93 kN/mm | 5.16 kN/mm | at least 2 | Pass |
| First mode, one foot | 20.97 Hz | 23.86 Hz | at least 20 Hz | Pass by 0.97 Hz, screening only |
| LC1, LC2, LC4, LC7 | Solved | Solved | None | Screening only |

The stress is the single highest point, and the thin model has a finer mesh, so part of its rise may come from the mesh. That was not separated.

M9 marks every result as exploratory, because the material curve and the joints are not validated. A pass here does not close a requirement.

## Decisions for upstream, most important first

1. **Add C6.** Done, see above. C5 stays unchanged as the reference. A concept without locating features now fails M4, which rules out C5 and C3.
2. **Analyse at minimum thickness (SRB-MAT-008).** Recommended for C6 onwards. C6 was solved once at an assumed 2.72 mm and passed. The standard decks still use nominal. Making this the rule needs an approved sheet tolerance.
3. **Where the hole-to-bend distance starts.** The document says "bend line" and cites PTC Creo, without defining it. A search found no Creo page that settles it. The pipeline measures 10.5 mm on C5, against 10.0 mm. From the true start of the bend it is 9.1 mm, which fails. C6 uses the true start, and C1 to C5 keep the old measurement.
4. **Add the two cost requirements.** Recommended, with a planned cost review. They need the plan file to change, so tell the M9 to M13 team.
5. **Misuse, fatigue and LC1 set.** Nothing to decide yet. They need the load share per foot, fatigue data and an approved stress-strain curve.

## Requirement by requirement

"Now" is what a tool does today. "Planned" is where the evidence must come from. None of the planned work has been done.

| ID | Priority | Now | Planned | Assumptions |
|---|---|---|---|---|
| SRB-REG-001 | M | - | DVP-05-LC1 (screen), DVP-05-LC2 (screen), DVP-13-SLED (system test) | - |
| SRB-REG-002 | M | - | DVP-05-LC4 (screen), DVP-14-PULL (system test) | A4 |
| SRB-REG-003 | M | - | DVP-15-TYPE (system test) | A8 |
| SRB-REG-004 | S | - | DVP-19-REG (document review) | - |
| SRB-REG-005 | M | - | DVP-13-SLED (system test), DVP-14-PULL (system test), DVP-15-TYPE (system test), DVP-19-REG (document review) | - |
| SRB-REG-006 | M | - | DVP-19-REG (document review), DVP-19-PROCESS (document review) | - |
| SRB-REG-007 | M | - | DVP-03-SPLIT (system analysis), DVP-14-PULL (system test), DVP-15-TYPE (system test), DVP-19-REG (document review) | - |
| SRB-REG-008 | M | - | DVP-19-REG (document review) | - |
| SRB-SAF-001 | M | - | DVP-05-LC1 (screen), DVP-05-LC2 (screen), DVP-05-LC4 (screen), DVP-05-LC7 (screen), DVP-05-LC3 (test), DVP-03-SPLIT (system analysis), DVP-13-SLED (system test), DVP-14-PULL (system test), DVP-15-TYPE (system test), DVP-15-ROBUST (system analysis) | A3 |
| SRB-SAF-002 | M | - | DVP-05-LC1 (screen), DVP-05-LC2 (screen), DVP-05-LC4 (screen), DVP-05-LC7 (screen), DVP-05-LC3 (test), DVP-04-SYSTEM (system analysis), DVP-05-SYSTEM (system analysis), DVP-13-SLED (system test), DVP-14-PULL (system test) | - |
| SRB-SAF-003 | M | - | DVP-05-LC4 (screen), DVP-M18-CORRELATION (test), DVP-03-SPLIT (system analysis), DVP-14-PULL (system test) | - |
| SRB-SAF-004 | S | - | DVP-15-ROBUST (system analysis) | A10 |
| SRB-SAF-005 | S | - | DVP-05-LC4 (screen), DVP-05-SYSTEM (system analysis) | a value marked assumed |
| SRB-SAF-006 | M | - | DVP-05-LC7 (screen), DVP-05-LC3 (test), DVP-05-SYSTEM (system analysis), DVP-13-SLED (system test), DVP-14-PULL (system test), DVP-15-TYPE (system test), DVP-15-ROBUST (system analysis) | - |
| SRB-SAF-007 | S | - | DVP-05-LC4 (screen), DVP-M18-CORRELATION (test), DVP-04-SYSTEM (system analysis), DVP-05-SYSTEM (system analysis) | a value marked assumed |
| SRB-SAF-008 | M | - | DVP-05-LC1 (screen), DVP-05-LC2 (screen), DVP-13-SLED (system test) | - |
| SRB-SAF-009 | S | - | DVP-05-LC1 (screen), DVP-13-SLED (system test) | a value marked assumed |
| SRB-PER-001 | M | Stress and residual limits. The elastic model cannot judge permanent set | DVP-04-WORK (simulation), DVP-11-UTM-RIG (test) | A12, a value marked assumed |
| SRB-PER-002 | M | - | DVP-12-FATIGUE (test), DVP-07-FATIGUE-ANALYSIS (system analysis) | A13, a value marked assumed |
| SRB-PER-003 | S | - | DVP-12-FATIGUE (test) | a value marked assumed |
| SRB-PER-004 | M | - | DVP-11-UTM-RIG (test), DVP-04-SYSTEM (system analysis) | A14, a value marked assumed |
| SRB-PER-005 | S | Both stiffness limits | DVP-04-STIFF-Z (simulation), DVP-04-STIFF-X (simulation), DVP-11-UTM-RIG (test) | a value marked assumed |
| SRB-PER-006 | M | One foot only. The requirement is for the installed seat | DVP-06-MODAL (screen), DVP-06-SEAT (system test) | A15 |
| SRB-PER-007 | S | - | DVP-18-FITUP (system test) | - |
| SRB-PER-008 | S | - | DVP-18-FITUP (system test) | a value marked assumed |
| SRB-MAT-001 | M | - | DVP-10-DRAWING (inspection) | A19 |
| SRB-MAT-002 | M | 355 MPa is an input. Coupons must prove it | DVP-08-COUPONS (external test) | A19 |
| SRB-MAT-003 | M | E and Poisson ratio are inputs. The crash stress-strain curve is missing | DVP-08-COUPONS (external test) | - |
| SRB-MAT-004 | M | - | DVP-08-COUPONS (external test) | - |
| SRB-MAT-005 | M | - | DVP-08-COUPONS (external test) | - |
| SRB-MAT-006 | M | - | DVP-19-SUPPLY (document review) | - |
| SRB-MAT-007 | M | - | DVP-19-SUPPLY (document review) | - |
| SRB-MAT-008 | M | Range 2.0 to 3.2 mm. Decks use nominal thickness, not minimum | DVP-10-DRAWING (inspection) | A19 |
| SRB-MAT-009 | M | - | DVP-19-SUPPLY (document review) | - |
| SRB-ENV-001 | M | - | DVP-17-COATING (external test) | A20 |
| SRB-ENV-002 | M | - | DVP-16-CORROSION (external test) | A20 |
| SRB-ENV-003 | S | - | DVP-16-CORROSION (external test) | - |
| SRB-ENV-004 | M | - | DVP-17-COATING (external test) | a value marked assumed |
| SRB-ENV-005 | M | - | DVP-17-COATING (external test) | a value marked assumed |
| SRB-ENV-006 | S | - | DVP-17-COATING (external test) | A21, a value marked assumed |
| SRB-ENV-007 | M | - | DVP-19-SUPPLY (document review) | A18 |
| SRB-ENV-008 | M | - | DVP-19-SUPPLY (document review) | - |
| SRB-PKG-001 | M | Size against the design space | DVP-02-DMU (system analysis) | A17 |
| SRB-PKG-002 | M | - | DVP-02-DMU (system analysis) | A16, A3 |
| SRB-PKG-003 | M | - | DVP-02-DMU (system analysis) | A16 |
| SRB-PKG-004 | M | - | DVP-02-DMU (system analysis), DVP-18-FITUP (system test) | - |
| SRB-PKG-005 | M | - | DVP-02-DMU (system analysis), DVP-18-FITUP (system test) | - |
| SRB-PKG-006 | M | - | DVP-10-DRAWING (inspection), DVP-18-FITUP (system test) | a value marked assumed |
| SRB-PKG-007 | S | - | DVP-10-DRAWING (inspection), DVP-18-FITUP (system test) | - |
| SRB-PKG-008 | M | - | DVP-02-DMU (system analysis) | - |
| SRB-INT-001 | M | - | DVP-10-DRAWING (inspection) | A18 |
| SRB-INT-002 | M | - | DVP-10-DRAWING (inspection) | A18 |
| SRB-INT-003 | M | - | DVP-10-DRAWING (inspection) | - |
| SRB-INT-004 | M | - | DVP-09-WELDNUT (test) | - |
| SRB-INT-005 | M | - | DVP-09-WELDNUT (test) | - |
| SRB-INT-006 | M | - | DVP-11-JOINT (system test) | A18 |
| SRB-INT-007 | M | - | DVP-10-DRAWING (inspection) | - |
| SRB-INT-008 | M | A concept without both fails M4 (C3 and C5). Positions are not checked | DVP-10-CMM (test), DVP-10-DRAWING (inspection) | a value marked assumed |
| SRB-INT-009 | M | - | DVP-10-CMM (test), DVP-10-DRAWING (inspection) | - |
| SRB-INT-010 | M | - | DVP-10-CMM (test), DVP-10-DRAWING (inspection) | a value marked assumed |
| SRB-INT-011 | M | - | DVP-10-CMM (test), DVP-10-DRAWING (inspection) | a value marked assumed |
| SRB-INT-012 | M | - | DVP-02-DMU (system analysis) | - |
| SRB-MFG-001 | M | - | DVP-19-PROCESS (document review) | - |
| SRB-MFG-002 | M | - | DVP-19-PROCESS (document review) | - |
| SRB-MFG-003 | M | Forming rules, except bend relief and prototype bend tolerance | DVP-01-DFM (design review) | - |
| SRB-MFG-004 | S | - | DVP-01-DFM (design review) | - |
| SRB-MFG-005 | S | - | DVP-01-DFM (design review) | a value marked assumed |
| SRB-MFG-006 | M | - | DVP-09-WELDNUT (test), DVP-19-PROCESS (document review) | a value marked assumed |
| SRB-MFG-007 | M | - | DVP-19-PROCESS (document review) | - |
| SRB-MFG-008 | M | - | DVP-19-PROCESS (document review) | - |
| SRB-MFG-009 | M | - | DVP-19-PROCESS (document review) | - |
| SRB-QUA-001 | M | - | DVP-19-PROCESS (document review) | - |
| SRB-QUA-002 | M | - | DVP-19-PROCESS (document review) | - |
| SRB-QUA-003 | M | - | DVP-10-DRAWING (inspection), DVP-17-COATING (external test), DVP-19-PROCESS (document review) | A3 |
| SRB-QUA-004 | M | - | DVP-19-PROCESS (document review) | - |
| SRB-QUA-005 | M | - | DVP-19-PROCESS (document review) | - |
| SRB-QUA-006 | M | - | DVP-19-PROCESS (document review) | - |
| SRB-QUA-007 | M | - | DVP-19-PROCESS (document review) | - |
| SRB-QUA-008 | M | - | DVP-19-PROCESS (document review) | A25 |
| SRB-QUA-009 | M | - | DVP-10-CMM (test), DVP-10-DRAWING (inspection), DVP-19-PROCESS (document review) | - |
| SRB-QUA-010 | M | - | DVP-19-PROCESS (document review) | - |
| SRB-QUA-011 | S | - | DVP-19-PROCESS (document review) | - |
| SRB-QUA-012 | M | - | DVP-19-PROCESS (document review) | - |
| SRB-ASM-001 | M | - | DVP-18-FITUP (system test) | a value marked assumed |
| SRB-ASM-002 | M | - | DVP-18-FITUP (system test) | - |
| SRB-ASM-003 | M | Tool radius only, not the 100 mm approach | DVP-18-FITUP (system test) | - |
| SRB-ASM-004 | S | - | DVP-18-FITUP (system test) | - |
| SRB-ASM-005 | S | - | DVP-18-FITUP (system test) | - |
| SRB-ASM-006 | S | - | DVP-19-PROCESS (document review) | - |
| SRB-CST-001 | M | CAD mass per foot. Not the set, and without nuts or coating | DVP-10-DRAWING (inspection) | A23 |
| SRB-CST-002 | M | - | **Not in the pipeline** | A24, A9 |
| SRB-CST-003 | S | - | **Not in the pipeline** | A24 |
| SRB-CST-004 | S | - | DVP-01-DFM (design review) | a value marked assumed |
| SRB-SUS-001 | M | - | DVP-19-SUPPLY (document review) | - |
| SRB-SUS-002 | M | - | DVP-19-SUPPLY (document review) | - |
| SRB-SUS-003 | S | - | DVP-19-SUPPLY (document review) | - |
