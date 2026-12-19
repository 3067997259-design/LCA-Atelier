"""Build clean, text-free, multi-slot semantic asset pack for Atelier Round 3 & dynamic wardrobe workflows.

Strictly read-only on `D:\\love, college&agent` and existing `D:\\LCA-Atelier\\runs\\*` folders.
Outputs sliced canonical RGB PNGs, an `import_pack`-ready `pack-manifest.json`, and an accessible
HTML contact sheet into `D:\\LCA-Atelier\\runs\\round3-dynamic-pack`.
"""
from __future__ import annotations

from hashlib import sha256
import html
import json
from pathlib import Path
import shutil

from PIL import Image, ImageDraw

ATELIER_ROOT = Path(__file__).resolve().parents[1]
LCA_RET_DIR = Path(r"D:\love, college&agent\art\retouch\2026-10-28-design-sheet-v2")
R2_REF_DIR = ATELIER_ROOT / "runs/library-round2-reference/Library-Round2/references"
OUT_DIR = ATELIER_ROOT / "runs/round3-dynamic-pack"
ASSETS_DIR = OUT_DIR / "assets"


def _flatten_rgb(im: Image.Image) -> Image.Image:
    if im.mode == "RGB":
        return im.copy()
    rgba = im.convert("RGBA")
    bg = Image.new("RGB", rgba.size, (255, 255, 255))
    bg.paste(rgba, mask=rgba.getchannel("A"))
    return bg


def _crop_padded(im: Image.Image, box: tuple[int, int, int, int], pad: int = 24) -> Image.Image:
    rgb = _flatten_rgb(im)
    x0, y0, x1, y1 = box
    cropped = rgb.crop((max(0, x0), max(0, y0), min(rgb.width, x1), min(rgb.height, y1)))
    if pad <= 0:
        return cropped
    canvas = Image.new("RGB", (cropped.width + pad * 2, cropped.height + pad * 2), (255, 255, 255))
    canvas.paste(cropped, (pad, pad))
    return canvas


def _save_png(im: Image.Image, dest: Path) -> dict:
    dest.parent.mkdir(parents=True, exist_ok=True)
    im.save(dest, format="PNG", compress_level=5)
    raw = dest.read_bytes()
    return {
        "file": dest.name,
        "width": im.width,
        "height": im.height,
        "bytes": len(raw),
        "sha256": sha256(raw).hexdigest(),
    }


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)

    block_a = Image.open(LCA_RET_DIR / "block-a-turnaround-facefix-x4.png")
    block_b = Image.open(LCA_RET_DIR / "block-b-details-x2.png")
    block_c = Image.open(LCA_RET_DIR / "block-c-expressions-x2.png")
    block_d = Image.open(LCA_RET_DIR / "block-d-side-face-study-x2.png")

    # 1. Taozi clean slices (zero text, separated outfits, universal head anchors cropped above cardigan)
    taozi_specs = [
        {
            "id": "mat_taozi_outing_front",
            "file": "taozi-outing-body-front.png",
            "label": "桃子 外出斗篷全身正面",
            "roleLabel": "外出深色斗篷裙装全身正面",
            "purpose": "body",
            "variant": "outing",
            "status": "default",
            "priority": 95,
            "tags": ["front", "standing", "outing"],
            "image": _crop_padded(block_a, (3200, 60, 4005, 2245), pad=28),
        },
        {
            "id": "mat_taozi_outing_face",
            "file": "taozi-outing-face-front.png",
            "label": "桃子 外出斗篷正面半身",
            "roleLabel": "外出斗篷领口与正面五官及左耳发夹",
            "purpose": "face",
            "variant": "outing",
            "status": "adopted",
            "priority": 92,
            "tags": ["front", "outing"],
            "image": _crop_padded(block_a, (3290, 70, 3910, 780), pad=24),
        },
        {
            "id": "mat_taozi_home_front",
            "file": "taozi-home-body-front.png",
            "label": "桃子 居家鹅黄开衫全身正面",
            "roleLabel": "居家鹅黄针织开衫长裙全身正面",
            "purpose": "body",
            "variant": "home",
            "status": "adopted",
            "priority": 90,
            "tags": ["front", "standing", "home"],
            "image": _crop_padded(block_a, (160, 60, 810, 2245), pad=28),
        },
        {
            "id": "mat_taozi_home_side",
            "file": "taozi-home-body-profile.png",
            "label": "桃子 居家开衫左侧全身",
            "roleLabel": "居家开衫左侧面全身与左耳发夹",
            "purpose": "body",
            "variant": "home",
            "status": "adopted",
            "priority": 82,
            "tags": ["profile", "side", "home"],
            "image": _crop_padded(block_a, (1230, 60, 1785, 2245), pad=28),
        },
        {
            "id": "mat_taozi_home_back",
            "file": "taozi-home-body-back.png",
            "label": "桃子 居家开衫背面全身",
            "roleLabel": "居家开衫背面全身与左侧脑后发夹",
            "purpose": "body",
            "variant": "home",
            "status": "adopted",
            "priority": 75,
            "tags": ["back", "home"],
            "image": _crop_padded(block_a, (2130, 60, 2805, 2245), pad=28),
        },
        # Universal head anchors (variant="" — cropped cleanly at neck/hairline ABOVE yellow cardigan!)
        {
            "id": "mat_taozi_face_3q",
            "file": "taozi-face-three-quarter.png",
            "label": "桃子 四分之三侧脸特写",
            "roleLabel": "四分之三侧脸五官与左耳蝴蝶结发夹",
            "purpose": "face",
            "variant": "",
            "status": "adopted",
            "priority": 94,
            "tags": ["three_quarter", "side"],
            "image": _crop_padded(block_d, (722, 55, 1348, 708), pad=24),
        },
        {
            "id": "mat_taozi_face_profile",
            "file": "taozi-face-profile-left.png",
            "label": "桃子 正侧面轮廓特写",
            "roleLabel": "正左侧面鼻梁下巴轮廓与左耳发夹",
            "purpose": "face",
            "variant": "",
            "status": "adopted",
            "priority": 88,
            "tags": ["profile", "side"],
            "image": _crop_padded(block_d, (82, 55, 700, 708), pad=24),
        },
        {
            "id": "mat_taozi_face_down",
            "file": "taozi-face-down-tilt.png",
            "label": "桃子 微低头阅读侧脸特写",
            "roleLabel": "微低头垂眸阅读角度与左耳发夹",
            "purpose": "face",
            "variant": "",
            "status": "adopted",
            "priority": 89,
            "tags": ["down", "focus", "three_quarter"],
            "image": _crop_padded(block_d, (1362, 55, 1995, 712), pad=24),
        },
        {
            "id": "mat_taozi_expr_gentle",
            "file": "taozi-expr-gentle-front.png",
            "label": "桃子 温和浅笑表情特写",
            "roleLabel": "温和睁眼浅笑面部特写",
            "purpose": "expression",
            "variant": "",
            "status": "adopted",
            "priority": 86,
            "tags": ["front", "smile", "gentle"],
            "image": _crop_padded(block_c, (552, 20, 965, 424), pad=20),
        },
        {
            "id": "mat_taozi_expr_happy",
            "file": "taozi-expr-happy-smile.png",
            "label": "桃子 弯眼开心笑容特写",
            "roleLabel": "弯眼开心微笑面部特写",
            "purpose": "expression",
            "variant": "",
            "status": "adopted",
            "priority": 85,
            "tags": ["smile", "happy"],
            "image": _crop_padded(block_c, (2502, 20, 2934, 424), pad=20),
        },
        {
            "id": "mat_taozi_expr_focus",
            "file": "taozi-expr-calm-focus.png",
            "label": "桃子 专注平静神态特写",
            "roleLabel": "安静专注凝视神态特写",
            "purpose": "expression",
            "variant": "",
            "status": "adopted",
            "priority": 84,
            "tags": ["focus", "calm", "front"],
            "image": _crop_padded(block_c, (2026, 20, 2432, 424), pad=20),
        },
        {
            "id": "mat_taozi_expr_concern",
            "file": "taozi-expr-concern.png",
            "label": "桃子 关切微怔神态特写",
            "roleLabel": "微怔关切眼神特写",
            "purpose": "expression",
            "variant": "",
            "status": "adopted",
            "priority": 80,
            "tags": ["concern", "shy"],
            "image": _crop_padded(block_c, (3442, 20, 3876, 420), pad=20),
        },
        {
            "id": "mat_taozi_detail_clip",
            "file": "taozi-detail-hairclip.png",
            "label": "桃子 左耳黑色蝴蝶结发夹细节",
            "roleLabel": "左耳侧黑色双垂带蝴蝶结发夹结构特写",
            "purpose": "detail",
            "variant": "",
            "status": "adopted",
            "priority": 78,
            "tags": ["detail", "hairclip"],
            "image": _crop_padded(block_b, (68, 50, 586, 422), pad=16),
        },
    ]

    # 2. Qingxi clean multi-angle & expression assets
    qingxi_sources = [
        {
            "id": "mat_qingxi_summer_body",
            "src": R2_REF_DIR / "qingxi-summer.png",
            "file": "qingxi-summer-body.png",
            "label": "晴汐 夏装全身主参考",
            "roleLabel": "夏装米白短款泡泡袖水手服（灰蓝白边领）与灰蓝百褶短裙全身参考",
            "purpose": "body",
            "variant": "summer",
            "status": "default",
            "priority": 95,
            "tags": ["front", "standing", "summer"],
        },
        {
            "id": "mat_qingxi_face_front",
            "src": ATELIER_ROOT / "runs/qingxi-front-review-06/Qingxi-Front-v06.png",
            "file": "qingxi-face-front.png",
            "label": "晴汐 正面五官与发夹特写",
            "roleLabel": "正面五官、浅绿瞳色、浅奶茶金长发与左前额浅金发夹特写",
            "purpose": "face",
            "variant": "summer",
            "status": "adopted",
            "priority": 92,
            "tags": ["front"],
        },
        {
            "id": "mat_qingxi_face_up",
            "src": ATELIER_ROOT / "runs/qingxi-up-review-01/Qingxi-Up-v01.png",
            "file": "qingxi-face-up.png",
            "label": "晴汐 仰头望高处面部特写",
            "roleLabel": "仰头向上看高处书架的侧仰脸特写",
            "purpose": "face",
            "variant": "summer",
            "status": "adopted",
            "priority": 94,
            "tags": ["up", "three_quarter"],
        },
        {
            "id": "mat_qingxi_face_profile",
            "src": ATELIER_ROOT / "runs/qingxi-profile-review-01/Qingxi-Profile-v01.png",
            "file": "qingxi-face-profile.png",
            "label": "晴汐 侧面轮廓特写",
            "roleLabel": "侧面五官轮廓与长发层次特写",
            "purpose": "face",
            "variant": "summer",
            "status": "adopted",
            "priority": 88,
            "tags": ["profile", "side"],
        },
        {
            "id": "mat_qingxi_expr_smile",
            "src": ATELIER_ROOT / "runs/qingxi-smile-review-01/Qingxi-Smile-v01.png",
            "file": "qingxi-expr-smile.png",
            "label": "晴汐 清浅微笑特写",
            "roleLabel": "温和递书清浅微笑神态特写",
            "purpose": "expression",
            "variant": "summer",
            "status": "adopted",
            "priority": 87,
            "tags": ["smile", "happy", "gentle"],
        },
        {
            "id": "mat_qingxi_expr_notice",
            "src": ATELIER_ROOT / "runs/qingxi-expression-review-03/Qingxi-Expressions-v03/Qingxi-Notice-v02.png",
            "file": "qingxi-expr-notice.png",
            "label": "晴汐 察觉回望神态特写",
            "roleLabel": "微侧脸察觉回望专注神态特写",
            "purpose": "expression",
            "variant": "summer",
            "status": "adopted",
            "priority": 85,
            "tags": ["focus", "three_quarter"],
        },
        {
            "id": "mat_qingxi_expr_concern",
            "src": ATELIER_ROOT / "runs/qingxi-expression-review-03/Qingxi-Expressions-v03/Qingxi-Concern-v01.png",
            "file": "qingxi-expr-concern.png",
            "label": "晴汐 关切神态特写",
            "roleLabel": "轻蹙眉关切神态特写",
            "purpose": "expression",
            "variant": "summer",
            "status": "adopted",
            "priority": 80,
            "tags": ["concern"],
        },
    ]

    # 3. Library place assets (wide & close)
    library_sources = [
        {
            "id": "mat_library_wide",
            "src": R2_REF_DIR / "library-wide.png",
            "file": "library-wide.png",
            "label": "图书馆 阅览室全景",
            "roleLabel": "大学图书馆木质书架与高窗全景环境",
            "purpose": "wide",
            "variant": "",
            "status": "default",
            "priority": 90,
            "tags": ["wide"],
        },
        {
            "id": "mat_library_close",
            "src": R2_REF_DIR / "library-close.png",
            "file": "library-close.png",
            "label": "图书馆 两排书架间近景",
            "roleLabel": "两排高大木质书架走廊与午后侧光近景",
            "purpose": "close",
            "variant": "",
            "status": "adopted",
            "priority": 95,
            "tags": ["close", "aisle"],
        },
    ]

    manifest_entities = [
        {
            "id": "ent_taozi",
            "kind": "character",
            "world_id": "demo",
            "name": "桃子",
            "aliases": ["Taozi", "桃子学妹"],
            "externalMappings": [{"externalId": "taozi", "branchId": "main"}],
            "defaultVariant": "home",
            "defaultOutingVariant": "outing",
            "publicDesc": "浅蜜桃粉短鲍伯发、暖琥珀棕瞳，角色自身左耳侧佩戴一枚黑色双垂带蝴蝶结发夹。",
            "allowPublicDesc": True,
            "bindings": [],
        },
        {
            "id": "ent_qingxi",
            "kind": "character",
            "world_id": "demo",
            "name": "晴汐",
            "aliases": ["Qingxi"],
            "externalMappings": [{"externalId": "qingxi", "branchId": "main"}],
            "defaultVariant": "summer",
            "defaultOutingVariant": "summer",
            "publicDesc": "浅奶茶金长发、脑后系雾紫大蝴蝶结、角色自身左前额佩戴一枚浅金发夹、浅绿瞳色。",
            "allowPublicDesc": True,
            "bindings": [],
        },
        {
            "id": "ent_library",
            "kind": "place",
            "world_id": "demo",
            "name": "图书馆",
            "aliases": ["Library", "大学图书馆"],
            "externalMappings": [{"externalId": "library", "branchId": "main"}],
            "publicDesc": "安静通透的大学木质书架图书馆，午后暖阳从高窗斜射入书架过道。",
            "allowPublicDesc": True,
            "bindings": [],
        },
    ]
    ent_by_id = {e["id"]: e for e in manifest_entities}

    gallery_rows = []

    for item in taozi_specs:
        meta = _save_png(item["image"], ASSETS_DIR / item["file"])
        bind_entry = {
            "id": "bind_" + item["id"].removeprefix("mat_"),
            "materialId": item["id"],
            "file": f"assets/{item['file']}",
            "label": item["label"],
            "roleLabel": item["roleLabel"],
            "purpose": item["purpose"],
            "variant": item["variant"],
            "status": item["status"],
            "priority": item["priority"],
            "conditions": {"tags": item["tags"]},
            **{k: meta[k] for k in ("width", "height", "bytes", "sha256")},
        }
        ent_by_id["ent_taozi"]["bindings"].append(bind_entry)
        gallery_rows.append(("桃子 (ent_taozi)", bind_entry))

    for item in qingxi_sources:
        im = _flatten_rgb(Image.open(item["src"]))
        meta = _save_png(im, ASSETS_DIR / item["file"])
        bind_entry = {
            "id": "bind_" + item["id"].removeprefix("mat_"),
            "materialId": item["id"],
            "file": f"assets/{item['file']}",
            "label": item["label"],
            "roleLabel": item["roleLabel"],
            "purpose": item["purpose"],
            "variant": item["variant"],
            "status": item["status"],
            "priority": item["priority"],
            "conditions": {"tags": item["tags"]},
            **{k: meta[k] for k in ("width", "height", "bytes", "sha256")},
        }
        ent_by_id["ent_qingxi"]["bindings"].append(bind_entry)
        gallery_rows.append(("晴汐 (ent_qingxi)", bind_entry))

    for item in library_sources:
        im = _flatten_rgb(Image.open(item["src"]))
        meta = _save_png(im, ASSETS_DIR / item["file"])
        bind_entry = {
            "id": "bind_" + item["id"].removeprefix("mat_"),
            "materialId": item["id"],
            "file": f"assets/{item['file']}",
            "label": item["label"],
            "roleLabel": item["roleLabel"],
            "purpose": item["purpose"],
            "variant": item["variant"],
            "status": item["status"],
            "priority": item["priority"],
            "conditions": {"tags": item["tags"]},
            **{k: meta[k] for k in ("width", "height", "bytes", "sha256")},
        }
        ent_by_id["ent_library"]["bindings"].append(bind_entry)
        gallery_rows.append(("图书馆 (ent_library)", bind_entry))

    manifest = {
        "packVersion": "atelier.pack/1",
        "worldId": "demo",
        "title": "Round 3 无字多角度与动态换装基础素材包",
        "totalAssets": len(gallery_rows),
        "entities": manifest_entities,
    }
    (OUT_DIR / "pack-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # Accessible HTML contact sheet (high value contrast, shape/border badges + explicit text, zero red-green reliance)
    cards_html = []
    for owner, b in gallery_rows:
        var_badge = (
            f'<span class="badge var">造型: {html.escape(b["variant"])}</span>'
            if b["variant"]
            else '<span class="badge univ">通用头部锚点 (跨服装复用)</span>'
        )
        tags_txt = ", ".join(b["conditions"]["tags"]) or "—"
        kb = round(b["bytes"] / 1024, 1)
        cards_html.append(f"""
        <article class="card">
          <div class="thumb-wrap"><img src="assets/{html.escape(Path(b['file']).name)}" alt="{html.escape(b['label'])}"></div>
          <div class="meta">
            <div class="top-line"><strong>{html.escape(b['label'])}</strong></div>
            <div class="badges">
              <span class="badge owner">{html.escape(owner)}</span>
              <span class="badge purpose">用途: {html.escape(b['purpose'])}</span>
              {var_badge}
            </div>
            <p class="role">{html.escape(b['roleLabel'])}</p>
            <p class="sub">标签: <code>{html.escape(tags_txt)}</code> · {b['width']}×{b['height']} · {kb} KiB · SHA <code>{b['sha256'][:10]}</code></p>
          </div>
        </article>""")

    index_html = f"""<!doctype html>
<html lang="zh-Hans">
<head>
  <meta charset="utf-8">
  <title>Round 3 无字多角度角色与场景素材审阅表</title>
  <style>
    body {{ margin: 0; padding: 28px; background: #11161d; color: #eef2f7; font: 14px/1.55 "Segoe UI", "Microsoft YaHei", sans-serif; }}
    h1 {{ margin: 0 0 6px; font-size: 22px; }}
    .lead {{ color: #b5c0ce; margin: 0 0 22px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(270px, 1fr)); gap: 16px; }}
    .card {{ background: #1a222d; border: 1.5px solid #2e3b4e; border-radius: 10px; overflow: hidden; display: flex; flex-direction: column; }}
    .thumb-wrap {{ background: #ffffff; height: 240px; display: flex; align-items: center; justify-content: center; padding: 8px; border-bottom: 1.5px solid #2e3b4e; }}
    .thumb-wrap img {{ max-width: 100%; max-height: 100%; object-fit: contain; }}
    .meta {{ padding: 12px 14px; }}
    .badges {{ display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0; }}
    .badge {{ font-size: 12px; padding: 2px 8px; border-radius: 4px; font-weight: 600; }}
    .badge.owner {{ background: #243447; color: #d8e8ff; border: 1px solid #4a6a8f; }}
    .badge.purpose {{ background: #2b2640; color: #e7ddff; border: 1px dashed #7b68b8; }}
    .badge.var {{ background: #3b2e14; color: #ffe099; border: 1.5px solid #d49b27; }}
    .badge.univ {{ background: #13333d; color: #9cebff; border: 1.5px double #2ea8c9; }}
    .role {{ margin: 6px 0; color: #dbe4f0; font-size: 13px; }}
    .sub {{ margin: 4px 0 0; color: #95a3b5; font-size: 12px; }}
    code {{ background: #0d1117; padding: 1px 5px; border-radius: 3px; color: #c9d6e5; }}
  </style>
</head>
<body>
  <h1>Round 3 无字多角度与动态换装基础素材包（共 {len(gallery_rows)} 张）</h1>
  <p class="lead">全部裁片均源自无字精修底板：桃子外出服 (outing) 与居家服 (home) 物理拆分，通用侧脸与表情特写均在衣领上方净切（零黄开衫串色），晴汐含正面 / 仰视 / 侧面 / 微笑 / 察觉 / 关切多角度锚点。</p>
  <div class="grid">{''.join(cards_html)}</div>
</body>
</html>
"""
    (OUT_DIR / "index.html").write_text(index_html, encoding="utf-8")

    # Also render a quick visual audit sheet of all 13 Taozi slices so we verify zero clipping/bleed
    cols = 5
    rows_n = (len(taozi_specs) + cols - 1) // cols
    cell = 260
    sheet = Image.new("RGB", (cols * cell, rows_n * cell), (28, 34, 44))
    for i, item in enumerate(taozi_specs):
        r, c = divmod(i, cols)
        im = item["image"].copy()
        im.thumbnail((cell - 20, cell - 20), Image.Resampling.LANCZOS)
        ox = c * cell + (cell - im.width) // 2
        oy = r * cell + (cell - im.height) // 2
        sheet.paste(im, (ox, oy))
        d = ImageDraw.Draw(sheet)
        d.rectangle((c * cell + 4, r * cell + 4, (c + 1) * cell - 5, (r + 1) * cell - 5), outline=(90, 160, 220), width=2)
    sheet.save(OUT_DIR / "taozi-slices-audit.png")
    print(f"Built {len(gallery_rows)} clean assets into {OUT_DIR}")


if __name__ == "__main__":
    main()
