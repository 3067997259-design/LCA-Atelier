"""Offline postcard drawing node. No user-provided paths, network or model calls."""

from functools import lru_cache
import random
import re

from PIL import Image, ImageOps

from .common import MAX_BRIEF
from .illustrations import horizons, library
from .illustrations.caption import MARGIN, caption, font_paths
from .illustrations.colors import PALETTES
from .illustrations.ink import HEIGHT, WIDTH


__all__ = ("font_paths", "render_card", "render_scene_preview")
_SCENES = {"library": library.draw, "coast": horizons.coast, "sky": horizons.sky}
_TERMS = {
    "library": ("图书馆", "书架", "借书", "阅览室", "library", "bookshelf"),
    "coast": ("海边", "海面", "海风", "海岸", "海鸥", "海滩", "海洋", "海岛", "大海", "出海",
              "海上", "海浪", "灯塔", "航行", "港口", "渔船", "沙滩", "浪花", "帆船", "小岛", "码头",
              "coast", "shore", "beach", "lighthouse", "ocean", "sea"),
    "sky": ("星空", "星星", "流星", "星河", "星光", "星辰", "繁星", "星座", "星夜", "北极星",
            "天文", "山", "雪", "望远镜", "银河", "月夜", "月亮", "夜空", "森林", "彗星",
            "sky", "star", "observatory", "mountain", "moon", "comet"),
}


def _scene(text):
    lower = text.strip().lower()
    if lower in ("海", "星"):
        return "coast" if lower == "海" else "sky"
    english = set(re.findall("[a-z]+", lower))
    for scene, terms in _TERMS.items():
        if any(word in (english if word.isascii() else lower) for word in terms):
            return scene
    return "library"


@lru_cache(maxsize=1)
def _paper_grain():
    # Pillow's effect_noise uses a process-global PRNG. Keep film grain repeatable.
    pixels = random.Random(1904).randbytes(WIDTH * (HEIGHT + MARGIN))
    return Image.frombytes("L", (WIDTH, HEIGHT + MARGIN), pixels).convert("RGB")


def render_card(text: str, *, scene="auto", palette="auto", variant=0,
                references=(), swatches=()) -> Image.Image:
    """Return a 1200 × 768 RGB postcard. Three fixed motifs, no semantic model.

    The optional ordered swatches are #RRGGBB colours sampled by the caller from
    approved synthetic references. With no swatches use the illustration's inks.
    """
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_BRIEF:
        raise ValueError("请使用 1 至 120 个字符的非空文字绘制场景卡。")
    if re.search(r"[\ud800-\udfff]", text):
        raise ValueError("请求含有不完整的字符。")
    if type(variant) is not int or variant not in (0, 1, 2):
        raise ValueError("候选序号应为 0、1 或 2。")
    if scene == "auto":
        scene = _scene(text)
    if not isinstance(scene, str) or scene not in _SCENES:
        raise ValueError("未识别的本机场景。")
    if palette == "auto":
        palette = {
            "library": ("dawn", "twilight", "mint"),
            "coast": ("mint", "dawn", "twilight"),
            "sky": ("twilight", "mint", "dawn"),
        }[scene][variant]
    if not isinstance(palette, str) or palette not in PALETTES:
        raise ValueError("未识别的本地色板。")
    if (not isinstance(references, (tuple, list))
            or any(r not in ("qingxi-q2", "library-wide") for r in references)
            or len(references) != len(set(references))):
        raise ValueError("场景卡仅接受晴汐 q2 和图书馆全景两种合成参考。")
    if (not isinstance(swatches, (tuple, list))
            or (swatches and len(swatches) != len(references))
            or any(not isinstance(s, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", s)
                   for s in swatches)):
        raise ValueError("参考色应与合成参考逐项对应，格式为 #RRGGBB。")
    colors = PALETTES[palette]
    rng = random.Random(102 + variant)
    image = _SCENES[scene](colors, rng, variant, dict(zip(references, swatches)),
                           palette == "twilight")
    if variant == 1:
        image = ImageOps.mirror(image)
    elif variant == 2:
        image = image.crop((58, 5, 1183, 575)).resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
    result = Image.new("RGB", (WIDTH, HEIGHT + MARGIN))
    result.paste(image)
    result.paste(caption(text, scene, colors), (0, HEIGHT))
    return Image.blend(result, _paper_grain(), .026)


def _sample_swatch(image: Image.Image) -> tuple[int, int, int]:
    """Sample dominant center color from an approved reference image."""
    w, h = image.size
    px = image.getpixel((w // 2, h // 2))
    return (int(px[0]), int(px[1]), int(px[2]))


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#%02X%02X%02X" % rgb


def render_scene_preview(
    shot_text: str,
    scene_meta: dict,
    selected_refs: list[dict],
    ref_images: dict[str, Image.Image],
    missing: list[dict],
    *,
    palette: str = "auto",
    variant: int = 0,
) -> Image.Image:
    """Render a deterministic 1200x768 offline synthetic scene card.

    Visibly reflects perspective, observer, visible characters, outfits, exact
    material swatches/thumbnails, place backdrop, objects, style, and honest
    missing-closeup notices. Zero external calls.
    """
    from PIL import ImageDraw, ImageFont

    pal = palette if palette in PALETTES else ("dawn", "twilight", "mint")[variant % 3]
    colors = PALETTES[pal]
    bg_hex = colors.get("sky", "#1B2336") if isinstance(colors, dict) else "#1B2336"

    # Base stage tinted by place reference swatch if available
    place_ref = next((r for r in selected_refs if r.get("roleGroup") == "place"), None)
    style_ref = next((r for r in selected_refs if r.get("roleGroup") == "style"), None)
    if place_ref and place_ref["sha256"] in ref_images:
        pr, pg, pb = _sample_swatch(ref_images[place_ref["sha256"]])
        stage_bg = (max(18, pr // 2 + 24), max(20, pg // 2 + 26), max(26, pb // 2 + 34))
    else:
        stage_bg = (28, 33, 44) if pal != "dawn" else (44, 38, 48)

    canvas = Image.new("RGB", (WIDTH, HEIGHT + MARGIN), stage_bg)
    draw = ImageDraw.Draw(canvas)
    font_path = str(font_paths()[0])
    f_title = ImageFont.truetype(font_path, 24)
    f_sub = ImageFont.truetype(font_path, 17)
    f_small = ImageFont.truetype(font_path, 15)

    # Style accent band
    accent_rgb = (232, 166, 75)
    if style_ref and style_ref["sha256"] in ref_images:
        accent_rgb = _sample_swatch(ref_images[style_ref["sha256"]])
    draw.rectangle((0, 0, WIDTH, 62), fill=(15, 17, 23))
    draw.rectangle((0, 62, WIDTH, 68), fill=accent_rgb)

    persp = scene_meta.get("perspective", "third_person")
    obs = scene_meta.get("observer", "")
    persp_label = f"第一人称 · 观察者：{obs}（不入镜）" if persp == "first_person" else "第三人称视角"
    place_label = scene_meta.get("place") or "未指定场所"
    world_label = f"{scene_meta.get('world_id', 'demo')}/{scene_meta.get('branch_id', 'main')}"
    draw.text((24, 18), f"{persp_label}   |   {place_label}   |   {world_label}", font=f_title, fill=(240, 243, 248))
    draw.rounded_rectangle((WIDTH - 246, 14, WIDTH - 20, 48), 6, fill=(38, 44, 58), outline=accent_rgb, width=2)
    draw.text((WIDTH - 133, 31), "本机合成图 · 零外发", font=f_sub, anchor="mm", fill=(250, 224, 170))

    # Place backdrop frame + thumbnail if present
    draw.rounded_rectangle((28, 88, WIDTH - 28, HEIGHT - 22), 12, fill=(22, 26, 35), outline=(72, 82, 102), width=2)
    if place_ref and place_ref["sha256"] in ref_images:
        thumb = ref_images[place_ref["sha256"]].resize((240, 140), Image.Resampling.LANCZOS)
        canvas.paste(thumb, (WIDTH - 288, 106))
        draw.rectangle((WIDTH - 288, 106, WIDTH - 48, 246), outline=accent_rgb, width=2)
        draw.text(
            (WIDTH - 288, 254),
            f"场所：{place_ref['entity_name']} ({place_ref['purpose']}) {place_ref['material_id']}@v{place_ref['material_version']}",
            font=f_small,
            fill=(210, 220, 234),
        )

    # Perspective framing indicator (left column)
    if persp == "first_person":
        draw.rounded_rectangle((48, 108, 268, 168), 8, fill=(34, 48, 66), outline=(110, 190, 224), width=2)
        draw.text((62, 120), "POV 镜头框", font=f_sub, fill=(176, 226, 248))
        draw.text((62, 144), f"视角：{obs or '观察者'}", font=f_small, fill=(215, 228, 242))
    else:
        draw.rounded_rectangle((48, 108, 268, 168), 8, fill=(44, 38, 56), outline=(196, 168, 232), width=2)
        draw.text((62, 120), "第三人称全景", font=f_sub, fill=(226, 208, 250))
        draw.text((62, 144), f"构图变体 #{variant + 1}", font=f_small, fill=(215, 220, 235))

    # Visible actor cards with actual reference thumbnails & color-distinct badges
    actors = [r for r in selected_refs if r.get("roleGroup") == "actor"]
    if actors:
        card_w = min(280, (WIDTH - 360) // max(len(actors), 1) - 18)
        for idx, ref in enumerate(actors):
            x0 = 56 + idx * (card_w + 22)
            y0 = 194
            im = ref_images.get(ref["sha256"])
            swatch = _sample_swatch(im) if im else (160, 170, 190)
            draw.rounded_rectangle((x0, y0, x0 + card_w, y0 + 290), 10, fill=(30, 35, 46), outline=swatch, width=3)
            if im:
                fit = im.resize((card_w - 24, 150), Image.Resampling.LANCZOS)
                canvas.paste(fit, (x0 + 12, y0 + 12))
            else:
                draw.rectangle((x0 + 12, y0 + 12, x0 + card_w - 12, y0 + 162), fill=swatch)
            draw.rectangle((x0 + 12, y0 + 172, x0 + 36, y0 + 196), fill=swatch, outline=(240, 240, 240), width=1)
            draw.text((x0 + 46, y0 + 174), f"{ref['entity_name']}", font=f_sub, fill=(244, 246, 250))
            outfit_txt = f"服装：{ref['variant'] or '默认'}"
            draw.text((x0 + 14, y0 + 206), outfit_txt, font=f_small, fill=(208, 218, 232))
            draw.text((x0 + 14, y0 + 230), f"{ref['material_id']}@v{ref['material_version']}", font=f_small, fill=(166, 178, 196))
            draw.text((x0 + 14, y0 + 254), f"SHA {ref['sha256'][:10]} · {_hex(swatch)}", font=f_small, fill=(140, 154, 174))
    else:
        draw.rounded_rectangle((56, 210, 520, 340), 10, fill=(28, 33, 42), outline=(105, 118, 138), width=2)
        draw.text((80, 256), "空镜 / 无可见人物参考", font=f_title, fill=(195, 206, 222))

    # Fixed object / style chips on right side
    extras = [r for r in selected_refs if r.get("roleGroup") in ("object", "style")]
    for idx, ref in enumerate(extras[:3]):
        y0 = 290 + idx * 72
        im = ref_images.get(ref["sha256"])
        sw = _sample_swatch(im) if im else accent_rgb
        draw.rounded_rectangle((WIDTH - 288, y0, WIDTH - 48, y0 + 60), 8, fill=(28, 34, 44), outline=sw, width=2)
        draw.rectangle((WIDTH - 276, y0 + 12, WIDTH - 244, y0 + 48), fill=sw)
        draw.text((WIDTH - 234, y0 + 10), f"{ref['purpose']}: {ref['entity_name']}", font=f_small, fill=(232, 238, 246))
        draw.text((WIDTH - 234, y0 + 32), f"{ref['material_id']}@v{ref['material_version']}", font=f_small, fill=(160, 172, 190))

    # Honest missing-closeup banner if triggered
    if missing:
        msg = " · ".join(m.get("detail", m.get("reason", "")) for m in missing[:2])[:72]
        draw.rounded_rectangle((48, HEIGHT - 82, WIDTH - 48, HEIGHT - 36), 6, fill=(58, 42, 22), outline=(235, 175, 72), width=2)
        draw.text((64, HEIGHT - 68), f"缺失说明：{msg}", font=f_sub, fill=(252, 224, 168))

    # Footer caption
    draw.rectangle((0, HEIGHT, WIDTH, HEIGHT + MARGIN), fill=(13, 15, 20))
    first_line = (shot_text.splitlines()[0] if shot_text else "")[:64]
    draw.text((28, HEIGHT + 24), first_line, font=f_title, fill=(236, 240, 246))
    summary = f"已选参考 {len(selected_refs)} 张：" + ("、".join(f"{r['entity_name']}({r['purpose']}@{r['material_version']})" for r in selected_refs) or "无")
    draw.text((28, HEIGHT + 64), summary[:96], font=f_sub, fill=(158, 172, 194))
    return canvas

