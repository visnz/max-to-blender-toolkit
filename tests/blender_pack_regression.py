"""Run inside a background Blender: valid + missing images must survive save/reopen."""
import json
from pathlib import Path
import sys
import bpy
from bpy_extras import image_utils
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from asset_packing import pack_images

report_path=Path(sys.argv[sys.argv.index('--')+1]).resolve()
report_path.parent.mkdir(parents=True,exist_ok=True)
folder=report_path.parent/'packing-fixture'
folder.mkdir(exist_ok=True)
image_path=folder/'valid.png'
generated=bpy.data.images.new('ValidFixture',width=2,height=2)
generated.pixels[:]=[0.25,0.5,0.75,1.0]*4
generated.filepath_raw=str(image_path)
generated.file_format='PNG'
generated.save()
bpy.data.images.remove(generated)
valid=bpy.data.images.load(str(image_path))
valid.name='ValidFixture'
missing=image_utils.load_image('Checker',dirname=str(folder),place_holder=True)
assert missing is not None
missing.name='MissingFixture'
# Match the real failure: an absolute, nonexistent file reference such as C:\Checker.
missing.filepath=str(folder/'Checker')
before_path=Path(bpy.path.abspath(missing.filepath)).resolve()
material=bpy.data.materials.new('MissingReferenceFixture')
material.use_nodes=True
node=material.node_tree.nodes.new('ShaderNodeTexImage')
node.image=missing
node_name=node.name
material.node_tree.links.new(node.outputs['Color'],material.node_tree.nodes.get('Principled BSDF').inputs['Base Color'])
cube=bpy.data.objects.get('Cube')
cube.data.materials.append(material)
valid.use_fake_user=True
result=pack_images(bpy.data.images,bpy.path.abspath)
assert any(row['image']=='MissingFixture' for row in result['texture_issues']),result
assert valid.packed_file
target=folder/'saved-with-warning.blend'
bpy.ops.wm.save_as_mainfile(filepath=str(target))
# Delete only the generated fixture PNG to prove that the packed image is portable.
assert image_path.parent==folder and image_path.name=='valid.png'
image_path.unlink()
bpy.ops.wm.open_mainfile(filepath=str(target))
assert bpy.data.objects.get('Cube') is not None
assert bpy.data.images['ValidFixture'].packed_file
assert len(bpy.data.images['ValidFixture'].pixels)==16
assert Path(bpy.path.abspath(bpy.data.images['MissingFixture'].filepath)).resolve()==before_path
assert bpy.data.materials['MissingReferenceFixture'].node_tree.nodes[node_name].image.name=='MissingFixture'
result.update(ok=True,reopen_verified=True,geometry_saved=True,missing_reference_preserved=True,
              valid_image_embedded=True,blend_file=str(target),blender_version=bpy.app.version_string)
report_path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False),flush=True)
