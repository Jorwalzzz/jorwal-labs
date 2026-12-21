#!/usr/bin/env python3
"""Deterministic ChimeraX / Goodsell-grade crystallographic hero plate renderer.

Reads real atomic coordinates, HELIX/SHEET secondary structure, and co-crystallized
Imatinib (STI) ligand records directly from data/pdbs/2HYY.pdb (Chain A, 2.40 A X-ray),
renders four paired WebP plates (surface/ribbon x light/dark) via:
  - A vectorized smooth triangle-mesh z-buffer with interpolated Phong vertex normals
    for silky continuous alpha-helix ribbons and directional beta-sheet arrowheads
  - An analytic sphere/capsule z-buffer with organic ATP-cleft cutaway cavity culling
  - Multi-scale hemisphere screen-space ambient occlusion (SSAO)
  - Three-point studio lighting + rim + anti-aliased calligraphic crease/contour ink
and emits exact camera-projected pin metadata to assets/img/hero_2hyy_meta.json.
"""

from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np
from Bio.PDB import PDBParser
from PIL import Image, ImageFilter

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

REPO_ROOT = Path(__file__).resolve().parent.parent
PDB_PATH = REPO_ROOT / "data" / "pdbs" / "2HYY.pdb"
OUT_DIR = REPO_ROOT / "assets" / "img"

# 1.5x supersample -> Lanczos downsample to crisp 1200x900 (4:3) WebP
SS_W, SS_H = 1800, 1350
OUT_W, OUT_H = 1200, 900

VDW_RADII: dict[str, float] = {
    "C": 1.70,
    "N": 1.55,
    "O": 1.52,
    "S": 1.80,
    "P": 1.80,
    "F": 1.47,
    "CL": 1.75,
    "H": 1.10,
}

# Material IDs
MAT_EMPTY = 0
MAT_PROT_SURFACE = 1
MAT_PROT_POCKET = 2
MAT_HELIX = 3
MAT_HELIX_INNER = 4
MAT_SHEET = 5
MAT_LOOP = 6
MAT_POCKET_C = 7
MAT_POCKET_N = 8
MAT_POCKET_O = 9
MAT_POCKET_S = 10
MAT_LIG_C = 11
MAT_LIG_N = 12
MAT_LIG_O = 13
MAT_HBOND = 14

# Iconic real crystal H-bond anchors (verified from 2HYY Chain A, <=3.35 A)
KEY_ANCHORS: list[dict[str, str]] = [
    {"id": "met318", "resnum": "318", "atom": "N", "lig_atom": "N3", "label": "MET318", "role": "Hinge H-bond"},
    {"id": "thr315", "resnum": "315", "atom": "OG1", "lig_atom": "N13", "label": "THR315", "role": "Gatekeeper"},
    {"id": "glu286", "resnum": "286", "atom": "OE2", "lig_atom": "N21", "label": "GLU286", "role": "αC-helix"},
    {"id": "asp381", "resnum": "381", "atom": "N", "lig_atom": "O29", "label": "ASP381", "role": "DFG motif"},
    {"id": "ile360", "resnum": "360", "atom": "O", "lig_atom": "N51", "label": "ILE360", "role": "Piperazine"},
]


def _hex_to_rgb01(h: str) -> np.ndarray:
    h = h.lstrip("#")
    return np.array([int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4)], dtype=np.float32)


def _build_palettes() -> dict[str, dict[str, Any]]:
    return {
        "light": {
            "bg": _hex_to_rgb01("#F3F0E9"),
            "ink": _hex_to_rgb01("#1E2420"),
            "ink_strength": 0.56,
            "crease_strength": 0.24,
            "ao_tint": _hex_to_rgb01("#203B30"),
            "ao_strength": 0.72,
            "rim_color": _hex_to_rgb01("#FFFDF8"),
            "rim_strength": 0.30,
            "shadow_color": _hex_to_rgb01("#1F2622"),
            "shadow_alpha": 0.13,
            "ghost_color": _hex_to_rgb01("#DBD5C7"),
            "ghost_edge": _hex_to_rgb01("#9B9587"),
            "ghost_alpha": 0.26,
            "materials": {
                MAT_PROT_SURFACE: (_hex_to_rgb01("#EAE5DA"), 0.10, 22.0, 0.04),
                MAT_PROT_POCKET: (_hex_to_rgb01("#CBD3CC"), 0.08, 18.0, 0.02),
                MAT_HELIX: (_hex_to_rgb01("#2A5B47"), 0.26, 36.0, 0.10),
                MAT_HELIX_INNER: (_hex_to_rgb01("#5A8270"), 0.18, 28.0, 0.06),
                MAT_SHEET: (_hex_to_rgb01("#2E5C8A"), 0.24, 34.0, 0.08),
                MAT_LOOP: (_hex_to_rgb01("#BEB7A7"), 0.12, 22.0, 0.04),
                MAT_POCKET_C: (_hex_to_rgb01("#928C7E"), 0.20, 30.0, 0.04),
                MAT_POCKET_N: (_hex_to_rgb01("#255894"), 0.28, 40.0, 0.06),
                MAT_POCKET_O: (_hex_to_rgb01("#A43535"), 0.28, 40.0, 0.06),
                MAT_POCKET_S: (_hex_to_rgb01("#B89132"), 0.30, 40.0, 0.06),
                MAT_LIG_C: (_hex_to_rgb01("#CE731F"), 0.56, 62.0, 0.18),
                MAT_LIG_N: (_hex_to_rgb01("#1A4F96"), 0.56, 64.0, 0.16),
                MAT_LIG_O: (_hex_to_rgb01("#AE2828"), 0.56, 64.0, 0.16),
                MAT_HBOND: (_hex_to_rgb01("#693B08"), 0.12, 16.0, 0.0),
            },
        },
        "dark": {
            "bg": _hex_to_rgb01("#181A19"),
            "ink": _hex_to_rgb01("#080A09"),
            "ink_strength": 0.72,
            "crease_strength": 0.34,
            "ao_tint": _hex_to_rgb01("#0B100E"),
            "ao_strength": 0.78,
            "rim_color": _hex_to_rgb01("#9DD3BC"),
            "rim_strength": 0.42,
            "shadow_color": _hex_to_rgb01("#040505"),
            "shadow_alpha": 0.42,
            "ghost_color": _hex_to_rgb01("#29312D"),
            "ghost_edge": _hex_to_rgb01("#638677"),
            "ghost_alpha": 0.24,
            "materials": {
                MAT_PROT_SURFACE: (_hex_to_rgb01("#58635D"), 0.18, 26.0, 0.12),
                MAT_PROT_POCKET: (_hex_to_rgb01("#374A42"), 0.14, 22.0, 0.08),
                MAT_HELIX: (_hex_to_rgb01("#60A387"), 0.32, 42.0, 0.18),
                MAT_HELIX_INNER: (_hex_to_rgb01("#35614F"), 0.20, 30.0, 0.08),
                MAT_SHEET: (_hex_to_rgb01("#70A2D2"), 0.30, 40.0, 0.16),
                MAT_LOOP: (_hex_to_rgb01("#68716C"), 0.16, 24.0, 0.10),
                MAT_POCKET_C: (_hex_to_rgb01("#7F8681"), 0.24, 32.0, 0.08),
                MAT_POCKET_N: (_hex_to_rgb01("#7AAAE2"), 0.32, 42.0, 0.12),
                MAT_POCKET_O: (_hex_to_rgb01("#E38282"), 0.32, 42.0, 0.12),
                MAT_POCKET_S: (_hex_to_rgb01("#DCBF64"), 0.34, 42.0, 0.12),
                MAT_LIG_C: (_hex_to_rgb01("#EBA951"), 0.62, 66.0, 0.28),
                MAT_LIG_N: (_hex_to_rgb01("#87BBF5"), 0.60, 66.0, 0.24),
                MAT_LIG_O: (_hex_to_rgb01("#F08A8A"), 0.60, 66.0, 0.24),
                MAT_HBOND: (_hex_to_rgb01("#E5B267"), 0.22, 20.0, 0.16),
            },
        },
    }


def _parse_secondary_structure(pdb_path: Path, chain_id: str) -> dict[int, str]:
    ss: dict[int, str] = {}
    with pdb_path.open("r", encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            if line.startswith("HELIX") and len(line) > 37 and line[19] == chain_id:
                start = int(line[21:25].strip())
                end = int(line[33:37].strip())
                for r in range(start, end + 1):
                    ss[r] = "H"
            elif line.startswith("SHEET") and len(line) > 37 and line[21] == chain_id:
                start = int(line[22:26].strip())
                end = int(line[33:37].strip())
                for r in range(start, end + 1):
                    ss[r] = "E"
    return ss


def _parse_resolution(pdb_path: Path) -> float:
    pat = re.compile(r"RESOLUTION\.\s+(\d+\.\d+)")
    with pdb_path.open("r", encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            if line.startswith("REMARK   2"):
                m = pat.search(line)
                if m:
                    return float(m.group(1))
    raise ValueError(f"Could not parse REMARK 2 RESOLUTION from {pdb_path}")


def _catmull_rom(pts: np.ndarray, samples_per_seg: int = 12) -> np.ndarray:
    """Evaluate smooth Catmull-Rom spline through N x 3 control points."""
    n = len(pts)
    if n < 2:
        return pts.copy()
    ext = np.vstack([2 * pts[0] - pts[1], pts, 2 * pts[-1] - pts[-2]])
    out = []
    t = np.linspace(0.0, 1.0, samples_per_seg, endpoint=False)[:, None]
    t2 = t * t
    t3 = t2 * t
    for i in range(n - 1):
        p0, p1, p2, p3 = ext[i], ext[i + 1], ext[i + 2], ext[i + 3]
        seg = 0.5 * (
            (2 * p1)
            + (-p0 + p2) * t
            + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2
            + (-p0 + 3 * p1 - 3 * p2 + p3) * t3
        )
        out.append(seg)
    out.append(pts[-1:])
    return np.vstack(out)


def _gaussian_smooth_1d(arr: np.ndarray, sigma: float = 2.0) -> np.ndarray:
    """Smooth an N x D array along axis 0 with a symmetric Gaussian kernel."""
    if len(arr) < 3 or sigma <= 0.1:
        return arr.copy()
    radius = max(1, math.ceil(sigma * 2.5))
    kx = np.arange(-radius, radius + 1, dtype=np.float32)
    kernel = np.exp(-0.5 * (kx / sigma) ** 2)
    kernel /= kernel.sum()
    padded = np.pad(arr, ((radius, radius), (0, 0)), mode="edge")
    out = np.zeros_like(arr, dtype=np.float32)
    for d in range(arr.shape[1]):
        out[:, d] = np.convolve(padded[:, d], kernel, mode="valid")
    return out


def _compute_camera_basis(
    prot_coords: np.ndarray,
    lig_coords: np.ndarray,
    n_lobe_center: np.ndarray,
    c_lobe_center: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Choose an unobstructed camera frame facing the ATP cleft with N-lobe on top."""
    lc = lig_coords.mean(axis=0)
    n_dirs = 180
    idx = np.arange(n_dirs) + 0.5
    phi = np.arccos(1.0 - 2.0 * idx / n_dirs)
    theta = np.pi * (1.0 + 5.0**0.5) * idx
    dirs = np.stack([np.sin(phi) * np.cos(theta), np.sin(phi) * np.sin(theta), np.cos(phi)], axis=1)

    cov = np.cov((lig_coords - lc).T)
    _, eigvecs = np.linalg.eigh(cov)
    lig_long = eigvecs[:, -1]

    lobe_axis = n_lobe_center - c_lobe_center
    lobe_axis /= np.linalg.norm(lobe_axis) + 1e-9

    best_score = -1e9
    best_d = np.array([0.0, 0.0, 1.0])
    rel_p = prot_coords - lc
    rel_l = lig_coords - lc
    for d in dirs:
        d = d / np.linalg.norm(d)
        zp = rel_p @ d
        zl = rel_l @ d
        occ = 0
        for j in range(len(lig_coords)):
            front = zp > zl[j] + 1.4
            if not np.any(front):
                continue
            diff = prot_coords[front] - lig_coords[j]
            proj = (diff @ d)[:, None] * d[None, :]
            if np.any(np.sum((diff - proj) ** 2, axis=1) < 3.6):
                occ += 1
        vis = 1.0 - occ / len(lig_coords)
        spread = 1.0 - abs(float(d @ lig_long))
        side_on = 1.0 - abs(float(d @ lobe_axis))
        score = vis * 0.52 + spread * 0.34 + side_on * 0.14
        if score > best_score:
            best_score = score
            best_d = d

    forward = best_d / np.linalg.norm(best_d)
    up_hint = lobe_axis - (lobe_axis @ forward) * forward
    if np.linalg.norm(up_hint) < 1e-3:
        up_hint = np.array([0.0, 1.0, 0.0])
    up = up_hint / np.linalg.norm(up_hint)
    right = np.cross(up, forward)
    right /= np.linalg.norm(right)
    up = np.cross(forward, right)
    up /= np.linalg.norm(up)
    # Apply a subtle 14-degree editorial roll so the kinase silhouette breathes dynamically across 4:3
    roll = math.radians(-14.0)
    cr, sr = math.cos(roll), math.sin(roll)
    right_r = right * cr + up * sr
    up_r = -right * sr + up * cr
    return right_r, up_r, forward


class ZBufferRenderer:
    """Vectorized orthographic sphere, capsule, and smooth-normal triangle z-buffer."""

    def __init__(self, width: int, height: int) -> None:
        self.w = width
        self.h = height
        self.z = np.full((height, width), -1e9, dtype=np.float32)
        self.nx = np.zeros((height, width), dtype=np.float32)
        self.ny = np.zeros((height, width), dtype=np.float32)
        self.nz = np.zeros((height, width), dtype=np.float32)
        self.mat = np.zeros((height, width), dtype=np.uint8)
        self.obj = np.zeros((height, width), dtype=np.int32)

    def draw_sphere(
        self,
        cx: float,
        cy: float,
        cz: float,
        r_px: float,
        mat_id: int,
        obj_id: int,
    ) -> None:
        if r_px <= 0.4:
            return
        x0 = max(0, math.floor(cx - r_px))
        x1 = min(self.w - 1, math.ceil(cx + r_px))
        y0 = max(0, math.floor(cy - r_px))
        y1 = min(self.h - 1, math.ceil(cy + r_px))
        if x1 < x0 or y1 < y0:
            return
        xs = np.arange(x0, x1 + 1, dtype=np.float32) - cx
        ys = np.arange(y0, y1 + 1, dtype=np.float32) - cy
        dx = xs[None, :]
        dy = ys[:, None]
        d2 = dx * dx + dy * dy
        r2 = r_px * r_px
        inside = d2 <= r2
        if not np.any(inside):
            return
        dz = np.sqrt(np.maximum(0.0, r2 - d2))
        z_surf = cz + dz

        z_sub = self.z[y0 : y1 + 1, x0 : x1 + 1]
        win = inside & (z_surf > z_sub)
        if not np.any(win):
            return

        inv_r = 1.0 / r_px
        snx = np.broadcast_to(dx * inv_r, d2.shape)
        sny = np.broadcast_to(-dy * inv_r, d2.shape)
        snz = dz * inv_r

        z_sub[win] = z_surf[win]
        self.nx[y0 : y1 + 1, x0 : x1 + 1][win] = snx[win]
        self.ny[y0 : y1 + 1, x0 : x1 + 1][win] = sny[win]
        self.nz[y0 : y1 + 1, x0 : x1 + 1][win] = snz[win]
        self.mat[y0 : y1 + 1, x0 : x1 + 1][win] = mat_id
        self.obj[y0 : y1 + 1, x0 : x1 + 1][win] = obj_id

    def draw_capsule(
        self,
        p0: np.ndarray,
        p1: np.ndarray,
        r_px: float,
        mat_id: int,
        obj_id: int,
        dashed: bool = False,
    ) -> None:
        v = p1 - p0
        length_2d = float(math.hypot(v[0], v[1]))
        length_3d = float(np.linalg.norm(v))
        if length_3d < 1e-4:
            self.draw_sphere(float(p0[0]), float(p0[1]), float(p0[2]), r_px, mat_id, obj_id)
            return
        if dashed:
            n_dashes = max(4, round(length_2d / 18.0))
            for i in range(n_dashes):
                t0 = (i + 0.14) / n_dashes
                t1 = (i + 0.62) / n_dashes
                self.draw_capsule(p0 + v * t0, p0 + v * t1, r_px, mat_id, obj_id, dashed=False)
            return

        step = max(0.8, r_px * 0.25)
        n_steps = max(2, math.ceil(length_2d / step) + 1)
        for t in np.linspace(0.0, 1.0, n_steps, dtype=np.float32):
            pt = p0 + v * t
            self.draw_sphere(float(pt[0]), float(pt[1]), float(pt[2]), r_px, mat_id, obj_id)

    def draw_triangle(
        self,
        v0: np.ndarray,
        v1: np.ndarray,
        v2: np.ndarray,
        n0: np.ndarray,
        n1: np.ndarray,
        n2: np.ndarray,
        mat_id: int,
        obj_id: int,
        inner_mat_id: int | None = None,
    ) -> None:
        """Rasterize one smooth-shaded triangle with perspective-free barycentric interpolation."""
        x0 = max(0, math.floor(min(v0[0], v1[0], v2[0])))
        x1 = min(self.w - 1, math.ceil(max(v0[0], v1[0], v2[0])))
        y0 = max(0, math.floor(min(v0[1], v1[1], v2[1])))
        y1 = min(self.h - 1, math.ceil(max(v0[1], v1[1], v2[1])))
        if x1 < x0 or y1 < y0:
            return

        denom = (v1[1] - v2[1]) * (v0[0] - v2[0]) + (v2[0] - v1[0]) * (v0[1] - v2[1])
        if abs(denom) < 1e-4:
            return
        inv_d = 1.0 / denom

        # Screen-space signed winding -> flip normal cleanly for back faces
        front = denom < 0.0
        xs = np.arange(x0, x1 + 1, dtype=np.float32)[None, :]
        ys = np.arange(y0, y1 + 1, dtype=np.float32)[:, None]

        w0 = ((v1[1] - v2[1]) * (xs - v2[0]) + (v2[0] - v1[0]) * (ys - v2[1])) * inv_d
        w1 = ((v2[1] - v0[1]) * (xs - v2[0]) + (v0[0] - v2[0]) * (ys - v2[1])) * inv_d
        w2 = 1.0 - w0 - w1

        eps = -1e-3
        inside = (w0 >= eps) & (w1 >= eps) & (w2 >= eps)
        if not np.any(inside):
            return

        z_tri = w0 * v0[2] + w1 * v1[2] + w2 * v2[2]
        z_sub = self.z[y0 : y1 + 1, x0 : x1 + 1]
        win = inside & (z_tri > z_sub)
        if not np.any(win):
            return

        nx_i = w0 * n0[0] + w1 * n1[0] + w2 * n2[0]
        ny_i = w0 * n0[1] + w1 * n1[1] + w2 * n2[1]
        nz_i = w0 * n0[2] + w1 * n1[2] + w2 * n2[2]
        # Orient normal strictly toward viewer (+Z in screen-world convention: Y up!)
        flip = np.where(nz_i < 0.0, -1.0, 1.0)
        n_len = np.sqrt(nx_i * nx_i + ny_i * ny_i + nz_i * nz_i) + 1e-8
        snx = (nx_i * flip) / n_len
        sny = (-ny_i * flip) / n_len  # screen Y down -> lighting Y up
        snz = np.abs(nz_i) / n_len

        z_sub[win] = z_tri[win]
        self.nx[y0 : y1 + 1, x0 : x1 + 1][win] = snx[win]
        self.ny[y0 : y1 + 1, x0 : x1 + 1][win] = sny[win]
        self.nz[y0 : y1 + 1, x0 : x1 + 1][win] = snz[win]

        if inner_mat_id is not None:
            # Distinguish inner face of helix ribbon when back-facing normal faces viewer
            use_mat = inner_mat_id if (not front and np.mean(nz_i[win]) < -0.1) else mat_id
            # More robust: per-pixel check based on raw interpolated normal facing camera
            inner_mask = win & (nz_i < 0.0)
            outer_mask = win & ~(nz_i < 0.0)
            m_sub = self.mat[y0 : y1 + 1, x0 : x1 + 1]
            m_sub[outer_mask] = mat_id
            m_sub[inner_mask] = inner_mat_id
            _ = use_mat
        else:
            self.mat[y0 : y1 + 1, x0 : x1 + 1][win] = mat_id
        self.obj[y0 : y1 + 1, x0 : x1 + 1][win] = obj_id

    def draw_tube_ring_strip(
        self,
        rings_p: np.ndarray,
        rings_n: np.ndarray,
        mat_id: int,
        obj_ids: np.ndarray,
        inner_mat_id: int | None = None,
    ) -> None:
        """Connect consecutive cross-section rings (M x K x 3) into a seamless smooth closed mesh."""
        m, k, _ = rings_p.shape
        for i in range(m - 1):
            oid = int(obj_ids[i])
            for j in range(k):
                jn = (j + 1) % k
                v00, v01 = rings_p[i, j], rings_p[i, jn]
                v10, v11 = rings_p[i + 1, j], rings_p[i + 1, jn]
                n00, n01 = rings_n[i, j], rings_n[i, jn]
                n10, n11 = rings_n[i + 1, j], rings_n[i + 1, jn]
                self.draw_triangle(v00, v10, v11, n00, n10, n11, mat_id, oid, inner_mat_id=inner_mat_id)
                self.draw_triangle(v00, v11, v01, n00, n11, n01, mat_id, oid, inner_mat_id=inner_mat_id)

        # Cap start & end rings cleanly
        for end_idx in (0, m - 1):
            center_p = rings_p[end_idx].mean(axis=0)
            avg_n = (rings_p[0] - rings_p[min(1, m - 1)]).mean(axis=0) if end_idx == 0 else (rings_p[-1] - rings_p[max(0, m - 2)]).mean(axis=0)
            avg_n /= np.linalg.norm(avg_n) + 1e-8
            oid = int(obj_ids[end_idx])
            for j in range(k):
                jn = (j + 1) % k
                self.draw_triangle(center_p, rings_p[end_idx, j], rings_p[end_idx, jn], avg_n, avg_n, avg_n, mat_id, oid)


def _compute_ssao(z: np.ndarray, mask: np.ndarray, px_per_a: float) -> np.ndarray:
    """Fast multi-radius golden-spiral screen-space ambient occlusion in [0, 1]."""
    h, w = z.shape
    occ = np.zeros((h, w), dtype=np.float32)
    if not np.any(mask):
        return np.ones((h, w), dtype=np.float32)

    radii_a = (1.5, 3.2, 6.0, 10.5, 16.5)
    dirs_per_ring = 8
    total_w = 0.0
    max_dz = 24.0 * px_per_a
    bias = 0.30 * px_per_a

    bg_z = float(np.min(z[mask])) - 220.0
    z_work = np.where(mask, z, bg_z)

    for ri, rad_a in enumerate(radii_a):
        r_px = max(2, round(rad_a * px_per_a))
        ring_w = 1.0 / (1.0 + ri * 0.25)
        phase = ri * 0.785398
        for k in range(dirs_per_ring):
            ang = phase + (2.0 * math.pi * k) / dirs_per_ring
            dx = round(math.cos(ang) * r_px)
            dy = round(math.sin(ang) * r_px)
            if dx == 0 and dy == 0:
                continue
            sx0, sx1 = max(0, -dx), min(w, w - dx)
            sy0, sy1 = max(0, -dy), min(h, h - dy)
            tx0, tx1 = max(0, dx), min(w, w + dx)
            ty0, ty1 = max(0, dy), min(h, h + dy)

            dz = z_work[sy0:sy1, sx0:sx1] - z_work[ty0:ty1, tx0:tx1]
            contrib = np.where((dz > bias) & (dz < max_dz), np.minimum(1.0, (dz - bias) / (rad_a * px_per_a * 1.1)), 0.0)
            fade = np.clip(1.0 - dz / max_dz, 0.0, 1.0)
            occ[ty0:ty1, tx0:tx1] += contrib * (0.45 + 0.55 * fade) * ring_w
            total_w += ring_w

    ao_raw = 1.0 - np.clip(occ / max(total_w * 0.48, 1e-4), 0.0, 1.0)
    ao_img = Image.fromarray(np.clip(ao_raw * 255.0, 0, 255).astype(np.uint8))
    ao_smooth = np.asarray(ao_img.filter(ImageFilter.GaussianBlur(radius=2.0)), dtype=np.float32) / 255.0
    return np.where(mask, np.clip(0.16 + 0.84 * ao_smooth, 0.0, 1.0), 1.0)


def _shade_buffer(
    buf: ZBufferRenderer,
    palette: dict[str, Any],
    px_per_a: float,
    ghost_mask: np.ndarray | None = None,
) -> Image.Image:
    h, w = buf.h, buf.w
    bg = palette["bg"]
    mask = buf.mat > 0
    ao = _compute_ssao(buf.z, mask, px_per_a)

    nx, ny, nz = buf.nx, buf.ny, buf.nz
    nlen = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-8
    nx, ny, nz = nx / nlen, ny / nlen, nz / nlen

    l_key = np.array([-0.40, 0.56, 0.72], dtype=np.float32)
    l_key /= np.linalg.norm(l_key)
    l_fill = np.array([0.64, -0.32, 0.70], dtype=np.float32)
    l_fill /= np.linalg.norm(l_fill)
    view = np.array([0.0, 0.0, 1.0], dtype=np.float32)
    h_vec = l_key + view
    h_vec /= np.linalg.norm(h_vec)

    ndotl_key = np.clip(nx * l_key[0] + ny * l_key[1] + nz * l_key[2], 0.0, 1.0)
    ndotl_fill = np.clip(nx * l_fill[0] + ny * l_fill[1] + nz * l_fill[2], 0.0, 1.0)
    ndoth = np.clip(nx * h_vec[0] + ny * h_vec[1] + nz * h_vec[2], 0.0, 1.0)
    rim = np.power(np.clip(1.0 - np.abs(nz), 0.0, 1.0), 2.2)

    img = np.broadcast_to(bg, (h, w, 3)).copy()

    # Soft studio grounding shadow behind specimen
    shadow_src = mask | (ghost_mask if ghost_mask is not None else False)
    sh_img = Image.fromarray((shadow_src.astype(np.float32) * 255.0).astype(np.uint8))
    sh_blur = np.asarray(sh_img.filter(ImageFilter.GaussianBlur(radius=38)), dtype=np.float32) / 255.0
    sh_shift = np.zeros_like(sh_blur)
    oy, ox = 28, 22
    sh_shift[oy:, ox:] = sh_blur[:-oy, :-ox]
    sh_a = (sh_shift * palette["shadow_alpha"])[:, :, None]
    img = img * (1.0 - sh_a) + palette["shadow_color"][None, None, :] * sh_a

    # Subtle architectural ghost contour around Ribbon Fold (zero blotch!)
    if ghost_mask is not None:
        g_img = Image.fromarray((ghost_mask.astype(np.float32) * 255.0).astype(np.uint8))
        g_soft = np.asarray(g_img.filter(ImageFilter.GaussianBlur(radius=1.0)), dtype=np.float32) / 255.0
        g_wide = np.asarray(g_img.filter(ImageFilter.GaussianBlur(radius=3.0)), dtype=np.float32) / 255.0
        g_edge = np.clip((g_soft - g_wide) * 2.8, 0.0, 1.0)
        g_fill = np.clip(g_soft * palette["ghost_alpha"] * 0.28, 0.0, 0.14)[:, :, None]
        img = img * (1.0 - g_fill) + palette["ghost_color"][None, None, :] * g_fill
        ge_a = (g_edge * 0.28)[:, :, None]
        img = img * (1.0 - ge_a) + palette["ghost_edge"][None, None, :] * ge_a

    albedo = np.zeros((h, w, 3), dtype=np.float32)
    spec_s = np.zeros((h, w), dtype=np.float32)
    spec_p = np.full((h, w), 24.0, dtype=np.float32)
    rim_boost = np.zeros((h, w), dtype=np.float32)

    for mat_id, (col, sp, sh, rb) in palette["materials"].items():
        m = buf.mat == mat_id
        if np.any(m):
            albedo[m] = col
            spec_s[m] = sp
            spec_p[m] = sh
            rim_boost[m] = rb

    if np.any(mask):
        zmin = float(np.percentile(buf.z[mask], 4))
        zmax = float(np.percentile(buf.z[mask], 98))
        znorm = np.clip((buf.z - zmin) / max(zmax - zmin, 1e-4), 0.0, 1.0)
    else:
        znorm = np.ones((h, w), dtype=np.float32)

    amb = 0.30 + 0.70 * ao
    diff = 0.44 + 0.56 * ndotl_key + 0.18 * ndotl_fill
    ao_mix = ((1.0 - ao) * palette["ao_strength"])[:, :, None]
    lit = albedo * (amb * diff)[:, :, None]
    lit = lit * (1.0 - ao_mix) + (palette["ao_tint"][None, None, :] * lit * 0.50 + palette["ao_tint"][None, None, :] * 0.08) * ao_mix

    spec = spec_s * np.power(ndoth, spec_p) * (0.38 + 0.62 * ao)
    lit += spec[:, :, None] * np.array([1.0, 0.985, 0.95], dtype=np.float32)[None, None, :]

    rim_k = (rim * (palette["rim_strength"] * 0.45 + rim_boost))[:, :, None]
    lit = lit * (1.0 - rim_k * 0.45) + palette["rim_color"][None, None, :] * rim_k

    # Keep ligand & H-bonds razor crisp against depth fade
    is_hero_fg = (buf.mat >= MAT_LIG_C) & (buf.mat <= MAT_HBOND)
    depth_fade = np.where(is_hero_fg, 0.0, (1.0 - znorm) * 0.13)[:, :, None]
    lit = lit * (1.0 - depth_fade) + bg[None, None, :] * depth_fade

    # Crisp calligraphic contour & depth-jump ink lines
    dz_x = np.zeros((h, w), dtype=np.float32)
    dz_y = np.zeros((h, w), dtype=np.float32)
    dz_x[:, 1:] = np.abs(buf.z[:, 1:] - buf.z[:, :-1])
    dz_y[1:, :] = np.abs(buf.z[1:, :] - buf.z[:-1, :])
    dz_max = np.maximum(dz_x, dz_y)

    sil_edge = np.zeros((h, w), dtype=bool)
    sil_edge[:, 1:] |= mask[:, 1:] & ~mask[:, :-1]
    sil_edge[:, :-1] |= mask[:, :-1] & ~mask[:, 1:]
    sil_edge[1:, :] |= mask[1:, :] & ~mask[:-1, :]
    sil_edge[:-1, :] |= mask[:-1, :] & ~mask[1:, :]

    depth_edge = (dz_max > (1.80 * px_per_a)) & mask

    # Restrict crease/object lines to meaningful depth steps so ribbons stay silky smooth!
    dn_x = np.zeros((h, w), dtype=np.float32)
    dn_y = np.zeros((h, w), dtype=np.float32)
    dn_x[:, 1:] = 1.0 - (nx[:, 1:] * nx[:, :-1] + ny[:, 1:] * ny[:, :-1] + nz[:, 1:] * nz[:, :-1])
    dn_y[1:, :] = 1.0 - (nx[1:, :] * nx[:-1, :] + ny[1:, :] * ny[:-1, :] + nz[1:, :] * nz[:-1, :])
    crease_edge = (np.maximum(dn_x, dn_y) > 0.42) & mask

    ink_mask = np.clip(
        sil_edge.astype(np.float32) * palette["ink_strength"]
        + depth_edge.astype(np.float32) * (palette["ink_strength"] * 0.80)
        + crease_edge.astype(np.float32) * palette["crease_strength"],
        0.0,
        0.88,
    )
    ink_soft = np.asarray(
        Image.fromarray((ink_mask * 255.0).astype(np.uint8)).filter(ImageFilter.GaussianBlur(radius=0.55)),
        dtype=np.float32,
    ) / 255.0
    ink_a = ink_soft[:, :, None]
    lit = lit * (1.0 - ink_a) + palette["ink"][None, None, :] * ink_a

    img[mask] = lit[mask]
    pil = Image.fromarray(np.clip(img * 255.0, 0, 255).astype(np.uint8), mode="RGB")
    return pil.resize((OUT_W, OUT_H), resample=Image.Resampling.LANCZOS)


def _extract_structure() -> dict[str, Any]:
    parser = PDBParser(QUIET=True)
    struct = parser.get_structure("2HYY", str(PDB_PATH))
    chain = struct[0]["A"]
    ss_map = _parse_secondary_structure(PDB_PATH, "A")
    resolution = _parse_resolution(PDB_PATH)

    prot_res = [r for r in chain if r.id[0] == " "]
    lig_res = next(r for r in chain if r.resname == "STI")

    prot_atoms = []
    for r in prot_res:
        resnum = int(r.id[1])
        for a in r.get_atoms():
            el = (a.element or a.name[0]).strip().upper()
            prot_atoms.append(
                {
                    "coord": a.coord.astype(np.float32),
                    "elem": el,
                    "resnum": resnum,
                    "resname": r.resname,
                    "atom_name": a.name,
                    "radius": VDW_RADII.get(el, 1.70),
                }
            )

    lig_atoms = []
    for a in lig_res.get_atoms():
        el = (a.element or a.name[0]).strip().upper()
        lig_atoms.append(
            {
                "coord": a.coord.astype(np.float32),
                "elem": el,
                "atom_name": a.name,
                "radius": VDW_RADII.get(el, 1.70),
            }
        )

    lig_bonds: list[tuple[int, int]] = []
    for i in range(len(lig_atoms)):
        for j in range(i + 1, len(lig_atoms)):
            d = float(np.linalg.norm(lig_atoms[i]["coord"] - lig_atoms[j]["coord"]))
            if 0.85 < d < 1.85:
                lig_bonds.append((i, j))

    ca_records = []
    for r in prot_res:
        if "CA" in r:
            resnum = int(r.id[1])
            ca_pos = r["CA"].coord.astype(np.float32)
            o_pos = r["O"].coord.astype(np.float32) if "O" in r else ca_pos + np.array([0.0, 1.0, 0.0], dtype=np.float32)
            ca_records.append(
                {
                    "resnum": resnum,
                    "resname": r.resname,
                    "ca": ca_pos,
                    "o": o_pos,
                    "ss": ss_map.get(resnum, "C"),
                }
            )

    n_pts = np.array([c["ca"] for c in ca_records if c["resnum"] < 317], dtype=np.float32)
    c_pts = np.array([c["ca"] for c in ca_records if c["resnum"] > 322], dtype=np.float32)

    lig_by_name = {a["atom_name"]: a for a in lig_atoms}
    anchors = []
    for spec in KEY_ANCHORS:
        r_target = [r for r in prot_res if int(r.id[1]) == int(spec["resnum"])]
        if not r_target:
            continue
        res = r_target[0]
        if spec["atom"] not in res or spec["lig_atom"] not in lig_by_name:
            continue
        pa = res[spec["atom"]].coord.astype(np.float32)
        la = lig_by_name[spec["lig_atom"]]["coord"]
        dist = float(np.linalg.norm(pa - la))
        anchors.append(
            {
                "id": spec["id"],
                "label": spec["label"],
                "role": spec["role"],
                "prot_atom": spec["atom"],
                "lig_atom": spec["lig_atom"],
                "distance_a": round(dist, 2),
                "p_coord": pa,
                "l_coord": la,
                "res": res,
            }
        )

    return {
        "prot_atoms": prot_atoms,
        "lig_atoms": lig_atoms,
        "lig_bonds": lig_bonds,
        "ca_records": ca_records,
        "n_lobe": n_pts.mean(axis=0),
        "c_lobe": c_pts.mean(axis=0),
        "anchors": anchors,
        "resolution": resolution,
        "n_res": len(prot_res),
    }


def _project_fn(center: np.ndarray, right: np.ndarray, up: np.ndarray, forward: np.ndarray, scale: float, cx: float, cy: float):
    def proj(p: np.ndarray) -> np.ndarray:
        rel = p - center
        return np.array([cx + float(rel @ right) * scale, cy - float(rel @ up) * scale, float(rel @ forward) * scale], dtype=np.float32)

    return proj


def _draw_ligand_and_hbonds(buf: ZBufferRenderer, data: dict[str, Any], proj, scale: float, draw_pocket_sticks: bool) -> None:
    lig_atoms = data["lig_atoms"]
    lig_pts = [proj(a["coord"]) for a in lig_atoms]

    # Slightly bolder enameled ball-and-stick Imatinib so it commands the ATP cleft!
    bond_r = max(2.8, 0.29 * scale)
    for i, j in data["lig_bonds"]:
        buf.draw_capsule(lig_pts[i], lig_pts[j], bond_r, MAT_LIG_C, 9000 + i)

    for i, a in enumerate(lig_atoms):
        p = lig_pts[i]
        el = a["elem"]
        mat = MAT_LIG_N if el == "N" else MAT_LIG_O if el == "O" else MAT_LIG_C
        rad_a = 0.64 if el in ("N", "O") else 0.54
        buf.draw_sphere(float(p[0]), float(p[1]), float(p[2]), rad_a * scale, mat, 10000 + i)

    if draw_pocket_sticks:
        for idx, anc in enumerate(data["anchors"]):
            res = anc["res"]
            ratoms = [a for a in res.get_atoms() if a.name not in ("N", "C", "O") or a.name == anc["prot_atom"]]
            if res.resname == "MET" and "CA" in res:
                ratoms = [a for a in res.get_atoms() if a.name in ("N", "CA", "CB", "C", "O")]
            rpts = {a.name: proj(a.coord.astype(np.float32)) for a in ratoms}
            rcoords = {a.name: a.coord.astype(np.float32) for a in ratoms}
            names = list(rpts.keys())
            for i in range(len(names)):
                for j in range(i + 1, len(names)):
                    d = float(np.linalg.norm(rcoords[names[i]] - rcoords[names[j]]))
                    if 0.9 < d < 1.92:
                        buf.draw_capsule(rpts[names[i]], rpts[names[j]], max(1.8, 0.17 * scale), MAT_POCKET_C, 12000 + idx)
            for a in ratoms:
                p = rpts[a.name]
                el = (a.element or a.name[0]).strip().upper()
                mat = MAT_POCKET_N if el == "N" else MAT_POCKET_O if el == "O" else MAT_POCKET_S if el == "S" else MAT_POCKET_C
                rad_a = 0.38 if el in ("N", "O", "S") else 0.29
                buf.draw_sphere(float(p[0]), float(p[1]), float(p[2]), rad_a * scale, mat, 12500 + idx)

    hb_r = max(2.0, 0.17 * scale)
    for idx, anc in enumerate(data["anchors"]):
        p0 = proj(anc["p_coord"])
        p1 = proj(anc["l_coord"])
        buf.draw_capsule(p0, p1, hb_r, MAT_HBOND, 14000 + idx, dashed=True)


def _render_surface_buffer(data: dict[str, Any], proj, scale: float, lig_center: np.ndarray) -> ZBufferRenderer:
    """Render Goodsell-style smooth spacefill molecular surface with an organic open ATP cleft."""
    buf = ZBufferRenderer(SS_W, SS_H)
    lig_pts_3d = np.array([a["coord"] for a in data["lig_atoms"]], dtype=np.float32)
    lig_px = np.array([proj(p) for p in lig_pts_3d], dtype=np.float32)

    # Organic atom culling cone directly in front of Imatinib (no flat coin clipping!)
    for a in data["prot_atoms"]:
        p = proj(a["coord"])
        r_px = a["radius"] * 1.15 * scale
        # Distance on screen plane to nearest Imatinib atom
        d_xy = np.sqrt(np.sum((lig_px[:, :2] - p[:2]) ** 2, axis=1))
        min_idx = int(np.argmin(d_xy))
        dist_2d = float(d_xy[min_idx])
        dz_front = float(p[2] - lig_px[min_idx, 2])
        # Smooth anatomical canyon: remove front overhanging lid atoms blocking Imatinib
        open_r = 4.6 * scale + max(0.0, dz_front) * 0.42
        if dz_front > -0.6 * scale and dist_2d < open_r:
            continue
        # Tint atoms lining the interior pocket wall subtly sage-slate for sculpted contrast!
        min_d3 = float(np.min(np.linalg.norm(lig_pts_3d - a["coord"], axis=1)))
        mat_id = MAT_PROT_POCKET if min_d3 < 5.6 else MAT_PROT_SURFACE
        buf.draw_sphere(float(p[0]), float(p[1]), float(p[2]), r_px, mat_id, a["resnum"])

    _draw_ligand_and_hbonds(buf, data, proj, scale, draw_pocket_sticks=True)
    return buf


def _make_ellipse_ring(
    center: np.ndarray,
    side: np.ndarray,
    normal: np.ndarray,
    half_w: float,
    half_t: float,
    n_seg: int = 12,
    squircle_p: float = 0.65,
) -> tuple[np.ndarray, np.ndarray]:
    """Generate one smooth rounded-rectangle / superellipse ribbon cross-section + outward normals."""
    thetas = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False, dtype=np.float32)
    ct = np.cos(thetas)
    st = np.sin(thetas)
    # Superellipse gives crisp ChimeraX-style beveled ribbon edges with glossy highlights
    u = np.sign(ct) * np.power(np.abs(ct), squircle_p)
    v = np.sign(st) * np.power(np.abs(st), squircle_p)
    pts = center[None, :] + (u * half_w)[:, None] * side[None, :] + (v * half_t)[:, None] * normal[None, :]
    nrms = (u / max(half_w, 1e-4))[:, None] * side[None, :] + (v / max(half_t, 1e-4))[:, None] * normal[None, :]
    nrms /= np.linalg.norm(nrms, axis=1, keepdims=True) + 1e-8
    return pts.astype(np.float32), nrms.astype(np.float32)


def _render_ribbon_buffer(data: dict[str, Any], proj, scale: float) -> tuple[ZBufferRenderer, np.ndarray]:
    """Render silky continuous triangle-mesh alpha-helices, beta-sheet arrows, and coil tubes."""
    buf = ZBufferRenderer(SS_W, SS_H)
    ca_records = data["ca_records"]
    n_ca = len(ca_records)

    ca_coords = np.array([c["ca"] for c in ca_records], dtype=np.float32)
    o_coords = np.array([c["o"] for c in ca_records], dtype=np.float32)
    ss_list = [c["ss"] for c in ca_records]

    # Segment contiguous runs of secondary structure (H / E / C)
    runs: list[tuple[str, int, int]] = []
    start = 0
    for i in range(1, n_ca):
        if ss_list[i] != ss_list[start] or ca_records[i]["resnum"] != ca_records[i - 1]["resnum"] + 1:
            runs.append((ss_list[start], start, i))
            start = i
    runs.append((ss_list[start], start, n_ca))

    # Build global smooth Catmull-Rom spline in 3D, then project to screen space
    sp_per = 10
    p_3d_all = _catmull_rom(ca_coords, samples_per_seg=sp_per)
    o_3d_all = _catmull_rom(o_coords, samples_per_seg=sp_per)
    p_scr_all = np.array([proj(p) for p in p_3d_all], dtype=np.float32)
    o_scr_all = np.array([proj(p) for p in o_3d_all], dtype=np.float32)
    # Lightly smooth only beta/loop jitter while keeping helix radius tight
    p_scr_smooth = _gaussian_smooth_1d(p_scr_all, sigma=1.1)

    total_sp = len(p_scr_all)

    for ss, i0, i1 in runs:
        s0 = max(0, i0 * sp_per)
        # Join seamlessly to next residue unless there is a real PDB chain break
        has_break_after = i1 < n_ca and ca_records[i1]["resnum"] != ca_records[i1 - 1]["resnum"] + 1
        s1 = min(total_sp - 1, ((i1 - 1) * sp_per) if has_break_after else (i1 * sp_per))
        if s1 <= s0:
            continue
        pad_s0 = max(0, s0 - (3 if ss == "C" and i0 > 0 and ca_records[i0]["resnum"] == ca_records[i0 - 1]["resnum"] + 1 else 0))
        pad_s1 = min(total_sp - 1, s1 + (3 if ss == "C" and not has_break_after else 0))
        pts = p_scr_smooth[pad_s0 : pad_s1 + 1] if ss != "H" else p_scr_all[pad_s0 : pad_s1 + 1]
        if ss == "E" and len(pts) > 6:
            pts = _gaussian_smooth_1d(pts, sigma=2.6)
        m = len(pts)
        if m < 2:
            continue

        # Compute smooth tangents
        tangents = np.zeros_like(pts)
        tangents[1:-1] = pts[2:] - pts[:-2]
        tangents[0] = pts[1] - pts[0]
        tangents[-1] = pts[-1] - pts[-2]
        tangents /= np.linalg.norm(tangents, axis=1, keepdims=True) + 1e-8

        obj_ids = np.array([ca_records[min(n_ca - 1, (pad_s0 + k) // sp_per)]["resnum"] for k in range(m)], dtype=np.int32)

        if ss == "H":
            # Compute smooth helix axis via wide moving average, then outward radial normal
            win = max(6, int(sp_per * 2.1))
            normals = np.zeros_like(pts)
            for k in range(m):
                a0, a1 = max(0, k - win), min(m, k + win + 1)
                axis_pt = pts[a0:a1].mean(axis=0)
                rad = pts[k] - axis_pt
                rad -= (rad @ tangents[k]) * tangents[k]
                if np.linalg.norm(rad) < 1e-3:
                    rad = normals[k - 1] if k > 0 else np.array([0.0, 0.0, 1.0], dtype=np.float32)
                normals[k] = rad / (np.linalg.norm(rad) + 1e-8)
            normals = _gaussian_smooth_1d(normals, sigma=2.2)
            # Re-orthogonalize cleanly with parallel-transport continuity
            for k in range(m):
                normals[k] -= (normals[k] @ tangents[k]) * tangents[k]
                if k > 0 and (normals[k] @ normals[k - 1]) < 0.0:
                    normals[k] = -normals[k]
                normals[k] /= np.linalg.norm(normals[k]) + 1e-8

            sides = np.cross(tangents, normals)
            sides /= np.linalg.norm(sides, axis=1, keepdims=True) + 1e-8

            n_seg = 12
            rings_p = np.zeros((m, n_seg, 3), dtype=np.float32)
            rings_n = np.zeros((m, n_seg, 3), dtype=np.float32)
            for k in range(m):
                pos_t = k / max(m - 1, 1)
                # Smoothly flare from coil radius -> wide sculptural ribbon -> coil radius
                end_fade = min(1.0, min(pos_t, 1.0 - pos_t) * 7.5)
                end_fade = end_fade * end_fade * (3.0 - 2.0 * end_fade)
                hw = (0.30 + 0.90 * end_fade) * scale
                ht = (0.28 + 0.06 * (1.0 - end_fade)) * scale
                rp, rn = _make_ellipse_ring(pts[k], sides[k], normals[k], hw, ht, n_seg=n_seg, squircle_p=0.58)
                rings_p[k], rings_n[k] = rp, rn
            buf.draw_tube_ring_strip(rings_p, rings_n, MAT_HELIX, obj_ids, inner_mat_id=MAT_HELIX_INNER)

        elif ss == "E":
            # Broad silky pleated beta-sheet with crisp flared arrowhead
            raw_sides = np.zeros_like(pts)
            for k in range(m):
                gi = min(total_sp - 1, pad_s0 + k)
                pept = o_scr_all[gi] - p_scr_all[gi]
                pept -= (pept @ tangents[k]) * tangents[k]
                if np.linalg.norm(pept) < 1e-3:
                    pept = raw_sides[k - 1] if k > 0 else np.array([1.0, 0.0, 0.0], dtype=np.float32)
                if k > 0 and (pept @ raw_sides[k - 1]) < 0.0:
                    pept = -pept
                raw_sides[k] = pept / (np.linalg.norm(pept) + 1e-8)
            sides = _gaussian_smooth_1d(raw_sides, sigma=3.5)
            for k in range(m):
                sides[k] -= (sides[k] @ tangents[k]) * tangents[k]
                if k > 0 and (sides[k] @ sides[k - 1]) < 0.0:
                    sides[k] = -sides[k]
                sides[k] /= np.linalg.norm(sides[k]) + 1e-8
            normals = np.cross(sides, tangents)
            normals /= np.linalg.norm(normals, axis=1, keepdims=True) + 1e-8

            n_seg = 10
            rings_p = np.zeros((m, n_seg, 3), dtype=np.float32)
            rings_n = np.zeros((m, n_seg, 3), dtype=np.float32)
            arrow_len = min(m * 0.34, sp_per * 1.15)
            for k in range(m):
                rem = (m - 1) - k
                if rem <= arrow_len and m >= sp_per * 2:
                    t_arr = max(0.0, rem / max(arrow_len, 1.0))
                    hw = (0.16 + 1.56 * t_arr) * scale
                    ht = (0.18 + 0.12 * t_arr) * scale
                else:
                    lead = min(1.0, k / max(sp_per * 0.55, 1.0))
                    hw = (0.30 + 0.72 * lead) * scale
                    ht = 0.25 * scale
                rp, rn = _make_ellipse_ring(pts[k], sides[k], normals[k], hw, ht, n_seg=n_seg, squircle_p=0.45)
                rings_p[k], rings_n[k] = rp, rn
            buf.draw_tube_ring_strip(rings_p, rings_n, MAT_SHEET, obj_ids)

        else:
            # Smooth parallel-transported cylindrical loop tube
            n_seg = 8
            rings_p = np.zeros((m, n_seg, 3), dtype=np.float32)
            rings_n = np.zeros((m, n_seg, 3), dtype=np.float32)
            ref = np.array([0.0, 0.0, 1.0], dtype=np.float32)
            if abs(float(ref @ tangents[0])) > 0.9:
                ref = np.array([1.0, 0.0, 0.0], dtype=np.float32)
            n_cur = ref - (ref @ tangents[0]) * tangents[0]
            n_cur /= np.linalg.norm(n_cur) + 1e-8
            rad = max(1.8, 0.29 * scale)
            for k in range(m):
                if k > 0:
                    n_cur = n_cur - (n_cur @ tangents[k]) * tangents[k]
                    n_cur /= np.linalg.norm(n_cur) + 1e-8
                s_cur = np.cross(tangents[k], n_cur)
                s_cur /= np.linalg.norm(s_cur) + 1e-8
                rp, rn = _make_ellipse_ring(pts[k], s_cur, n_cur, rad, rad, n_seg=n_seg, squircle_p=1.0)
                rings_p[k], rings_n[k] = rp, rn
            buf.draw_tube_ring_strip(rings_p, rings_n, MAT_LOOP, obj_ids)

    _draw_ligand_and_hbonds(buf, data, proj, scale, draw_pocket_sticks=True)

    # Subtle architectural envelope silhouette behind Ribbon Fold
    ghost_buf = ZBufferRenderer(SS_W, SS_H)
    for a in data["prot_atoms"][::2]:
        p = proj(a["coord"])
        ghost_buf.draw_sphere(float(p[0]), float(p[1]), float(p[2]), a["radius"] * 1.15 * scale, MAT_PROT_SURFACE, 1)
    return buf, ghost_buf.mat > 0


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Parsing {PDB_PATH.name} ...")
    data = _extract_structure()
    prot_coords = np.array([a["coord"] for a in data["prot_atoms"]], dtype=np.float32)
    lig_coords = np.array([a["coord"] for a in data["lig_atoms"]], dtype=np.float32)
    lig_center = lig_coords.mean(axis=0)
    prot_center = prot_coords.mean(axis=0)
    center = prot_center * 0.54 + lig_center * 0.46

    right, up, forward = _compute_camera_basis(prot_coords, lig_coords, data["n_lobe"], data["c_lobe"])

    rel = prot_coords - center
    xs = rel @ right
    ys = rel @ up
    span_x = float(xs.max() - xs.min()) + 6.5
    span_y = float(ys.max() - ys.min()) + 5.0
    scale = min((SS_W * 0.86) / span_x, (SS_H * 0.89) / span_y)
    cx, cy = SS_W * 0.50, SS_H * 0.50
    proj = _project_fn(center, right, up, forward, scale, cx, cy)

    palettes = _build_palettes()

    print("Rendering 2HYY pocket cutaway (surface) z-buffer ...")
    surf_buf = _render_surface_buffer(data, proj, scale, lig_center)
    for theme in ("light", "dark"):
        img = _shade_buffer(surf_buf, palettes[theme], scale, ghost_mask=None)
        out_path = OUT_DIR / f"hero_2hyy_surface_{theme}.webp"
        img.save(out_path, format="WEBP", quality=92, method=6)
        print(f"  wrote {out_path.relative_to(REPO_ROOT)} ({out_path.stat().st_size:,} B)")

    print("Rendering 2HYY crystallographic smooth ribbon fold z-buffer ...")
    rib_buf, ghost_mask = _render_ribbon_buffer(data, proj, scale)
    for theme in ("light", "dark"):
        img = _shade_buffer(rib_buf, palettes[theme], scale, ghost_mask=ghost_mask)
        out_path = OUT_DIR / f"hero_2hyy_ribbon_{theme}.webp"
        img.save(out_path, format="WEBP", quality=92, method=6)
        print(f"  wrote {out_path.relative_to(REPO_ROOT)} ({out_path.stat().st_size:,} B)")

    def pct(p3: np.ndarray) -> tuple[float, float]:
        sp = proj(p3)
        return round(float(sp[0]) / SS_W * 100.0, 2), round(float(sp[1]) / SS_H * 100.0, 2)

    lig_x, lig_y = pct(lig_center)
    anchors_meta = []
    for anc in data["anchors"]:
        px, py = pct(anc["p_coord"])
        lx, ly = pct(anc["l_coord"])
        anchors_meta.append(
            {
                "id": anc["id"],
                "label": anc["label"],
                "role": anc["role"],
                "prot_atom": anc["prot_atom"],
                "lig_atom": anc["lig_atom"],
                "distance_a": anc["distance_a"],
                "x_pct": px,
                "y_pct": py,
                "lig_x_pct": lx,
                "lig_y_pct": ly,
            }
        )

    px_per_a_out = scale * (OUT_W / SS_W)
    scale_bar_10a_pct = round((10.0 * px_per_a_out) / OUT_W * 100.0, 2)

    meta = {
        "pdb_id": "2HYY",
        "chain": "A",
        "title": "Human ABL1 Kinase Domain + Imatinib (STI571)",
        "resolution_a": round(data["resolution"], 2),
        "residues": data["n_res"],
        "ligand_resname": "STI",
        "ligand_heavy_atoms": len(data["lig_atoms"]),
        "ligand_center": {"x_pct": lig_x, "y_pct": lig_y},
        "px_per_angstrom": round(px_per_a_out, 3),
        "scale_bar_10a_pct": scale_bar_10a_pct,
        "anchors": anchors_meta,
        "source_file": "data/pdbs/2HYY.pdb",
    }
    meta_path = OUT_DIR / "hero_2hyy_meta.json"
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"  wrote {meta_path.relative_to(REPO_ROOT)}")
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
