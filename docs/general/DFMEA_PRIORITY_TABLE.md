# DFMEA priority table

Made from `modules/m6_dfmea/priority_table.py` and the project's `failure_modes.yaml` by `python -m scripts.export_priority_table`. Change those files, not this page.

## How to read it

Each failure mode gets three ratings from 1 to 10. The table turns them into one letter that says which risk to work on first. The ratings are not multiplied.

- **Severity (S):** how bad the effect is. 10 is worst.
- **Occurrence (O):** how likely the cause is. 10 is most likely.
- **Detection (D):** how likely our checks are to miss it. 10 is most likely to be missed.
- **High:** act, or record why the present controls are enough. **Medium:** should act. **Low:** could act.

## The table

| Severity | Occurrence | D 7 to 10 | D 5 to 6 | D 2 to 4 | D 1 |
|---|---|---|---|---|---|
| 9 to 10 | 8 to 10 | High | High | High | High |
| 9 to 10 | 6 to 7 | High | High | High | High |
| 9 to 10 | 4 to 5 | High | High | High | Medium |
| 9 to 10 | 2 to 3 | High | Medium | Low | Low |
| 9 to 10 | 1 | Low | Low | Low | Low |
| 7 to 8 | 8 to 10 | High | High | High | High |
| 7 to 8 | 6 to 7 | High | High | High | Medium |
| 7 to 8 | 4 to 5 | High | Medium | Medium | Medium |
| 7 to 8 | 2 to 3 | Medium | Medium | Low | Low |
| 7 to 8 | 1 | Low | Low | Low | Low |
| 4 to 6 | 8 to 10 | High | High | Medium | Medium |
| 4 to 6 | 6 to 7 | Medium | Medium | Medium | Low |
| 4 to 6 | 4 to 5 | Medium | Low | Low | Low |
| 4 to 6 | 2 to 3 | Low | Low | Low | Low |
| 4 to 6 | 1 | Low | Low | Low | Low |
| 2 to 3 | 8 to 10 | Medium | Medium | Low | Low |
| 2 to 3 | 6 to 7 | Low | Low | Low | Low |
| 2 to 3 | 4 to 5 | Low | Low | Low | Low |
| 2 to 3 | 2 to 3 | Low | Low | Low | Low |
| 2 to 3 | 1 | Low | Low | Low | Low |
| 1 | 1 to 10 | Low | Low | Low | Low |

## Where it was read

1. [Relyence white paper, 2020](https://relyence.com/wp-content/uploads/2020/09/FMEA-Risk-Assessment-White-Paper.pdf), pages 13 to 15. The table above is this copy.
2. [Action Priority in new FMEA, IJSER 12(4), 2021](https://eprints.uklo.edu.mk/id/eprint/6566/), journal pages 923 and 924.
3. [fmearatings.com](https://fmearatings.com/aiag-vda-fmea-tables), a web page read on 23 December 2026. It disagrees with the other two and is not used.

Copies 1 and 2 agree wherever severity is 4 or more. For severity 2 to 3 with occurrence 8 to 10, copy 1 gives Medium for detection 5 to 10 and copy 2 seems to give Low. Copy 2 was read as text taken from its PDF, which is jumbled there.

### Where copy 3 disagrees

| Severity | Occurrence | Detection | This table | Copy 3 |
|---|---|---|---|---|
| 9 to 10 | 4 to 5 | 1 | Medium | High |
| 9 to 10 | 2 to 3 | 7 to 10 | High | Medium |
| 9 to 10 | 1 | 7 to 10 | Low | Medium |
| 9 to 10 | 1 | 5 to 6 | Low | Medium |
| 7 to 8 | 8 to 10 | 1 | High | Medium |
| 7 to 8 | 4 to 5 | 5 to 6 | Medium | High |
| 7 to 8 | 4 to 5 | 2 to 4 | Medium | High |
| 4 to 6 | 6 to 7 | 7 to 10 | Medium | High |
| 4 to 6 | 6 to 7 | 5 to 6 | Medium | High |
| 4 to 6 | 6 to 7 | 1 | Low | Medium |
| 2 to 3 | 8 to 10 | 2 to 4 | Low | Medium |
| 1 | 8 to 10 | 7 to 10 | Low | Medium |
| 1 | 8 to 10 | 5 to 6 | Low | Medium |
| 1 | 8 to 10 | 2 to 4 | Low | Medium |

None of them is the AIAG and VDA handbook itself. Check the table against a licensed copy before relying on it.

## Starting ratings: Driver-seat riser foot

The ratings are engineering judgement to start a review. No failure rate or detection capability was measured. Only the engineer sets the final ratings and priority.

| ID | Failure mode | S | O | D | Priority | With copy 3 | Why this occurrence | Why this detection |
|---|---|---|---|---|---|---|---|---|
| DFMEA-01 | Bracket web or floor flange tears/fractures under 13 kN belt-anchorage load (LC4) | 10 | 4 | 7 | High | High | Material and geometry rules reduce the tear risk. Installed load sharing and strength still need confirmation. | The belt pull test checks the failure directly. The current single-foot model provides sizing evidence. |
| DFMEA-02 | Projection weld nut strips or pushes out before bracket body yields | 10 | 4 | 6 | High | High | The specified nut and weld schedule address the cause. Projection fusion can vary as the weld process changes. | Push-out and torque-out tests directly challenge the joint. Destructive sampling checks a subset of the welds. |
| DFMEA-03 | Excessive twist/permanent set (> 5 mm) of track-mounting face under 20 g LC1 | 9 | 4 | 7 | High | High | Stiffening features address twist. Eccentric loading and the critical seat positions still need verification. | A representative sled test checks track deformation and lock retention. The static sizing case covers limited behavior. |
| DFMEA-04 | Seat-on-brackets first lateral or fore-aft mode < 20 Hz | 6 | 5 | 6 | Low | Low | Installed track, floor and joint compliance can shift the frequency given by the single-foot screen. | The planned impact-hammer test checks seat-system modes. The coarse single-foot model only screens the bracket concept. |
| DFMEA-05 | Fatigue cracking or more than 20% loss of installation torque after cycling | 7 | 5 | 6 | Medium | High | Bend radius and torque rules reduce risk. Edge condition and bolt settling can still vary in production. | The fatigue rig and crack inspection check the failure after cycling. Sample coverage still needs review. |
| DFMEA-06 | E-coat buildup fouls M10x1.25 weld-nut threads | 8 | 4 | 4 | Medium | High | The specified thread mask or chase addresses coating buildup. Its effectiveness depends on process consistency. | The planned thread gauge directly detects interference. Confirm the inspection coverage and gauge results. |
| DFMEA-07 | Foot height/angle springback shifts H-point > +-2 mm or coplanarity > 1.0 mm | 7 | 5 | 5 | Medium | High | Springback depends on sheet and forming variation. Die compensation still needs first-article measurements. | CMM or scan measurements can find dimensional errors in inspected parts. Check how the sampling covers variation. |
| DFMEA-08 | Nutrunner socket clashes with web (KOZ-07) or under-seat harness chafes edge (KOZ-05) | 8 | 4 | 5 | Medium | High | Clearance and edge rules address known interference points. Final harness and tool envelopes still need confirmation. | Fit-up can expose tool interference and nearby contact. Coverage depends on the installed configuration. |
| DFMEA-09 | Track-to-foot or floor-to-foot joint slips in service or misuse | 8 | 5 | 6 | Medium | High | The torque window addresses clamp load. Grip, engagement, and surface variation still affect slip. | A representative joint test measures slip directly. The current rigid-coupling simulation gives no slip measurement. |
| DFMEA-10 | Corrosion starts at cut edges, formed returns, or weld-nut lands | 7 | 4 | 6 | Medium | High | Coating and drainage rules reduce corrosion risk. Coverage at edges and formed returns can vary. | Environmental testing and coating inspections check selected parts. Long-term and batch variation still need review. |
| DFMEA-11 | Wrong foot is fitted, or a foot is fitted in the wrong position | - | - | - | Not rated | - | - | - |
| DFMEA-12 | Fatigue crack starts at the end or toe of a weld | - | - | - | Not rated | - | - | - |
| DFMEA-13 | Weld is missing, short or not fully fused | - | - | - | Not rated | - | - | - |
| DFMEA-14 | Weld heat pulls the loaded face out of position | - | - | - | Not rated | - | - | - |
