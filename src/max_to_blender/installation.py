"""Bounded, read-only discovery of installed applications and their matching addons."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import os
import ntpath
from pathlib import Path
import re
import subprocess


def version_key(value):
    return tuple(int(x) for x in re.findall(r'\d+', str(value))[:3])


def path_key(value):
    return ntpath.normcase(ntpath.normpath(str(value).strip().strip('"'))) if value else ''


def same_path(left, right):
    return bool(left and right) and path_key(left) == path_key(right)


def resolve_max_batch(value):
    path = Path(str(value).strip().strip('"'))
    if path.name.casefold() == '3dsmax.exe':
        batch = path.with_name('3dsmaxbatch.exe')
        if not batch.is_file():
            raise ValueError('选择的是普通 Max，但同目录没有 3dsmaxbatch.exe。请指定可用的批处理程序。')
        return str(batch)
    if path.name.casefold() != '3dsmaxbatch.exe':
        raise ValueError('Max 程序必须是 3dsmaxbatch.exe；也可选择 3dsmax.exe 自动匹配同目录的批处理程序。')
    return str(path)


def normalize_config(config, strict=False):
    result = dict(config)
    for key in ('max_batch', 'max_plugin', 'blender', 'blender_plugin', 'bridge', 'output'):
        if result.get(key):
            result[key] = str(Path(str(result[key]).strip().strip('"')))
    if result.get('max_batch'):
        try:
            result['max_batch'] = resolve_max_batch(result['max_batch'])
        except ValueError:
            if strict:
                raise
    return result


def bundled_max_plugin(plugin):
    """The observed RedHalo layout bundles its exporter beside __init__.py."""
    if not plugin:
        return ''
    path = Path(plugin)
    if re.sub('[^a-z0-9]', '', path.parent.name.casefold()) == 'redhalom2b':
        exporter = path.parent / 'export.mse'
        if path.is_file() and exporter.is_file():
            return str(exporter)
    return ''


def max_rows_for_plugin(rows, blender_plugin, force=False):
    bundled = bundled_max_plugin(blender_plugin)
    result = []
    for original in rows:
        row = dict(original)
        native = row.get('native_plugin', row['plugin'])
        manual = row.get('manual_plugin', '')
        row['plugin'] = (bundled or manual or native) if force else (manual or bundled or native)
        row['error'] = '' if row['plugin'] else '未找到 Max 导出插件'
        row['note'] = 'RedHalo 配套 export.mse，转换接口待实测。' if bundled and same_path(row['plugin'], bundled) else ''
        result.append(row)
    return result


def children(path):
    try:
        return list(Path(path).iterdir())
    except OSError:
        return []


def blender_version(executable):
    flags = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    result = subprocess.run([str(executable), '--version'], capture_output=True,
                            timeout=10, **flags)
    output = result.stdout.decode('utf-8', errors='replace')
    match = re.search(r'^Blender\s+(\d+\.\d+(?:\.\d+)?)', output, re.M)
    if result.returncode or not match:
        raise RuntimeError(f'无法读取 Blender 版本（退出码 {result.returncode}）：{output[:300]}')
    return match.group(1)


def blender_plugins(executable, version):
    profile = '.'.join(str(x) for x in version_key(version)[:2])
    install = Path(executable).parent
    bases = [Path(os.environ.get('APPDATA', str(Path.home()))) / 'Blender Foundation/Blender' / profile,
             install / profile, install / 'portable']
    roots = []
    for base in bases:
        roots.extend([base / 'scripts/addons', base / 'scripts/addons_core'])
        roots.extend(p for p in children(base / 'extensions') if p.is_dir())
    if os.environ.get('BLENDER_USER_SCRIPTS'):
        roots.append(Path(os.environ['BLENDER_USER_SCRIPTS']) / 'addons')
    found = []
    for root in roots:
        for entry in children(root):
            name = re.sub('[^a-z0-9]', '', entry.stem.casefold())
            if 'maxtoblender' not in name and 'max2blender' not in name and name != 'redhalom2b':
                continue
            candidate = entry / '__init__.py' if entry.is_dir() else entry
            if candidate.is_file() and candidate.suffix == '.py':
                found.append(str(candidate))
    return list(dict.fromkeys(found))


def max_plugins(executable, version):
    base = Path(executable).parent
    roots = [base / 'scripts', base / 'plugins']
    user = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'Autodesk/3dsMax'
    for profile in children(user):
        if str(version) in profile.name:
            roots.extend(locale / 'scripts' for locale in children(profile) if locale.is_dir())
    found = []
    for root in roots:
        # Plugin root or one vendor folder deep, including startup scripts.
        for parent in [root, root / 'Startup']:
            for folder in [parent] + [p for p in children(parent) if p.is_dir()]:
                found.extend(str(p) for p in children(folder)
                             if p.is_file() and p.name.casefold() == 'maxtoblender.mse')
    return list(dict.fromkeys(found))


def registered_installs(notes):
    """Only read installation metadata for the two requested applications."""
    if os.name != 'nt':
        return []
    import winreg
    found = []
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall',
                                    0, winreg.KEY_READ | view) as root:
                    for index in range(winreg.QueryInfoKey(root)[0]):
                        try:
                            with winreg.OpenKey(root, winreg.EnumKey(root, index)) as key:
                                name = str(winreg.QueryValueEx(key, 'DisplayName')[0])
                                if not re.search(r'(^Blender\b|\b3ds Max\s+20\d\d\b)', name, re.I):
                                    continue
                                for field in ('InstallLocation', 'DisplayIcon'):
                                    try:
                                        value = str(winreg.QueryValueEx(key, field)[0]).strip()
                                        if field == 'DisplayIcon':
                                            value = re.sub(r',-?\d+$', '', value).strip('"')
                                        if value:
                                            found.append((name, Path(os.path.expandvars(value.strip('"')))))
                                    except OSError:
                                        pass
                        except OSError:
                            continue
            except OSError as error:
                notes.append('安装注册表分支不可用：' + str(error))
    return found


def candidate_paths(config, notes):
    maxes, blenders = set(), set()
    roots = {Path(os.environ.get('ProgramFiles', r'C:\Program Files')),
             Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)'))}
    for root in roots:
        maxes.update(p / '3dsmaxbatch.exe' for p in children(root / 'Autodesk')
                     if p.is_dir() and p.name.casefold().startswith('3ds max'))
        blenders.update(p / 'blender.exe' for p in children(root / 'Blender Foundation') if p.is_dir())
    steam_roots = {root / 'Steam' for root in roots}
    if os.name == 'nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam') as key:
                steam_roots.add(Path(winreg.QueryValueEx(key, 'SteamPath')[0]))
        except OSError:
            pass
    for steam in list(steam_roots):
        try:
            content = (steam / 'steamapps/libraryfolders.vdf').read_text(encoding='utf-8')
            steam_roots.update(Path(p.replace('\\\\', '\\')) for p in re.findall(r'"path"\s+"([^"]+)"', content))
        except OSError:
            pass
    blenders.update(p / 'steamapps/common/Blender/blender.exe' for p in steam_roots)
    for name, path in registered_installs(notes):
        directory = path.parent if path.suffix.lower() == '.exe' else path
        (blenders if 'blender' in name.casefold() else maxes).add(
            directory / ('blender.exe' if 'blender' in name.casefold() else '3dsmaxbatch.exe'))
    for key, target in (('max_batch', maxes), ('blender', blenders)):
        if config.get(key):
            try:
                target.add(Path(resolve_max_batch(config[key]) if key == 'max_batch' else config[key]))
            except ValueError as error:
                notes.append(str(error))
    def existing(paths):
        return sorted({str(p.resolve()) for p in paths if p.is_file()}, key=str.casefold)
    return existing(maxes), existing(blenders)


def scan_installations(config=None):
    original = config or {}
    config = normalize_config(original)
    notes = []
    if original.get('max_batch') and not same_path(original['max_batch'], config['max_batch']):
        notes.append('已将普通 Max 改为同目录的批处理程序：' + config['max_batch'])
    max_paths, blender_paths = candidate_paths(config, notes)
    maxes = []
    for executable in max_paths:
        match = re.search(r'20\d\d', executable)
        version = match.group() if match else '0'
        plugins = max_plugins(executable, version)
        native = next(iter(plugins), '')
        manual = config['max_plugin'] if same_path(executable, config.get('max_batch')) and Path(config.get('max_plugin', '')).is_file() else ''
        maxes.append(dict(executable=executable, version=version, plugin=manual or native,
                          native_plugin=native, manual_plugin=manual,
                          plugins=plugins, error='' if manual or native else '未找到 Max 导出插件'))
    def inspect(executable):
        row = dict(executable=executable, version='', plugin='', plugins=[], error='')
        try:
            row['version'] = blender_version(executable)
            plugins = blender_plugins(executable, row['version'])
            if same_path(executable, config.get('blender')) and Path(config.get('blender_plugin', '')).is_file():
                plugins.insert(0, config['blender_plugin'])
            row.update(plugins=plugins, plugin=next(iter(plugins), ''))
            if re.sub('[^a-z0-9]', '', Path(row['plugin']).parent.name.casefold()) == 'redhalom2b':
                row['note'] = '已识别 RedHalo_M2B；转换接口待实测。'
            if not plugins:
                row['error'] = '此版本未找到 MaxToBlender 插件'
        except Exception as error:
            row['error'] = str(error)
        return row
    with ThreadPoolExecutor(max_workers=4) as pool:
        blenders = list(pool.map(inspect, blender_paths))
    for rows in (maxes, blenders):
        rows.sort(key=lambda r: version_key(r['version']), reverse=True)
    available = [r for r in blenders if r['plugin'] and not r['error']]
    selected = next((r for r in available if same_path(r['executable'], config.get('blender'))), next(iter(available), None))
    maxes = max_rows_for_plugin(maxes, selected['plugin'] if selected else '')
    return dict(scanned_at=datetime.now().astimezone().isoformat(), max=maxes, blender=blenders,
                notes=notes, scope='常用安装目录、卸载注册表、Steam 库和当前手动路径；不扫描整盘。')


def apply_recommendations(config, scan, force=False):
    result = normalize_config(config)
    # Choose Blender first so a bundled exporter comes from the same addon package.
    for kind, exe_key, plugin_key in (('blender', 'blender', 'blender_plugin'), ('max', 'max_batch', 'max_plugin')):
        if not force and Path(result.get(exe_key, '')).is_file() and Path(result.get(plugin_key, '')).is_file():
            continue
        rows = max_rows_for_plugin(scan[kind], result.get('blender_plugin', ''), force) if kind == 'max' else scan[kind]
        eligible = [r for r in rows if r['plugin'] and not r['error']]
        if eligible:
            best = max(eligible, key=lambda r: version_key(r['version']))
            # A manually selected executable with a blank addon uses its own addon first.
            same = next((r for r in eligible if same_path(r['executable'], result.get(exe_key))), None)
            selected = same if same and not force else best
            result.update({exe_key: selected['executable'], plugin_key: selected['plugin']})
    return result
