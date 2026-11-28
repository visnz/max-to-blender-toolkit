import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from max_to_blender import installation as install, runner


class InstallationRegressions(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def file(self, relative):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return path

    def test_forward_back_slashes_case_and_dot_segments_match(self):
        self.assertTrue(install.same_path('C:/Program Files/Blender/./blender.exe', r'c:\program files\blender\blender.exe'))
        self.assertFalse(install.same_path('', ''))
        self.assertFalse(install.same_path(r'C:\Max2022\3dsmax.exe', r'C:\Max2025\3dsmax.exe'))

    def test_gui_executable_maps_only_to_its_own_batch(self):
        gui = self.file('Max2022/3dsmax.exe')
        batch = self.file('Max2022/3dsmaxbatch.exe')
        config = install.normalize_config({'max_batch':gui.as_posix()}, strict=True)
        self.assertTrue(install.same_path(config['max_batch'], batch))
        with self.assertRaisesRegex(ValueError, '同目录没有'):
            install.resolve_max_batch(self.file('Max2021/3dsmax.exe'))

    def test_wrong_existing_executable_rejected_before_native_process(self):
        wrong = self.file('unrelated.exe')
        config = {'max_batch':str(wrong), '_state_dir':str(self.root/'state')}
        with patch.object(runner, 'start_process') as start:
            with self.assertRaisesRegex(ValueError, '3dsmaxbatch.exe'):
                runner.convert_one(self.file('model.max'), config)
            start.assert_not_called()
        attempt = next((self.root/'state/diagnostics/attempts').glob('*.json'))
        self.assertEqual(json.loads(attempt.read_text(encoding='utf-8'))['failed_stage'], 'preflight')

    def test_manually_supplied_plugin_survives_forward_slash_rescan(self):
        batch = self.file('Max2022/3dsmaxbatch.exe')
        max_plugin = self.file('custom/export.mse')
        blender = self.file('Blender45/blender.exe')
        addon = self.file('custom/__init__.py')
        config = dict(max_batch=batch.as_posix(), max_plugin=max_plugin.as_posix(),
                      blender=blender.as_posix(), blender_plugin=addon.as_posix())
        with patch.object(install,'candidate_paths',return_value=([str(batch)],[str(blender)])), \
             patch.object(install,'blender_version',return_value='4.5.5'), \
             patch.object(install,'blender_plugins',return_value=[]), \
             patch.object(install,'max_plugins',return_value=[]):
            scan = install.scan_installations(config)
        self.assertTrue(install.same_path(scan['max'][0]['plugin'],max_plugin))
        self.assertTrue(install.same_path(scan['blender'][0]['plugin'],addon))
        self.assertEqual(scan['blender'][0]['error'], '')

    def test_colleague_layout_discovers_redhalo_and_pairs_exporter(self):
        batch = self.file('Max2022/3dsmaxbatch.exe')
        gui = self.file('Max2022/3dsmax.exe')
        b45 = self.file('Blender45/blender.exe')
        b52 = self.file('Blender52/blender.exe')
        addon = self.file('profile/Blender Foundation/Blender/4.5/scripts/addons/RedHalo_M2B/__init__.py')
        exporter = self.file('profile/Blender Foundation/Blender/4.5/scripts/addons/RedHalo_M2B/export.mse')
        config = {'max_batch':gui.as_posix()}
        env = {'APPDATA':str(self.root/'profile'), 'BLENDER_USER_SCRIPTS':''}
        with patch.dict(os.environ,env), \
             patch.object(install,'candidate_paths',return_value=([str(batch)],[str(b45),str(b52)])), \
             patch.object(install,'blender_version',side_effect=lambda p:'4.5.5' if str(p)==str(b45) else '5.2.0'), \
             patch.object(install,'max_plugins',return_value=[]):
            scan = install.scan_installations(config)
            chosen = install.apply_recommendations(config,scan)
        self.assertTrue(install.same_path(chosen['max_batch'],batch))
        self.assertTrue(install.same_path(chosen['blender'],b45))
        self.assertTrue(install.same_path(chosen['blender_plugin'],addon))
        self.assertTrue(install.same_path(chosen['max_plugin'],exporter))
        self.assertTrue(scan['notes'])
        self.assertFalse(scan['max'][0]['error'])
        self.assertTrue(scan['max'][0]['note'])

    def test_force_recommendation_pairs_new_blender_exporter(self):
        batch = self.file('Max2022/3dsmaxbatch.exe')
        b45 = self.file('Blender45/blender.exe')
        b51 = self.file('Blender51/blender.exe')
        a45 = self.file('4.5/RedHalo_M2B/__init__.py')
        e45 = self.file('4.5/RedHalo_M2B/export.mse')
        a51 = self.file('5.1/RedHalo_M2B/__init__.py')
        e51 = self.file('5.1/RedHalo_M2B/export.mse')
        config=dict(max_batch=str(batch),max_plugin=str(e45),blender=str(b45),blender_plugin=str(a45))
        scan={'max':[dict(executable=str(batch),version='2022',plugin=str(e45),native_plugin='',manual_plugin=str(e45),error='')],
              'blender':[dict(executable=str(b45),version='4.5.5',plugin=str(a45),error=''),
                         dict(executable=str(b51),version='5.1.0',plugin=str(a51),error='')]}
        self.assertEqual(install.apply_recommendations(config,scan),config)
        chosen=install.apply_recommendations(config,scan,force=True)
        self.assertEqual(chosen['blender'],str(b51))
        self.assertEqual(chosen['max_plugin'],str(e51))

    def test_only_real_script_markers_advance_loading_stage(self):
        self.assertEqual(runner.max_stage_name(''), 'max.start')
        self.assertEqual(runner.max_stage_name('SCRIPT_BEGIN | date'), 'max.script')
        self.assertEqual(runner.max_stage_name('SCRIPT_BEGIN | date\nLOAD_BEGIN | date'), 'max.load')
        self.assertEqual(runner.max_stage_name('LOAD_BEGIN | date\nLOADED objects=16 | date'), 'max.plugin')
        self.assertEqual(runner.max_stage_name('LOADED objects=16\nEXPORT_BEGIN | date\nERROR failure'), 'max.export')


if __name__ == '__main__':
    unittest.main()
