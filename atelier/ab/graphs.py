"""Only compile the fixed local A+B pilot. No on-disk workflow execution."""

from ..recipes import compile_profile
from ..prompting import image_graph
from .session import check, read, manifest, source

STYLE = (
    "A delicate hand-drawn Japanese illustrated storybook portrait. Thin, varied warm pencil "
    "lines with breathing space, soft low-contrast washes on ivory paper, quiet natural daylight. "
    "Matte light beige-blond long hair with soft loose wisps framing the cheeks, a large misty "
    "periwinkle bow behind the crown, muted grey-green eyes, short hatch marks of blush. "
    "Small, young, shy schoolgirl with a compact rounded face, a short soft jaw, ivory blouse "
    "and a navy sailor collar. Simple warm off-white backdrop. "
)
FRONT = (
    "Straight-on eye-level portrait, one child listening to someone just in front of her, "
    "looking straight at us. Full head with the bow, neck and shoulders in frame, centered. "
    "Both ears at the same height, upright head, symmetrical camera, no tilt. She hesitates "
    "before replying, calm open eyes, small almost horizontal mouth. One slim gold hair clip "
    "fastening her fringe on the viewer's RIGHT, her own left, above her left eyebrow. "
    "No hands in frame. " + STYLE
)
PAPER = (
    "Overhead view of one single long, vertical, cool light grey rectangular paper bookmark "
    "on a honey maple desktop. A small round hole near the top reveals the warm wood. "
    "A blank unprinted strip of paper. Sunlit, soft handmade colored pencil illustration. "
    "Plain surface, no writing or people."
)
PEACH = (
    "A close crop from a quiet hand-painted Japanese visual novel. Keep the existing head angle "
    "and pose, muted pale amber irises, fine brown eyelash lines, soft apricot pink bob, the dark "
    "navy ribbon and shading unchanged. Small restrained expression. Keep the mouth still. "
)
PROMPTS = {
    "paper": PAPER,
    "paper_text": PAPER,
    "contrast": PAPER,
    "repeat": PAPER,
    "neg": "text, watermark, logo, low resolution, distorted anatomy, extra fingers, glossy plastic, hard cel shading, photorealism, 3D",
    "paper_neg": "text, watermark, people, multiple objects, flowers, lettering, book, extra bookmarks",
    "color": (
        "Color this sketch gently. Keep precisely the drawn lines, the sideways head tilt, "
        "gaze, short mouth, the natural hair flow, single golden barrette and both hands "
        "gathering locks of hair close to her collar. " + STYLE
    ),
    "portrait": FRONT,
    "portrait_text": FRONT,
    "glance": PEACH
    + "Only raise her gaze from her writing toward the person in front of her. The eyes look up attentively while the head remains lowered.",
    "think": PEACH
    + "She pauses to think. Both eyes glance slightly downward to the side, and the brows gently draw together.",
    "insert": (
        "A hand-drawn Japanese storybook illustration in warm watercolour with fine coloured lines. "
        "First person oblique close view of two hands above an open book facing its reader on a "
        "maple desk. The left hand steadies the ivory pages. The right thumb and index finger "
        "pinch one slim grey paper bookmark with a round punched hole, slipping its lower "
        "end underneath the partly lifted page. Pale cream cardigan sleeves, rib knit cuffs. "
        "Soft afternoon light. Only the book, hands and paper in frame. Blank pages."
    ),
    "eyes": STYLE + "She lowers her gaze to the page below, keeping her head still, mouth unchanged.",
    "relief": STYLE
    + "As she hears the answer she relaxes in relief. Her brow softens, the eyes gently close, cheeks lift and her mouth curves into a small, warm smile.",
}
VISION = {"paper": "neutral", "repeat": "repeat", "contrast": "contrast", "portrait": "sketch"}
TILE = dict(tile_size=384, overlap=64, temporal_size=64, temporal_overlap=8)


def node(kind, **kw):
    return dict(class_type=kind, inputs=kw)


def cond_name(code):
    check(code in PROMPTS, "Unregistered text condition")
    return "cond_" + code + "_00001_.safetensors"


def encode(code):
    check(code in PROMPTS, "Unregistered text condition")
    graph, _ = compile_profile("moss", 1729)
    clip = graph["2"]
    clip["inputs"]["device"] = "cpu"
    g = {
        "2": clip,
        "6": node("CLIPTextEncode", text=PROMPTS[code], clip=["2", 0]),
        "13": node("SaveConditioning", conditioning=["6", 0], filename_prefix="cond_" + code),
    }
    if code in VISION:
        g["15"] = node("LoadImage", image=VISION[code] + ".png")
        g["6"] = node(
            "TextEncodeMOSSImageEdit",
            clip=["2", 0],
            prompt=PROMPTS[code],
            edit_format="ai-toolkit",
            image_strength=1.0,
            **{"images.image_0": ["15", 0]},
        )
    return g


def codes(job, vision):
    group = job["group"]
    if group == "P":
        return ("paper" if vision else "paper_text"), "paper_neg"
    if group == "A2":
        return ("portrait" if vision else "portrait_text"), "neg"
    return ("color" if group == "A1" else group), "neg"


def needs_mask(job):
    return "masked" in job["needs"]


def build(job, vision, use_maps):
    group, arm, seed = job["group"], job["arm"], job["seed"]
    check(job in manifest()["jobs"], "Unregistered job")
    check(vision or arm not in {"Q0", "Q3"}, "Reference missing")
    check(use_maps or (arm != "Q2" and group != "P"), "Control missing")
    positive, negative = codes(job, vision)
    common = manifest()["common"]
    g = image_graph("E", seed, {"E": "cond_E_00001_.safetensors", "N": "cond_N_00001_.safetensors"})
    for i, code in (("6", positive), ("7", negative)):
        g[i]["inputs"]["conditioning_name"] = cond_name(code)
    s = g["8"]["inputs"]
    s["denoise"] = common["denoise"][arm if group == "A2" else group]
    g["5"]["inputs"]["filename_prefix"] = "ab_" + job["id"]
    if arm != "Q0":
        g["15"] = node("LoadImage", image="base.png")
        g["4"] = node("VAEEncodeTiled", pixels=["15", 0], vae=["3", 0], **TILE)
        if needs_mask(job):
            g["16"] = node("LoadImageMask", image="mask.png", channel="red")
            g["17"] = node("SetLatentNoiseMask", samples=["4", 0], mask=["16", 0])
            s["latent_image"] = ["17", 0]
            g["25"] = node("MaskToImage", mask=["16", 0])
            g["26"] = node("SaveImage", images=["25", 0], filename_prefix="actual_mask")
        g["27"] = node("VAEDecodeTiled", samples=["4", 0], vae=["3", 0], **TILE)
        g["28"] = node("SaveImage", images=["27", 0], filename_prefix="codec")
    if use_maps and (group == "P" or arm in {"Q1", "Q2"}):
        g["18"] = node("LoadImage", image="regions.png")
        g["19"] = node("LoadImage", image="depth.png")
        g["20"] = node(
            "LoraLoaderModelOnly",
            model=["1", 0],
            strength_model=1.0,
            lora_name=read(source("control_lock"))["file"].split("/")[-1],
        )
        g["21"] = node(
            "MOSSImageControl",
            positive=["6", 0],
            negative=["7", 0],
            vae=["3", 0],
            color_map=["18", 0],
            depth_map=["19", 0],
            strength=0.0 if arm == "Q1" else 1.0,
            start_percent=0.0,
            end_percent=1.0,
        )
        s.update(model=["20", 0], positive=["21", 0], negative=["21", 1])
    # Capture the same links that feed the sampler. These are independent output
    # branches so the original sample -> decode -> save measurement stays intact.
    for n, name in enumerate(("positive", "negative"), 22):
        g[str(n)] = node("SaveConditioning", conditioning=s[name], filename_prefix="reloaded_" + name)
    g["30"] = node("SaveLatent", samples=s["latent_image"], filename_prefix="before")
    g["31"] = node("SaveLatent", samples=["8", 0], filename_prefix="after")
    return g


def lookup(jobid):
    return next(x for x in manifest()["jobs"] if x["id"] == jobid)


def sources_in(g):
    return sorted(
        {v["inputs"]["image"] for v in g.values() if v["class_type"] in {"LoadImage", "LoadImageMask"}}
    )


def validate_fixed(graph, job):
    check(sum(n["class_type"] == "KSampler" for n in graph.values()) == 1, "Sampler count")
    s = graph["8"]["inputs"]
    c = manifest()["common"]
    check(
        (s["seed"], s["steps"], s["cfg"], s["sampler_name"], s["scheduler"])
        == (job["seed"], c["steps"], c["cfg"], c["sampler"], c["scheduler"]),
        "Sampling recipe",
    )
    check("2" not in graph, "Do not run the text encoder alongside the sampler")
    check(len(graph) < 40 and job in manifest()["jobs"], "Unexpected job")


def graph_data():
    return dict(
        prompts=PROMPTS,
        images=VISION,
        codes={c: encode(c) for c in PROMPTS},
        primary={x["id"]: build(x, True, True) for x in manifest()["jobs"]},
        fallback_text={
            x["id"]: build(x, False, True)
            for x in manifest()["jobs"]
            if x["arm"] in ("Q1", "Q2", "left", "right")
        },
        fallback_no_maps={
            x["id"] + str(int(v)): build(x, v, False)
            for x in manifest()["jobs"]
            if x["arm"] == "Q1"
            for v in [False, True]
        },
    )
