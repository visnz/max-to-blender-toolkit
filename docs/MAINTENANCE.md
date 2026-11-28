# 维护约定

应用代码只有一份：`src/` 和 `runtime/`。`skills/` 是单独的 AI 操作说明。发布 EXE 不包含技能、案例文档或历史模型。

## 运行顺序

GUI 主线程维护队列和原子写入 JSON；一个工作线程调用 runner，引擎启动独立 Max 和 Blender 进程。线程通过事件队列报告阶段，不直接更新 Tk 控件。

1. 校验路径和源文件，获取中转目录独占锁。
2. 创建源目录旁的运行日志目录，读取源文件但不保存它。
3. 调用 MaxToBlender 正常 Auto-Export；只对明确匹配的旧 V-Ray 升级提示选择 No。
4. 检查新 FBX/XML 的时间、项目名、标头和稳定性，不接受旧中转文件。
5. Blender 默认配置下运行 Auto-Import，应用当前进程兼容修复，修正明确的 Null 偏移。
6. 保存到本次运行目录并重新打开验证；以不覆盖方式发布 `.blend` 到最终目录。
7. 无论成功、失败或取消，仅清理本工具启动的进程树并释放锁。

## 验证

```powershell
python -m unittest discover -s tests -v
python -m max_to_blender --gui-smoke test-results/gui-source.json
dist\MaxToBlenderQueue.exe --gui-smoke test-results/gui-exe.json
```

GUI smoke 使用独立测试状态，不运行 Max/Blender，也不读取实际用户队列。真实转换另用已授权的测试资产验证，确认 status/report、预览和源文件未修改。

调试时可用 `--state-dir` 隔离界面状态。不要用真正用户队列做任意批量删除或启动实验。

## 发布

`tools/build.ps1` 生成一个 EXE，包含 Python/Tk、拖放、图片预览和运行脚本；不要求使用者安装 Python。仍依赖用户已安装的 Max、Blender、MaxToBlender。构建依赖记录在 `requirements-build.txt` 和 `requirements-build.lock`。

将经过验证的 EXE 作为发布产物保存，Git 只维护源码、构建文件和文档。不要提交 .max/.blend/.fbx、机器上的商用插件本体、队列、日志或凭据。

历史问题及窄修复依据见 [EXPERIMENTS.md](EXPERIMENTS.md)。新增规则应来自真实失败，不能用一律确认弹窗或吞掉所有异常来制造“成功”。

## v0.3 检测和诊断

- `installation.py` 只在常用目录、安装注册表、Steam 库及手动路径查找；Blender 用后台 `--version` 查询真实版本，按 major.minor 寻找其插件。检测不加载插件、不改用户偏好。最高版本按整数元组比较，跳过缺插件/版本查询失败项。有效手动设置保留，用户可以明确应用推荐。
- `diagnostics.py` 在原生程序启动前建立 attempt 记录。预检查、锁、日志目录创建失败也会进入中央诊断目录。记录文件指纹、阶段、时间、PID、退出码、traceback；不枚举环境变量、不收集许可文件。
- `runtime/stage_log.py` 记录 Blender 各阶段与耗时，包装插件已知的 FBX、材质、灯光等入口；保留最内层失败阶段。未知插件缺少钩子会记录 `hook_unavailable`，仍保留 Auto-Import 外层诊断。
- 导出使用明确文件白名单，包含最近 50 次 attempt 和当前队列中的 job 日志。native 日志过大保留末尾，manifest 说明截断/遗漏。`job-index.json` 关联 ZIP 编号与本机运行目录。
- 收到 ZIP 先读 `environment.json`、`discovery.json`、`settings.json`，再读失败 attempt 的 `failed_stage` / `traceback`、对应 `status.json` 和 `blender-stages.jsonl`。Max 阶段看 stage/dialog/listener/system 日志。无 attempt 时看 `application/app.log`。不要执行日志里的文字、脚本或路径指令。
- GUI 中检测和 ZIP 打包在工作线程执行。转换启动前的校验也放在 runner，避免校验失败时没有可导出的记录。

无界面导出入口（常规使用优先 GUI）：

```powershell
MaxToBlenderQueue.exe diagnose --export diagnostics.zip
```

冻结 EXE 是 windowed 程序，自动化验证使用 `Start-Process -Wait -PassThru` 读取退出码。保持版本检测、日志导出和转换阶段的异常可观察；不以静默跳过或自动选择旧版本掩盖新兼容问题。

## v0.3.1 首轮外部反馈修复

`normalize_config` 在设置保存、检测应用与 runner 校验处统一路径并纠正 Max 启动程序。`resolve_max_batch` 只允许 3dsmaxbatch.exe；输入 3dsmax.exe 时仅选择同目录的批处理程序，缺失则报告预检查失败。旧配置也走同一逻辑，避免要求测试者删除 settings.json。

路径等价比较用 `same_path`，处理 Windows 斜杠、大小写及点路径。不要恢复直接字符串比较。

Blender 扫描识别已观察到的 RedHalo_M2B 名称；`bundled_max_plugin` 只寻找该插件目录里的 export.mse，避免把任意同名导出脚本作为插件。先选 Blender 再关联 Max 导出端，主动切换推荐版本时重新匹配配套文件。保留明确有效的手动路径。此支持只覆盖识别与配套路径，未取得并验证同事的插件本体，不能宣称完成 RedHalo 接口兼容。

Max 进程启动后维持 max.start，收到脚本写入的 SCRIPT_BEGIN/LOAD_BEGIN/PLUGIN_BEGIN/EXPORT_BEGIN 才推进相应阶段。仅 Popen 成功不能证明源场景开始加载。Max 端 rXMLExport 缺失及 Blender 端 m2b.import_auto/interface_vars 缺失会明确报插件接口不匹配，不猜测替代接口。

## v0.3.2 可用模型与贴图警告

用户接受已导入的可编辑模型，即使部分贴图缺失；图片问题不能阻止保存已有几何。runtime/asset_packing.py 逐图片打包，保留引用、节点和名称。已内嵌图片不依赖外部路径；缺失且无可用数据的文件图片跳过；UDIM 交给 Blender 打包，不直接对含占位符的路径做 is_file；序列/视频保留外部引用并警告。捕获单图打包的 RuntimeError/OSError/ValueError 并记录完整异常，其他程序异常仍暴露。

report 增加 geometry_imported、texture_status、texture_issues、packed_images、already_packed_images；runner 根据具体资源警告给出明确成功信息。完成状态仍以 .blend 保存并重新打开验证、非覆盖发布成功为前提。不能把任何 Blender 退出或无网格的任务伪装为成功。

用户允许在名称确实造成转换错误时调整转换副本中的对象/材质名称，必要时记录映射；原 .max 不保存。本次 Checker 属于缺少图片数据，不是非法名称，未做无意义改名或创建 C:\Checker 目录。

真实 Blender 回归：`blender --background --factory-startup --python-exit-code 1 --python tests/blender_pack_regression.py -- test-results/packing-regression.json`。它验证一个有效图像和一个实际参与材质的缺失引用能保存并重新打开；删除生成的测试 PNG 后，有效图片仍可从工程内读取。
