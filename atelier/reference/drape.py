"""Blender cloth experiment. Isolate gravity sag from changes in hold distance.
Samples are two-edge textile analogues, not collision-certified garment simulations.
"""

import math
import bpy
from ..common import new_run, save, seal, verify
import numpy as np


def simulate(s, dy, stiff, frame_max=26):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = 30
    scene.render.threads_mode = "FIXED"
    scene.render.threads = 2
    scene.gravity = (0, 0, -9.81)
    cols, rows = 21, 11
    a, b = np.meshgrid(np.linspace(0, 1, cols), np.linspace(-0.5, 0.5, rows))
    # Sample an arc-length preserving section. Gravity then relaxes it.
    chord = math.hypot(0.50 * s, dy)
    lo, hi = 0.0, math.pi
    for _ in range(52):
        m = (lo + hi) * 0.5
        if math.sin(m) / m > chord / 0.50:
            lo = m
        else:
            hi = m
    radius = 0.25 / m
    t = (a * 2 - 1) * m
    along = radius * (np.sin(t) + math.sin(m))
    depth = radius * (np.cos(t) - math.cos(m))
    xyz = np.stack(
        (
            (0.50 * s * along - dy * depth) / chord,
            0.23 * b,
            (-dy * along - 0.50 * s * depth) / chord
            + 0.0007 * np.sin(a * 2 * math.pi) * np.cos(3 * b),
        ),
        axis=-1,
    )
    verts = xyz.reshape(-1, 3)
    faces = [
        (i, i + 1, i + cols + 1, i + cols)
        for i in range(cols * (rows - 1))
        if i % cols != cols - 1
    ]
    mesh = bpy.data.meshes.new("panel")
    mesh.from_pydata(verts.tolist(), [], faces)
    mesh.update()
    fabric = bpy.data.objects.new("test panel", mesh)
    scene.collection.objects.link(fabric)
    pins = [i for i in range(len(verts)) if i % cols in (0, cols - 1)]
    hold = fabric.vertex_groups.new(name="two seams")
    hold.add(pins, 1, "REPLACE")
    cloth = fabric.modifiers.new("drape", "CLOTH")
    c = cloth.settings
    c.quality = 7
    c.mass = 0.14
    c.vertex_group_mass = hold.name
    c.tension_stiffness = 35
    c.compression_stiffness = 32
    c.shear_stiffness = 9
    c.bending_stiffness = stiff
    c.air_damping = 4
    cloth.collision_settings.use_collision = False
    cloth.point_cache.use_disk_cache = False
    cloth.point_cache.frame_end = frame_max
    trail = []
    for f in range(1, frame_max + 1):
        scene.frame_set(f)
        deps = bpy.context.evaluated_depsgraph_get()
        ob = fabric.evaluated_get(deps)
        pts = np.array([tuple(v.co) for v in ob.data.vertices]).reshape(rows, cols, 3)
        trail.append(float(-(pts[:, :, 2] + dy * a).min()))
    err = np.linalg.norm(pts.reshape(-1, 3)[pins] - verts[pins], axis=1).max()
    section = pts[rows // 2]
    seg = np.linalg.norm(np.diff(section, axis=0), axis=1)
    strain = abs(seg - 0.025).max() / 0.025
    length = seg.sum()
    result = dict(
        id=f"panel-{round(s * 100)}-{round(dy * 100)}-{round(stiff * 100)}",
        span=s,
        drop=dy,
        bend=stiff,
        pin_error_mm=float(err * 1000),
        sag_mm=round(trail[-1] * 1000, 2),
        arc_mm=round(float(length * 1000), 2),
        max_strain=round(float(strain), 4),
        last_change_mm=round(abs(trail[-1] - trail[-2]) * 1000, 3),
        positions=pts.round(6).tolist(),
        trace_mm=[round(t * 1000, 2) for t in trail],
        frames=frame_max,
    )
    print(
        result["id"],
        result["sag_mm"],
        result["arc_mm"],
        result["max_strain"],
        result["last_change_mm"],
        flush=True,
    )
    if (
        not np.isfinite(pts).all()
        or err > 0.0002
        or strain > 0.05
        or abs(length - 0.50) > 0.018
    ):
        raise ValueError("Drape diverged")
    return result


def main():
    out = new_run("02d1-drape")
    print(out.name, bpy.app.version_string)
    sims = [
        simulate(s, dy, bend, 45)
        for s in (0.64, 0.74, 0.84, 0.94)
        for dy in (0, 0.095)
        for bend in (0.08, 1.5)
    ]
    save(
        out / "drape.json",
        dict(
            version=bpy.app.version_string,
            rows=sims,
            conditions="0.50 m x 0.23 m, pin two seam rows, no body collision, 30 FPS, final snapshot",
        ),
    )
    seal(out)
    print("DRAPE", out.name, verify(out))


if __name__ == "__main__":
    main()
