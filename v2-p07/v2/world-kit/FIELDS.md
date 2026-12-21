# visual-snapshot-draft/0 的 W1 本地读取约定

本文件定义本练习接受的窄范围。原始递书样例沿用世界引擎需求第 5 节的全部字段和值。该版本未冻结为线上协议。未列字段、类型、枚举、版本应返回可定位的错误，不能删除后继续发送。

## 读取约束

单个 UTF-8 无 BOM JSON 对象，最多 512 KiB。拒绝重复键、非有限数与孤立代理码点。文本非空，禁止控制字符、双向覆盖字符与隔离控制符。只有 request 可以含 LF。ID 区分大小写，完整匹配 `[A-Za-z0-9][A-Za-z0-9._:-]{0,95}`，只用于关联。禁止解释为路径、命令、地址或下载指示。数组至多 128 项。正整数取 1 至 2147483647，拒绝布尔、小数和指数形式。文本按 Unicode 码点计数。

| 必需字段 | 类型、语义和单位 |
|---|---|
| format / snapshot_id | 固定字符串 `visual-snapshot-draft/0` 与本份快照的 ID |
| scope | world、branch 两个 ID 确定作用域。分支同名 ID 不能自动合并 |
| moment | event 为事件 ID。step、day、history_revision 为正整数，分别是事件内次序、合成日序和本次采用的记录修订。local_time 使用 24 小时制 HH:mm。相同钟点可用 step 排序 |
| scene | id 为镜头 ID，revision 为该镜头修订号，place 须指向一个 place 实体 |
| view | intent 仅支持 event。mode 为 first_person 时 observer 必须引用不入镜的人物，third_person 不带 observer |
| request | 1 至 8192 码点，最多 127 个 LF。只给本幕获准文字，不应写观察者秘密、整份日志或未来剧情 |
| entities | 本幕有用的实体。每项有唯一 id、kind 和正整数 state。kind 支持 person、place、book_copy、bookmark、rail。可选 name 长度 1 至 96。人物须有布尔 visible，其他类型可省略 |
| facts | 每项须有唯一 id、指向本幕实体的 subject、property、status。值、来源、用途按下表 |
| shot | must_show 为实体 ID 数组。must_not_show、performance、artistic_freedom 为文字数组。可选 may_occlude 为文字数组。单项至多 512 码点。不可强制隐藏者入镜，不可同时必画和禁画同一 ID |
| distribution | 仅支持 local_only。缺失、其他值或附带外发权限均拒绝 |

可选 continuity 包含前序快照 ID previous，以及以下三组可选数组。每个条目引用**当前**实体，只能属于一组。单份读取只保留 previous，不寻找文件。`--pair` 检查同一世界、分支、事件的向前次序、前序引用和身份约束。

- same_instances 维持先前身份、类型和非倒退的状态版本。
- different_instances 用新 ID 明确与前幕目标不同。本练习每题仅有一个跨幕目标物。
- unknown_instances 用新的临时 ID 保留不能确认的身份，禁止从封面相似性补成同册。

## 事实、来源和用途

同一时点每个实体同一属性只出现一次。真实冲突用单条 conflict 标出。basis 为不透明来源 ID，检查器不解引用。未指定字段保留缺省。对这些属性不接受 JSON null 代替未知，也不赋予省略字段删除语义。

| status | 允许的内容 |
|---|---|
| confirmed / estimated | 须有 value 和 basis。估计值保留其状态，不能自动作为硬性判据 |
| absent | 明确不存在，须有 basis，不带 value |
| unknown / conflict / unavailable | 尚未确定、来源冲突、暂时不可查。可附 basis，不带 value。关系关键时暂停核实 |

| property | subject 与 value |
|---|---|
| standing_height_cm | 人物自然直立、不含鞋跟的标称身高，单位 cm。前倾、服装或相机变换不改此值 |
| rail_top_cm | 护栏顶相对本幕站立面的竖直高度，单位 cm。已含挡台。两种长度均须在 (0,1000] |
| owner | 书册或书签所有者为人物或地点 ID。图书馆可为所有者 |
| held_by | 书册或书签的唯一持有人 ID。明确无人持有用 absent |
| location | 书册或书签在地点的 ID，或携带者的人物 ID。与已确认持有人同时给出时必须一致 |
| cover_color | 书册封面色，1 至 64 码点。无身份推断能力 |

可选 use 缺省为 visible，许可只在本地表现。local_only 仅可在本机修订中保存和计算，不能进入画面、节点提示、评审或可传递导出。整份快照的 distribution 仍限制所有信息不得外发。原文第 3 步未提供 location，独立对账仅用 held_by 推得随携带者移动，不回填来源。人物状态、物件状态、场景修订、历史记录和意图代次互相独立。

## 明确未支持

本草案不能表示任意属性、精细可见范围、真实授权票据、复杂位置系统、体态骨架、照片文件、世界写入提案或任意脚本。时间更正、照片标签、见闻、撤权和分支提案均置于 `simulation/world.json`，由单独练习核对，不能作为扩展键透传。比较器理解结构与本组固定反例，不做任意自然语言矛盾识别、图像隐写检测或事实真伪裁定。
