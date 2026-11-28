"""Conversion engine shared by the CLI and the GUI's worker thread."""
import contextlib
import json
import os
from pathlib import Path
import subprocess
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from .paths import resource_root, write_json
from .diagnostics import Attempt, file_info
from .installation import blender_version, blender_plugins, normalize_config

class Cancelled(Exception):
    pass

def read_text(path):
    try:
        data = Path(path).read_bytes()
        if data.startswith((b'\xff\xfe',b'\xfe\xff')):
            return data.decode('utf-16',errors='replace')
        sample=data[:512]
        if sample and sample.count(b'\x00') > len(sample)//4:
            encoding='utf-16-le' if sample[1::2].count(0) >= sample[0::2].count(0) else 'utf-16-be'
            return data.decode(encoding,errors='replace')
        return data.decode('utf-8-sig',errors='replace').replace('\x00','')
    except OSError:
        return ''

def hidden_options():
    return {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {}

def start_process(args, log):
    return subprocess.Popen([str(a) for a in args], stdout=log, stderr=subprocess.STDOUT, **hidden_options())

def stop_owned_tree(proc):
    if proc is None or proc.poll() is not None:
        return
    if os.name=='nt':
        subprocess.run(['taskkill','/PID',str(proc.pid),'/T','/F'],capture_output=True,**hidden_options())
    else:
        proc.terminate()
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()

@contextlib.contextmanager
def file_lock(path):
    import msvcrt
    path = Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    handle = path.open('a+b')
    handle.seek(0,2)
    if not handle.tell():
        handle.write(b'0'); handle.flush()
    handle.seek(0)
    try:
        msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:
        handle.close()
        raise RuntimeError('另一个实例正在使用此队列或中转目录，请先结束它。')
    try:
        yield
    finally:
        handle.seek(0)
        msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
        handle.close()

def discover(sources, recursive=False):
    found = []
    for value in sources:
        source = Path(str(value).strip().strip('"')).resolve()
        if source.is_file() and source.suffix.lower()=='.max':
            found.append(source)
        elif source.is_dir():
            candidates = source.rglob('*') if recursive else source.iterdir()
            found.extend(p for p in candidates if p.is_file() and p.suffix.lower()=='.max')
        else:
            raise ValueError(f'不是 Max 文件或文件夹：{source}')
    return sorted(set(found),key=lambda p:str(p).casefold())

def find_plugin(config):
    if config.get('blender_plugin'):
        path = Path(config['blender_plugin'])
        if path.is_file():
            return path
        raise RuntimeError(f'MaxToBlender 插件不存在：{path}')
    plugins = blender_plugins(config['blender'], blender_version(config['blender']))
    if plugins:
        return Path(plugins[0])
    raise RuntimeError('未找到 Blender 端 MaxToBlender，请在设置中指定 __init__.py。')

def validate_config(config):
    config = normalize_config(config, strict=True)
    for key in ('max_batch','max_plugin','blender'):
        if not Path(config.get(key,'')).is_file():
            raise RuntimeError(f'{key} 程序或插件未找到：{config.get(key) or "尚未设置"}。请使用“测试 / 日志”重新检测，或在设置中指定路径。')
    find_plugin(config)
    if int(config['timeout_seconds']) < 10:
        raise ValueError('超时需至少 10 秒。')
    return config


def max_stage_name(log):
    """Only script-written markers prove that scene loading has begun."""
    markers = {line.split(' | ', 1)[0].split(' ', 1)[0] for line in log.splitlines()}
    if markers & {'EXPORT_BEGIN', 'EXPORT_RETURNED'}:
        return 'max.export'
    if markers & {'LOADED', 'PLUGIN_BEGIN', 'PLUGIN_READY'}:
        return 'max.plugin'
    if 'LOAD_BEGIN' in markers:
        return 'max.load'
    if 'SCRIPT_BEGIN' in markers:
        return 'max.script'
    return 'max.start'

def fresh_exports(bridge, started_ns, source):
    paths = [Path(bridge)/'3dm2b.fbx',Path(bridge)/'3dm2b.xml']
    try:
        stats = [p.stat() for p in paths]
        if any(s.st_size<64 or s.st_mtime_ns<started_ns for s in stats):
            return None
        project = ET.parse(paths[1]).find('./rsettings/projectname')
        if project is None or project.get('name','').casefold()!=source.name.casefold():
            return None
        with paths[0].open('rb') as stream:
            if not stream.read(23).startswith(b'Kaydara FBX Binary'):
                return None
        return tuple((s.st_size,s.st_mtime_ns) for s in stats)
    except (OSError,ET.ParseError):
        return None

def allocate_job(source, output=''):
    # Final blend lives directly beside the .max unless a custom root is requested.
    base = Path(output).resolve() if output else source.parent
    job = base/'.max-to-blender'/f'{source.stem}_{time.strftime("%Y%m%d-%H%M%S")}_{uuid.uuid4().hex[:6]}'
    job.mkdir(parents=True)
    return base,job

def publish_blend(staged, base, stem):
    serial = 1
    while True:
        suffix = '' if serial==1 else f'_{serial:02d}'
        target = base/(stem+suffix+'.blend')
        # Windows rename is atomic and refuses to replace an existing target.
        if target.exists():
            serial += 1
            continue
        try:
            os.rename(staged,target)
            return target
        except FileExistsError:
            serial += 1

def collect_warnings(result, logs):
    warnings = list(result.get('warnings',[]))
    reported = {row.get('path') for row in result.get('texture_issues',[])}
    warnings.extend('缺失素材：'+s for s in result.get('missing_assets',[]) if s not in reported)
    warnings.extend('未自动修正：'+s for s in result.get('skipped_group_corrections',[]))
    for name in ('max-console.log','max-listener.log','max-system.log'):
        for line in read_text(logs/name).splitlines():
            if 'Missing dll:' in line:
                warnings.append('缺失 Max 插件：'+line.split('Missing dll:',1)[1].strip())
    return list(dict.fromkeys(warnings))


def completion_message(result):
    if result.get('texture_issues') or result.get('missing_assets'):
        return '模型已导入并保存；部分贴图缺失或未打包，详见警告。'
    if result.get('warnings'):
        return '模型已导入并保存；有其他警告，详见详情。'
    return '模型已导入并保存。'

def convert_one(source, config, event=None, cancel=None):
    source = Path(source).resolve()
    event = event or (lambda **kwargs: None)
    cancel = cancel or threading.Event()
    config = dict(config)
    trace = Attempt(source, config)
    try:
        original_config = dict(config)
        config = validate_config(config)
        adjustments = {k: {'from':original_config.get(k), 'to':v} for k,v in config.items() if original_config.get(k) != v}
        if adjustments:
            trace.record('config_adjusted', changes=adjustments)
        trace.data['settings'].update({k:config[k] for k in trace.data['settings']})
        config['blender_plugin'] = str(find_plugin(config))
        trace.data['settings']['blender_plugin'] = config['blender_plugin']
        trace.data['files'] = {key:file_info(config[key], hash_small=True) for key in ('max_batch','max_plugin','blender','blender_plugin')}
        trace.data['runtime'] = {p.name:file_info(p, hash_small=True) for p in (resource_root()/'runtime').iterdir() if p.is_file()}
        trace.data['blender_version'] = blender_version(config['blender'])
        if not source.is_file() or source.suffix.lower()!='.max':
            raise ValueError(f'源文件不存在：{source}')
        trace.stage('bridge_lock')
        with file_lock(Path(config['bridge'])/'.maxtoblender-runner.lock'):
            result = _convert_locked(source,config,event,cancel,trace)
        trace.finish(result['status'])
        return result
    except BaseException as error:
        trace.finish('cancelled' if isinstance(error,(Cancelled,KeyboardInterrupt)) else 'failed', error)
        error.failed_stage=trace.current
        event(message=f'阶段：{trace.current}；{error}')
        raise

def _convert_locked(source,config,event,cancel,trace=None):
    trace = trace or Attempt(source, config)
    trace.stage('prepare_job')
    base,job = allocate_job(source,config.get('output',''))
    trace.data['job_dir'] = str(job); trace.save()
    logs = job/'_logs'; logs.mkdir()
    event(job_dir=str(job))
    source_stat = source.stat()
    report = {'source':str(source),'status':'running','output_directory':str(base),'job_directory':str(job)}
    write_json(job/'status.json',report)
    task = {'source':str(source),'output':str(job),'bridge':config['bridge'],
            'blender_plugin':str(find_plugin(config)),'fix_group_offsets':config['fix_group_offsets'],
            'keep_raw':config.get('keep_raw',False),'preview':config.get('preview',True)}
    job_config = logs/'job.json'; write_json(job_config,task)
    runtime = resource_root()/'runtime'
    text = (runtime/'export.ms').read_text(encoding='utf-8')
    for key,value in {'SOURCE':source,'PLUGIN':config['max_plugin'],'BRIDGE':config['bridge'],
                      'STAGE_LOG':logs/'max-stage.log','DIALOG_LOG':logs/'max-dialogs.log'}.items():
        if '"' in str(value) or '\n' in str(value):
            raise ValueError('路径含有不支持的字符')
        text = text.replace('@@'+key+'@@',str(value))
    export_script = logs/'export.ms'; export_script.write_text(text,encoding='utf-8-sig')
    max_proc = blender_proc = None
    began = time.monotonic(); started_ns = time.time_ns()
    def check():
        if cancel.is_set():
            raise Cancelled('已取消当前转换；源文件未保存。')
        if time.monotonic()-began>config['timeout_seconds']:
            raise TimeoutError('转换超时。请查看 Max 弹窗及日志；未知提示不会自动确认。')
    try:
        check()
        trace.stage('max.start')
        with (logs/'max-console.log').open('wb') as max_log:
            max_proc = start_process([config['max_batch'],export_script,'-listenerlog',logs/'max-listener.log','-log',logs/'max-system.log'],max_log)
            trace.record('process_start', application='max', pid=max_proc.pid, executable=config['max_batch'])
            event(status='starting',message='启动 Max 批处理，等待转换脚本开始执行。')
            prior=None; stable=0; stage_seen=''; dialog_seen=''
            while True:
                check()
                stage=read_text(logs/'max-stage.log').strip()
                if stage!=stage_seen:
                    trace.record('max_stage', text=stage)
                    phase = max_stage_name(stage)
                    trace.stage(phase)
                    if phase == 'max.export':
                        event(status='exporting',message='MaxToBlender Auto-Export')
                    elif phase == 'max.plugin':
                        event(message='场景已加载，准备导出。')
                    elif phase == 'max.load':
                        event(status='loading',message='转换脚本已执行，正在加载源场景。')
                    elif phase == 'max.script':
                        event(status='starting',message='转换脚本已执行，正在准备加载场景。')
                    stage_seen=stage
                if any(line.startswith('ERROR ') for line in stage.splitlines()):
                    raise RuntimeError(stage.splitlines()[-1])
                dialogs=read_text(logs/'max-dialogs.log').strip()
                if dialogs!=dialog_seen:
                    import re
                    additions=dialogs[len(dialog_seen):] if dialogs.startswith(dialog_seen) else dialogs
                    trace.record('max_dialog', text=additions)
                    for title in re.findall(r'DIALOG title=\[(.*?)\]',additions):
                        if not any(s in title.lower() for s in ('toolbar','maxtoblender','export complete','v-ray warning')):
                            event(status='waiting',message='请查看 Max 提示：'+title)
                    dialog_seen=dialogs
                signature=fresh_exports(config['bridge'],started_ns,source)
                stable=stable+1 if signature and signature==prior else 0; prior=signature
                if signature and stable>=3:
                    trace.record('export_ready', files=signature)
                    break
                if max_proc.poll() is not None and not signature:
                    trace.record('process_exit', application='max', code=max_proc.returncode)
                    if trace.current == 'max.start':
                        raise RuntimeError(f'Max 在转换脚本启动前退出（{max_proc.returncode}）。请导出诊断包检查 Max 启动日志。')
                    raise RuntimeError(f'Max 已退出（{max_proc.returncode}），未生成本次导出。')
                cancel.wait(1)
            event(status='importing',message='Blender Auto-Import、兼容修复和素材打包。')
            trace.stage('blender.start')
            with (logs/'blender.log').open('wb') as blender_log:
                blender_proc=start_process([config['blender'],'--background','--factory-startup','--python-exit-code','1',
                    '--python',runtime/'import_scene.py','--',job_config],blender_log)
                trace.record('process_start', application='blender', pid=blender_proc.pid, executable=config['blender'])
                def track_blender():
                    try:
                        phase=json.loads((logs/'blender-phase.json').read_text(encoding='utf-8'))
                        trace.stage(phase.get('failed_stage') or phase['stage'])
                    except (OSError,ValueError,KeyError):
                        pass
                verifying=False
                geometry_ready=False
                while blender_proc.poll() is None:
                    track_blender()
                    check()
                    if not geometry_ready and trace.current in {'blender.frame','blender.pack_images','blender.save','blender.reopen_verify'}:
                        event(message='模型已导入，正在处理贴图并保存工程。'); geometry_ready=True
                    if not verifying and 'SAVE_AND_VERIFY' in read_text(logs/'blender.log'):
                        event(status='verifying',message='保存工程、重新打开验证并生成预览。'); verifying=True
                    cancel.wait(0.5)
                track_blender()
                trace.record('process_exit', application='blender', code=blender_proc.returncode)
                if blender_proc.returncode:
                    raise RuntimeError(f'Blender 失败（{blender_proc.returncode}），阶段 {trace.current}。可在“测试 / 日志”导出诊断包。')
            check()
            trace.stage('verify_result')
            result=json.loads((job/'report.json').read_text(encoding='utf-8'))
            if not result.get('reopen_verified'):
                raise RuntimeError('保存后的工程尚未通过重新打开验证。')
            now=source.stat()
            if (now.st_size,now.st_mtime_ns)!=(source_stat.st_size,source_stat.st_mtime_ns):
                raise RuntimeError('转换期间源文件发生变化，请检查后重新排队。')
            trace.stage('publish_blend')
            target=publish_blend(Path(result['blend_file']),base,source.stem)
            result['blend_file']=str(target)
            result['warnings']=collect_warnings(result,logs)
            result['seconds']=round(time.monotonic()-began,1)
            result['message']=completion_message(result)
            write_json(job/'report.json',result)
            state='warning' if result['warnings'] else 'complete'
            report.update(result); report['status']=state
            write_json(job/'status.json',report)
            event(status=state,message=result['message'],output=str(target),warnings=result['warnings'],seconds=result['seconds'])
            return report
    except BaseException as error:
        state='cancelled' if isinstance(error,(Cancelled,KeyboardInterrupt)) else 'failed'
        report.update(status=state,error=str(error),failed_stage=trace.current,seconds=round(time.monotonic()-began,1))
        write_json(job/'status.json',report)
        raise
    finally:
        trace.record('cleanup_begin')
        stop_owned_tree(blender_proc)
        stop_owned_tree(max_proc)
        trace.record('cleanup_end', max_exit=max_proc.poll() if max_proc else None,
                     blender_exit=blender_proc.poll() if blender_proc else None)

def open_blender(config, blend, job_dir):
    # Only called by explicit user action, never by convert_one or the queue scheduler.
    return subprocess.Popen([config['blender'],'--factory-startup',str(blend),'--python',
                             str(resource_root()/'runtime/open_result.py'),'--',str(Path(job_dir)/'_logs/job.json')])
