"""Camera-space diagnostics in an isolated Blender Python runtime. Not character art."""

import argparse
import math
import bpy
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view
from ..common import new_run, save, read, seal, verify, RUNS, digest
from .fetch import RAW
from . import strand
import numpy as np


def vec(p):
    return Vector((p[0] * 0.002, -p[2] * 0.002, p[1] * 0.002))


def material(key, url):
    rgb = tuple((int(url[i : i + 2], 16) / 255.0) ** 2.2 for i in [0, 2, 4])
    m = bpy.data.materials.new(key)
    m.diffuse_color = (*rgb, 1)
    m.use_nodes = True
    bs = m.node_tree.nodes.get("Principled BSDF")
    bs.inputs["Base Color"].default_value = (*rgb, 1)
    bs.inputs["Roughness"].default_value = 0.74
    return m


def paint(name, mat):
    o = bpy.context.object
    o.name = name
    o.data.materials.append(mat)
    for face in o.data.polygons:
        face.use_smooth = True
    return o


def blob(name, pos, s, m):
    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=32, ring_count=18, radius=1, location=vec(pos)
    )
    ob = paint(name, m)
    if isinstance(s, tuple):
        ob.scale = (s[0] * 0.002, s[2] * 0.002, s[1] * 0.002)
    else:
        ob.scale = (s * 0.002,) * 3
    return ob


def tube(name, a, b, ra, rb, m, n=24):
    start, end = vec(a), vec(b)
    if (start - end).length < 0.00005:
        return
    bpy.ops.mesh.primitive_cone_add(
        vertices=n,
        radius1=ra * 0.002,
        radius2=rb * 0.002,
        depth=(end - start).length,
        location=(start + end) * 0.5,
    )
    ob = paint(name, m)
    ob.rotation_euler = (end - start).to_track_quat("Z", "Y").to_euler()
    for f in ob.data.polygons:
        if len(f.vertices) > 4:
            f.use_smooth = False
    return ob


def path(name, x, rad, m):
    d = bpy.data.curves.new(name, "CURVE")
    d.dimensions = "3D"
    s = d.splines.new("POLY")
    s.points.add(len(x) - 1)
    for i, val in enumerate(x):
        s.points[i].co = (*vec(val), 1)
    d.bevel_depth = rad * 0.002
    d.bevel_resolution = 3
    d.use_fill_caps = True
    ob = bpy.data.objects.new(name, d)
    ob.data.materials.append(m)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def model(data, route):
    p = np.array(data["after"])
    a, b, c, d, e, f = [
        material(n, col)
        for n, col in [
            ("ivory", "edd4af"),
            ("cloth", "627695"),
            ("joint", "b56b41"),
            ("guide", "168a8d"),
            ("contact", "ff773d"),
            ("stitch", "eed083"),
        ]
    ]
    for n in [15, 19]:
        tube("upper leg", p[n], p[n + 1], 37, 30, b)
        blob("knee", p[n + 1], 30, b)
        tube("lower leg", p[n + 1], p[n + 2], 30, 19, a)
        blob("shoe", (p[n + 2] + p[n + 3]) / 2 + [0, -11, 0], (32, 26, 57), b)
    tube("skirt", p[0] + [0, -213, 0], p[0] + [0, 85, 0], 164, 87, b, 18)
    tube("band", p[0] + [0, -206, 0], p[0] + [0, -198, 0], 163, 161, f, 18)
    tube("trunk", p[0] + [0, 57, 0], p[3], 75, 77, d)
    blob("shoulders", p[3], (100, 44, 70), d)
    tube("neck", p[3], p[6], 38, 29, c)
    for j in [8, 12]:
        tube("sleeve A", p[j], p[j + 1], 36, 31, a)
        blob("shoulder cap", p[j], 37, a)
        blob("elbow", p[j + 1], 31, b)
        tube("sleeve B", p[j + 1], p[j + 2], 30, 19, a)
        blob("cuff", p[j + 2], 20, b)
    blob("resting hand", p[10] + [0, -25, 4], (14, 31, 17), c)
    head = p[6]
    blob("cranial guide", head, (96, 103, 87), a)
    phi = np.linspace(-1.35, 1.35, 54)
    path(
        "ocular plane",
        [head + [97 * np.sin(t), -14, 87 * np.cos(t)] for t in phi],
        1.6,
        b,
    )
    path("midline", [head + [0, 104 * np.sin(t), 88 * np.cos(t)] for t in phi], 1.35, b)
    blob("near ear", head + [-94, -17, 3], (11, 20, 14), c)
    blob("far ear", head + [94, -17, 3], (11, 20, 14), c)
    h = np.array(list(data["hand"].values()))
    for roots in strand.ROOTS:
        for i, j in zip(roots, roots[1:]):
            tube("finger", h[i], h[j], 2.2, 1.98, c, 12)
            blob("pad", h[j], 2.15 if j in [5, 10] else 2.31, e if j in (5, 10) else c)
    g = np.array(data["goal"])
    line = np.array(route["points"])
    along = unit(line[2] - g)
    path("strand guide", line, route["radius"], d)
    curve = np.array(data["curve"])
    path("sag analogue", [p[13], *[v + [0, 0, 20] for v in curve], p[14]], 2.4, f)
    # Check both idealized fingertip spheres tangent to the strand cylinder.
    cyl = float(np.linalg.norm(h[10] - h[5]) / 2 - 2.15)
    err = max(
        abs(np.linalg.norm(np.cross(h[i] - g, along)) - 2.15 - cyl) for i in [5, 10]
    )
    if cyl <= 0 or err > 0.001:
        raise ValueError("Tip proxy intersection")
    return dict(
        head=head,
        wrist=p[14],
        target=g,
        thumb=h[5],
        index=h[10],
        hand=h,
        elbow=p[13],
        shoulder=p[12],
    )


def unit(a):
    return a / np.linalg.norm(a)


def camera(scene, aim, yaw, distance, mm, ortho=0):
    v = vec(aim)
    t = math.radians(yaw)
    o = scene.camera
    o.location = v + Vector((-math.sin(t) * distance, -math.cos(t) * distance, 0))
    o.rotation_euler = (v - o.location).to_track_quat("-Z", "Y").to_euler()
    o.data.lens = mm
    o.data.type = "ORTHO" if ortho else "PERSP"
    if ortho:
        o.data.ortho_scale = ortho
    o.data.clip_start = 0.005
    bpy.context.view_layer.update()


def setup():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 12
    sc.cycles.use_denoising = True
    sc.render.threads_mode = "FIXED"
    sc.render.threads = 3
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = True
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGBA"
    sc.world = bpy.data.worlds.new("HDR reference")
    sc.world.use_nodes = True
    bpy.ops.object.camera_add()
    sc.camera = bpy.context.object
    return sc


def lighting(sc, record):
    path = RAW / record["light"]["file"]
    assert path.parent == RAW and digest(path) == record["light_hash"]
    nodes = sc.world.node_tree
    tex = nodes.nodes.new("ShaderNodeTexEnvironment")
    tex.image = bpy.data.images.load(str(path))
    tex.image.pack()
    tex.image.filepath = "//" + path.name
    bg = nodes.nodes.get("Background")
    nodes.links.new(tex.outputs["Color"], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = 1.5


def build(transfer):
    folder = RUNS / transfer
    assert folder.parent == RUNS and "-02d1-transfer-" in transfer
    verify(folder)
    rec = read(folder / "trial.json")
    out = new_run("02d1-proxy")
    print("Proxy", out.name)
    sc = setup()
    route = strand.plan(rec["baseline"])
    save(out / "contact.json", dict(**route, script=digest(strand.__file__)))
    m = model(rec["baseline"], route)
    sc.view_settings.view_transform = "AgX"
    shots = {}

    def shot(label, aim, yaw, distance, mm, ortho=0, sz=(600, 660)):
        sc.render.resolution_x, sc.render.resolution_y = sz
        camera(sc, aim, yaw, distance, mm, ortho)

        def project(q):
            v = world_to_camera_view(sc, sc.camera, vec(q))
            return [round(v.x * sz[0], 3), round((1 - v.y) * sz[1], 3)]

        xy = {k: project(x) for k, x in m.items() if k != "hand"}
        diff = math.dist(xy["thumb"], xy["index"])
        shots[label] = dict(
            yaw=yaw,
            mm=mm,
            ortho=ortho,
            pixels=xy,
            tip_distance=round(diff, 3),
            resolution=sz,
        )
        sc.render.filepath = str(out / (label + ".png"))
        bpy.ops.render.render(write_still=True)
        assert (out / (label + ".png")).is_file()

    lighting(sc, rec["baseline"])
    shot("whole", [0, -62, 0], 22, 4.9, 64, 2.41, (480, 760))
    for name, yaw in [("front", 0), ("three", 32), ("profile", 90)]:
        shot(name, [0, 309, 32], yaw, 2.0, 74, 0.876)
    shot("pinch", m["target"] + [0, -24, 0], 25, 1.0, 64, 0.285, (512, 512))
    sc.render.filepath = "//diagnostic.png"
    bpy.ops.wm.save_as_mainfile(
        filepath=str(out / "geometry.blend"), compress=True, relative_remap=False
    )
    lighting(sc, rec["warm"])
    shot("warm", [0, 309, 32], 32, 2.0, 74, 0.876)
    assert shots["three"]["pixels"] == shots["warm"]["pixels"]
    assert digest(out / "three.png") != digest(out / "warm.png")
    save(
        out / "cameras.json",
        dict(
            blender=bpy.app.version_string,
            experiment=transfer,
            views=shots,
            script=digest(__file__),
            note="Clothed proxy for wrist registration and silhouette only. Body, lock and fold indicators are schematic.",
        ),
    )
    seal(out)
    print("PROXY", out.name, verify(out))


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--transfer", required=True)
    build(**vars(a.parse_args()))
