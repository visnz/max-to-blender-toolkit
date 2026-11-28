"""Local diagnostic records and an explicit, asset-free ZIP export."""
from datetime import datetime
import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import platform
import sys
import threading
import time
import traceback
import uuid
import zipfile
from . import __version__
from .paths import resource_root, state_root, write_json

CONFIG_KEYS = ('max_batch', 'max_plugin', 'blender', 'blender_plugin', 'bridge', 'timeout_seconds',
               'fix_group_offsets', 'output', 'recursive', 'preview', 'keep_raw')
JOB_FILES = ('status.json', 'report.json', '_logs/job.json', '_logs/export.ms',
             '_logs/max-stage.log', '_logs/max-dialogs.log', '_logs/max-console.log',
             '_logs/max-listener.log', '_logs/max-system.log', '_logs/blender.log',
             '_logs/blender-stages.jsonl', '_logs/blender-phase.json')


def stamp():
    return datetime.now().astimezone().isoformat(timespec='milliseconds')


def environment():
    return dict(app_version=__version__, python=sys.version, windows=platform.platform(),
                machine=platform.machine(), frozen=bool(getattr(sys, 'frozen', False)),
                executable=sys.executable)


def setup_logging(root):
    folder = Path(root) / 'diagnostics'
    folder.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger('max_to_blender')
    logger.setLevel(logging.INFO)
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)
    handler = RotatingFileHandler(folder / 'app.log', maxBytes=4*1024*1024, backupCount=3, encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s [%(threadName)s] %(message)s'))
    logger.addHandler(handler)
    logger.info('SESSION_START %s', json.dumps(environment(), ensure_ascii=False))
    return logger


def file_info(path, hash_small=False):
    if not path:
        return {'path': '', 'exists': False}
    p = Path(path)
    data = {'path': str(p)}
    try:
        stat = p.stat()
        data.update(exists=True, bytes=stat.st_size, mtime_ns=stat.st_mtime_ns)
        if hash_small and p.is_file() and stat.st_size <= 16*1024*1024:
            data['sha256'] = hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError as error:
        data.update(exists=False, error=str(error))
    return data


class Attempt:
    def __init__(self, source, config):
        root = Path(config.get('_state_dir') or state_root()) / 'diagnostics/attempts'
        root.mkdir(parents=True, exist_ok=True)
        self.id = time.strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:8]
        self.path = root / (self.id + '.json')
        self.events = root / (self.id + '.jsonl')
        self.began = time.monotonic()
        self.stage_began = self.began
        self.current = ''
        self.data = dict(attempt_id=self.id, started_at=stamp(), status='running', source=file_info(source),
                         environment=environment(), settings={k: config[k] for k in CONFIG_KEYS if k in config}, stages=[])
        self.stage('preflight')

    def record(self, event, **fields):
        row = dict(at=stamp(), elapsed=round(time.monotonic()-self.began, 3), event=event, **fields)
        with self.events.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(row, ensure_ascii=False, default=str) + '\n')

    def stage(self, name):
        if self.current == name:
            return
        if self.current:
            self.record('stage_end', stage=self.current, seconds=round(time.monotonic()-self.stage_began, 3))
        self.current = name
        self.stage_began = time.monotonic()
        self.data.update(stage=name)
        self.data['stages'].append({'stage': name, 'at': stamp()})
        self.record('stage_begin', stage=name)
        self.save()

    def save(self):
        write_json(self.path, self.data)

    def finish(self, status, error=None):
        self.data.update(status=status, finished_at=stamp(), seconds=round(time.monotonic()-self.began, 3))
        if error:
            self.data.update(error=str(error), failed_stage=self.current, traceback=traceback.format_exc())
        self.record('attempt_end', status=status, stage=self.current, error=str(error) if error else '',
                    stage_seconds=round(time.monotonic()-self.stage_began, 3))
        self.save()


def export_bundle(destination, storage, settings, jobs):
    storage = Path(storage)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + '.' + uuid.uuid4().hex[:8] + '.tmp')
    manifest = dict(created_at=stamp(), files=[], omissions=[], limits='最近 50 次运行；每文件最多 8 MiB，文件总计最多 80 MiB；大文件保留末尾。')
    budget = 80*1024*1024
    job_dirs = {str(j['job_dir']) for j in jobs if j.get('job_dir')}
    attempts = sorted((storage / 'diagnostics/attempts').glob('*.json'), reverse=True)
    if len(attempts) > 50:
        manifest['omissions'].append(f'超过最近 50 次的运行记录：{len(attempts)-50} 次')
    with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED) as archive:
        def add(path, name):
            nonlocal budget
            p = Path(path)
            if not p.exists():
                return
            try:
                size = p.stat().st_size
                if budget <= 0:
                    manifest['omissions'].append(name + '：总大小达到上限')
                    return
                keep = min(size, 8*1024*1024, budget)
                with p.open('rb') as stream:
                    stream.seek(max(0, size-keep))
                    data = stream.read(keep)
                archive.writestr(name, data)
                budget -= len(data)
                manifest['files'].append(dict(name=name, original_bytes=size, included_bytes=len(data),
                                              truncated=size > len(data)))
            except OSError as error:
                manifest['omissions'].append(name + '：' + str(error))
        archive.writestr('environment.json', json.dumps(environment(), ensure_ascii=False, indent=2))
        archive.writestr('settings.json', json.dumps({k: settings.get(k) for k in CONFIG_KEYS}, ensure_ascii=False, indent=2))
        archive.writestr('queue.json', json.dumps(jobs, ensure_ascii=False, indent=2))
        add(storage / 'discovery.json', 'discovery.json')
        for path in sorted((storage / 'diagnostics').glob('app.log*')):
            add(path, 'application/' + path.name)
        for path in attempts[:50]:
            add(path, 'attempts/' + path.name)
            add(path.with_suffix('.jsonl'), 'attempts/' + path.with_suffix('.jsonl').name)
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
                if data.get('job_dir'):
                    job_dirs.add(data['job_dir'])
            except (OSError, ValueError):
                pass
        index = {}
        for number, directory in enumerate(sorted(job_dirs), 1):
            index[str(number)] = directory
            for name in JOB_FILES:
                add(Path(directory) / name, f'jobs/{number}/{name}')
        archive.writestr('job-index.json', json.dumps(index, ensure_ascii=False, indent=2))
        archive.writestr('README.txt', '诊断包包含本机路径、软件版本、队列、阶段、警告、错误堆栈及运行日志。\n未收集模型、FBX、贴图、插件本体、环境变量全集或许可文件。\n先看 attempts/*.json 的 failed_stage / traceback，再看对应 jobs/ 日志。\nmanifest.json 标明截断和遗漏；导出运行中的任务时，记录截至导出时刻。\n')
        archive.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
    os.replace(temporary, destination)
    logging.getLogger('max_to_blender').info('DIAGNOSTICS_EXPORTED %s', destination)
    return str(destination)
