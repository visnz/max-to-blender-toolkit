import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from max_to_blender import installation, diagnostics, runner


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_highest_version_with_plugin_and_manual_override(self):
        rows=[dict(version=v,executable='blender-'+v,plugin=p,error='' if p else 'missing')
              for v,p in [('5.11.0',''),('5.9.0','plugin-9'),('5.10.0','plugin-10')]]
        scan={'max':[],'blender':rows}
        selected=installation.apply_recommendations({},scan)
        self.assertEqual(selected['blender'],'blender-5.10.0')
        exe=self.root/'portable.exe'; exe.touch()
        plugin=self.root/'__init__.py'; plugin.touch()
        custom={'blender':str(exe),'blender_plugin':str(plugin)}
        self.assertEqual(installation.apply_recommendations(custom,scan),custom)
        forced=installation.apply_recommendations(custom,scan,force=True)
        self.assertEqual(forced['blender'],'blender-5.10.0')

    def test_addon_does_not_leak_across_blender_versions(self):
        addon=self.root/'Blender Foundation/Blender/5.1/scripts/addons/MaxToBlender/__init__.py'
        addon.parent.mkdir(parents=True); addon.touch()
        exe=self.root/'install/blender.exe'
        with patch.dict(os.environ,{'APPDATA':str(self.root),'BLENDER_USER_SCRIPTS':''}):
            self.assertEqual(installation.blender_plugins(exe,'5.1.9'),[str(addon)])
            self.assertEqual(installation.blender_plugins(exe,'5.2.0'),[])

    def test_scan_keeps_version_probe_failure(self):
        with patch.object(installation,'candidate_paths',return_value=([],['broken.exe'])), \
             patch.object(installation,'blender_version',side_effect=TimeoutError('probe timed out')):
            scan=installation.scan_installations()
        self.assertIn('timed out',scan['blender'][0]['error'])
        self.assertEqual(installation.apply_recommendations({},scan),{})

    def test_console_utf16_without_bom_keeps_chinese_and_missing_plugin_warnings(self):
        text='路径：E:/资产/模型.max\n***WARNING*** Missing dll: old.gup - 属性\n'
        (self.root/'max-console.log').write_bytes(text.encode('utf-16-le'))
        self.assertEqual(runner.read_text(self.root/'max-console.log'),text)
        warnings=runner.collect_warnings({},self.root)
        self.assertEqual(warnings,['缺失 Max 插件：old.gup - 属性'])

    def test_preflight_failure_exportable_without_job_folder(self):
        config={'_state_dir':str(self.root),'max_batch':'missing.exe'}
        with self.assertRaises(ValueError):
            runner.convert_one(self.root/'missing.max',config)
        attempt=next((self.root/'diagnostics/attempts').glob('*.json'))
        data=json.loads(attempt.read_text(encoding='utf-8'))
        self.assertEqual(data['failed_stage'],'preflight')
        self.assertIn('ValueError',data['traceback'])
        output=self.root/'诊断.zip'
        diagnostics.export_bundle(output,self.root,config,[])
        with zipfile.ZipFile(output) as archive:
            self.assertIn('attempts/'+attempt.name,archive.namelist())
            self.assertIn('missing.exe',archive.read('attempts/'+attempt.name).decode('utf-8'))

    def test_export_excludes_assets_plugins_and_marks_truncation(self):
        job=self.root/'job'; logs=job/'_logs'; logs.mkdir(parents=True)
        for name in ('asset.max','asset.blend','asset.fbx','texture.png','MaxToBlender.mse','__init__.py'):
            (job/name).write_text('do not include')
        (logs/'arbitrary-secret.txt').write_text('do not include')
        (job/'status.json').write_text('{"status":"failed"}')
        (logs/'blender.log').write_bytes(b'a'*(8*1024*1024+20)+b'TAIL')
        output=self.root/'bundle.zip'
        diagnostics.export_bundle(output,self.root,{'password':'not exported'},[{'job_dir':str(job)}])
        with zipfile.ZipFile(output) as archive:
            names=archive.namelist()
            self.assertFalse(any(name.endswith(('.max','.blend','.fbx','.png','.mse','.py')) for name in names))
            self.assertNotIn('password',archive.read('settings.json').decode())
            manifest=json.loads(archive.read('manifest.json'))
            log=next(row for row in manifest['files'] if row['name'].endswith('blender.log'))
            self.assertTrue(log['truncated'])
            self.assertTrue(archive.read(log['name']).endswith(b'TAIL'))

    def test_deepest_blender_phase_and_full_traceback_survive_nested_failure(self):
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
        try:
            from stage_log import StageLog
            trace=StageLog(self.root)
            with contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(ValueError):
                    with trace.phase('blender.auto_import'):
                        with trace.phase('blender.materials'):
                            raise ValueError('material parameter example')
            phase=json.loads((self.root/'blender-phase.json').read_text())
            self.assertEqual(phase['failed_stage'],'blender.materials')
            self.assertIn('ValueError: material parameter example',phase['traceback'])
            rows=[json.loads(line) for line in (self.root/'blender-stages.jsonl').read_text().splitlines()]
            self.assertTrue(any(row['stage']=='blender.materials' and row['event']=='error' for row in rows))
        finally:
            sys.path.pop(0)


if __name__=='__main__':unittest.main()
