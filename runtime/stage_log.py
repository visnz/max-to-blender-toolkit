"""Runs inside Blender, independently of the frozen application."""
from contextlib import contextmanager
from datetime import datetime
from functools import wraps
import json
import os
from pathlib import Path
import time
import traceback


class StageLog:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.failed = None
        self.stack = []

    def write(self, event, stage, **fields):
        row = dict(at=datetime.now().astimezone().isoformat(timespec='milliseconds'),
                   event=event, stage=stage, **fields)
        with (self.folder / 'blender-stages.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(row, ensure_ascii=False, default=str) + '\n')
        temporary = self.folder / 'blender-phase.tmp'
        temporary.write_text(json.dumps(dict(row, failed_stage=self.failed), ensure_ascii=False), encoding='utf-8')
        os.replace(temporary, self.folder / 'blender-phase.json')
        print('M2B_STAGE', json.dumps(row, ensure_ascii=False, default=str), flush=True)

    @contextmanager
    def phase(self, name, fatal=True):
        began = time.monotonic()
        self.stack.append(name)
        self.write('begin', name)
        try:
            yield
        except BaseException as error:
            if fatal and self.failed is None:
                self.failed = name
            self.write('error' if fatal else 'warning', name, seconds=round(time.monotonic()-began, 3),
                       error=str(error), traceback=traceback.format_exc())
            raise
        else:
            self.write('end', name, seconds=round(time.monotonic()-began, 3))
        finally:
            self.stack.pop()
            if self.stack and self.failed is None:
                self.write('resume', self.stack[-1])

    def instrument(self, module):
        for name, stage in {'importFile':'fbx_import', 'applyMats':'materials', 'applyWorld':'world',
                            'applySettings':'settings', 'applyLights':'lights', 'doCams':'cameras',
                            'cleanUp':'cleanup', 'loadXML':'xml_load', 'DoGlobalLights':'global_lights'}.items():
            function = getattr(module, name, None)
            if not callable(function):
                self.write('hook_unavailable', 'blender.' + stage, function=name)
                continue
            def wrap(fn, label):
                @wraps(fn)
                def logged(*args, **kwargs):
                    with self.phase('blender.' + label):
                        return fn(*args, **kwargs)
                return logged
            setattr(module, name, wrap(function, stage))
