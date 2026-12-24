# Add a bracket

A new bracket needs two things: a shape in the family pack and a project folder. Neither needs code.

## 1. Describe the shape

Add a template to `families/formed_bolted_bracket/family.yaml`. This one is in the pack:

```yaml
angled_tab:
  label: Base with angled tab
  parameters: [thickness_mm, base_flat_mm, ...]     # declared at the top of the file, with their ranges
  editable: [thickness_mm, base_flat_mm, ...]       # the ones that get a slider
  sheet:
    thickness: thickness_mm
    inside_radius: inside_bend_radius_mm
    relief: {width: relief_width_mm, depth: relief_depth_mm}
    panels:
      base: {length: base_flat_mm, width: base_width_mm}
      tab: {joins: base, edge: start, bend: up, angle: bend_angle_deg, length: tab_flat_mm, width: tab_width_mm}
    holes:
      - {tag: base_hole, panel: base, at: [bolt_from_bend_mm, -bolt_spacing_mm / 2], diameter: bolt_hole_dia_mm}
    faces:
      base_bottom: {panel: base, side: bottom}
```

**Sizes** are numbers or formulas of the declared dimensions, with `+ - * /` and brackets. `t` is the thickness and `R` the inside bend radius.

| Part | How to write it |
|---|---|
| First panel | Lies flat. Its length runs along X and its width along Y. `at` moves it |
| Other panels | `joins` names an earlier panel. `edge` is `start`, `end`, `left` or `right` of that panel. `bend` is `up` or `down` |
| `length`, `width` | Flat sizes, without the bend. Without a width, the panel is as wide as the edge it is on. `offset` moves it along that edge |
| `angle` | Degrees the sheet turns through, 90 if left out. At 90 degrees a flat length is the outside size less `t + R` for each bend |
| `cut` | Straight cut across a corner, for a taper or a gusset: `cut: {end_left: [along, across]}`. Corners are `end_left`, `end_right` and, on the first panel only, `start_left` and `start_right`. Two cuts can meet at a point |
| `beyond` | How far a panel reaches past the `left` or `right` end of its bend, so that it can meet another panel |
| `welds` | `{tag: weld_left, panels: [gusset_left, upright]}`. The two panels must touch. They are joined over their whole contact at full thickness, which is an assumption |
| `stands_at` | Makes a panel a separate flat plate, cut on its own and welded on. It stands upright with its length along X. The three numbers are the middle of its start edge, on its +Y face. Its thickness goes towards -Y, and its `left` edge is the upper one. It needs a weld, and cannot carry holes, ribs or bends. See `Z_side_plates` |
| `contact_width` of a weld | How much of the sheet edge the two panels share, `t` if left out. Use `t / 2` for a half-open corner joint. The weld length is the contact area divided by it, and counts flat panels only, not the bends |
| `at` of a hole | Distance from the panel's start edge, then sideways from its middle. The start edge is where the panel joins its parent |
| Slot | Give a hole a `length`. `runs` is `along` or `across`. Use `kind: slot` for a locating slot. A bolt in a slot stays a bolt hole, and is measured at its worst position |
| `pressed` | Ribs and round embosses: `{tag: base_rib, panel: base, at: [along, across], side: top, depth: .., width: .., length: ..}`. `at` is the middle of the shape. `side` is the side it stands out from. `width` is where the sheet leaves the flat, so it includes the sloping walls. Without a `length` it is a round emboss. `runs` is `along` or `across`. `wall_angle` is the steepest slope, 45 degrees if left out. The bends of the shape use the part's inside radius |
| `bend_ribs` | A rib pressed into a bend from the outside: `{tag: bend_rib, panel: upright, reach: .., width: .., offset: ..}`. `panel` is the one that starts with the bend. `reach` runs from each end of the bend to where the ridge leaves the outer face. `width` is the opening in the middle of the bend. `offset` moves it sideways |
| `relief` | One size for every notch. A notch is cut on each side where a bend stops short of the edge. Depth runs from the start of the bend |
| `faces` | Tags for the faces that a project clamps or loads. `bottom` and `top` follow the sheet round its bends |

A pressed shape has to stay on one flat panel. The builder refuses one that runs into an edge, a bend, a hole or another shape, one too narrow for its depth, and one that stands out from a tagged face.

The builder refuses a part whose panels run into each other or touch without a weld when bent, or overlap when flat. A cut flange is checked at its shortest side, so one that ends in a point at its bend fails the flange rule. Two bends that meet at a corner need both flanges shortened, with relief between them.

Raise `version` in `family.yaml` when the pack changes, and `family_version` in each project.

## 2. Make the project

Copy `projects/equipment_bracket/` and edit its files. That project is invented and only tests the software, so replace every value and delete `test_only: true`, or the workbench will not offer the part. Point each interface at a hole or face tag of the new shape, choose the forming rules, and list the concepts. Every value needs a source. Mark the ones that have none as assumptions.

- List `relief_width`, `relief_depth` and `weld_length` in `dfm.rules` for a shape that has them. A feature that no rule covers does not pass M4.
- For a shape with welds, list the three weld failure modes and `weld_inspection` from the pack. `needs: weld` keeps them out of a concept without welds. M6 stops if a concept has welds and the project lists no weld mode.
- For a shape with ribs or embosses, list the five `pressed_...` rules, or the four `bend_rib_...` rules for a rib across a bend, the three failure modes with `needs: pressed` and `pressed_inspection`. M6 stops here too if no such mode is listed.
- A rule that cannot be measured does not pass. For example, a part with a single bolt has no bolt spacing. Name that hole under `not_checked` with the reason.
- Record where each limit, load, failure mode and test comes from in the project's `basis.yaml`. Rules from the pack already have a record. A value without a source states its gap. `/basis` in the workbench shows what is still missing as "No record", and `tests/test_basis.py` fails until every item has one.
- For an exact flat size, set `k_factor` to the place of the K-factor in the requirements file. Without it only a range is given.

## 3. Run it

```powershell
uv run --no-sync python -m scripts.run_project <id> --out runs/<name>
```

This does not solve anything. The flat pattern is in `m4_concepts/<concept>_flat.json`.

## Not covered

A hole inside an emboss, hems, curved outlines and holes across a bend. These need a builder in `templates.py`.

A bent gusset is joined to the part only at its own bend. Without a weld to the upright it adds little stiffness: compare `L_side_gussets` with `L_welded_gussets`.

A pressed shape keeps the full sheet thickness in the model, which is an assumption. A press thins the sheet. `stretch_pct` in the features file is the average stretch if no metal is drawn in from around the shape, and some places stretch more. Compare it with the elongation of the steel. For a rib across a bend, `across_pct` is the growth straight across the rib at the bend. That is the larger one, because the ridge itself is shorter than the way round the corner. No rule judges these numbers, and splitting is not checked.

A rib across a bend meets the flat sheet at a sharp corner in the model. Stress along that corner is not reliable.

A weld bead is not drawn or checked for tool access. Weld strength, heat effects and distortion are not checked. Stress at the end of a weld is not reliable, because the model has a sharp corner there.
