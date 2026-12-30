"""Small synthetic alpha and rule checks, no game or network required."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

try:
    from PIL import Image
except ImportError:
    Image = None

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "galgame-sprite-extractor" / "scripts" / "compose.py"


@unittest.skipIf(Image is None, "Pillow required for composition tests")
class ComposeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.dest = self.root / "result"
        self.source = self.root / "layers"
        self.source.mkdir()
        data = (
            "\t\t\t\t5\t4\n"
            "0\tface\t2\t1\t1\t1\t0\t128\t1\t2\t7\teye\n"
            "0\tbase\t1\t1\t2\t2\t0\t255\t1\t1\t\tbody\n"
            "2\thead\t0\t0\t0\t0\t0\t255\t1\t7\n"
        )
        (self.source / "x.txt").write_text(data, encoding="utf-16")
        self.info = self.source / "x_info.txt"
        self.rules = (
            "dress\tD\tbase\tbase\n"
            "dress\tD\tdiff\tP\t\thead\n"
            "face\tclosed#Z\tbase\tface\n"
            "face\topen#P@D\tbase\tface\teye==2\n"
            "face\tother\tbase\tface$lip0\n"
        )
        self.info.write_text(self.rules, encoding="utf-8")
        Image.new("RGBA", (2, 2), "blue").save(self.source / "body.png")
        Image.new("RGBA", (1, 1), "red").save(self.source / "eye.png")

    def cli(self, op, *args, code=0):
        options = ["--base", "1", "--out", str(self.dest)] if op == "render" else []
        proc = subprocess.run([sys.executable, str(SCRIPT), op, str(self.source), *options, *args],
                              capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def test_list_and_preview(self):
        bases = self.cli("list")["bases"]
        self.assertEqual(bases[0]["dresses"], [{"name": "D", "poses": ["P"]}])
        self.assertEqual(bases[0]["faces"], ["closed", "open", "other"])
        result = self.cli("render")
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["files"][0]["face"], "open")
        path = Path(result["files"][0]["path"])
        with Image.open(path) as src:
            self.assertEqual(src.size, (5, 4))
            self.assertEqual(src.getpixel((2, 1)), (128, 0, 127, 255))
            self.assertEqual(src.getpixel((0, 0)), (0, 0, 0, 0))
        old = path.read_bytes()
        self.assertTrue(self.cli("render", code=1)["errors"])
        self.assertEqual(path.read_bytes(), old)

    def test_filters(self):
        self.assertTrue(self.cli("render", "--face", "closed", code=1)["errors"])
        self.assertEqual(self.cli("render", "--face", "other")["count"], 1)

    def test_missing_and_unsupported(self):
        self.info.write_text(self.rules.replace("eye==2", "unknown()"), encoding="utf-8")
        self.assertTrue(self.cli("render", code=1)["errors"])
        self.info.write_text(self.rules, encoding="utf-8")
        (self.source / "eye.png").unlink()
        self.assertEqual(self.cli("render", code=1)["count"], 0)
        self.assertFalse(self.dest.exists())


if __name__ == "__main__":
    unittest.main()
