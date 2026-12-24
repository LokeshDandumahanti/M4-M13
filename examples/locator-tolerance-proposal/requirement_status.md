# Requirement status: c7b-locator-tolerance-proposal

Modules read: M9 no, M10 yes, M11 yes, M12 yes, M13 yes

DRAFTED 4 · FAIL 1 · NOT_EVALUATED 3 · NO_EVIDENCE 78 · OPEN 1 · PASS 7

| Requirement | Status | Evidence |
| --- | --- | --- |
| SRB-INT-003 | PASS | M12 PASS: M4 weld-nut rules |
| SRB-INT-006 | DRAFTED | M12 DRAFTED: m12_assembly_instructions.md |
| SRB-INT-007 | PASS | M13 PASS: Bolt assembles in 100.000% of samples; Mating nut position Ø0.528 mm is derived, not given. Agree it with the body engineer (SRB-INT-012). |
| SRB-INT-009 | DRAFTED | M13 DRAFTED: Datums A, B, C and general tolerance on the draft drawing. |
| SRB-INT-010 | FAIL | M13 FAIL: floor_mount_hole: 100.0% within Ø0.5; track_mount_hole: 69.7% within Ø0.5 (bends floor_bend, top_bend) |
| SRB-INT-011 | PASS | M13 PASS: Datum A height spread over 4 feet within 1 mm in 100.00% of samples (bend scatter only; floor pan and thickness variation not included). |
| SRB-MFG-002 | NOT_EVALUATED | M11 NOT_EVALUATED: No shop capability profile (M0) was given. Pass --shop <file>. |
| SRB-MFG-003 | PASS | M11 PASS: 16 rule checks, 0 failed |
| SRB-MFG-004 | NOT_EVALUATED | M11 NOT_EVALUATED: Template 'gusseted_L_sloped' is coded, not described as a sheet, so it cannot be unfolded. A one-blank stamping is not shown (HANDOFF section 16). |
| SRB-MFG-005 | NOT_EVALUATED | M11 NOT_EVALUATED: No bend angles: the template is not described as a sheet. |
| SRB-MFG-006 | PASS | M11 PASS: 1 rule checks, 0 failed |
| SRB-QUA-003 | DRAFTED | M13 DRAFTED: 6 special characteristics in the drawing notes. |
| SRB-QUA-012 | OPEN | M13 OPEN: STEP is written without product manufacturing information (PMI). |
| SRB-ASM-001 | DRAFTED | M12 DRAFTED: m12_assembly_instructions.md |
| SRB-ASM-002 | PASS | M12 PASS: Locating pattern does not fit turned or mirrored. |
| SRB-ASM-003 | PASS | M12 PASS: track_mount_hole: Ø32 tool PASS; floor_mount_hole: Ø32 tool PASS |

78 requirements have no evidence from M9 to M13 yet.

## M10 variant C7b_sloped_L_3p2_m10_opt0 (not this concept)

| Requirement | Status | Evidence |
| --- | --- | --- |
| SRB-CST-001 | SCREENED_PASS | CAD mass 275.9 g <= 300 (nominal mass scaled to 3.54 mm) |
| SRB-PER-001 | SCREENED_PASS | Working stress 26.41 MPa < 355 (screened at 2.84 mm) |
| SRB-PER-005 | SCREENED_PASS | Vertical stiffness 7.326 kN/mm >= 5 (screened at 2.84 mm) |
| SRB-PER-005 | SCREENED_PASS | Fore-aft stiffness 4.812 kN/mm >= 2 (screened at 2.84 mm) |
| SRB-PER-006 | SCREENED_PASS | Single-foot first mode 20.11 Hz >= 20 (screened at 2.84 mm) |
| SRB-MFG-003 | PASS | M4 DFM rules at nominal and thinnest sheet |
