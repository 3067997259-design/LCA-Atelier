"""Compile data-only requests for future, explicitly authorized local model tests."""

from pathlib import Path

from .common import LOCAL, digest, new_run, read, save, seal

TEMPLATES = LOCAL / "comfy-env/Lib/site-packages/comfyui_workflow_templates_json/templates"
MODELS = LOCAL / "comfy/models"
PROFILES = {
    "moss": (
        "image_moss_image_t2i",
        "moss_image",
        "EmptyFlux2LatentImage",
        25,
        2.5,
        "er_sde",
        "simple",
    ),
    "anima": (
        "image_anima_base_v1",
        "stable_diffusion",
        "EmptyLatentImage",
        30,
        4.0,
        "euler",
        "simple",
    ),
    "sdxl": ("image_sdxl_simple", None, "EmptyLatentImage", 25, 7, "dpmpp_2m", "karras"),
}
LOADERS = {
    "UNETLoader": ("diffusion_models", "unet_name"),
    "CLIPLoader": ("text_encoders", "clip_name"),
    "VAELoader": ("vae", "vae_name"),
    "CheckpointLoaderSimple": ("checkpoints", "ckpt_name"),
}
PROMPT = (
    "Pastel illustration, colored line art. An open book on a maple desk by a window. "
    "One pale gray rectangular paper bookmark with a single circular hole near its top, "
    "lying beside the book. Quiet afternoon. No text or people."
)
SEEDS = (1729, 2718, 3141)


def compile_profile(name, seed):
    template, clip_type, latent, steps, cfg, sampler, scheduler = PROFILES[name]
    file = TEMPLATES / (template + ".json")
    doc = read(file)
    nodes = doc["nodes"] + [
        n for group in doc.get("definitions", {}).get("subgraphs", []) for n in group["nodes"]
    ]
    loaders = {}
    weights = []
    for n in nodes:
        typ = n["type"]
        if typ not in LOADERS:
            continue
        directory, key = LOADERS[typ]
        value = n["widgets_values"][0]
        if Path(value).name != value or not value.endswith(".safetensors"):
            raise ValueError("Unexpected local model name")
        loaders[typ] = {key: value}
        path = MODELS / directory / value
        weights.append({"file": directory + "/" + value, "present": path.is_file()})
    graph = {}

    def node(i, typ, **inputs):
        graph[str(i)] = {"class_type": typ, "inputs": inputs}

    if name == "sdxl":
        node(1, "CheckpointLoaderSimple", **loaders["CheckpointLoaderSimple"])
        clip, vae = ["1", 1], ["1", 2]
    else:
        node(1, "UNETLoader", **loaders["UNETLoader"], weight_dtype="default")
        node(2, "CLIPLoader", **loaders["CLIPLoader"], type=clip_type, device="default")
        node(3, "VAELoader", **loaders["VAELoader"])
        clip, vae = ["2", 0], ["3", 0]
    node(4, latent, width=1024, height=1024, batch_size=1)
    node(6, "CLIPTextEncode", text=PROMPT, clip=clip)
    node(7, "CLIPTextEncode", text="text, watermark, people, extra bookmarks", clip=clip)
    node(
        8,
        "KSampler",
        model=["1", 0],
        seed=seed,
        steps=steps,
        cfg=cfg,
        sampler_name=sampler,
        scheduler=scheduler,
        positive=["6", 0],
        negative=["7", 0],
        latent_image=["4", 0],
        denoise=1.0,
    )
    node(9, "VAEDecode", samples=["8", 0], vae=vae)
    node(5, "SaveImage", images=["9", 0], filename_prefix="atelier_" + name + "_" + str(seed))
    return graph, dict(
        profile=name,
        seed=seed,
        template=template,
        template_sha=digest(file),
        weights=weights,
        status="prepared-only",
        executed=False,
    )


def prepare(args):
    folder = new_run("recipes")
    items = []
    for name in PROFILES:
        for seed in SEEDS:
            graph, info = compile_profile(name, seed)
            path = folder / f"{name}-{seed}.api.json"
            save(path, graph)
            info.update(workflow=path.name, sha256=digest(path))
            items.append(info)
    save(folder / "plan.json", items)
    seal(folder)
    print(folder, len(items), "compiled; no generation")
    return folder
