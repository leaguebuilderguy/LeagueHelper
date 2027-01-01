import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(importlib.util.find_spec("PIL"), "Pillow is a desktop build dependency")
class InstallerArtTests(unittest.TestCase):
    def test_every_scaling_size_gets_its_own_bitmap_and_setup_uses_them(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as folder:
            subprocess.run(
                [sys.executable, str(ROOT / "tools" / "generate_installer_art.py"), "--output-dir", folder],
                check=True, capture_output=True)
            sizes = {}
            for kind in ("Large", "Small"):
                sizes[kind] = set()
                for path in Path(folder).glob(f"Wizard-{kind}-*.bmp"):
                    with Image.open(path) as image:
                        sizes[kind].add(image.size)
        # 100% and 150% scaling, from the Inno Setup documentation.
        self.assertLessEqual({(202, 386), (336, 643)}, sizes["Large"])
        self.assertLessEqual({(58, 58), (97, 97)}, sizes["Small"])
        script = (ROOT / "packaging" / "LeagueHelper.iss").read_text(encoding="utf-8")
        self.assertIn(r"WizardImageFile=..\build\desktop\Wizard-Large-*.bmp", script)
        self.assertIn(r"WizardSmallImageFile=..\build\desktop\Wizard-Small-*.bmp", script)


if __name__ == "__main__":
    unittest.main()
