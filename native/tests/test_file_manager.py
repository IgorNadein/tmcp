import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from termux_mcp import file_manager as fm


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.patcher = patch.object(fm, "HOME", self.root)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        (self.root / "Docs").mkdir()
        (self.root / "Docs" / "a.txt").write_text("fixture text", encoding="utf-8")
        (self.root / ".private").mkdir()
        (self.root / "link").symlink_to(self.root / "Docs", target_is_directory=True)

    def result(self, name, **args):
        return fm.run(name, args)

    def entry(self, path):
        base, _, name = path.rpartition("/")
        return next(x for x in fm.listing(base)["entries"] if x["name"] == name)

    def mutate(self, action, path, dest=None, **extra):
        p = {"action": action, "path": path, "confirmed": True}
        if action != "mkdir":
            p["expected"] = self.entry(path)["expected"]
        if dest is not None:
            p["destination"] = dest
        p.update(extra)
        return self.result("fm_mutate", **p)

    def test_list_and_scope(self):
        sc = self.result("file_manager_open")["structuredContent"]
        self.assertEqual(sc["path"], "")
        self.assertEqual([x["name"] for x in sc["entries"]], ["Docs", "link"])
        self.assertEqual(sc["entries"][1]["kind"], "link")
        for p in ("/", "../", ".private", "Docs/../", "link", "termuxGPT"):
            self.assertTrue(self.result("fm_list", path=p)["is_error"], p)

    def test_preview_and_stale(self):
        e = self.entry("Docs/a.txt")
        self.assertEqual(self.result("fm_preview", path=e["path"], expected=e["expected"])["structuredContent"]["text"], "fixture text")
        (self.root / "Docs/a.txt").write_text("updated")
        self.assertTrue(self.result("fm_preview", path=e["path"], expected=e["expected"])["is_error"])

    def test_binary_and_limit(self):
        (self.root / "Docs/a.txt").write_bytes(b"\0test")
        e = self.entry("Docs/a.txt")
        self.assertTrue(self.result("fm_preview", path=e["path"], expected=e["expected"])["structuredContent"]["binary"])
        (self.root / "Docs/a.txt").write_text("a" * (fm.PREVIEW_BYTES + 1))
        e = self.entry("Docs/a.txt")
        p = self.result("fm_preview", path=e["path"], expected=e["expected"])["structuredContent"]
        self.assertTrue(p["truncated"])
        self.assertEqual(len(p["text"]), fm.PREVIEW_BYTES)

    def test_create_confirmation(self):
        self.assertTrue(self.mutate("mkdir", "New", confirmed=False)["is_error"])
        self.assertFalse((self.root / "New").exists())
        self.assertNotIn("is_error", self.mutate("mkdir", "New"))
        self.assertTrue(self.mutate("mkdir", "New")["is_error"])

    def test_copy_rename_move_no_overwrite(self):
        self.assertNotIn("is_error", self.mutate("copy", "Docs/a.txt", "b.txt"))
        self.assertEqual((self.root / "b.txt").read_text(), "fixture text")
        self.assertTrue(self.mutate("copy", "Docs/a.txt", "b.txt")["is_error"])
        self.assertTrue(self.mutate("move", "Docs/a.txt", "b.txt")["is_error"])
        self.assertEqual((self.root / "b.txt").read_text(), "fixture text")
        self.assertNotIn("is_error", self.mutate("rename", "Docs/a.txt", "Docs/c.txt"))
        self.assertFalse((self.root / "Docs/a.txt").exists())
        self.assertNotIn("is_error", self.mutate("move", "Docs/c.txt", "c.txt"))
        self.assertEqual((self.root / "c.txt").read_text(), "fixture text")
        self.assertFalse(any(x.name.startswith(".tmcp-copy-") for x in self.root.iterdir()))

    def test_trash_restore_metadata(self):
        sc = self.mutate("trash", "Docs/a.txt")["structuredContent"]
        stored = self.root / sc["trash_path"]
        self.assertFalse((self.root / "Docs/a.txt").exists())
        self.assertEqual(stored.read_text(), "fixture text")
        self.assertEqual(json.loads((stored.parent / "restore.json").read_text())["original"], "Docs/a.txt")
        self.assertTrue(self.result("fm_list", path="termuxGPT")["is_error"])

    def test_folder_operations_and_symlinks(self):
        self.assertTrue(self.mutate("move", "Docs", "Docs/nested")["is_error"])
        self.assertTrue(self.mutate("copy", "Docs", "New")["is_error"])
        self.assertTrue(self.mutate("move", "link", "New")["is_error"])
        self.assertTrue(self.mutate("copy", "Docs/a.txt", "link/x.txt")["is_error"])
        self.assertNotIn("is_error", self.mutate("rename", "Docs", "Renamed"))
        self.assertTrue((self.root / "Renamed/a.txt").is_file())

    def test_paging_and_filter(self):
        for i in range(24):
            (self.root / f"item-{i:02}").touch()
        page = fm.listing()
        self.assertEqual(len(page["entries"]), 10)
        self.assertEqual(page["total"], 26)
        self.assertEqual(len(fm.listing(offset=20)["entries"]), 6)
        self.assertEqual(fm.listing(query="ITEM-2")["total"], 4)

    def test_stale_mutation(self):
        e = self.entry("Docs/a.txt")
        (self.root / "Docs/a.txt").write_text("changed")
        self.assertTrue(self.result("fm_mutate", action="trash", path=e["path"], expected=e["expected"], confirmed=True)["is_error"])
        self.assertEqual((self.root / "Docs/a.txt").read_text(), "changed")

if __name__ == "__main__":
    unittest.main()
