"""R5. Explicit case boundaries and scope of reuse; derivatives are observations only."""

import sys
from .chain import trace, finish
from ..c_measure import need

# source locators | concepts | invariant | transferable observation
CLOTH = """17|衣料 袖子 牵拉 张力|布面被两处牵住|先找牵拉两端，再排连接的长折线
18|衣料 袖子 弯肘 屈臂 压缩|弯肘挤压内侧布量|从弯折内侧挤出短褶，外侧保持较长的线
27|衣料 挂点 下垂 重力|单点固定|比较由悬点向下展开的边缘
29|衣料 挂点 松量 下垂|两点不等高|先判断两端之间松量，再读弧线最低处
33-1|上衣 重力 宽松 下摆|宽上衣下垂|顺重力分配长折，避免强行贴腰
33-2|衣料 袖口 收束 褶皱 拢发|袖子收口|褶子向固定口聚集，翻出的小面保留明暗变化
40|衣料 材质 流动 张力|同一类纹路改变曲率|缓弧与锐折的比例提示紧绷程度
46|上衣 材质 松量 练习|遮住材质标签观察贴合区|把轮廓松量和纹理线索分开记录
57|衣料 圆筒 环绕 透视|布围成筒|图案应跨过转面逐渐压缩
62|坐姿 屈膝 褶皱 裤脚|膝关节弯曲|比较膝前拉伸、膝后堆积和下摆上提。裙子只借用受力方向
70|光照 头发 高光|发丝随头壳转动|高光带沿大体块走，局部被发束打断
77|光照 全身 阴影|身体体块与衣物覆盖|大暗面先按光源分组，再细分布料
82|光照 袖子 褶皱 阴影|主光不变，改变折面|对比截面判断哪条线要加阴影
85|袖子 手臂 弯肘 褶皱|屈臂并简化袖管|从圆筒过渡到肘部短折，保留外轮廓
95|光照 水手服 拢发 手臂|双臂在头侧|先画肩袖大阴影再看小折面，衣服颜色不用照搬
102,103,104|拢发 双臂 抬手 肩膀 受力 光照 阴影|两手举到脑后|对照同姿真人、牵拉图、投影图，辨别肩下拉力和腋下投影
115,116|抬手 单臂 肩膀 牵拉 光照|一手在颈后一手靠腰|从抬高侧向对侧腰部读长斜线，再对照上方光
140,141,142|裙摆 百褶裙 转身 腰部 光照|转体带动裙装|分开读腰线、裙摆扩张和明暗分组
175,176|手持 书本 纸张 手臂 光照|双手持纸|比较持物侧袖管受力与纸边遮挡。没有杯把证据
212|裙摆 牵拉 肩膀|一侧手牵衣物|对比肩部固定点和手下放射折，局部放大不能换成新姿势
251|光照 抬手 宽松 下摆|宽松长上衣|用少量暗部表现衣料与腰侧之间的空间
292|手臂 袖子 褶皱 弯肘|单独放大的袖部|只借肘部折线的聚合方向，整身姿态未知"""

DESIGN = """4-1|转面 脸部 头发 帽子|斜侧头部|看帽檐、发梢、脸颊之间的留白
4-2|手部 相机 双手|托住小型相机|手指与相机下沿分层，保留体积
22-1|角色 造型 比例|大头身比的角色小稿|比较头饰占比与轮廓可辨认性
22-2|角色 侧面 背面 简化|同页小稿|简化后保留特征的相对位置，暂不认定同一角色
23-1|角色 站立 服装|同页衣装探索|看大轮廓与装饰的疏密
23-2|转面 表情 发饰|两张头肩稿|观察面部朝向与头饰位置的关系
53-1|颜色 角色 简化|彩色小形象|比较大色块和小高光
53-2|表情 头饰 脸部|头肩线稿|观察眼睛附近如何留空
65-1|转面 帽子 发束|侧面与斜面头像|前后发束的遮挡给出头部朝向
65-2|坐姿 屈膝 头发|蜷腿与站姿同页|观察膝部和头发轮廓之间的负形
81-1|角色 简化 多视角|头身比例夸张的小稿|比较不同视图的头饰轮廓
81-2|角色 背面 服装|服装多方向对照|看衣摆高度、发尾和后领的重叠
81-3|转面 角色 身高|一排不同姿态|只取轮廓节奏，不把不同人物强行合成三视
94-1|构图 遮挡 前景|草稿上部|角色轮廓在分格处需要保持可读
94-2|构图 表情 分镜|草稿下部|近景面部与远处轮廓的线条密度不同
106-1|侧面 脸部 眼睛|侧脸线稿|眉骨、鼻尖与发际构成侧面剪影
106-2|长发 表情 发束|抬头局部|看碎发在外轮廓上保留多少间隔
119-1|角色 配色 头像|上部色稿|看局部强调色在多种外轮廓中的作用
119-2|构图 动态 道具|动作与道具同页|核查遮挡次序和重心，未确认演变顺序
134-1|转面 眼睛 下巴 表情|多角度头像|留意远侧眼角、脸颊和下巴的相对移动
134-2|长发 发束 表情 侧身|不同视角的头肩稿|让发束先分成大组，再留少量游离的线
144-1|光照 室内 构图|多格彩稿|将主体亮度与室内大暗面分开"""


def make(layout):
    records = []
    regions = layout["regions"]
    for group, prefix, source in [("cloth", "C", CLOTH), ("design", "D", DESIGN)]:
        for i, line in enumerate(source.splitlines(), 1):
            ids, tags, when, tip = line.split("|")
            refs = []
            for loc in ids.split(","):
                token = (
                    prefix + loc.zfill(3)
                    if "-" not in loc
                    else prefix + loc.split("-")[0].zfill(3) + "-" + loc.split("-")[1]
                )
                parts = (
                    [token]
                    if "-" in token
                    else [k for k, r in regions.items() if r["unit"] == token]
                )
                need(
                    parts and all(x in regions for x in parts), "Unknown case " + token
                )
                refs += parts
            records.append(
                dict(
                    id=prefix + f"{i:02}",
                    kind=group,
                    refs=refs,
                    tags=tags,
                    when=when,
                    repair=tip,
                    confidence="观察建议，未认定不同稿件为同一角色或连续步骤",
                )
            )
    expected = {k for k in regions if k[0] in "CD"}
    used = [s for r in records for s in r["refs"]]
    need(set(used) == expected and len(used) == len(expected), "Orphan or duplicate")
    need(
        all(sum(r["kind"] == g for r in records) >= 20 for g in ("cloth", "design")),
        "Insufficient",
    )
    need(
        any(
            [regions[x]["unit"] for x in r["refs"]]
            == ["C102", "C103", "C103", "C104", "C104"]
            for r in records
        ),
        "Disconnected case",
    )
    return records


def build(parent):
    steps = trace(parent, 4)
    cards = make(steps[2][1])
    return finish(
        5,
        steps[4][0],
        dict(
            cards=cards,
            counts={k: sum(x["kind"] == k for x in cards) for k in ("cloth", "design")},
        ),
        [__file__],
    )


if __name__ == "__main__":
    build(sys.argv[1])
