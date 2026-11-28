# 开发、测试和发布

更新日期：2026-11-28。以下 PowerShell 命令从解压后的项目根目录执行；路径示例需替换为本机真实安装和已授权测试资产。

## 1. 建立环境

安装带 Tcl/Tk 的 Windows Python，建议沿用历史验证的 3.13 系列。源码采用 src 布局，开发使用 editable install；runtime 和默认配置位于项目根目录，不能只复制 Python 包目录，也不把普通 wheel 当成完整交付包。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.lock
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m tkinter
.\.venv\Scripts\python.exe -m max_to_blender --state-dir test-results\dev-state
```

第三条前一步锁定历史依赖版本，不能保证不同 Python/系统下产生相同二进制。依赖下载需要可用的软件包源；不需要安装 Max/Blender 才能运行纯 Python 单元测试。

## 2. 自动测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m max_to_blender --gui-smoke test-results\gui-source.json
```

v0.3.2 历史基线为 23 项单元测试。GUI smoke 需要可用 Windows 桌面和 Tk，覆盖拖放加载、诊断导出、状态警告及任务完成后不自动打开 Blender。它用隔离状态与模拟转换，不代替真实软件转换验收。

原生 Blender 的逐图打包回归：

```powershell
$blenderExe = 'C:\Program Files\Blender Foundation\Blender 5.1\blender.exe'
& $blenderExe --background --factory-startup --python-exit-code 1 --python tests\blender_pack_regression.py -- test-results\packing-regression.json
if ($LASTEXITCODE -ne 0) { throw 'Blender regression failed' }
```

该测试自己生成几何和图片，验证有效图片及缺失图片节点一起保存、删除测试源图后重开仍可使用内嵌数据。它不运行 Max 或商业插件。

## 3. 构建 EXE

```powershell
.\tools\build.ps1 -Python .\.venv\Scripts\python.exe
```

输出为 `dist\MaxToBlenderQueue.exe`。脚本会先安装 requirements-build.txt，再调用 PyInstaller。txt 固定直接依赖；未预装 lock 时，间接依赖会根据当时环境解析。要求尽量复用历史依赖时先安装 lock，并保存实际 pip freeze 输出。

当前构建为 onefile + windowed，包含 runtime、config.default.json、Tk 拖放资源、图标。不包含商业插件或模型。运行时 PyInstaller 会解压到临时 _MEI 目录，日志中的 _MEI 路径属于正常行为。

如需严格使用已经安装的依赖、不执行 build.ps1 的安装步骤，可直接运行其打包命令：

```powershell
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name MaxToBlenderQueue --paths src --add-data 'runtime;runtime' --add-data 'config.default.json;.' --collect-all tkinterdnd2 --icon assets/app.ico src/app_entry.py
```

不要在 EXE 正运行时覆盖它。构建前关闭本项目旧 EXE，或在另一份源码目录构建；无需关闭用户正常使用的 Blender。

## 4. 冻结程序验收

窗口版 EXE 不提供可靠的终端输出。用 Start-Process 等待退出，读取报告和诊断文件：

```powershell
$smoke = Start-Process '.\dist\MaxToBlenderQueue.exe' -ArgumentList '--gui-smoke test-results\gui-exe.json' -WindowStyle Hidden -Wait -PassThru
if ($smoke.ExitCode -ne 0) { throw 'Frozen GUI smoke failed' }
Get-Content test-results\gui-exe.json
```

真实转换配置可从本机 `%LOCALAPPDATA%\MaxToBlenderQueue\settings.json` 复制为 local.settings.json 后检查路径；不要提交这个本机文件。独立 state-dir 可避免修改日常队列。

```powershell
$run = Start-Process '.\dist\MaxToBlenderQueue.exe' -ArgumentList '--state-dir test-results\real-state convert "E:\测试资产\模型.max" --config local.settings.json --timeout 900' -WindowStyle Hidden -Wait -PassThru
if ($run.ExitCode -ne 0) { throw 'Real conversion failed; inspect attempts and native logs' }
$diag = Start-Process '.\dist\MaxToBlenderQueue.exe' -ArgumentList '--state-dir test-results\real-state diagnose --export test-results\diagnostics.zip' -WindowStyle Hidden -Wait -PassThru
if ($diag.ExitCode -ne 0) { throw 'Diagnostics export failed' }
```

核对：新建 .blend 位于源文件旁；已有结果未覆盖；report.reopen_verified=true；网格与预览符合测试资产；警告完整；源文件 SHA-256 前后相同；没有自动弹出 Blender。可恢复图片警告仍返回退出码 0，多文件 CLI 任一任务失败最终返回 1，其余任务继续尝试。

## 5. CLI 参考

```powershell
# 多输入、递归和自定义输出
.\.venv\Scripts\python.exe -m max_to_blender --state-dir test-results\cli-state convert 'E:\资产A' 'E:\资产B\模型.max' --recursive --output 'E:\转换结果' --config local.settings.json
# 可选开关：--no-preview、--no-group-fix、--timeout 秒数
# 检测并导出本地诊断
.\.venv\Scripts\python.exe -m max_to_blender diagnose --export test-results\diagnostics.zip
```

--state-dir、--gui-smoke 是全局参数，放在 convert/diagnose 前；--config 是 convert 专用。源码命令和 EXE 共用引擎，但 EXE 的 stdout 不适合做自动化协议。稳定读取 status/report/attempt 文件。

## 6. 发布约定

1. 在 `pyproject.toml` 和 `src/max_to_blender/__init__.py` 同步版本。只改文档不必升应用版本。
2. 按变更范围运行测试；修改原生转换逻辑必须增加对应真实资产验收。
3. 更新 VALIDATION.md，区分新验证与历史结果，记录环境、统计、警告和 EXE SHA-256。
4. 维护项目 `dist\MaxToBlenderQueue.exe` 为本机统一发布入口。分发包使用带版本号目录，并附同事测试说明。
5. 旧 EXE 或快捷方式可能仍指向 outputs 根目录等旧位置。核对标题版本、诊断中的 environment.executable / app_version 和 SHA-256；不能只看文件名。
6. 更新共享入口前先退出旧程序。不要同时提供多个无版本名称的“最新”副本；不要擅自结束用户任务。
7. 对外分发用 GitHub Releases：给对应提交打 tag（如 `v0.3.2`），上传 `MaxToBlenderQueue.exe` 和 SHA-256 文本。EXE 不提交到 Git，避免仓库膨胀和每次构建产生的二进制噪音。

最后经过真实资产验收的 0.3.2 EXE SHA-256：
`0de89463910a35a429013a4ab1baad993b4314afbb09748abc9cd8df0ca4e3e6`（原维护机构建）。

当前仓库首轮重建产物仅通过单元测试和源码/冻结 GUI smoke，尚未做真实转换验收，校验值见 VALIDATION.md 2026-11-28 一节。换机器或换 Python 构建出的 EXE 哈希必然不同，不能用哈希相同来判断“版本没更新”。

## 7. 仓库与清理

仓库只提交 src、runtime、tests、tools、assets、docs、skills，以及根目录配置和依赖清单。.gitignore 排除 dist、build、.git 之外的缓存、虚拟环境、egg-info、生成的 spec（`MaxToBlenderQueue.spec`、`/MaxToBlenderQueue.spec`）、本机设置、诊断包和模型文件。不要把图标 assets/app.ico 当作可删除的模型资源。

提交前用 `git status --short` 确认没有 .venv、dist、test-results、*.log 或本机 settings；这些一旦误提交会污染历史。资产旁的历史诊断记录属于用户数据，清理只针对工作区副本。
