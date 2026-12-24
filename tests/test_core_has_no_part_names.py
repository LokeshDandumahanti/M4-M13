"""The core serves every project, so the names of one part may only appear in its project folder."""
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCANNED = ("core", "modules", "schemas", "workbench", "orchestrator.py")
SUFFIXES = {".py", ".js", ".html", ".css", ".json", ".yaml"}
# Plans saved as version 1.0.0 used the first project's names, so the module that reads them must know them.
EXEMPT = {"core/compat_1_0.py"}
PART = re.compile(r"(?<![a-z])(seats?|tracks?|risers?|C5|SRB)(?![a-z0-9])", re.IGNORECASE)
FLOOR = re.compile(r"(?<![a-z])(?<!math\.)floors?(?![a-z0-9])", re.IGNORECASE)
FLOOR_FOLDERS = ("modules/m5_screening/", "modules/m8_cae_prep/")
# A joint seats under clamp load, and a slider has a track. Neither names a part.
ORDINARY = ("joints seat under clamp load", "seat under preload", "wb-track")


def part_names(root: Path = ROOT) -> list[str]:
    found = []
    for top in SCANNED:
        path = root / top
        for file in [path] if path.is_file() else sorted(path.rglob("*")):
            name = file.relative_to(root).as_posix()
            if file.suffix not in SUFFIXES or name in EXEMPT or "/vendor/" in name:
                continue
            for number, line in enumerate(file.read_text(encoding="utf-8").splitlines(), start=1):
                for phrase in ORDINARY:
                    line = line.replace(phrase, "")
                hit = PART.search(line) or (FLOOR.search(line) if name.startswith(FLOOR_FOLDERS) else None)
                if hit:
                    found.append(f"{name}:{number}: {hit.group()}")
    return found


class TestCoreHasNoPartNames(unittest.TestCase):
    def test_the_core_names_no_part(self):
        self.assertEqual(part_names(), [])

    def test_a_banned_word_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "modules" / "m8_cae_prep").mkdir(parents=True)
            file = root / "modules" / "m8_cae_prep" / "deck.py"
            for text in ("track_hole = 1", "# SRB-PER-001", "CONCEPT = 'C5_gusseted'", "floor_pad = 2", "seat_riser"):
                with self.subTest(text=text):
                    file.write_text(text, encoding="utf-8")
                    self.assertEqual(len(part_names(root)), 1)
            file.write_text("# joints seat under clamp load\nn = math.floor(2.5)\ncoarse = SEATED_REF\n", encoding="utf-8")
            self.assertEqual(part_names(root), [])


if __name__ == "__main__":
    unittest.main()
