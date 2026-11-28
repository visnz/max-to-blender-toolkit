import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from max_to_blender.queue_model import QueueStore
from max_to_blender import runner

class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.source=self.root/'资产.max'; self.source.write_bytes(b'original')
    def tearDown(self):self.temp.cleanup()

    def test_default_output_is_beside_max_and_never_overwrites(self):
        base,job=runner.allocate_job(self.source)
        self.assertEqual(base,self.source.parent)
        original=base/'资产.blend'; original.write_bytes(b'keep')
        staged=job/'staged.blend'; staged.write_bytes(b'new')
        result=runner.publish_blend(staged,base,self.source.stem)
        self.assertEqual(result.name,'资产_02.blend')
        self.assertEqual(original.read_bytes(),b'keep')
        self.assertEqual(result.read_bytes(),b'new')
        self.assertEqual(self.source.read_bytes(),b'original')

    def test_queue_restart_marks_active_interrupted_and_preserves_pending(self):
        store=QueueStore(self.root/'queue.json')
        store.add([self.source]); store.add([self.source])
        self.assertEqual(len(store.jobs),1)
        store.add([self.source],allow_duplicate=True)
        store.jobs[0].status='exporting'; store.save()
        loaded=QueueStore(store.path); loaded.load()
        self.assertEqual(loaded.jobs[0].status,'interrupted')
        self.assertEqual(loaded.pending().id,loaded.jobs[1].id)

    def test_remove_only_changes_queue(self):
        store=QueueStore(self.root/'queue.json'); jobs=store.add([self.source])
        store.remove({jobs[0].id})
        self.assertTrue(self.source.exists())
        self.assertEqual(store.jobs,[])

    def test_discovery_does_not_recurse_implicitly(self):
        nested=self.root/'nested'; nested.mkdir(); (nested/'b.max').write_bytes(b'b')
        self.assertEqual(len(runner.discover([self.root])),1)
        self.assertEqual(len(runner.discover([self.root],True)),2)

    def test_rejects_stale_or_wrong_project_exports(self):
        fbx=self.root/'3dm2b.fbx'; xml=self.root/'3dm2b.xml'
        fbx.write_bytes(b'Kaydara FBX Binary'+b'\x00'*100)
        xml.write_text('<settings><rsettings><projectname name="资产.max"/></rsettings></settings>',encoding='utf-8')
        now=time.time_ns()
        for p in (fbx,xml):os.utime(p,ns=(now-1000000000,now-1000000000))
        self.assertIsNone(runner.fresh_exports(self.root,now,self.source))
        for p in (fbx,xml):os.utime(p,ns=(now+1000000000,now+1000000000))
        self.assertIsNotNone(runner.fresh_exports(self.root,now,self.source))
        xml.write_text('<settings><rsettings><projectname name="wrong.max"/></rsettings></settings>')
        os.utime(xml,ns=(now+1000000000,now+1000000000))
        self.assertIsNone(runner.fresh_exports(self.root,now,self.source))

    def test_cancel_before_process_creation(self):
        config={'output':'','bridge':str(self.root),'max_plugin':'plugin','fix_group_offsets':True,'timeout_seconds':20,'_state_dir':str(self.root/'state')}
        stop=threading.Event(); stop.set()
        with patch.object(runner,'find_plugin',return_value=Path('plugin')),patch.object(runner,'start_process') as start:
            with self.assertRaises(runner.Cancelled):runner._convert_locked(self.source,config,lambda **data:None,stop)
        start.assert_not_called()

if __name__=='__main__':unittest.main()
