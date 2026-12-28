"""Session discovery and selective removal, exclusively in temporary folders."""
import csv
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from history import remove_session, scan, summarize
from recording import LEGACY, WITH_PHOTOS, Point, Recording


class HistoryTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def record(self, keep_open=False):
        rec = Recording(self.root)
        self.addCleanup(rec.close)
        rec._write(Point(0, "2026-05-03 04:05:06", 85, "苦难", "数字识别", "1059:57"),
                   snapshot=b"photo")
        rec._write(Point(3, "2026-05-03 04:05:09", 95, "", "数字识别", "1060:00"),
                   snapshot=b"picture")
        rec._write(Point(4.5, "2026-05-03 04:05:10", None, "", "采样结束"))
        if not keep_open:
            rec.close()
        return rec

    def make_csv(self, directory, header, rows):
        directory.mkdir(exist_ok=True)
        path = directory/"监控记录.csv"
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(header)
            writer.writerows(rows)
        return path

    def test_stats_and_order_do_not_open_images(self):
        rec = self.record()
        previous = self.make_csv(self.root/"old", LEGACY, [
            ["2025-01-01 00:30:21", 0, 0, "", "数字识别", "", ""],
            ["2025-01-01 00:30:24", 3, "", "", "采样结束", "", ""]])
        bad = self.root/"bad"
        bad.mkdir()
        (bad/"监控记录.sqlite3").write_bytes(b"bad")
        (self.root/"unrelated.csv").write_bytes(b"unrelated")
        with patch("recording.review_frame", side_effect=AssertionError):
            entries, skipped = scan(self.root)
        self.assertEqual(skipped, 1)
        self.assertEqual([e.path for e in entries], [rec.path, previous])
        new, old = entries
        self.assertEqual((new.elapsed, new.mission, new.average), (4.5, 63600, 90))
        self.assertEqual((new.visits, new.photos, new.size), (1, 2, 12))
        self.assertEqual((old.elapsed, old.mission, old.average), (3, None, 0))
        self.assertEqual(scan(self.root, rec.path), ([old], 1))
        self.assertEqual(scan(self.root/"missing"), ([], 0))
        self.assertEqual(scan(self.root, cancelled=lambda: True), ([], 0))

    def test_latest_timer_may_be_lower_than_first(self):
        csv_path = self.make_csv(self.root, WITH_PHOTOS, [
            ["2026-05-01 15:00:00", 0, "", "", "", "", "", "9999:59", "", "", 0],
            ["2026-05-01 15:00:03", 3, "", "", "", "", "", "00:01", "", "", 0]])
        entry = summarize(csv_path)
        self.assertEqual(entry.mission, 1)
        self.assertIsNone(entry.average)
        remove_session(self.root, entry)
        self.assertTrue(self.root.is_dir())
        self.assertFalse(csv_path.exists())

    def test_refresh_reuses_unchanged_stats_and_reloads_edited_files(self):
        rec = self.record()
        path = self.make_csv(self.root, LEGACY, [
            ["2025-01-01 00:30:21", 0, 90, "", "数字识别", "", ""]])
        entries, _ = scan(self.root)
        self.assertEqual(entries[0].path, rec.path)
        with patch("history.history_db", side_effect=AssertionError):
            self.assertEqual(scan(self.root)[0], entries)
            with path.open("a", encoding="utf-8", newline="") as stream:
                csv.writer(stream).writerow(["2025-01-01 00:30:24", 3, 80, "", "数字识别", "", ""])
            self.assertEqual(scan(self.root)[0][1].average, 85)

    def test_remove_only_own_photos_leave_unrelated_files_and_other_sessions(self):
        one, two = self.record(), self.record()
        folder = one.path.parent
        extra = folder/"screenshots"/"9999999_122455.jpg"
        extra.write_bytes(b"keep me")
        (folder/"notes.txt").write_text("notes")
        remove_session(self.root, summarize(one.path))
        self.assertFalse(one.path.exists())
        self.assertTrue(all(not (folder/p.photo).exists() for p in one.photos))
        self.assertEqual(extra.read_bytes(), b"keep me")
        self.assertTrue((folder/"notes.txt").is_file())
        self.assertTrue(two.path.exists())
        (two.path.parent/two.photos[1].photo).unlink()
        remove_session(self.root, summarize(two.path))
        self.assertFalse(two.path.parent.exists())

    def test_shared_csv_photo_and_malformed_reference(self):
        rec = self.record()
        folder = rec.path.parent
        shared = rec.photos[0].photo
        csv_path = self.make_csv(folder, WITH_PHOTOS, [
            ["2026-05-01 15:00:01", 1, 96, "", "", "", "", "00:09", "", shared, 5]])
        remove_session(self.root, summarize(rec.path))
        self.assertTrue((folder/shared).exists())
        self.assertFalse((folder/rec.photos[1].photo).exists())
        remove_session(self.root, summarize(csv_path))
        self.assertFalse(folder.exists())
        victim = self.root/"notes.txt"
        victim.write_text("keep")
        csv_path = self.make_csv(self.root/"other", WITH_PHOTOS, [
            ["2026-05-01 15:00:01", 1, 96, "", "", "", "", "00:09", "", "../notes.txt", 4]])
        with self.assertRaises(ValueError):
            remove_session(self.root, summarize(csv_path))
        self.assertTrue(csv_path.exists() and victim.exists())

    def test_changed_active_or_outside_paths_cannot_be_removed(self):
        rec = self.record()
        entry = summarize(rec.path)
        for root, item, active in ((self.root, entry, rec.path), (self.root.parent, entry, None),
                                   (self.root, replace(entry, signature=()), None)):
            with self.assertRaises(ValueError):
                remove_session(root, item, active)
        with patch("history.linked", side_effect=lambda p: p.name == "screenshots"):
            with self.assertRaises(ValueError):
                remove_session(self.root, entry)
        self.assertTrue(rec.path.exists())
        self.assertTrue(all((rec.path.parent/p.photo).exists() for p in rec.photos))

    @unittest.skipUnless(os.name=="nt", "Windows open-file semantics")
    def test_db_still_open_in_another_instance(self):
        rec = self.record(keep_open=True)
        with self.assertRaises(OSError):
            remove_session(self.root, summarize(rec.path))
        self.assertTrue(rec.path.exists())
        self.assertTrue(all((rec.path.parent/p.photo).exists() for p in rec.photos))

    def test_locked_photo_keeps_manifest_for_retry(self):
        rec = self.record()
        item = summarize(rec.path)
        with patch.object(Path, "unlink", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                remove_session(self.root, item)
        self.assertTrue(rec.path.is_file())
        remove_session(self.root, item)
        self.assertFalse(rec.path.parent.exists())
