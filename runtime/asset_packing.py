"""Pack each image independently; keep unavailable references editable."""
from pathlib import Path
import traceback


def pack_images(images, abspath, log=None):
    result = {'packed_images': [], 'already_packed_images': [], 'texture_issues': [], 'warnings': []}

    def issue(image, path, kind, reason, error_trace=''):
        row = dict(image=image.name, path=path, source=image.source,
                   users=image.users, kind=kind, reason=reason)
        result['texture_issues'].append(row)
        use = '未使用的图像引用' if image.users == 0 else '贴图'
        result['warnings'].append(f'{use} {image.name}：{reason}；保留引用，未打包。路径：{path or "未提供"}')
        if log:
            log('warning', 'blender.pack_images', **row, traceback=error_trace)

    for image in list(images):
        source = image.source
        if source in {'VIEWER', 'RENDER_RESULT'}:
            continue
        path = abspath(image.filepath, library=image.library) if image.filepath else ''
        packed = bool(image.packed_file or image.packed_files)
        if packed and (source != 'TILED' or len(image.packed_files) >= len(image.tiles)):
            result['already_packed_images'].append(image.name)
            continue
        if source in {'MOVIE', 'SEQUENCE'}:
            issue(image, path, 'external_sequence', '动画/序列贴图保留为外部引用')
            continue
        if source == 'FILE' and (not path or not Path(path).is_file()) and not image.has_data:
            issue(image, path, 'missing', '找不到图片文件或可用的图像数据')
            continue
        try:
            # UDIM images are handled by Blender itself rather than testing a
            # literal <UDIM> filename. In-memory/generated images can pack too.
            image.pack()
        except (RuntimeError, OSError, ValueError) as error:
            issue(image, path, 'pack_failed', str(error), traceback.format_exc())
            continue
        if not (image.packed_file or image.packed_files):
            issue(image, path, 'pack_incomplete', 'Blender 未生成内嵌图像数据')
            continue
        result['packed_images'].append(image.name)
    if log:
        log('packing_summary', 'blender.pack_images', packed=len(result['packed_images']),
            already_packed=len(result['already_packed_images']), issues=len(result['texture_issues']))
    return result
