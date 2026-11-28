import bpy
import json
from pathlib import Path
import sys
import time
sys.path.insert(0, str(Path(__file__).parent))
from blender_support import load_addon, resolve_assets, fix_null_geometric_offsets, frame_scene, render_preview
from stage_log import StageLog
from asset_packing import pack_images

job_path = Path(sys.argv[sys.argv.index('--')+1])
trace = StageLog(job_path.parent)


def run():
    with trace.phase('blender.read_job'):
        job = json.loads(job_path.read_text(encoding='utf-8'))
        output, bridge, source = (Path(job[k]) for k in ('output', 'bridge', 'source'))
        began = time.monotonic()
        trace.write('environment', 'blender.read_job', version=bpy.app.version_string,
                    version_tuple=bpy.app.version, python=sys.version, executable=bpy.app.binary_path)
    with trace.phase('blender.addon_load_register'):
        module, patches = load_addon(job['blender_plugin'], bridge)
    with trace.phase('blender.addon_interface'):
        try:
            bpy.ops.m2b.import_auto.get_rna_type()
        except Exception as error:
            raise RuntimeError('Plugin interface mismatch: m2b.import_auto is unavailable. Export diagnostics to check this plugin variant.') from error
        if not hasattr(bpy.context.window_manager, 'interface_vars'):
            raise RuntimeError('Plugin interface mismatch: window_manager.interface_vars is unavailable.')
    with trace.phase('blender.xml_assets'):
        root, missing, relinked = resolve_assets(bridge/'3dm2b.xml', source.parent)
        module.loadXML = lambda: setattr(module, 'root', root)
        module.m2b_PopupContext = bpy.context
        settings = bpy.context.window_manager.interface_vars
        settings.radioButtonsProp = '0'
        settings.fbxImportScale = 1.0
        settings.importAnimations = False
        trace.instrument(module)
    with trace.phase('blender.auto_import'):
        print('AUTO_IMPORT_BEGIN', flush=True)
        result = bpy.ops.m2b.import_auto()
        if result != {'FINISHED'}:
            raise RuntimeError(f'Auto-Import returned {result}')
    with trace.phase('blender.geometry_check'):
        scene = bpy.context.scene
        meshes = [obj for obj in scene.objects if obj.type == 'MESH']
        if not meshes or not any(len(obj.data.vertices) for obj in meshes):
            raise RuntimeError('Auto-Import did not create mesh geometry.')
        bpy.context.preferences.filepaths.save_version = 0
        trace.write('geometry_ready', 'blender.geometry_check', objects=len(scene.objects), meshes=len(meshes))
    if job['keep_raw']:
        with trace.phase('blender.save_raw'):
            bpy.ops.wm.save_as_mainfile(filepath=str(output/(source.stem+'_raw.blend')))
    fixed, skipped = ([], [])
    if job['fix_group_offsets']:
        with trace.phase('blender.group_offsets'):
            fixed, skipped = fix_null_geometric_offsets(bridge/'3dm2b.fbx')
    with trace.phase('blender.frame'):
        low, high, *_ = frame_scene()
    with trace.phase('blender.pack_images'):
        packing = pack_images(bpy.data.images, bpy.path.abspath, trace.write)
        missing.extend(row['path'] for row in packing['texture_issues'] if row['kind'] == 'missing')
    target = output/(source.stem+'.blend')
    report = {
        'blend_file': str(target), 'blender_version': bpy.app.version_string,
        'operator': 'bpy.ops.m2b.import_auto', 'runtime_version_patches': patches,
        'runtime_light_patches': module._batch_light_patches,
        'objects': len(scene.objects), 'meshes': len(meshes),
        'polygons': sum(len(obj.data.polygons) for obj in meshes),
        'materials': len(bpy.data.materials), 'images': len(bpy.data.images),
        'cameras': sum(obj.type=='CAMERA' for obj in scene.objects),
        'lights': sum(obj.type=='LIGHT' for obj in scene.objects),
        'corrected_group_count': len(fixed), 'corrected_groups': fixed,
        'skipped_group_corrections': skipped, 'missing_assets': sorted(set(missing)),
        'relinked_assets': relinked, 'bounds': [list(low), list(high)],
        'preview': None, 'warnings': packing['warnings'],
        'geometry_imported': True,
        'texture_issues': packing['texture_issues'],
        'packed_images': packing['packed_images'],
        'already_packed_images': packing['already_packed_images'],
        'texture_status': 'warning' if packing['texture_issues'] or missing else 'packed',
    }
    print('SAVE_AND_VERIFY', flush=True)
    with trace.phase('blender.save'):
        bpy.ops.wm.save_as_mainfile(filepath=str(target))
    with trace.phase('blender.reopen_verify'):
        bpy.ops.wm.open_mainfile(filepath=str(target))
        if len(bpy.context.scene.objects) != report['objects']:
            raise RuntimeError('Saved-file object count differs after reopening.')
        report['reopen_verified'] = True
    if job['preview']:
        try:
            with trace.phase('blender.preview', fatal=False):
                preview = output/'preview.png'
                render_preview(preview)
                report['preview'] = str(preview)
        except Exception as error:
            report['warnings'].append('Preview failed: '+str(error))
    with trace.phase('blender.report'):
        report['blender_seconds'] = round(time.monotonic()-began, 1)
        (output/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('AUTO_IMPORT_COMPLETE', json.dumps(report, ensure_ascii=False), flush=True)


run()
