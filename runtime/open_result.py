from pathlib import Path
import json
import sys
sys.path.insert(0,str(Path(__file__).parent))
from blender_support import load_addon
job=json.loads(Path(sys.argv[sys.argv.index('--')+1]).read_text(encoding='utf-8'))
load_addon(job['blender_plugin'],job['bridge'])
