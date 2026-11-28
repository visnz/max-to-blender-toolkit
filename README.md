# Max to Blender Toolkit

Windows 本地转换队列，使用已有的 3ds Max、MaxToBlender 与 Blender。v0.3.2 在模型已导入后允许缺失贴图以警告继续保存；保留自动版本检测、Max 启动路径纠正和 RedHalo_M2B 配套文件识别。日常转换不需要 AI；不包含商用插件、模型或渲染器。

## 项目交接（2026-11-28）

- [项目技术文档](docs/PROJECT.md)：模块、执行流程、配置、数据格式与兼容边界。
- [开发、测试和发布](docs/BUILD_RELEASE.md)：环境搭建、构建命令、验收和发布入口。
- [项目交接说明](docs/HANDOVER.md)：接手步骤、历史验证、故障排查和后续边界。
- [维护约定](docs/MAINTENANCE.md)、[试错记录](docs/EXPERIMENTS.md)、[验证记录](docs/VALIDATION.md)。

仓库只保存源码：`dist/`、`build/`、虚拟环境、本机设置、日志和模型都由 .gitignore 排除，克隆后需按下方命令自行构建 EXE。正式程序入口固定为本仓库构建出的 `dist/MaxToBlenderQueue.exe`，不要混用其他目录的旧 EXE；二进制分发走 GitHub Releases，不进入 Git 历史。

## 使用

运行 `dist/MaxToBlenderQueue.exe`。拖入多个文件/文件夹，或通过按钮和多行路径添加任务，再点击“开始队列”。

- `.blend` 默认直接保存在源 `.max` 旁；已有同名文件时另存 `_02`、`_03`。
- 多任务串行处理，可暂停后续、取消当前、重新排队、移除记录。
- 完成后**不会自动启动 Blender**。只有点击“打开工程 / 打开 Blender”才启动。
- 行内文件夹图标打开源或结果所在目录；详情区显示预览、警告和运行日志。
- 队列自动保存。重开程序后，未完成任务标为中断，不自动重试。
- 设置、队列保存在 `%LOCALAPPDATA%/MaxToBlenderQueue/`。不修改 Blender 默认首选项。
- “测试 / 日志”查看版本、插件和最近运行阶段，一键导出诊断 ZIP 发回维护者。参见 [同事测试说明](docs/TESTING.md)。

详见 [使用说明](docs/USER_GUIDE.md)。

## 开发与构建

使用带 Tk 的 Windows Python 3.11+，推荐 Python 3.13。

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-build.txt
.\.venv\Scripts\python -m pip install -e .
.\.venv\Scripts\python -m max_to_blender
.\.venv\Scripts\python -m unittest discover -s tests -v
.\tools\build.ps1 -Python .\.venv\Scripts\python.exe
```

CLI 也使用同一个转换引擎，默认不打开 Blender：

```powershell
python -m max_to_blender convert 'E:\资产部\3d66\616361102'
```

## 项目结构

- `src/max_to_blender/`：Python 队列界面、持久化与转换引擎。
- `runtime/`：在 Max/Blender 内运行的脚本与兼容修复，随 EXE 打包。
- `skills/max-to-blender/`：独立维护的 Codex 技能，仅保留指导，不复制应用脚本。
- `docs/`：使用、维护、实际试错记录与验证证据。
- `tests/`：覆盖输出保护、队列恢复、源文件识别与取消行为。
- `tools/`：构建和技能安装入口。
- `dist/`、`build/`：构建产物，不进入 Git。

本项目以 GNU GPL v3 发布，见 [LICENSE](LICENSE)；商用 MaxToBlender、Autodesk、Blender 及构建依赖仍遵循各自许可。分发环境需要合法可用的本机软件与插件，仓库不包含这些第三方组件。
