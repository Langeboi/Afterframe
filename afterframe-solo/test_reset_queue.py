"""Destructive operations are tested only under a disposable Solo installation."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import os

from common import read, write
import media
import reset_queue


class Reset(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.paths=[root/name for name in ("state","work","NAS Shorts","inbox")]
        self.state,self.work,self.out,self.inbox=self.paths
        self.tv=root/"tv"
        self.movies=root/"movies"
        for path in self.paths+[self.tv,self.movies]:
            path.mkdir()
        self.enterContext(patch.dict(os.environ,TV_ROOT=str(self.tv),MOVIE_ROOT=str(self.movies),SETTLE_SECONDS="0"))
        self.source=self.tv/"Show.S01E01.mkv"
        self.source.write_bytes(b"source")
        self.key=media.identity(self.source,self.inbox)
        self.folder=self.out/self.key
        self.folder.mkdir()
        write(self.folder/"episode.json",dict(clips=[dict(file="01-Scene.mp4")]))
        (self.folder/"01-Scene.mp4").write_bytes(b"render")

    def test_rebuild(self):
        s,w,o=self.state,self.work,self.out
        key=self.key
        (s/"uploads").mkdir()
        (s/"drafts").mkdir()
        (s/"thumbnails").mkdir()
        saved=[s/"uploads"/f"{key}-1.sent",s/"uploads"/f"{key}-2.pending",s/"youtube.json",
               s/"processing.json",s/"pulse-settings.json",s/"controller.jsonl",o/"unrelated.mp4"]
        for path in saved:
            path.write_bytes(b'{"preserve":true}')
        for path in [s/f"{key}.json",s/f"{key}.error.json",s/f"purge-{key}-1.json",s/f"deleted-{key}-1.json",
                     s/"redo-jobs.json",s/"queue-skips.json",s/"queue-first.json",s/"media-release.json",s/"pulse-status.json",s/"autopilot.json",
                     s/"drafts"/f"{key}-1.json",s/"thumbnails"/f"{key}-0.jpg",w/"processing.pause"]:
            write(path,dict(session="old"))
        (w/key).mkdir()
        for name in reset_queue.WORK:
            write(w/key/name,{})
        partial=o/("."+key)
        partial.mkdir()
        (partial/"07-Half.mp4").touch()
        (partial/"tmpabcd1234").mkdir()
        (partial/"tmpabcd1234"/"story.mkv").touch()
        pulse=o/("b"*20)
        pulse.mkdir()
        write(pulse/"episode.json",dict(clips=[dict(file="pulse.mp4")]))
        (pulse/"pulse.mp4").touch()
        reset_queue.reset(*self.paths)
        self.assertEqual(list(w.iterdir()),[])
        self.assertEqual(list(o.iterdir()),[o/"unrelated.mp4"])
        self.assertEqual(read(s/"autopilot.json"),{})
        self.assertFalse(media.run_first(s))
        self.assertEqual([k for _,k,_ in media.queue(self.inbox,s,{},w)],[key])
        self.assertEqual(self.source.read_bytes(),b"source")
        self.assertTrue(all(path.read_bytes()==b'{"preserve":true}' for path in saved))
        self.assertFalse(any((s/"thumbnails").iterdir()))
        self.assertFalse(any((s/"drafts").iterdir()))
        reset_queue.reset(*self.paths)

    def test_reject_links_and_unrecognized_files_before_deletion(self):
        other=self.folder/"keep.txt"
        other.touch()
        with self.assertRaises(ValueError):
            reset_queue.reset(*self.paths)
        self.assertTrue((self.folder/"01-Scene.mp4").exists())
        other.unlink()
        (self.work/self.key).symlink_to(self.tv,target_is_directory=True)
        with self.assertRaises(ValueError):
            reset_queue.reset(*self.paths)
        self.assertEqual(self.source.read_bytes(),b"source")
        self.assertTrue((self.folder/"01-Scene.mp4").exists())
