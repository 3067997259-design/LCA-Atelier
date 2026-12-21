"""Small, synthetic storyboards. Each call returns an independent editable document."""
from copy import deepcopy

from .common import check

FORMAT = "atelier.scene/1"
SAMPLES = {
    "roof": "天台 · 护栏与身高",
    "library": "图书馆 · 够书到接住",
    "other": "图书馆 · 同款不同册",
    "reverse": "图书馆 · 过道反打",
    "bookmark": "书签 · 第 100 天回看",
    "blank": "新场景",
}


def _camera(mode="ortho", *, reverse=False):
    return dict(mode=mode, reverse=reverse, distance=460, height=98, fov=32)


def _shot(key, title, step, request, *, day=13, previous=None, observer=None):
    return dict(id=key, title=title, step=step, day=day, time=f"16:{step+1:02d}", request=request,
                view="first_person" if observer else "third_person", observer=observer,
                cast=[], props=[], facts=[], must=[], forbid=[], occlude=[], suggestions=[],
                camera=_camera(), previous=previous, locked=False, overrides={})


def _person(key, name, height, appearance, reach):
    return dict(id=key, name=name, height=height, measurement="自然直立，不含鞋底", reach=reach,
                appearance=appearance, source="合成档案", status="confirmed", revision=1)


def _cast(key, x, *, pose="stand", action="", depth=0, lean=0, visible=True, emotion=""):
    if not visible:
        return dict(id=key, visible=False)
    outfit = "蜂蜜黄开衫" if key == "taozi" else "湖蓝色外套"
    return dict(id=key, visible=visible, x=x, depth=depth, support=0, shoe=0,
                pose=pose, lean=lean, action=action, emotion=emotion, outfit=outfit)


def _base(name, *, kind="library"):
    people = [_person("taozi", "桃子", 161, "栗棕色长发，左侧别一枚发夹", 200),
              _person("qingxi", "晴汐", 155, "墨蓝色短发，圆领衬衫", 191)]
    if kind == "roof":
        place = dict(id="roof-a", kind=kind, name="校园天台", floor=0,
                     curb=20, rail=110, railBase="floor", railDepth=24)
    elif kind == "library":
        place = dict(id="library-a", kind=kind, name="图书馆西侧过道", floor=0,
                     shelf=200, windowWall="west")
    else:
        place = dict(id="place-1", kind=kind, name="", floor=0)
    place.update(source="合成场地测绘", status="confirmed", revision=1)
    return dict(format=FORMAT, title=SAMPLES[name], world="atelier-example", branch="main",
                event="visit-02", unit="cm", distribution="local_only", people=people,
                place=place, objects=[], shots=[], art=dict(style="淡彩线稿", palette="海蓝与蜂蜜黄", heads=6.5))


def _roof():
    doc = _base("roof", kind="roof")
    doc["event"] = "roof-study"
    frames = [
        ("stand", "同深度直立", "两人在天台护栏内侧并肩直立，望向远处。", "stand", 0, 0),
        ("lean", "晴汐前倾", "桃子直立，晴汐前倾看向两人之间的书页。", "lean", 32, 0),
        ("depth", "前后错位", "晴汐往镜头方向走近，桃子仍在原地。", "stand", 0, -58),
    ]
    for step, (key, title, request, pose, lean, depth) in enumerate(frames, 1):
        shot = _shot(key, title, step, request, previous=frames[step-2][0] if step > 1 else None)
        shot["cast"] = [_cast("taozi", -46), _cast("qingxi", 46, pose=pose, depth=depth, lean=lean)]
        shot["must"] = ["两人的头顶和脚底能看清", "护栏顶边入镜"]
        shot["forbid"] = ["人物悬空"]
        if key == "lean":
            doc["objects"] = [_book("study-book", "随身书", "taozi")]
            shot["cast"][0].update(pose="offer", action="单手托住摊开的书")
            shot["props"] = [_prop("study-book", "taozi", 1)]
        if key == "depth":
            shot["camera"] = _camera("perspective")
        doc["shots"].append(shot)
    return doc


def _book(key, name, owner="library-a"):
    return dict(id=key, name=name, kind="book", model="海风诗集", appearance="浅色布脊，封面压印海鸟",
                version=1, owner=owner, source="合成馆藏目录", status="confirmed")


def _prop(key, holder, version, *, identity="same", visible=True):
    return dict(id=key, visible=visible, holder=holder, location="hand" if holder else "shelf",
                version=version, cover="#3F8382", identity=identity)


def _library():
    doc = _base("library")
    doc["objects"] = [_book("copy-a", "甲册")]
    data = [
        ("reach", "够书", "从书架间看向晴汐。她踮脚伸手去够高处的一本书。", "reach",
         "踮脚伸手", "仰起头，指尖靠近书脊", None, 1, "晴汐已把书捧在怀里"),
        ("take", "取下", "晴汐把刚才那本书取下，低头看了一眼封面。", "hold",
         "从高处取下书", "轻轻落回脚跟", "qingxi", 2, "书架上仍有同一册"),
        ("offer", "递出", "晴汐把书递向桃子。桃子伸手，还没有接住。", "offer",
         "单手托书递出", "稍作停顿，另一只手扶着书角", "qingxi", 2, "桃子已独自拿稳书"),
        ("catch", "接住", "桃子接稳这本书，晴汐把手收回。", "stand",
         "手指放松，收回手", "轻轻点头", "taozi", 3, "晴汐仍在托书"),
    ]
    for step, (key, title, request, pose, action, emotion, holder, version, forbid) in enumerate(data, 1):
        pov = step <= 2
        shot = _shot(key, title, step, request, observer="taozi" if pov else None,
                     previous=data[step-2][0] if step > 1 else None)
        shot["cast"] = [_cast("taozi", -44, visible=not pov,
                              pose="receive" if key == "offer" else "hold" if key == "catch" else "stand",
                              action="伸手" if key == "offer" else "接稳书" if key == "catch" else ""),
                        _cast("qingxi", 18 if pov else 44, pose=pose, action=action, emotion=emotion)]
        shot["props"] = [_prop("copy-a", holder, version)]
        shot["must"] = ["伸手尝试，书仍在高处"] if key == "reach" else ["看清这本书由谁支撑"]
        shot["forbid"] = [forbid, "同一册同时出现在两处"]
        shot["occlude"] = ["书名可以被手指挡住"]
        shot["suggestions"] = ["采用侧面机位"] if pov else ["画面保留过道纵深"]
        shot["camera"] = _camera("perspective")
        shot["camera"].update(height=112)
        doc["shots"].append(shot)
    return doc


def _other():
    doc = _library()
    doc["title"] = SAMPLES["other"]
    doc["branch"] = "different-copy"
    doc["objects"].append(_book("copy-b", "乙册"))
    for i, shot in enumerate(doc["shots"]):
        if i == 0:
            shot["props"].append(_prop("copy-b", None, 1, identity="different"))
        else:
            shot["props"][0].update(id="copy-b", identity="different" if i == 1 else "same")
            shot["props"].append(_prop("copy-a", None, 1))
    doc["shots"][1]["request"] = "晴汐改变主意，取下旁边同款的乙册。甲册仍在书架上。"
    doc["shots"][1]["forbid"] = ["甲册已离开原位", "乙册同时出现在两处"]
    return doc


def _reverse():
    doc = _library()
    doc.update(title=SAMPLES["reverse"], event="aisle-cameras")
    shot = doc["shots"][2]
    shot.update(id="front", title="正打", previous=None, step=1)
    other = deepcopy(shot)
    other.update(id="back", title="反打", previous="front", step=2)
    other["camera"]["reverse"] = True
    for s in (shot, other):
        s["must"].append("窗仍在西墙，书架与窗垂直")
    doc["shots"] = [shot, other]
    return doc


def _bookmark():
    doc = _base("bookmark")
    doc.update(event="bookmark-history", people=[])
    doc["objects"] = [dict(id="bookmark-a", name="海鸟书签", kind="bookmark", model="纸质书签",
                           appearance="圆孔系绳，浅金海鸟纹样", owner="library-a", version=1,
                           source="合成制作记录", status="confirmed")]
    for step, (key, title, day, as_of, folded) in enumerate([
        ("day13", "第 13 天", 13, 13, False),
        ("day64", "第 64 天 · 新折痕", 64, 64, True),
        ("lookback", "第 100 天 · 回看第 13 天", 100, 13, False),
        ("today", "第 100 天 · 当天", 100, 100, True),
    ], 1):
        shot = _shot(key, title, step, "摊开的书页上，海鸟书签露出一角。", day=day,
                     previous={2: "day13", 3: "day13", 4: "day64"}.get(step))
        shot.update(asOfDay=as_of)
        shot["props"] = [dict(id="bookmark-a", visible=True, holder=None, location="page",
                              version=2 if folded else 1, cover="#34767D", identity="same",
                              crease=folded, hole=True)]
        shot["occlude"] = ["圆孔允许被系绳部分遮挡"]
        shot["must"] = ["左上角保留折痕"] if folded else ["纸张完整平整"]
        doc["shots"].append(shot)
    return doc


def _blank():
    doc = _base("blank", kind="generic")
    doc.update(world="local", event="event-1", people=[], shots=[_shot("frame-1", "第一幕", 1, "")])
    doc["place"].update(source="作者录入", status="unknown")
    doc["shots"][0].update(day=1, time="12:00")
    return doc


def sample(name="blank"):
    factories = dict(roof=_roof, library=_library, other=_other, reverse=_reverse,
                     bookmark=_bookmark, blank=_blank)
    check(type(name) is str and name in factories, "这个场景样例不存在。", "scene_sample", 404)
    return factories[name]()
