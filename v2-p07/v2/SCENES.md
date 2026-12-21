# 在同一份场景上用画布和命令行 · P07

先双击 [Start-Demo.cmd](Start-Demo.cmd)。在它所在的 `D:\LCA-Atelier\v2-p07\v2` 打开 PowerShell 7。以下各段在**同一终端**依次执行，全部只用本机合成样例。`.\Demo.cmd` 总是指向演示库。日用 CLI 为 `.\atelier.cmd`，两个库的 ID、修订和许可相互独立。

从未修改过的模板开始。以下示例自动创建新场景 ID 和独立导出目录。每条命令都检查退出码，出现错误先读提示。遇到超时请按返回的单号或清单号查看，勿重跑整个脚本。`--json` 输出一行 JSON，`ConvertFrom-Json` 会还原中文。版本和数组位置从不同的数字开始，r1 是第一版，`people.1` 是第二人。

## 1　找到一幅可信的尺度图

```powershell
function Invoke-AtelierDemo {
    $Reply = & .\Demo.cmd @args --json | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or !$Reply.ok) { throw "画室未完成本步 $($Reply.code) $($Reply.error)" }
    return $Reply
}
$Tag = [guid]::NewGuid().ToString('N').Substring(0,8)
$Folder = (New-Item -ItemType Directory -Path (Join-Path $env:TEMP "Atelier-P07-$Tag")).FullName
$Roof = "roof$Tag"
$Books = "lib$Tag"
$Initial = Invoke-AtelierDemo scene new --sample roof --id $Roof --title "天台试题 $Tag"
Invoke-AtelierDemo scene list --q $Tag
Invoke-AtelierDemo scene validate $Roof
$Base = Invoke-AtelierDemo scene compile $Roof --rev 1 --shot stand
$Base.geometry
$Folder
```

`geometry.heightDifferenceCm` 应为 6。标称身高 161、155，护栏顶距站立面 110 cm，头顶分别高出 51 和 45 cm。只在正视、同一平面、自然直立的题面比较这两个比例。尺寸只用于合成算例。三维透视、前倾或脚下有高差时，请看投影位置和姿态。

```powershell
$Tall = Invoke-AtelierDemo scene edit $Roof --expect 1 --set 'people.1.height=165'
$Rail = Invoke-AtelierDemo scene edit $Roof --expect 2 --set 'place.railBase=curb' --set 'place.rail=70'
Invoke-AtelierDemo scene diff $Roof --rev 1 --other 3
$Camera = Invoke-AtelierDemo scene compile $Roof --rev 3 --shot stand
$Camera.geometry
Invoke-AtelierDemo scene guide $Roof --rev 1 --shot stand --ruler --file "$Folder\原始标尺.png"
Invoke-AtelierDemo scene guide $Roof --rev 3 --shot stand --ruler --file "$Folder\新标尺.png"
Invoke-AtelierDemo scene guide $Roof --rev 3 --shot stand --variant D --file "$Folder\引导图.png"
Invoke-AtelierDemo scene export $Roof --rev 3 --file "$Folder\场景.json"
$Copy = Invoke-AtelierDemo scene import --id "copy$Tag" --file "$Folder\场景.json"
Invoke-AtelierDemo scene show $Copy.id
```

r2 只改身高。r3 改为从 20 cm 挡台顶量 70 cm，总高 90 cm。旧 r1 保留 155 cm。`scene edit ID --expect N --unit m` 会换算量纲。`--unset` 用于移除可选字段。`scene show` 面向本机作者，可能包含私有信息。可移植的场景副本用 `scene export`，重新导入后按新库权限检查。导出不会复制外发授权、工作流或已运行的账本。

浏览器「场景」左栏搜索这串 `$Tag` 就能打开。想继续跑下文，请先保留 r3。若已经在 GUI 保存更新，先用 `scene show` 和 `scene diff` 核对差异。`--expect` 拒绝旧版写入，不用强制覆盖。按 Ctrl+S 可以保存当前场景。

## 2　切换输入与画法

```powershell
foreach ($Kind in 'A','B','C','D') {
    $Flow = if ($Kind -eq 'D') { 'shot_guided' } else { 'shot_audit' }
    $Spec = @($Roof,'--rev','3','--shot','stand','--variant',$Kind,'--flow',$Flow,'--flow-rev','1')
    $Preview = Invoke-AtelierDemo scene estimate @Spec
    if ($Preview.count -ne 0) { throw '本机练习不应外发' }
    $Result = Invoke-AtelierDemo scene run @Spec --wait 60
    $Result | Select-Object id,state,counts
}
```

A 为题面，B 补数值，C 补布局，D 再连无字引导图。D 的工作流多一个输入，不能把接入成功当成画质更好。要看清中间步骤，在「作品与记录」打开单号，到「沿途原稿」比较。另可把 `--flow` 改为 `shot_card` 直出或 `shot_relay` 接力，使用 A–C。按旧单重开时加 `--from-run 原单号`，先预演。场景和草稿修订各自锁定，改过画布请用 `flow show 草稿ID` 查实际版本。不同世界、分支、事件或镜头不能冒用来源。

### 如何核对一幕的使用范围与历史

- 打开「依据 → 添加依据」。用途选「仅本机」时，这项只供私有项目核对。选「限定接收节点」可分别勾选导演、绘制、评审。若只给其中一部分，整幕只能在本机试跑。在「选材与依据」展开三份文字，逐份核对。把限制写在依据字段里，题面中的文字会给多个岗位看。
- 项目左栏的「本版记录」只显示本修订。「跨版本查看」可按旧标题找到之前的图。选择「按最新场景另开」，先看预演的「直接变化的节点」和「可能受影响的下游」。移动画布上的卡片不改变输入。新分支试跑会从头执行所选镜头，条件分支仍可跳过。这份对照不表示命中了绘制缓存。若只想重算旧票，请用作品页的「只改汇总」。
- 「镜头」可以锁定一幕。已锁定的后续镜头引用这幕时，删除或改动前后次序可能被拒绝。先打开提示指出的镜头，核对日期、事件步骤、前序和锁定状态。暂未锁定的冲突可以存成草稿，修正对应提示后再试跑。标题相同的镜头在前序菜单内另带位置或 ID。

## 3　图书馆只跑选中的两幕

```powershell
$Volume = Invoke-AtelierDemo scene new --sample library --id $Books
$Pair = @($Books,'--rev','1','--flow','shot_card','--flow-rev','1','--shot','catch','--shot','offer')
$Plan = Invoke-AtelierDemo strip plan @Pair
$Plan.items | Format-Table shot,state
if ($Plan.count -ne 0) { throw '不执行外部清单' }
$List = Invoke-AtelierDemo strip create @Pair --approval $Plan.approval
$One = Invoke-AtelierDemo strip next $List.id --expect $List.rev --index $List.next --wait 60
$Left = Invoke-AtelierDemo strip show $List.id
$Done = Invoke-AtelierDemo strip next $List.id --expect $Left.rev --index $Left.next --wait 60
$Done.items | Format-Table shot,state,run
Invoke-AtelierDemo strip export $Books --rev 1 --file "$Folder\逐镜对照.html"
```

四幕按 `reach → take → offer → catch` 发生。命令选择了接住和递出，清单依然先执行递出。`strip create` 只建立清单。每次 `next` 需要最新的修订和游标，重启后用 `strip list --project 项目ID` 和 `strip show 清单ID` 找回。没有运行的镜头可以按结构显示。逐镜 HTML 带可导入的场景副本，请先检查后再选择是否分享。

```powershell
$Fork = Invoke-AtelierDemo scene copy $Books --expect 1 --from-shot take --new-id "fork$Tag" --branch "red$Tag"
$Red = Invoke-AtelierDemo scene edit $Fork.id --expect $Fork.rev --set 'shots.1.props.0.cover=#C44332'
Invoke-AtelierDemo scene diff $Fork.id --rev 1 --other 2
Invoke-AtelierDemo scene run $Fork.id --rev 2 --shot take --flow shot_card --wait 60
```

这段只改分支的「取下」。若希望把封面变化延续到后幕，在 GUI 修改原场景的本幕状态后点「从此幕分支」，先看影响和冲突、确认锁定项，再选择需要重跑的幕。请在原项目和新分支各看一次「前后幕」。

## 4　给书封单独换色

```powershell
$Origin = $Done.items[0].run
$Cut = Invoke-AtelierDemo patch new $Origin --name '甲册 · 递出' --target copy-a --box 565 390 68 47
$Tint = Invoke-AtelierDemo patch revise $Cut.id --expect 1 --colour '#be4250' --note '局部换色'
Invoke-AtelierDemo patch image $Cut.id --rev 2 --part result --file "$Folder\局部换色.png"
Invoke-AtelierDemo patch proposal $Cut.id --expect 2 --description '供审阅的合成书封' --file "$Folder\未提交提案.json"
Invoke-AtelierDemo patch adoption $Origin
$Off = Invoke-AtelierDemo patch revoke $Cut.id --expect 2
$Back = Invoke-AtelierDemo patch switch $Cut.id --expect $Off.rev --target-rev 1
$Back | Select-Object rev,changedPixels,protectedPixels
```

选区依次为原图像素 x、y、宽、高，仅适用于本例 1200×800 画面。改过机位时应在原件上重新框选。调色只写框内，撤回阻止后续复用，恢复产生新修订。提案保持未提交，整图采用、视觉资产复用和世界事实分别记录。跨幕换版可在当前幕另框一处，同一物件的有效旧版会出现在「替换来源」。

## 5　盲选三条画法

```powershell
$Routes = @($Books,'--rev','1','--shot','offer','--route','shot_card@1','--route','shot_relay@1','--route','shot_audit@1/fallback')
$Ask = Invoke-AtelierDemo compare plan @Routes
if ($Ask.count -ne 0) { throw '本机对照不应外发' }
$Round = Invoke-AtelierDemo compare new @Routes --round $Ask.id --approval $Ask.approval
$Open = Invoke-AtelierDemo compare show $Ask.id --wait 60
if ($Open.state -ne 'open') { throw '请先用 compare show 查询原题' }
foreach ($Letter in $Open.aliases) {
    Invoke-AtelierDemo compare image $Ask.id --alias $Letter --file "$Folder\匿名-$Letter.png"
}
```

先看匿名图。关闭终端后可以在场景「路线对照」找到待选题。以下单独一步记录**模拟弃权**并揭示本题，无法改票。如果想亲自选图，停在上一步去 GUI，演示库始终只记模拟选择。其他可选值为实际存在的匿名编号和 `reject_all`。不参与和全部不选的分母不同，选择不等于采用。

```powershell
Invoke-AtelierDemo compare vote $Ask.id --expect $Open.rev --choice abstain --source simulated
Invoke-AtelierDemo compare report $Ask.id --file "$Folder\揭示报告.json"
Invoke-AtelierDemo compare summary --project $Books
$Folder
```

按[复评说明](REVIEW.md)可进一步练习只换评委、只改汇总。结束后双击 [Stop-Demo.cmd](Stop-Demo.cmd)。完整重开与恢复见 [备份](BACKUP.md)。导出目录位于本机临时区，想长期保留请将该文件夹另存到自己的资料目录。
