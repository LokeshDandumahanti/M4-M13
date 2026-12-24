# VAIPER simulation investigation

The peak is located at the edge of the idealized rigid floor clamp. Independent reading of the eight original FRD files agrees with the viewer within 1.14e-13 MPa. No stress parsing error was found.

The corrected study imprints the existing 10 mm clamp circle into the mesh geometry. It preserves the CAD volume, dimensions, material and applied load. This removes the changing node cutoff boundary, while retaining the idealized rigid fixture.

| Mesh mm | Nodes | Surface displacement mm | Nodal stress p99 MPa | Peak nodal stress MPa |
|---:|---:|---:|---:|---:|
| 2.4 | 70,316 | 0.172371 | 131.770 | 353.213 |
| 2.0 | 102,858 | 0.173022 | 129.885 | 386.242 |
| 1.6 | 166,182 | 0.175055 | 130.670 | 446.395 |

Final successive changes are 1.16% displacement, 0.60% p99 and 13.48% peak. Displacement and p99 satisfy the 5% criterion over both comparisons. Peak stress does not.

The final peak is node 45466 at (11.151788, -1.540685, 0) mm, 0.4623 mm beyond the 10 mm floor clamp radius. This supports an unresolved rigid/free fixture-edge concentration. A finite washer, contact and fixture-compliance model requires actual fixture geometry, contact/preload assumptions and material data. No guessed stiffness or filtered stress has been substituted.

The corrected and original studies use different meshing of the fixture boundary. Their difference is model sensitivity and does not measure physical prediction error. Physical validation remains unavailable.

Reproduce in a separate study using the full refinement CLI option `--conforming-clamps`. Mixed mesh methods cannot be resumed in one study.

Latest result viewer: http://127.0.0.1:8876/?run=c7b-full-clamp-conforming-fea-142607-l3&stage=M9

The parent study is `runs/c7b-full-clamp-conforming/full_refinement/report.json` within the application repository. Raw solver evidence is retained in each linked run. GPU setup is paused.
