"""R3. Visible head, hip and focus landmarks, estimated by eye in page percent."""

import sys
from collections import Counter
from .chain import previous, finish
from ..c_measure import need

SAMPLE = """
12 站立垂手 斜前 双脚 无 21,34 20,57 30,60
12 站立举手拢发 正面 双脚 手贴头侧 51,27 51,49 40,27
12 站立回头 斜背 双脚 手搭肩 77,34 80,55 84,39
14 站立合掌 正面 双脚 双手合拢 21,36 22,58 22,42
14 站立屈臂招手 斜前 单脚 未见 48,15 51,37 57,15
14 站立举手交叠 背面 单脚 双手交握 76,36 79,59 69,30
18 站立俯身 侧面 双脚 手扶小腿 17,29 45,13 39,40
23 站立背手 斜背 双脚 手在背后 23,15 20,34 18,36
23 站立叉腰 正面 双脚 手扶腰 44,36 44,59 37,53
23 站立歪头 斜前 单脚 手在胸前 72,16 81,38 77,26
30 站立俯视 俯视 双脚 未见 39,16 39,36 51,39
30 站立拢发回眸 斜背 双脚 手贴头侧 72,28 72,50 78,30
30 侧身回头 斜背 未知 手扶腰 29,62 22,84 31,75
32 站立交叉腿 侧面 双脚 未见 19,34 19,57 30,61
32 站立伸展双臂 背面 单脚 未见 45,23 44,43 61,10
32 站立屈膝拉伸 斜前 单脚 手握脚踝 74,28 76,50 63,57
34 站立歪头举手 斜前 双脚 手贴脸侧 25,32 28,55 18,38
34 站立前倾 侧面 双脚 手覆膝 39,15 58,30 47,40
34 站立双手交叠 斜背 双脚 双手交握 79,33 78,56 84,57
40 站立前倾 侧面 双脚 手贴腿 19,35 29,56 26,59
40 站立叉腰 背面 双脚 手扶腰 51,15 49,38 43,31
40 站立垂手 背面 双脚 未见 78,34 78,57 68,60
46 跪姿整理头发 斜前 双膝 手贴头侧 39,14 37,34 35,11
46 跪姿举手拢发 斜背 双膝 手贴头侧 74,16 77,35 75,11
46 跪姿垂手 侧面 双膝 未见 20,48 18,70 17,74
46 跪姿叉腰 斜背 双膝 手扶腰 60,54 60,74 56,72
53 坐姿后仰伸展 侧面 臀腿和双手 手撑地 50,14 39,42 63,46
56 坐姿抱膝歪头 斜前 臀腿 手贴脸侧 25,15 26,36 32,23
56 坐姿屈膝伸手 斜侧 臀腿 双手前伸 77,14 78,36 53,23
56 坐姿抱膝 侧面 臀腿 手抱膝 24,61 20,83 39,74
56 坐姿环腿 背面 臀腿 手抱膝 67,59 70,84 82,72
60 跪坐俯身 俯视 臀腿 手覆膝 42,17 41,36 48,38
60 跪坐举手 俯视 臀腿 双手交握 74,37 75,63 72,27
60 跪坐挺身 斜背 臀腿 手覆膝 25,51 22,82 35,78
63 坐姿前倾 斜前 座面 双手垂落 38,15 34,34 35,36
63 坐姿垂腿 斜前 座面 手扶座面 76,30 75,54 66,53
63 坐姿侧身托腮 斜侧 座面 手托腮 41,51 46,71 36,58
65 坐姿翘腿托腮 斜前 座面 手托腮 23,15 24,36 21,21
65 坐姿交腿转身 斜背 座面 手扶座面 67,15 67,37 56,39
65 坐姿前倾托腮 侧面 座面 手托腮 54,53 42,72 59,60
67 坐姿屈腿后撑 斜侧 臀腿和双手 手撑地 21,21 22,43 17,54
67 坐姿抬起双腿 斜侧 臀腿和双手 手撑地 81,21 70,35 76,48
67 坐姿盘腿拢发 正面 臀腿 手贴头顶 54,55 51,79 53,49
68 坐姿伸腿 仰视 臀腿 手覆膝 29,24 27,48 22,51
68 坐姿抬腿 斜前 臀腿 手托大腿 78,15 70,36 76,38
68 坐姿侧坐撑地 斜前 臀腿和双手 手撑地 65,53 66,82 49,89
74 坐姿屈腿撑地 斜前 臀腿和双手 手撑地 27,16 27,42 38,40
74 坐姿盘腿托腮 正面 臀腿 手托腮 73,16 72,40 67,21
74 坐姿侧坐抬手 斜前 臀腿和单手 手撑地 50,56 45,80 60,77
78 坐姿屈腿托腮 斜前 臀腿 手托腮 31,16 39,36 37,19
78 坐姿后撑 斜前 臀腿和双手 手撑地 62,48 61,74 79,73
93 躺姿仰卧屈膝 斜侧 背部 手覆躯干 63,27 37,22 55,20
93 躺姿侧卧 斜前 身侧 手贴地 80,50 62,41 63,54
93 躺姿仰卧抬手 俯视 背部 手贴头侧 65,65 41,66 75,69
93 躺姿仰卧伸展 侧面 背部 手贴头侧 26,86 52,88 19,87
143 站立背手比手势 正面 双脚 手在背后 25,35 23,58 15,47
143 站立抬腿挥手 斜前 单脚 手在脸旁 49,22 48,44 59,25
143 站立屈膝拢发 斜背 单脚 手贴头侧 71,34 79,56 80,35
"""


def within(pt, rect):
    x, y = pt
    left, t, r, b = rect
    return left <= x <= r and t <= y <= b


def match(poses, **terms):
    return [p for p in poses if all(s in p[k] for k, s in terms.items())]


def annotate(regions):
    cards = []
    counter = Counter()
    for row in SAMPLE.strip().splitlines():
        n, action, view, support, touch, *pts = row.split()
        counter[n] += 1
        k = "P%03d-%d" % (int(n), counter[n])
        data = regions[k]
        coords = [list(map(int, s.split(","))) for s in pts]
        need(
            data["role"] == "姿势"
            and len(coords) == 3
            and all(within(t, data["box"]) for t in coords),
            "Bad mark " + k,
        )
        need(coords[0] != coords[1], "Collapsed " + k)
        cards.append(
            dict(
                id=k,
                kind="pose",
                action=action,
                view=view,
                support=support,
                touch=touch,
                head=coords[0],
                hip=coords[1],
                focus=coords[2],
                tags=action + " " + view + " " + support + " " + touch,
                refs=[k],
                confidence="图面估计，支撑面可为推定",
            )
        )
    need(
        {p["id"] for p in cards}
        == {i for i, r in regions.items() if r["role"] == "姿势"}
        and len(cards) >= 50,
        "Missing figure",
    )
    return cards


def build(parent):
    source, data = previous(parent, 2)
    cards = annotate(data["regions"])
    need(
        [p["id"] for p in match(cards, touch="脚踝", support="单脚")] == ["P032-3"],
        "Ankle",
    )
    need(
        match(cards, view="侧面", support="座面", touch="托腮")[0]["id"] == "P065-3",
        "Side seat",
    )
    need(not match(cards, action="跪姿", support="单脚"), "Reject incompatible")
    return finish(
        3,
        source,
        dict(cards=cards, counts=dict(poses=len(cards), anchors=len(cards) * 3)),
        [__file__],
    )


if __name__ == "__main__":
    build(sys.argv[1])
