"""Local black-box checks for selection and archive handling using synthetic bytes."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "galgame-sprite-extractor" / "scripts" / "yolksprite.py"


def chunk(tag, data):
    return tag + struct.pack("<Q", len(data)) + data


def xp3(name, data, protected=False, broken=False):
    stream = zlib.compress(data)
    path = name.encode("utf-16-le")
    info = struct.pack("<IQQH", int(protected), len(data), len(stream), len(path) // 2) + path
    parts = struct.pack("<IQQQ", 1, 19, len(data), len(stream))
    index = chunk(b"File", chunk(b"info", info) + chunk(b"segm", parts)
                  + chunk(b"adlr", struct.pack("<I", zlib.adler32(data) ^ int(broken))))
    return (b"XP3\r\n \n\x1a\x8bg\x01" + struct.pack("<Q", 19 + len(stream)) + stream
            + struct.pack("<BQ", 0, len(index)) + index)


class TestCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = self.home / "Game 日本語"
        self.root.mkdir()
        self.dest = self.home / "out"

    def call(self, command, *args, status=0):
        r = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPT), command, str(self.root),
                            "--out", str(self.dest), *args], capture_output=True, timeout=20)
        self.assertEqual(r.returncode, status, r.stdout + r.stderr)
        return json.loads(r.stdout)

    def test_scan_plan_select(self):
        with zipfile.ZipFile(self.root / "resources.zip", "w") as z:
            for name in ["小爱", "小美"]:
                for i in [10, 2, 1]:
                    z.writestr(f"立绘/{name}/表情{i}.png", b"x" * i)
            for other in ["bg/scene.png", "cg/chara_scene.png", "voice/b.ogg", "foo.ks", "bgm/a.mp3"]:
                z.writestr(other, b"ignored")
        s = self.call("scan")
        self.assertEqual((s["files"], s["bytes"]), (6, 26))
        self.assertFalse(s["game_started"])
        args = ["--scan-id", s["scan_id"], "--character", "小爱", "--character", "小美",
                "--limit", "2", "--kind", "expressions"]
        self.assertEqual(self.call("plan", *args)["known_bytes"], 6)
        self.assertFalse(self.dest.exists())
        r = self.call("extract", *args)
        self.assertEqual(r["by_character"], {"小爱": 2, "小美": 2})
        self.assertEqual((r["headers_checked"], r["bad_headers"]), (4, 4))
        self.assertNotEqual(self.call("extract", *args)["output"], r["output"])
        report = json.loads(Path(r["report"]).read_text(encoding="utf8"))
        self.assertEqual(len(report["manifest"]), 4)
        for item in report["manifest"]:
            file = Path(r["output"]) / item["path"]
            self.assertNotIn("10", file.name)
            self.assertEqual(hashlib.sha256(file.read_bytes()).hexdigest(), item["sha256"])

    def test_bad_paths_and_mixed_archives(self):
        with zipfile.ZipFile(self.root / "mix.zip", "w") as z:
            for n in ["../stand/sneak.png", "stand/CON.jpg", "D:/stand/a.png", "stand/a/ok.png"]:
                z.writestr(n, b"ok")
        (self.root / "other.pak").write_bytes(b"")
        (self.root / "data.xp3").write_bytes(xp3("stand/b/c.png", b"image"))
        (self.root / "skip.xp3").write_bytes(xp3("stand/c/d.png", b"skip", protected=True))
        r = self.call("scan")
        self.assertEqual(r["files"], 2)
        self.assertGreaterEqual(r["warning_count"], 5)
        self.assertEqual(self.call("extract", "--all")["saved_bytes"], 7)
        self.assertFalse(list(self.home.rglob("sneak.png")))

    def test_bad_checksum_partial(self):
        (self.root / "a.xp3").write_bytes(xp3("stand/hero/m.png", b"incomplete", broken=True))
        (self.root / "stand_hero.png").write_bytes(b"raw")
        r = self.call("extract", "--all", status=2)
        self.assertEqual((r["status"], r["saved"], r["error_count"]), ("partial", 1, 1))
        self.assertFalse(list(self.dest.rglob("m.png")))

    def test_rules_follow_related_images(self):
        (self.root / "x.txt").write_text("0\tface\t2\t1\t1\t1\t0\t128\t1\t2\t7\teye\n", encoding="utf16")
        (self.root / "x_info.txt").write_text("face\topen\tbase\tface\n", encoding="utf8")
        (self.root / "eye.png").write_bytes(b"png")
        (self.root / "title.png").write_bytes(b"ignored")
        s = self.call("scan")
        self.assertEqual(s["groups"][0]["kinds"], {"expressions": 1, "rules": 2})
        self.assertEqual(self.call("extract", "--character", "x")["saved"], 3)

    def test_invalid_selections_and_change(self):
        self.assertEqual(self.call("scan")["status"], "empty")
        (self.root / "sprites").mkdir()
        a = self.root / "sprites" / "Alice_01.png"
        a.write_bytes(b"A")
        inventory = self.call("scan")
        a.write_bytes(b"AB")
        for args in [["--character", "Bob"], ["--all", "--limit", "0"], ["--all", "--scan-id", inventory["scan_id"]]]:
            self.assertEqual(self.call("extract", *args, status=1)["status"], "failed")
        self.assertFalse(self.dest.exists())
        self.assertEqual(self.call("extract", "--character", "1")["saved_bytes"], 2)

    def test_sprite_only_root_and_repeat(self):
        (self.root / "sample.png").write_bytes(b"art")
        self.assertEqual(self.call("scan")["files"], 0)
        self.assertEqual(self.call("scan", "--sprite-root")["files"], 1)
        self.assertEqual(self.call("extract", "--all", "--sprite-root")["saved"], 1)
        self.assertFalse((self.root / ".yolksprite-output").exists())


if __name__ == "__main__":
    unittest.main()
