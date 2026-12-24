# Sources for the formed bolted bracket pack

The pack is a DRAFT. No engineer has approved it. The full research note, with links, is
[Industry basis for the bracket cases](https://claude.ai/artifact/CXAC2jT837CDyP5VvNJXvj).

The software reads the record of each item from `families/formed_bolted_bracket/basis.yaml`, and the part's own loads,
limits, failure modes and tests from `projects/<id>/basis.yaml`. Those files are newer than the table below and win where
they differ. See them at `/basis` in the workbench or in `engineering_basis.md` of a run.

| Content | Basis | Status |
|---|---|---|
| Inside bend radius 1.0t | HLH bending guide | Guide, not a controlled standard |
| Hole to bend 2.5t + R | Epocrafter, Hulk Metal and Atlas guides. They measure from the bend tangent line | The seat riser measures from another line. Open point |
| Hole to edge 2t | PTC Creo default, Xometry | Guide |
| Flange length 4t | The Fabricator, Protolabs | Guide |
| Bolt centre to edge 1.2 d, bolt spacing 2.4 d | EN 1993-1-8 summary. Spacing is 2.2 d along the load and 2.4 d across it | Building-steel standard, used as screening advice |
| Bend relief 1.5t wide, t + R deep | SendCutSend, Protocase and handbook advice, read as search extracts. Widths run from 0.5t to 1.5t | Guide. Not confirmed on the full pages |
| Weld length 30 mm | EN 1993-1-8 4.5.1(2), for fillet welds, read as search extracts. The clause asks for the larger of 30 mm and 6 throats | Not confirmed in the standard. Building-steel rule, used as screening advice |
| Failure modes | Published bracket failure studies, SSAB bending advice, weld-nut test procedure | Springback and edge corrosion are engineering judgement |
| Rib and emboss depth 3t, 3t to holes and edges, 3t + R to bends | Shop design guides (DFMPro, Justway, SMLease, LS Manufacturing), read as search extracts | They disagree on edges, from 2t to more than 3t. Not for one steel grade, and not a standard |
| Rib across a bend: reach 4t, 8t to holes, 8t + R to edges | Shop design guides for 45 degree gussets (sheetmetal.me and others), read as search extracts | The meaning of "flat edge" in the 4t rule is an interpretation. Not a standard |
| Pressed-shape failure modes and inspection | Engineering judgement | No thinning limit is chosen |
| Weld failure modes and weld inspection | ISO 5817:2023 for quality levels B, C and D of fusion welds in steel of 0.5 mm or more, scope read only | The causes and controls are engineering judgement. No quality level is chosen |
| Random vibration and shock tests | ISO 16750-3 (2007 and 2012 text), VW 80000 (December 2022) | The 2023 edition of ISO 16750-3 was not available |

The pack holds no ratings and no load values. A project states its own loads and limits.
