"""Built-in coarse C3D10 finite-element solver for M5 screening."""

from __future__ import annotations

import math
import threading
from pathlib import Path
import gmsh
import numpy as np
from scipy.sparse import bmat, coo_matrix, csc_matrix, diags
from scipy.sparse.linalg import LinearOperator, eigsh, splu

from core.project import Project
from modules.m8_cae_prep.couplings import check_clamp_areas, coupled_nodes, surfaces_in
from schemas.pipeline import ConceptArtifact

# 4-point Hammer Gauss quadrature on unit tetrahedron
_A = (5.0 + 3.0 * math.sqrt(5.0)) / 20.0
_B = (5.0 - math.sqrt(5.0)) / 20.0
_GP_RST = np.array([[_B, _B, _B], [_A, _B, _B], [_B, _A, _B], [_B, _B, _A]], dtype=float)
_GP_W = np.array([1.0 / 24.0] * 4, dtype=float)


def _dn_drst(r: float, s: float, t: float) -> np.ndarray:
    """Derivatives of Gmsh Tet10 shape functions wrt (r,s,t), shape (3, 10)."""
    l_coords = [1.0 - r - s - t, r, s, t]
    dl = np.array([
        [-1.0, -1.0, -1.0],
        [1.0, 0.0, 0.0],
        [0.0, 1.0, 0.0],
        [0.0, 0.0, 1.0],
    ])
    dn = np.zeros((3, 10), dtype=float)
    for i in range(4):
        dn[:, i] = (4.0 * l_coords[i] - 1.0) * dl[i]
    for k, (i, j) in enumerate([(0, 1), (1, 2), (2, 0), (0, 3), (2, 3), (1, 3)], start=4):
        dn[:, k] = 4.0 * (l_coords[i] * dl[j] + l_coords[j] * dl[i])
    return dn


_DN_GP = np.stack([_dn_drst(r, s, t) for r, s, t in _GP_RST], axis=0)


def _mesh_c3d10(artifact: ConceptArtifact, project: Project, char_len: float = 4.0):
    """Mesh the concept and return the node indices that each fixed and loaded interface couples."""
    regions = {region.tag: region for region in artifact.tagged_regions}
    check_clamp_areas(project.interfaces("fixed", "loaded"), regions)
    gmsh.initialize(interruptible=threading.current_thread() is threading.main_thread())
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add(artifact.parameters.concept_id)
        gmsh.model.occ.importShapes(str(artifact.step_path))
        gmsh.model.occ.synchronize()
        gmsh.option.setNumber("Mesh.CharacteristicLengthMin", char_len * 0.45)
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", char_len)
        gmsh.option.setNumber("Mesh.CharacteristicLengthFromCurvature", 1)
        gmsh.option.setNumber("Mesh.Optimize", 1)
        gmsh.option.setNumber("Mesh.OptimizeNetgen", 1)
        gmsh.option.setNumber("Mesh.ElementOrder", 2)
        gmsh.option.setNumber("Mesh.HighOrderOptimize", 0)
        gmsh.model.mesh.generate(3)

        ntags, ncoords, _ = gmsh.model.mesh.getNodes()
        tag_to_idx = {int(t): i for i, t in enumerate(ntags)}
        coords = np.asarray(ncoords, dtype=float).reshape(-1, 3)

        _, et_nodes = gmsh.model.mesh.getElementsByType(11)
        conn = np.vectorize(tag_to_idx.__getitem__)(np.asarray(et_nodes, dtype=int).reshape(-1, 10))

        nsets: dict[str, set[int]] = {}
        for r in artifact.tagged_regions:
            s_nodes: set[int] = set()
            for stag in surfaces_in(r):
                sn, _, _ = gmsh.model.mesh.getNodes(2, stag, includeBoundary=True)
                for t in sn:
                    s_nodes.add(tag_to_idx[int(t)])
            nsets[r.tag] = s_nodes
        coupled = {item.id: np.array(sorted(coupled_nodes(item, regions, nsets, coords)), dtype=int)
                   for item in project.interfaces("fixed", "loaded")}
        return coords, conn, coupled
    finally:
        gmsh.finalize()


def _assemble_c3d10(coords: np.ndarray, conn: np.ndarray, e: float = 210000.0, nu: float = 0.3, rho: float = 7.85e-9):
    n_nodes = len(coords)
    n_elems = len(conn)
    pts = coords[conn]

    lam = e * nu / ((1.0 + nu) * (1.0 - 2.0 * nu))
    mu = e / (2.0 * (1.0 + nu))
    d_mat = np.array([
        [lam + 2*mu, lam, lam, 0, 0, 0],
        [lam, lam + 2*mu, lam, 0, 0, 0],
        [lam, lam, lam + 2*mu, 0, 0, 0],
        [0, 0, 0, mu, 0, 0],
        [0, 0, 0, 0, mu, 0],
        [0, 0, 0, 0, 0, mu],
    ], dtype=float)

    ke = np.zeros((n_elems, 30, 30), dtype=float)
    vols = np.zeros(n_elems, dtype=float)
    b_centroid = np.zeros((n_elems, 6, 30), dtype=float)
    dn_cent = _dn_drst(0.25, 0.25, 0.25)

    for gp in range(4):
        dn = _DN_GP[gp]
        jac = np.einsum("ai,eib->eab", dn, pts)
        detj = np.linalg.det(jac)
        invj = np.linalg.inv(jac)
        d_xyz = np.einsum("eab,bc->eac", invj, dn)
        wt = np.abs(detj) * _GP_W[gp]
        vols += wt

        b = np.zeros((n_elems, 6, 30), dtype=float)
        for i in range(10):
            gx, gy, gz = d_xyz[:, 0, i], d_xyz[:, 1, i], d_xyz[:, 2, i]
            c0 = 3 * i
            b[:, 0, c0] = gx; b[:, 1, c0 + 1] = gy; b[:, 2, c0 + 2] = gz
            b[:, 3, c0] = gy; b[:, 3, c0 + 1] = gx
            b[:, 4, c0 + 1] = gz; b[:, 4, c0 + 2] = gy
            b[:, 5, c0] = gz; b[:, 5, c0 + 2] = gx
        db = np.einsum("ij,ejk->eik", d_mat, b)
        ke += np.einsum("e,eji,ejk->eik", wt, b, db)

    # Centroid B matrix for von Mises post-processing
    jac_c = np.einsum("ai,eib->eab", dn_cent, pts)
    invj_c = np.linalg.inv(jac_c)
    d_xyz_c = np.einsum("eab,bc->eac", invj_c, dn_cent)
    for i in range(10):
        gx, gy, gz = d_xyz_c[:, 0, i], d_xyz_c[:, 1, i], d_xyz_c[:, 2, i]
        c0 = 3 * i
        b_centroid[:, 0, c0] = gx; b_centroid[:, 1, c0 + 1] = gy; b_centroid[:, 2, c0 + 2] = gz
        b_centroid[:, 3, c0] = gy; b_centroid[:, 3, c0 + 1] = gx
        b_centroid[:, 4, c0 + 1] = gz; b_centroid[:, 4, c0 + 2] = gy
        b_centroid[:, 5, c0] = gz; b_centroid[:, 5, c0 + 2] = gx

    edofs = np.zeros((n_elems, 30), dtype=int)
    for i in range(10):
        edofs[:, 3*i] = 3 * conn[:, i]
        edofs[:, 3*i + 1] = 3 * conn[:, i] + 1
        edofs[:, 3*i + 2] = 3 * conn[:, i] + 2

    rows = np.repeat(edofs, 30, axis=1).ravel()
    cols = np.tile(edofs, (1, 30)).ravel()
    k_mat = coo_matrix((ke.ravel(), (rows, cols)), shape=(3*n_nodes, 3*n_nodes)).tocsc()

    m_node = np.zeros(n_nodes, dtype=float)
    np.add.at(m_node, conn.ravel(), np.repeat(rho * vols / 10.0, 10))
    m_diag = np.zeros(3 * n_nodes, dtype=float)
    m_diag[0::3] = m_node; m_diag[1::3] = m_node; m_diag[2::3] = m_node
    return k_mat, m_diag, b_centroid, d_mat, edofs


def run_coarse_c3d10_fea(
    artifact: ConceptArtifact, project: Project, *, mesh_size_mm: float = 4.0,
) -> tuple[float, float | None, float, float, str]:
    """Screen stress, first mode, Z stiffness and X stiffness at the loaded interface."""
    material = project.material
    case = project.load_case(project.spec.screening.stress_case)
    # The screen loads one interface: the one that holds the carried mass, or the first loaded one.
    holder = project.spec.carried_mass.interface if project.spec.carried_mass else project.interfaces("loaded")[0].id
    loaded = next(item for item in project.interfaces("loaded") if item.id == holder)
    coords, conn, coupled = _mesh_c3d10(artifact, project, char_len=mesh_size_mm)
    n_nodes = len(coords)
    ndof_solid = 3 * n_nodes
    total_dof = ndof_solid + 6

    k_solid, m_diag_solid, b_cent, d_mat, edofs = _assemble_c3d10(
        coords, conn, e=material["E_MPa"], nu=material["nu"], rho=material["density_kg_m3"] * 1e-12
    )
    centre = next(region.centroid_mm for region in artifact.tagged_regions if region.tag == loaded.region_tag)
    loaded_nodes = coupled[loaded.id]
    fixed_nodes = np.unique(np.concatenate([coupled[item.id] for item in project.interfaces("fixed")]))

    # Bolt-washer clamped BC (conservative: contact faces are left free to lift off)
    is_free = np.ones(total_dof, dtype=bool)
    is_free[(3 * fixed_nodes[:, None] + np.arange(3)).ravel()] = False
    free = np.flatnonzero(is_free)
    n_free_solid = len(free) - 6

    # A penalty ties each loaded node to six rigid-body motions of the reference point. In the solid part of the
    # matrix it only adds to the diagonal, so that part stays sparse and is factored once, however large the face is.
    pen = 1e8
    tied = np.zeros(ndof_solid)
    tied[(3 * loaded_nodes[:, None] + np.arange(3)).ravel()] = pen
    k_sparse = (k_solid + diags(tied)).tocsc()[free[:-6], :][:, free[:-6]]
    lu_solid = splu(k_sparse, permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0, options={"SymmetricMode": True})

    def system(ref_pt: np.ndarray):
        """The full matrix, and a solver that eliminates the six rigid-body motions."""
        motion = np.zeros((ndof_solid, 6))
        for ni in loaded_nodes:
            rx, ry, rz = coords[ni] - ref_pt
            motion[3*ni:3*ni + 3] = [[1, 0, 0, 0, rz, -ry], [0, 1, 0, -rz, 0, rx], [0, 0, 1, ry, -rx, 0]]
        link = -pen * motion[free[:-6]]
        rigid = pen * motion.T @ motion
        spread = lu_solid.solve(link)
        reduced = rigid - link.T @ spread

        matrix = bmat([[k_sparse, csc_matrix(link)], [csc_matrix(link.T), csc_matrix(rigid)]], format="csc")

        def eliminate(load: np.ndarray) -> np.ndarray:
            solid = lu_solid.solve(load[:n_free_solid])
            motions = np.linalg.solve(reduced, load[n_free_solid:] - link.T @ solid)
            return np.concatenate([solid - spread @ motions, motions])

        def solve(load: np.ndarray) -> np.ndarray:
            # One correction step recovers the digits the large penalty cancels in the reduced matrix.
            answer = eliminate(load)
            return answer + eliminate(load - matrix @ answer)

        return matrix, solve

    _, solve_static = system(np.array(centre))
    idx_x = np.searchsorted(free, ndof_solid)
    idx_z = np.searchsorted(free, ndof_solid + 2)

    # 1. Vertical stiffness Kz (1000 N Z)
    fz = np.zeros(len(free)); fz[idx_z] = 1000.0
    uz = solve_static(fz)
    kz = 1.0 / max(abs(float(uz[idx_z])), 1e-9)

    # 2. Fore-aft stiffness Kx (1000 N X)
    fx = np.zeros(len(free)); fx[idx_x] = 1000.0
    ux = solve_static(fx)
    kx = 1.0 / max(abs(float(ux[idx_x])), 1e-9)

    # Stress case: linear-elastic 99.5th-percentile von Mises stress.
    fw = np.zeros(len(free))
    fw[np.searchsorted(free, ndof_solid + np.arange(3))] = case["force_vector_N"]
    fw[np.searchsorted(free, ndof_solid + 3 + np.arange(3))] = np.array(project.case_moment_Nm(case)) * 1000.0
    uw_free = solve_static(fw)
    uw_full = np.zeros(total_dof, dtype=float)
    uw_full[free] = uw_free
    sig_w = np.einsum("ij,ejk,ek->ei", d_mat, b_cent, uw_full[edofs])
    vm_w = np.sqrt(
        0.5 * ((sig_w[:, 0] - sig_w[:, 1])**2 + (sig_w[:, 1] - sig_w[:, 2])**2 + (sig_w[:, 2] - sig_w[:, 0])**2)
        + 3.0 * (sig_w[:, 3]**2 + sig_w[:, 4]**2 + sig_w[:, 5]**2)
    )
    vm_work_p99 = float(np.percentile(vm_w, 99.5))

    if project.spec.carried_mass is None:
        return vm_work_p99, None, kz, kx, f"coarse_c3d10_fea_{len(conn)}elems"
    # First mode with the carried mass at its centre of mass.
    k_mod, solve_modal = system(np.array(project.mass_position(centre)))
    m_full = np.zeros(total_dof, dtype=float)
    m_full[:ndof_solid] = np.maximum(m_diag_solid, 1e-15)
    m_full[ndof_solid:ndof_solid+3] = project.carried_mass_tonne()
    m_full[ndof_solid+3:ndof_solid+6] = 1e-6
    m_ff = coo_matrix((m_full[free], (np.arange(len(free)), np.arange(len(free)))), shape=(len(free), len(free))).tocsc()
    inverse = LinearOperator(k_mod.shape, matvec=solve_modal, dtype=float)
    # A fixed start vector makes a repeat run give the same digits.
    vals, _ = eigsh(k_mod, k=2, M=m_ff, sigma=0.0, which="LM", OPinv=inverse, v0=np.ones(len(free)))
    f1 = float(np.sqrt(max(float(vals.min()), 0.0)) / (2.0 * math.pi))

    return vm_work_p99, f1, kz, kx, f"coarse_c3d10_fea_{len(conn)}elems"
