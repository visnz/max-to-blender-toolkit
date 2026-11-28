from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime'))
from asset_packing import pack_images
from max_to_blender.runner import completion_message


def image(name, path, error=None, packed=False):
    obj = SimpleNamespace(name=name, filepath=str(path), source='FILE', library=None,
                          users=1, has_data=False, packed_file=object() if packed else None, packed_files=[])
    def pack():
        if error:
            raise error
        obj.packed_file = object()
    obj.pack = Mock(side_effect=pack)
    return obj


class AssetPackingTests(unittest.TestCase):
    def test_missing_reference_does_not_block_valid_images_or_change_names(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            path=root/'good.png'; path.write_bytes(b'image')
            missing=image('Checker',root/'Checker')
            valid=image('材质贴图',path)
            result=pack_images([missing,valid],lambda p,**kwargs:p)
            missing.pack.assert_not_called()
            self.assertEqual(missing.name,'Checker')
            self.assertEqual(missing.filepath,str(root/'Checker'))
            self.assertIsNotNone(valid.packed_file)
            self.assertEqual(result['packed_images'],['材质贴图'])
            self.assertEqual(result['texture_issues'][0]['kind'],'missing')
            self.assertIn('模型已导入并保存',completion_message(result))

    def test_failed_pack_keeps_reference_and_continues_with_traceback(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'exists.png'; path.touch()
            broken=image('Unreadable',path,error=RuntimeError('image data unavailable'))
            valid=image('Next',path)
            events=[]
            result=pack_images([broken,valid],lambda p,**kw:p,lambda *a,**kw:events.append((a,kw)))
            self.assertEqual(result['packed_images'],['Next'])
            self.assertEqual(result['texture_issues'][0]['kind'],'pack_failed')
            self.assertEqual(broken.filepath,str(path))
            self.assertTrue(any('RuntimeError' in row.get('traceback','') for _,row in events))

    def test_packed_image_needs_no_external_source_and_unexpected_errors_remain_fatal(self):
        packed=image('Packed','missing',packed=True)
        result=pack_images([packed],lambda p,**kw:p)
        self.assertEqual(result['texture_issues'],[])
        packed.pack.assert_not_called()
        broken=image('Bug','missing',error=TypeError('unexpected API mismatch'))
        broken.has_data=True
        with self.assertRaises(TypeError):
            pack_images([broken],lambda p,**kw:p)


if __name__=='__main__':
    unittest.main()
