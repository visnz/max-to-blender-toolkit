# 实测经验与排错

本文保留 2026-10-27 的原型试错依据。v0.1 曾把结果放入 Blender/<模型名>；v0.2 已按用户要求改为直接放在源 .max 旁边，并取消一切转换完成后的自动 Blender 弹窗。

## 初始探索记录

1. 桌面操作能读到 Max 的 Security Messages，但截图超时、窗口坐标不可用，不能因此把问题断定为安全拦截。后续使用官方 3dsmaxbatch 与 Python，无需逐步截图。
2. `.mse` 是已有加密插件，不解密或改写。先在 Max 运行时加载，再用 globalVars.get 获取导出 Rollout，通过正常 Auto-Export 按钮回调执行。
3. 源场景加载停住的真实原因曾是 V-Ray 版本升级提示。用户要求保留旧行为，明确选择“否”；不进行 V-Ray/Corona 场景转换。
4. 批处理中的 MAXScript queryBox 会受到 quiet 模式影响并自动返回，不能拿它证明 No 按钮处理成功。最终使用 Max 内 .NET 原生 Yes/No 弹窗，观察 DialogMonitorOPS 回调识别内容并点击 No。
5. 安装目录里的插件无法写入；最终方案改为运行时 AST/函数适配，无需管理员修改商用插件文件。材质和灯光修复均已有真实资产验证。
6. 首次分组修复前先保留原导入工程，以 FBX Null 的几何矩阵解释叠加偏移，再对比修复后的实体预览。没有通过清零任意位置或手动猜坐标来凑外观。
7. GUI 原型的 TkDND 在受限运行环境中一度报告找不到包；正常 Windows 执行环境下拖放加载与冻结 EXE smoke 均通过。没有为了测试修改系统安全设置。

原始巨型模型、中间 FBX、商用插件和机器日志不提交 Git；这里保留问题、证据、修复边界，代码及行为测试保留在 runtime/ 与 tests/。

## 优先看哪份日志

| 阶段 | 文件 | 处理 |
|---|---|---|
| Max 未启动 | `_logs/max-console.log` | 检查安装路径、进程启动权限、已有授权；不关闭安全设置 |
| `LOAD_BEGIN` 后无进度 | `_logs/max-dialogs.log` | 确认真实弹窗。已知 V-Ray 升级选 No；其他提示人工处理 |
| `EXPORT_BEGIN` 后无结果 | `_logs/max-listener.log`、`max-system.log` | 处理明确的插件错误；检查导出文件是否新生成 |
| Blender 失败 | `_logs/blender.log` | 找第一个 traceback，不只看最末重复堆栈 |
| 看起来缺失材质 | `report.json` 的 `missing_assets` | 插件可能吞掉贴图读取异常；不能仅凭“loaded images 无缺失”推断贴图齐全 |
| 工程可打开但外观不同 | 预览与源 Max 缩略图 | 仅做已定位的小修复，保留未修正版本便于比对 |

## 已验证的问题

### 材质变量未初始化

旧 MaxToBlender 的 `applyMat` 仅在 `blender_version == 3` 或 `== 4` 分支赋值 `matTransmission`，Blender 5 抛出 UnboundLocalError，整个导入中断。它是透射参数，不是金属参数。当前材质接口沿用 Blender 4 分支；运行时 AST 仅将相应 `== 4` 改为 `>= 4`，不修改商用插件源文件。

### 灯光 cast_shadow

Blender 5.1 的旧 FBX 导入器执行 `lamp.cycles.cast_shadow = lamp.use_shadow`，而 CyclesLightSettings 已无该字段。`lamp.use_shadow` 已在上一行按源文件设置，运行时给旧分支增加属性存在检查即可，保留灯光本身。

### 嵌套分组散开

原旋转木马资产中，FBX Null 节点包含 GeometricTranslation/Rotation/Scaling。这些变换只作用于节点自己的几何，不应传给子节点；旧导入器把它们加入 Empty.matrix_basis 后传给了后代，形成多层位移叠加。

修正从本次 FBX 读取同名 Null 的原始几何矩阵，在无非单位子对象 parent-inverse 的静态 Empty 上计算 `matrix_basis @ geometric_matrix.inverted()`。只改分组变换，不重建网格、不清零任意物体坐标、不改骨骼。原资产成功修正 80 处分组偏移，顶部仍存在其他局部几何问题，用户接受不深修。

### 导出成功对话框不返回

MaxToBlender 可在 `Export Complete` 对话框等待，导致按钮调用迟迟不返回。但 FBX/XML 已关闭并写完。工具要求导出时间晚于本次启动、XML 的项目名匹配源文件、FBX 标头正确、大小与时间连续稳定，再用 Blender 真实解析验证；导入完成后只终止自己启动的 Max 进程树。绝不因为 C:\TEMP3D 里“存在文件”就认定本次成功。

### 用户安装的其他 Blender 插件

常规后台启动会加载用户所有插件；曾出现无关插件启动报错，甚至改变当前相机。转换和验收使用 `--factory-startup`；只载入本次必要插件。该参数不会改写保存的首选项。

## 实测场景

- `656179645 / 3dfreehub-0000004026-1.max`：约 577 MB，1026 对象，928 网格，约 800 万面。材质版本判断修复与 80 处分组偏移修复来自这个案例。
- `616361102 / 3dfreehub-0000413469-1.max`：约 74 MB，9 网格，约 124 万面，带灯光、相机和大型背景。灯光 cast_shadow 兼容修复来自这个案例。完成修复后，原版插件的 4 处材质版本分支和 1 处灯光接口补丁在运行时应用，完整独立运行 36.1 秒，无人工点击，工程重新打开验证通过。本机单文件实测，不是所有资产的耗时承诺。

## 工具验证

- 真实资产从源目录到最终 `.blend` 和 PNG 的完整运行已通过。
- 用 Max 内的原生 Yes/No 弹窗模拟已知 V-Ray 文案，日志记录 `AUTO_ACTION V-Ray legacy features: NO`，弹窗自动关闭。此验证不覆盖未知语言/新版文案，也不代表所有 Corona 弹窗已支持。
- 目录扫描范围、已有结果不覆盖、旧导出拒绝、XML 项目名检查、独占锁及异常释放均有行为测试。
- 技能 frontmatter 和脚本语法验证通过。

这些经验不意味着所有 V-Ray/Corona 场景都可完全无损转换。新错误优先做窄修复并用真实文件验证，不增加“一律点是/忽略全部异常”的规则。

## v0.3 同事测试版

本机自动检测找到 Max 2025.3 与多个 Blender。Steam 的 Blender 5.2.3 LTS 在自己的 `5.2/scripts/addons_core/MaxToBlender` 中有插件，因此被推荐。以这个组合实测 616361102 资产，通过 Auto-Import、保存、重新打开验证和预览；4 处材质版本适配仍生效，旧灯光补丁无需应用。此结果只覆盖本机该版本组合。

这次 Max 缺失旧插件的警告位于 `max-console.log`，未出现在 listener/system 日志。且 console 是无 BOM 的 UTF-16LE；原来的 UTF-8 兜底会损坏中文路径。v0.3 增加该日志的警告汇总和无 BOM UTF-16 识别，保留 6 项旧 mental ray/scripted 属性缺失警告。ZIP 保留原始日志字节，分析 Max console 时注意编码。

新增诊断记录在 runner 校验前分配，因此没有正确安装路径、目录不可写、未取得中转锁等失败也有阶段和完整堆栈。Blender 在每个已知入口独立记录时间和异常；最内层材质/FBX 等错误不会被外层 Auto-Import 重复堆栈覆盖。

## 2026-10-28：同事家庭环境的首轮诊断

收到 0.3.0 诊断包（运行时间 2026-10-27 19:57–20:05）。环境为 Max 2022、V-Ray 5.20.23、Blender 4.5.5；另有 Blender 5.2.0/4.1.1。插件目录名 RedHalo_M2B，Max 端 export.mse 位于该 Blender 插件目录。

共 4 次失败：首次未指定 Blender 插件且自动搜索漏识别；后三次手动路径已补齐，但 max_batch 指向普通 3dsmax.exe。Max 系统日志报打开生成的 export.ms 文件失败，没有 max-stage.log 和 Blender 日志，说明尚未进入转换脚本。不能据此判断模型损坏、Max 版本过旧或 Blender 不兼容。

已定位本工具缺陷：只校验文件存在，误放行普通 Max；插件名称识别范围不足；手选正斜杠路径与扫描反斜杠路径直接比较导致有效插件仍显示未找到；启动进程后过早标记 max.load。

v0.3.1 针对上述四项修复，增加模拟同事安装布局的行为测试。未取得 RedHalo 插件本体；不复制、解密或改写商用插件，也不凭名称猜测接口。未知接口继续输出明确失败阶段，等待新版诊断反馈。原始同事日志和个人路径不提交 Git。

## 2026-11-09：Checker 无效图像阻止保存

795042665 / 3dfreehub-0000081570-1.max 的旧流程完成 Max 导出和 Blender Auto-Import，随后 bpy.ops.file.pack_all() 因 C:\Checker 不存在抛出 RuntimeError，最终工程未生成。日志同时显示 Packed 72 file(s)。FBX 的 Checker 纹理项没有 FileName / RelativeFilename，导入器回退到纹理名称，形成无效文件引用；它不是工具建立的文件夹。用户确认接受模型可用、贴图待补的结果。

旧逻辑虽然已收集 missing_assets，仍直接调用 pack_all，导致一个无效引用使整个任务失败。v0.3.2 改为逐图片打包，并以警告保留缺失/无法打包引用，继续保存与验证。只证明文件打包状态，不声称自动恢复 Max 程序贴图，也不把所有贴图说成未连接。
