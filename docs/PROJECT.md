# 项目技术文档

更新日期：2026-11-28。适用应用版本：0.3.2。本文根据当前源码编写；历史验证与局限分别见 VALIDATION.md 和 EXPERIMENTS.md。

## 1. 目标与使用范围

这是 Windows 本地 Max 资产转换队列。用户选择多个 .max 文件或目录，工具依次调用已安装的 3ds Max、MaxToBlender 两端插件和 Blender，将可编辑 .blend 保存到源文件旁。日常使用不依赖 AI、Python 安装或远端服务。

定位是静态资产迁移最小工具：保留可用模型，明确报告材质、贴图和旧插件问题。不是通用渲染器转换器，不保证原场景渲染外观、动画、代理或所有商业插件的完全还原。Blender 导入设置明确关闭动画导入。

完成条件：导入生成有效网格、工程保存成功、重新打开后对象数一致、结果以不覆盖方式发布成功。重新打开验证不等于逐网格拓扑、材质外观或物理尺度的完整验收。

## 2. 运行环境与依赖

| 层级 | 依赖与要求 |
| --- | --- |
| 最终用户 | Windows；可用的 3ds Max 批处理程序；Blender；MaxToBlender 两端插件及其所需本机环境 |
| 开发 | 带 Tcl/Tk 的 Windows Python 3.11+，历史构建使用 Python 3.13.3 |
| Python 应用 | Pillow 11.3.0、tkinterdnd2 0.4.3 |
| 打包 | PyInstaller 6.16.0；完整历史依赖快照见 requirements-build.lock |
| 原生脚本 | MaxScript 在 3dsmaxbatch 内执行；bpy 在独立后台 Blender 内执行 |

仓库不提供 MaxToBlender、渲染器、模型或测试贴图。本项目源码以 GNU GPL v3 发布（见 LICENSE），不改变任何第三方组件的许可。

## 3. 模块职责

| 文件 | 责任 |
| --- | --- |
| src/app_entry.py | 冻结程序启动入口 |
| src/max_to_blender/__main__.py | 参数解析、GUI/convert/diagnose 分发、顶层错误日志 |
| gui.py | Tk 界面、拖放、队列调度、主线程事件消费、预览和诊断面板 |
| queue_model.py | Job 数据类、队列读写、去重、重新排序、中断恢复 |
| runner.py | 共用转换引擎、进程树生命周期、独占锁、导出检查、非覆盖发布 |
| installation.py | 安装路径扫描、版本排序、两端插件关联、配置路径纠正 |
| paths.py | 源码/冻结资源定位、默认设置、状态目录、JSON 原子替换 |
| diagnostics.py | attempt 记录、阶段/指纹/异常、主日志、诊断 ZIP 白名单 |
| runtime/export.ms | 加载 Max 场景、识别已知 V-Ray 提示、调用插件 Auto-Export |
| runtime/import_scene.py | Auto-Import、网格检查、打包、保存重开、报告 |
| runtime/blender_support.py | 进程内插件适配、素材重连、Null 偏移修正、取景和预览 |
| runtime/asset_packing.py | 逐图打包及可恢复图片错误分类 |
| runtime/stage_log.py | Blender 细分阶段、插件入口计时、最内层失败记录 |
| runtime/open_result.py | 用户主动打开结果时执行的辅助脚本 |
| tools/build.ps1 | 依赖安装和单文件窗口程序构建 |
| skills/max-to-blender/ | 可选 AI 维护指导，应用本身不依赖它 |

## 4. 执行流程与并发约束

```text
GUI 工作线程 / CLI
  → 建立 attempt → 校验设置 → 锁定中转目录 → 创建 job
  → 3dsmaxbatch 加载源场景 → Auto-Export → 检查新 FBX/XML
  → 后台 Blender 默认配置 → 注册插件 → Auto-Import
  → 网格检查 → 可选 Null 修正 → 逐图打包
  → 保存临时 .blend → 重新打开 → 可选预览 → report
  → 检查源文件大小/时间 → 非覆盖发布 → 完成或警告
  → 清理本次创建的进程树 → 释放锁
```

GUI 仅有一个转换工作线程。Tk 控件由主线程更新；工作线程通过事件队列回传。GUI 使用状态目录下 app.lock，转换使用中转目录下 .maxtoblender-runner.lock。CLI 也遵守中转锁，但不写 GUI 队列条目。隔离状态目录不会隔离公共中转目录；不得在自动转换期间手动 Auto-Export。

导出检查同时要求 FBX/XML 时间晚于本次启动、大小达到最低要求、XML 的 projectname 匹配源文件名、二进制 FBX 标头有效，以及连续采样稳定。不能仅凭中转文件存在就复用它。插件 Export Complete 弹窗可能不返回，此时以这些证据和后续真实 Blender 解析判断完成。

Max 只读加载源文件，脚本没有保存源场景。日常程序检查源文件大小和修改时间；历史端到端验收另外比较 SHA-256，两者不要混为一谈。结束或取消只清理本任务启动的进程树。

## 5. 配置与存储

默认状态目录为 `%LOCALAPPDATA%\MaxToBlenderQueue`。--state-dir 用于隔离开发测试状态，必须放在子命令前。

| 配置键 | 默认值/意义 |
| --- | --- |
| max_batch | 空；检测或手选 3dsmaxbatch.exe，普通 3dsmax.exe 自动纠正为同目录 batch |
| max_plugin | 空；Max 端 .mse 路径 |
| blender | 空；Blender 可执行程序 |
| blender_plugin | 检测或手选 Blender 插件 __init__.py |
| bridge | C:\TEMP3D；必须与 Max 插件实际 exportPath 一致 |
| timeout_seconds | 900；原生转换阶段整体超时，最低 10 秒 |
| fix_group_offsets | true；仅处理已知 FBX Null 几何变换偏移 |
| output | 空；默认源目录，CLI 可另指定输出根目录 |
| recursive | false；GUI 扫描选项，CLI 由 --recursive 决定 |
| preview | true；失败时警告，工程仍可交付 |
| keep_raw | false；保留修正前工程供开发定位，可能占大量空间 |

CLI 先加载状态目录 settings.json，再叠加 --config，执行检测并补充推荐；命令行 output、preview、group-fix 参数（包括它们的默认值）覆盖相应设置，timeout 仅显式提供时覆盖。CLI 不会把此临时配置写回用户设置。

自定义 bridge 不能任意切换：Blender 端会适配已知硬编码路径，但 Max 端要求插件自身 exportPath 与配置一致，否则明确失败。

```text
状态目录/
  settings.json               本机软件路径和偏好
  queue.json                  version=1，jobs 列表
  discovery.json              最近环境扫描
  diagnostics/app.log*        轮转应用日志
  diagnostics/attempts/       每次尝试的 JSON 和 JSONL
资产目录/
  模型.max
  模型.blend                  冲突时依次 _02、_03
  .max-to-blender/模型_时间_ID/
    status.json               running / complete / warning / failed / cancelled
    report.json               保存成功后的统计、结果路径和警告
    preview.png               可选实体模式预览
    _logs/                    job.json、生成的 MaxScript、原生日志、阶段日志
```

queue.json 的 Job 字段为 source、id、status、message、output、job_dir、warnings、seconds、started。重新启动时，活动状态改为 interrupted，不自动重试。移除记录只改列表；重新排队新建记录。

report 的重要字段包括 blend_file、objects、meshes、polygons、materials、images、reopen_verified、geometry_imported、texture_status、texture_issues、packed_images、already_packed_images、missing_assets、relinked_assets、warnings、preview、seconds。packed_images 是图片名称数组，不是整数；images 是 Blender 图像数据块数量，不等于材质使用的贴图数量。

texture_issues 的每项有 image、path、source、users、kind、reason；打包异常可能另有 traceback。users=0 表示当时未被使用的图像引用，也会记录警告，不能据此说模型的所有贴图都未连接。

## 6. 兼容策略

安装检测只搜索常用目录、注册表、Steam 库和手动路径。Blender 查询真实版本并匹配同主次版本插件，推荐具有插件的最高版本；有效手动选择保留。Max 的版本主要由安装目录名推断。发现文件不证明插件接口兼容。

已支持 RedHalo_M2B 名称及其配套 export.mse 的路径识别；真实 RedHalo 转换尚未通过本项目端到端验收。必需接口包括 Max 的 rXMLExport、Blender 的 m2b.import_auto 和 window_manager.interface_vars。

适配仅作用于当前后台进程：已知插件的 blender_version == 4 分支改为 >= 4；已知 FBX 灯光分支检查 cast_shadow 是否存在；不修改安装目录。升级 Blender 或插件后必须重新验收这些假设。

素材重连在源目录树按文件名查找，唯一匹配才重连，多匹配不猜测。Null 修正不处理任意位移、骨骼、奇异矩阵或非单位子对象 parent-inverse。对象名称确实影响转换时允许修改转换副本并记录映射；当前没有通用自动改名功能。

## 7. 错误分类与诊断

图片缺失、单图打包 RuntimeError/OSError/ValueError、视频/序列未内嵌、预览失败、旧 Max 插件缺失可产生 warning。已有图片缓存可能仍能打包；UDIM 交给 Blender 判断。无网格、插件接口错误、保存失败、重开对象数不符、发布失败及未分类程序异常仍是 failed。

attempt 在预检查之前建立，含 app_version、executable、软件和脚本指纹、stages、status、failed_stage、traceback。job 目录尚未建立的错误也能留痕。Blender 细分阶段从 read_job、addon_load_register、addon_interface、xml_assets、auto_import 到 geometry_check、pack_images、save、reopen_verify 等；插件内部入口另有阶段记录。

诊断 ZIP 包含环境、设置、队列、最近 50 次 attempt、相关 job 的白名单文本日志。单文件最多 8 MiB、文件内容总预算 80 MiB，大日志保留末尾；此预算不包括直接生成的汇总 JSON，因此不是整个 ZIP 的硬性大小上限。manifest 记录截断和遗漏。包不含模型、贴图或插件本体，但会包含本机路径和资产名称。导出只保存本地文件，不自动上传。

## 8. 维护入口

构建与测试见 BUILD_RELEASE.md；接手步骤、事故排查及待办见 HANDOVER.md；历史原因见 EXPERIMENTS.md。不要用重复的 runtime 副本或临时修改安装插件替代维护仓库中的修复。
