"""R4. Applied critiques authored for the atelier. An image is evidence for observation, not a universal rule."""

import sys
from .chain import trace, finish
from ..c_measure import need

# reference(s) | use | condition | symptom | action | diagnostic concept
TEXT = """033|正面 脸部 眼位|平视表情|双眼高低与头部倾斜不一致|先找眉间与下巴中心，再比较眼线相对耳位|eye_axis
035|侧面 转面 鼻梁|头部接近侧面|额鼻唇落在同一斜线上|分段观察眉弓、鼻尖和下唇外轮廓|profile
036|侧脸 轮廓 反例|侧脸检查|鼻部像粘在圆壳上的尖角|沿颌面复查轮廓转折|profile_fault
037|转面 眼睛 反例|三分之四角度|远眼像整片贴到头部外侧|重排远眼与脸缘遮挡再看鼻梁方向|flat_fault
040,045|转面 远近眼 脸颊|脸从正面转向斜侧|两眼等宽且靠近轮廓的一侧鼓出|让眼位沿面部弧线移动，给远侧留收窄空间|eye_turn
041|正面 转面 中线|正脸起稿|嘴与下巴中心相互偏离|分开画横向眼线和纵向面部中线|center
043|侧面 转面 后脑|侧头|后脑体积随角度消失|先保留颅顶球体再接下颌面|cranium
045,047|转面 下巴 脸缘|半转回头|下颌尖始终居中|用面部纵线和近侧下颌转折重新定位下巴|jaw_turn
051|眼睛 反例|眼睑检查|上睑和虹膜像独立贴件|复核遮挡边界是否服从眼形|lid_fault
052,053|眼睑 眼睛 转面|眼睛局部|上下眼线等粗而封死|从上睑落笔，检查下睑是否需要留白|lash
119|头发 发束 垂落|无风长发|所有发尾沿头部倾角斜飞|区分发根方向和重力下的末端|gravity
120,121|头发 风向 发束|迎风或背风|脸前碎发和背后长发互相矛盾|先确定风从哪来，再区分遮挡面|wind
128,129,130|头发 转面 发饰|转至侧后|发饰随屏幕镜像|将发饰系到头部的固定一侧|clip_side
148,150|表情 眉眼 笑|情绪变化|只换嘴型而双眼和脸颊静止|联合复核眉弓、眼睑和嘴角|expression
160,161|躯干 前倾 弯腰|身体俯身|只有头部折下|先标骨盆和胸廓之间的弧线|spine
164,165|躯干 坐姿 抱膝|收拢四肢|背部挺直但双肘已经抵膝|肩部随胸廓前移，预留腹部空间|curl
170,171|躯干 转身 中线|胸腹转动|领口中点和腰线中心脱节|沿胸腹正中线检查衣饰走向|torso
177|重心 单脚 站立|近静止单脚支撑|躯干重心偏向悬空脚|从受力脚反推骨盆的侧移|weight
180|重心 站立 支撑|分腿站立|两脚分开但上身无重心方向|同时看支撑范围和肩胯倾斜|stance
181|重心 倚靠 支撑|手扶桌面|只考虑两脚忽略额外受力点|把扶靠点和脚一起标出|lean
182,164|坐姿 前倾 座面 重心|屈髋坐下|臀部悬空或者腿和支撑相交|明确承重点再安排胸廓与小腿，椅高另行给定|seat
238,239|手臂 肩膀 侧面|肩部起稿|上臂从轮廓边突兀长出|用肩带下的关节定位起笔|shoulder
240,241|手臂 抬手 拢发 肩膀|手抬到脸侧|肘上抬但肩峰钉死|让肩带随上臂抬起并检查肘的方向|raise
243,244|手臂 透视 前伸|手臂伸向镜头|前臂与上臂的缩短方向相反|按关节前后顺序处理遮挡|arm_depth
249,251|坐姿 屈髋 大腿|腿向镜头折起|大腿从腰线生出|先画髋部截面再确定大腿根|hip
250,252|坐姿 屈膝 脚底|小腿折回|膝盖反折或脚无落点|从膝到足底确认朝向与支撑高度|foot
258,259|手部 手指 手掌|手指分组|指根全在一条直线上|先定掌块和拇指根，再画四指弧线|palm
260,264|手部 托住 手掌|向上托住物品|物件没有落在掌心上|查掌心朝向及近侧手指的遮挡|hold
263,267|手部 夹持 拢发 指尖|捏住细物|拇指和食指落在物体同侧|迁移夹持关系，把接触点分到发束两边，重查遮挡|grip
308,318|衣料 材质 垂坠|比较面料|材质不同却画同样密度的折线|比较同一挂点下的轮廓和折面|material
329,330|服装 松量 轮廓|同一人体换衣|宽松上衣仍逐寸贴身|核对腰侧留量和下摆悬空区|ease
331|袖口 褶皱 收束|松袖收口|袖管末端直接切平|增加收口前的体积和汇入袖口的短折|gather"""


def make(index):
    cards = []
    for i, row in enumerate(TEXT.splitlines(), 1):
        refs, tags, when, fault, repair, signal = row.split("|")
        ids = ["I" + s for s in refs.split(",")]
        diagnosis = "反例" in tags
        need(
            all((index[r]["role"] == "反例") == diagnosis for r in ids),
            "Wrong polarity " + signal,
        )
        cards.append(
            dict(
                id=f"K{i:02}",
                kind="rule",
                tags=tags,
                when=when,
                fault=fault,
                repair=repair,
                concept=signal,
                refs=ids,
                negative=diagnosis,
                confidence="插图观察与画室修正建议",
            )
        )
    need(len({x["concept"] for x in cards}) >= 30, "Duplicate concepts")
    return cards


def build(parent):
    steps = trace(parent, 3)
    cards = make(steps[2][1]["regions"])
    neg = [q for q in cards if q["negative"]]
    need({q["refs"][0] for q in neg} == {"I036", "I037", "I051"}, "Faults")
    return finish(
        4,
        steps[3][0],
        dict(cards=cards, counts=dict(knowledge=len(cards), diagnostic=len(neg))),
        [__file__],
    )


if __name__ == "__main__":
    build(sys.argv[1])
