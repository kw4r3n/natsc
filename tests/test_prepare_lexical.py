import bz2
from contextlib import closing
import importlib.util
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("prepare_lexical", Path(__file__).resolve().parents[1] / "scripts/prepare_lexical.py")
lexical = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lexical)


class LexicalTests(unittest.TestCase):
    def test_interrupted_atomic_publish_preserves_old_file_and_removes_temporary(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "dictionary"
            path.write_bytes(b"old valid dictionary")
            with patch.object(Path, "replace", side_effect=OSError("simulated interruption")):
                with self.assertRaisesRegex(OSError, "simulated interruption"):
                    lexical.atomic_write(path, b"replacement dictionary")
            self.assertEqual(path.read_bytes(), b"old valid dictionary")
            self.assertEqual(list(path.parent.iterdir()), [path])
            lexical.atomic_write(path, b"replacement dictionary")
            self.assertEqual(path.read_bytes(), b"replacement dictionary")
            self.assertEqual(path.stat().st_mode & 0o777, 0o644)

    def test_unexpected_cached_source_is_preserved_without_network(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "source"
            path.write_bytes(b"keep my file")
            with patch.object(lexical, "urlopen", side_effect=AssertionError("network")):
                with self.assertRaisesRegex(RuntimeError, "Preserving unexpected"):
                    lexical.download("https://example.invalid", path, "0" * 64, 12)
            self.assertEqual(path.read_bytes(), b"keep my file")

    def test_unicode_tokens_and_context_counts(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "tokens.bz2"
            path.write_bytes(bz2.compress(
                ("1\teng\tL’ÉCOLE, café! Don't 42 UTF_8\tdate\n"
                 "2\teng\tStraße, GRÜẞE; ÁRVÍZTŰRŐ TÜKÖRFÚRÓGÉP\tdate\n"
                 "3\teng\tWe breathe CO₂ every day.\tdate\n"
                 "4\teng\tRead Baháʼí books here.\tdate\n"
                 "5\teng\tValue of π is irrational.\tdate\n"
                 "6\teng\tDistance in km² matters.\tdate\n"
                 "7\teng\tOnly π.\tdate\n").encode()))
            training, heldout = lexical.split_sentences(path, "eng")
            sentences = training + heldout
            self.assertIn(["L’ÉCOLE", "café", "Don't", "UTF"], sentences)
            self.assertIn(["Straße", "GRÜẞE", "ÁRVÍZTŰRŐ", "TÜKÖRFÚRÓGÉP"], sentences)
            self.assertIn(["We", "breathe"], sentences)
            self.assertIn(["every", "day"], sentences)
            self.assertIn(["Read"], sentences)
            self.assertIn(["books", "here"], sentences)
            self.assertIn(["Value", "of"], sentences)
            self.assertIn(["is", "irrational"], sentences)
            self.assertIn(["Distance", "in"], sentences)
            self.assertIn(["matters"], sentences)
            self.assertNotIn(["Only"], sentences)
            corpus_uni, corpus_ngrams = lexical.counts(sentences)
            for rejected in ("co₂", "baháʼí", "π", "km²", "only"):
                self.assertNotIn(rejected, corpus_uni)
            self.assertNotIn(("we breathe", "every"), corpus_ngrams)
            self.assertNotIn(("breathe", "every"), corpus_ngrams)
            self.assertNotIn(("read", "books"), corpus_ngrams)
            self.assertNotIn(("of", "is"), corpus_ngrams)
            self.assertNotIn(("in", "matters"), corpus_ngrams)
            self.assertEqual(corpus_ngrams[("we", "breathe")], 1)
            self.assertEqual(corpus_ngrams[("every", "day")], 1)
        uni, ngrams = lexical.counts([["we", "read", "books"], ["we", "write", "code"], ["we", "read", "books"]])
        self.assertEqual(uni["we"], 3)
        self.assertEqual(ngrams[("we read", "books")], 2)
        self.assertNotIn(("books we", "read"), ngrams)
        score = lexical.evaluate(ngrams, [["we", "read", "books"], ["new", "context"]])
        self.assertEqual((score["tokens"], score["covered"], score["top5_correct"]), (3, 2, 2))

    def test_german_dictionary_conversion_preserves_accents_and_flags(self):
        affix = b"SET ISO8859-1\nTRY \xe4\xf6\xfc\xdf\nSFX A Y 1\nSFX A 0 e .\n"
        self.assertEqual(lexical.dictionary_payload("de.aff", affix).decode(),
                         "SET UTF-8\nFLAG UTF-8\nTRY äöüß\nSFX A Y 1\nSFX A 0 e .\n")
        self.assertEqual(lexical.dictionary_payload("de.dic", b"1\nGr\xfc\xdfe/A\n").decode(), "1\nGrüße/A\n")
        self.assertEqual(lexical.dictionary_payload("hu.dic", "tűrő".encode()), "tűrő".encode())

    def test_detailed_corpus_retains_author_attribution(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "detailed.bz2"
            path.write_bytes(bz2.compress("1\thun\tJó reggelt!\tAuthorB\tdate\tdate\n2\thun\tJó estét!\tAuthorA\tdate\tdate\n".encode()))
            notice = lexical.corpus_notice(path, "hun").decode()
            self.assertIn("CC BY 2.0 FR", notice)
            self.assertIn("AuthorA\nAuthorB\n", notice)
            training, heldout = lexical.split_sentences(path, "hun")
            self.assertEqual(len(training) + len(heldout), 2)
            path.write_bytes(bz2.compress(b"1\thun\ttext\t\\N\tdate\tdate\n"))
            with self.assertRaisesRegex(ValueError, "named author"):
                lexical.corpus_notice(path, "hun")

    def test_deduplication_prevents_train_test_overlap_and_sqlite_roundtrip(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "source.bz2"
            path.write_bytes(bz2.compress("1\teng\tWe read books.\tdate\n2\teng\tWe read books!\tdate\n3\teng\tWe write code.\tdate\n".encode()))
            training, heldout = lexical.split_sentences(path, "eng")
            self.assertEqual(len(training) + len(heldout), 2)
            self.assertFalse({tuple(map(lexical.normalized, tokens)) for tokens in training} &
                             {tuple(map(lexical.normalized, tokens)) for tokens in heldout})
            model = Path(temp) / "en.sqlite3"
            lexical.write_model(model, "en", "English", [["we", "read", "books"]])
            self.assertEqual(model.stat().st_mode & 0o777, 0o644)
            with closing(sqlite3.connect(model)) as db:
                self.assertEqual(db.execute("SELECT word FROM ngrams WHERE context='we read'").fetchone()[0], "books")
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)

    def test_display_spelling_keeps_sharp_s_and_noun_capitalization(self):
        with tempfile.TemporaryDirectory() as temp:
            model = Path(temp) / "de.sqlite3"
            sentences = [["Die", "Straße", "ist", "groß"], ["Eine", "Straße", "ist", "lang"], ["die", "strasse", "ist", "leer"]]
            lexical.write_model(model, "de", "Deutsch", sentences)
            with closing(sqlite3.connect(model)) as db:
                self.assertEqual(db.execute("SELECT display,count FROM words WHERE word='strasse'").fetchone(), ("Straße", 3))
                self.assertEqual(db.execute("SELECT display FROM words WHERE word='gross'").fetchone()[0], "groß")
                self.assertEqual(db.execute("SELECT count FROM ngrams WHERE context='strasse ist' AND word='gross'").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
