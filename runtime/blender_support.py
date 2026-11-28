"""Narrow, per-process compatibility adapters for the installed vendor addon."""
import ast
import math
from pathlib import Path, PureWindowsPath
import sys
import types
import xml.etree.ElementTree as ET

def adapt_fbx_importer():
    import inspect
    from io_scene_fbx import import_fbx
    function = import_fbx.blen_read_light
    source = inspect.getsource(function)
    old = 'if hasattr(lamp, "cycles"):'
    new = 'if hasattr(lamp, "cycles") and hasattr(lamp.cycles, "cast_shadow"):'
    if old not in source:
        return 0
    # lamp.use_shadow is already set above this branch. Only the obsolete
    # Cycles duplicate assignment is skipped on versions without that property.
    exec(compile(source.replace(old, new), '<MaxToBlender light compatibility>', 'exec'), function.__globals__)
    return 1

def load_addon(path, bridge):
    class Adapt(ast.NodeTransformer):
        version_patches = 0

        def visit_Compare(self, node):
            self.generic_visit(node)
            if (isinstance(node.left, ast.Name) and node.left.id == 'blender_version'
                    and len(node.ops) == 1 and isinstance(node.ops[0], ast.Eq)
                    and len(node.comparators) == 1 and isinstance(node.comparators[0], ast.Constant)
                    and node.comparators[0].value == 4):
                node.ops[0] = ast.GtE()
                self.version_patches += 1
            return node

        def visit_Constant(self, node):
            if isinstance(node.value, str):
                normalized = str(PureWindowsPath(node.value))
                prefix = 'C:\\TEMP3D'
                if normalized.casefold() == prefix.casefold() or normalized.casefold().startswith(prefix.casefold() + '\\'):
                    node.value = str(Path(bridge)) + normalized[len(prefix):]
            return node

    path = Path(path)
    tree = ast.parse(path.read_text(encoding='utf-8-sig'), filename=str(path))
    adapter = Adapt()
    tree = ast.fix_missing_locations(adapter.visit(tree))
    module = types.ModuleType('MaxToBlenderBatchRuntime')
    module.__file__ = str(path)
    module.__package__ = module.__name__
    module.__path__ = [str(path.parent)]
    sys.modules[module.__name__] = module
    exec(compile(tree, str(path), 'exec'), module.__dict__)
    module.register()
    module._batch_light_patches = adapt_fbx_importer()
    return module, adapter.version_patches

ASSET_EXTENSIONS = {'.jpg','.jpeg','.png','.bmp','.tif','.tiff','.tga','.dds','.hdr','.exr','.ies','.gif','.webp'}

def resolve_assets(xml_path, source_dir):
    tree = ET.parse(xml_path)
    missing = set()
    repaired = []
    names = None
    for element in tree.iter():
        for key, value in list(element.attrib.items()):
            if PureWindowsPath(value).suffix.lower() not in ASSET_EXTENSIONS:
                continue
            path = Path(value)
            if path.is_file():
                continue
            if names is None:
                names = {}
                for candidate in Path(source_dir).rglob('*'):
                    if candidate.is_file() and candidate.suffix.lower() in ASSET_EXTENSIONS:
                        names.setdefault(candidate.name.casefold(), []).append(candidate)
            matches = names.get(PureWindowsPath(value).name.casefold(), [])
            if len(matches) == 1:
                element.set(key, str(matches[0]))
                repaired.append({'original': value, 'resolved': str(matches[0])})
            else:
                missing.add(value)
    return tree.getroot(), sorted(missing), repaired

def fix_null_geometric_offsets(fbx_path):
    import bpy
    from mathutils import Matrix, Euler
    from io_scene_fbx import parse_fbx
    fbx, _ = parse_fbx.parse(str(fbx_path))
    objects = next(element for element in fbx.elems if element.id == b'Objects')
    fixed, skipped = [], []

    def near_identity(matrix):
        return max(abs(matrix[r][c] - (1 if r == c else 0)) for r in range(4) for c in range(4)) < 1e-6

    for element in objects.elems:
        if element.id != b'Model' or element.props[2] != b'Null':
            continue
        name = element.props[1].split(b'\x00')[0].decode('utf-8')
        obj = bpy.data.objects.get(name)
        if not obj or obj.type != 'EMPTY' or not obj.children:
            continue
        props = next((e for e in element.elems if e.id == b'Properties70'), None)
        if props is None:
            continue
        values = {p.props[0]: p.props[4:] for p in props.elems}
        translation = values.get(b'GeometricTranslation', (0,0,0))
        rotation = values.get(b'GeometricRotation', (0,0,0))
        scale = values.get(b'GeometricScaling', (1,1,1))
        geom = (Matrix.Translation(translation)
                @ Euler(tuple(math.radians(x) for x in rotation), 'XYZ').to_matrix().to_4x4()
                @ Matrix.Diagonal((*scale,1)))
        if near_identity(geom):
            continue
        if any(not near_identity(child.matrix_parent_inverse) for child in obj.children):
            skipped.append(name + ': nonidentity child parent-inverse; left unchanged')
            continue
        if abs(geom.determinant()) < 1e-12:
            skipped.append(name + ': singular geometric matrix; left unchanged')
            continue
        # FBX geometric transforms affect node geometry only, never descendants.
        # Empty/Null nodes have no geometry. Blender 5.1's legacy FBX importer
        # includes these offsets in matrix_basis, so remove them on Null nodes only.
        obj.matrix_basis = obj.matrix_basis @ geom.inverted()
        fixed.append(name)
    bpy.context.view_layer.update()
    return fixed, skipped

def scene_points(focus=False):
    import bpy
    from mathutils import Vector
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == 'MESH' and len(obj.data.vertices)]
    def points(objects):
        return [obj.matrix_world @ Vector(corner) for obj in objects for corner in obj.bound_box]
    all_points = points(meshes)
    if focus and meshes:
        total = sum(len(obj.data.polygons) for obj in meshes)
        detailed = [obj for obj in meshes if len(obj.data.polygons) >= max(100,total*0.001)]
        detailed_points = points(detailed)
        def diagonal(items):
            if not items:
                return 0
            return Vector(tuple(max(p[i] for p in items)-min(p[i] for p in items) for i in range(3))).length
        # A very large, low-poly studio backdrop should not make the asset
        # a few pixels tall. This changes viewing only; all geometry is retained.
        if (detailed_points and sum(len(obj.data.polygons) for obj in detailed) >= total*0.9
                and diagonal(all_points) > diagonal(detailed_points)*3):
            return detailed_points
    return all_points

def frame_scene():
    import bpy
    from mathutils import Vector
    points = scene_points(focus=True)
    if not points:
        raise RuntimeError('No nonempty mesh geometry was imported.')
    low = Vector(tuple(min(p[i] for p in points) for i in range(3)))
    high = Vector(tuple(max(p[i] for p in points) for i in range(3)))
    center = (low + high) / 2
    radius = max((high-low).length / 2, 0.1)
    direction = Vector((1,-1,0.65)).normalized()
    orientation = (-direction).to_track_quat('-Z','Y')
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                space = area.spaces.active
                space.shading.type = 'SOLID'
                space.clip_end = max(1000, radius * 20)
                space.region_3d.view_perspective = 'PERSP'
                space.region_3d.view_location = center
                space.region_3d.view_rotation = orientation
                space.region_3d.view_distance = radius * 3
    bpy.ops.object.select_all(action='DESELECT')
    return low, high, center, radius, direction, orientation

def render_preview(path):
    import bpy
    from mathutils import Vector
    low, high, center, radius, direction, orientation = frame_scene()
    inverse = orientation.inverted()
    projected = [inverse @ (p-center) for p in scene_points(focus=True)]
    width = max(p.x for p in projected) - min(p.x for p in projected)
    height = max(p.y for p in projected) - min(p.y for p in projected)
    aspect = 900/700
    bpy.ops.object.camera_add(location=center+direction*(radius*3+1))
    camera = bpy.context.object
    camera.rotation_euler = orientation.to_euler()
    camera.data.type = 'ORTHO'
    camera.data.ortho_scale = max(width, height*aspect, 0.1)*1.15
    camera.data.clip_end = max(1000,radius*20)
    scene = bpy.context.scene
    scene.camera = camera
    scene.render.engine = 'BLENDER_WORKBENCH'
    scene.render.resolution_x, scene.render.resolution_y = 900,700
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    scene.render.filepath = str(path)
    scene.display.shading.light = 'STUDIO'
    scene.display.shading.color_type = 'MATERIAL'
    scene.display.shading.show_shadows = True
    scene.display.shading.show_cavity = True
    bpy.ops.render.render(write_still=True)
    # Caller does not save after adding this temporary preview camera.
