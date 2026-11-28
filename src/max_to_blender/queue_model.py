from dataclasses import dataclass, asdict, field
from pathlib import Path
import json
import uuid
from .paths import write_json

ACTIVE = {'starting', 'loading', 'exporting', 'importing', 'verifying', 'waiting', 'cancelling'}
TERMINAL = {'complete', 'warning', 'failed', 'cancelled', 'interrupted'}
LABELS = {'pending':'等待中','starting':'启动 Max','loading':'加载场景','exporting':'导出中','importing':'导入 Blender',
          'verifying':'保存与验证','waiting':'查看 Max 提示','complete':'已完成','warning':'完成 · 有警告',
          'failed':'失败','cancelled':'已取消','interrupted':'上次被中断','cancelling':'正在取消'}

@dataclass
class Job:
    source: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: str = 'pending'
    message: str = ''
    output: str = ''
    job_dir: str = ''
    warnings: list = field(default_factory=list)
    seconds: float = 0
    started: float = 0

class QueueStore:
    def __init__(self, path):
        self.path = Path(path)
        self.jobs = []

    def load(self):
        if not self.path.exists():
            return
        data = json.loads(self.path.read_text(encoding='utf-8'))
        if data.get('version') != 1:
            raise ValueError('不支持的队列文件版本')
        self.jobs = [Job(**row) for row in data['jobs']]
        for job in self.jobs:
            if job.status in ACTIVE:
                job.status = 'interrupted'
                job.message = '上次程序退出时尚未完成；可重新排队。'

    def save(self):
        write_json(self.path, {'version':1,'jobs':[asdict(j) for j in self.jobs]})

    def add(self, paths, allow_duplicate=False):
        seen = {str(Path(j.source).resolve()).casefold() for j in self.jobs}
        added = []
        for path in paths:
            path = str(Path(path).resolve())
            if allow_duplicate or path.casefold() not in seen:
                job = Job(path)
                self.jobs.append(job)
                added.append(job)
                seen.add(path.casefold())
        self.save()
        return added

    def pending(self):
        return next((job for job in self.jobs if job.status == 'pending'), None)

    def move(self, job_id, offset):
        index = next(i for i,j in enumerate(self.jobs) if j.id == job_id)
        other = index+offset
        if 0 <= other < len(self.jobs) and self.jobs[index].status not in ACTIVE and self.jobs[other].status not in ACTIVE:
            self.jobs[index], self.jobs[other] = self.jobs[other], self.jobs[index]
            self.save()

    def remove(self, ids):
        # Queue metadata only. Never delete source, outputs, or logs.
        self.jobs = [j for j in self.jobs if j.id not in ids or j.status in ACTIVE]
        self.save()
