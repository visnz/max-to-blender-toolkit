import json
import os
from pathlib import Path
import sys

def resource_root():
    return Path(sys._MEIPASS) if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[2]

def state_root():
    return Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'MaxToBlenderQueue'

def defaults():
    data = json.loads((resource_root()/'config.default.json').read_text(encoding='utf-8-sig'))
    data.update(output='', recursive=False, preview=True, keep_raw=False)
    return data

def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temporary, path)

def load_settings(root):
    data = defaults()
    path = Path(root)/'settings.json'
    if path.exists():
        data.update(json.loads(path.read_text(encoding='utf-8')))
    # Opening Blender is always a user action, never a completion preference.
    data.pop('open', None)
    return data
