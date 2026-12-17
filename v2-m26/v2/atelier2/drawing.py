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


__all__ = ("font_paths", "render_card")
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
