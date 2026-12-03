import os
from pathlib import Path
import subprocess
import shutil
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "build/mozkey/src/bazel-bin/natsc_dictionary/natsc_dictionary"


@unittest.skipUnless(BINARY.is_file(), "Build the dictionary command with make dictionary first")
class DictionaryCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "build")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = dict(os.environ, XDG_CONFIG_HOME=str(self.root))
        self.file = self.root / "natsc/user_dictionary.db"

    def run_cli(self, *args, success=True):
        result = subprocess.run([str(BINARY), *args], env=self.env, text=True, capture_output=True, timeout=15)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
        return result

    def test_register_list_normalize_and_remove_without_touching_mozc(self):
        mozc = self.root / "mozc/user_dictionary.db"
        mozc.parent.mkdir()
        mozc.write_bytes(b"existing Mozc dictionary is separate")
        self.assertEqual(self.run_cli("list").stdout, "")
        self.assertFalse(self.file.exists())
        self.run_cli("add", "ナツスク", "Natsc", "PROPER_NOUN")
        self.assertEqual(self.run_cli("list").stdout, "なつすく\tNatsc\tPROPER_NOUN\n")
        before = self.file.read_bytes()
        self.run_cli("add", "なつすく", "Natsc", "PROPER_NOUN")
        self.assertEqual(self.file.read_bytes(), before)
        self.run_cli("add", "べつのたんご", "別の単語")
        self.run_cli("remove", "ナツスク", "Natsc")
        self.assertEqual(self.run_cli("list").stdout, "べつのたんご\t別の単語\tNOUN\n")
        self.assertEqual(mozc.read_bytes(), b"existing Mozc dictionary is separate")
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.file.parent.stat().st_mode & 0o777, 0o700)

    def test_invalid_input_never_replaces_valid_data(self):
        self.run_cli("add", "たんご", "単語")
        before = self.file.read_bytes()
        for args in [("add", "", "単語"), ("add", "漢字", "単語"),
                     ("add", "よみ", "bad\tword"), ("add", "よみ", "単語", "UNKNOWN_POS"),
                     ("add", "よみ", "単語", "NO_POS"), ("remove",), ("invalid",)]:
            self.run_cli(*args, success=False)
            self.assertEqual(self.file.read_bytes(), before)

    def test_update_and_exact_delete_are_atomic(self):
        self.run_cli("add", "ことば", "言葉", "NOUN")
        self.run_cli("add", "ことば", "言葉", "PROPER_NOUN")
        self.run_cli("update", "コトバ", "言葉", "NOUN", "ことば", "言の葉", "NOUN")
        self.assertIn("ことば\t言の葉\tNOUN\n", self.run_cli("list").stdout)
        before = self.file.read_bytes()
        for replacement in [("漢字", "失敗", "NOUN"), ("ことば", "言葉", "PROPER_NOUN")]:
            self.run_cli("update", "ことば", "言の葉", "NOUN", *replacement, success=False)
            self.assertEqual(self.file.read_bytes(), before)
        self.run_cli("update", "ない", "不在", "NOUN", "ことば", "別", "NOUN", success=False)
        self.assertEqual(self.file.read_bytes(), before)
        self.run_cli("add", "ことば", "言の葉", "PROPER_NOUN")
        self.run_cli("remove", "ことば", "言の葉", "NOUN")
        self.assertIn("ことば\t言の葉\tPROPER_NOUN\n", self.run_cli("list").stdout)
        self.assertNotIn("ことば\t言の葉\tNOUN\n", self.run_cli("list").stdout)

    @unittest.skipUnless(shutil.which("protoc"), "Requires protoc to construct metadata fixture")
    def test_update_preserves_entry_metadata(self):
        self.file.parent.mkdir()
        data = b'dictionaries { id: 1 name: "Natsc" entries { key: "kana" value: "original" pos: NOUN comment: "keep metadata" } }'
        encoded = subprocess.run(["protoc", "--encode=mozc.user_dictionary.UserDictionaryStorage", "protocol/user_dictionary_storage.proto"],
            input=data, capture_output=True, check=True, cwd=ROOT / "build/mozkey/src").stdout
        self.file.write_bytes(encoded)
        self.run_cli("update", "kana", "original", "NOUN", "kana", "edited", "NOUN")
        decoded = subprocess.run(["protoc", "--decode=mozc.user_dictionary.UserDictionaryStorage", "protocol/user_dictionary_storage.proto"],
            input=self.file.read_bytes(), capture_output=True, check=True, cwd=ROOT / "build/mozkey/src").stdout
        self.assertIn(b'comment: "keep metadata"', decoded)
        self.assertIn(b'value: "edited"', decoded)

    def test_pos_does_not_create_profile(self):
        self.assertIn("NOUN", self.run_cli("pos").stdout.splitlines())
        self.assertFalse(self.file.parent.exists())

    def test_broken_existing_dictionary_is_preserved(self):
        self.file.parent.mkdir()
        self.file.write_bytes(b"broken user dictionary\xff")
        before = self.file.read_bytes()
        self.run_cli("add", "よみ", "単語", success=False)
        self.assertEqual(self.file.read_bytes(), before)

    def test_symlinks_do_not_redirect_dictionary_writes(self):
        victim = self.root / "keep-this-file"
        victim.write_bytes(b"untouched")
        self.file.parent.mkdir()
        self.file.symlink_to(victim)
        self.run_cli("add", "よみ", "単語", success=False)
        self.assertEqual(victim.read_bytes(), b"untouched")
        self.file.unlink()
        Path(str(self.file) + ".tmp").symlink_to(victim)
        self.run_cli("add", "よみ", "単語", success=False)
        self.assertEqual(victim.read_bytes(), b"untouched")


if __name__ == "__main__":
    unittest.main()
