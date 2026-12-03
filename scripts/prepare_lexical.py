#!/usr/bin/env python3
"""Build local word completion and n-gram tables from pinned public sentences."""

import bz2
from collections import Counter, defaultdict
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import unicodedata
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "build/lexical/source"
CORPUS_SOURCE = ROOT / "latin/data/source"
DATA = ROOT / "build/lexical/share/fcitx5/natsc-latin"
REVISION = "4f1df64b2e8e14751aa7c2205d170ca016071315"
CORPORA = {
    "en": ("eng", "English", "eng_sentences_CC0.tsv.bz2", "CC0-1.0", "a144a0c52f8be13bee7cc30eb109eb5836803f22128a8ef8376c1ca5c6c5cf8a", 1288635),
    "fr": ("fra", "Français", "fra_sentences_CC0.tsv.bz2", "CC0-1.0", "cf4509f2f3fd542222be2cf085d0d814ce3f9405263c5746bcc965d7e83dfd08", 313297),
    "de": ("deu", "Deutsch", "deu_sentences_detailed_50k.tsv.bz2", "CC-BY-2.0-FR", "2a331169b01e8d1a7d22aa0573f9276735a1af76e479ba268420115b37b777ac", 1076416),
    "hu": ("hun", "Magyar", "hun_sentences_detailed_50k.tsv.bz2", "CC-BY-2.0-FR", "efa91faeb41463957206d4d7d61211b048aa550ee8e6f68c4e903f13f7fda64e", 1065772),
}
SPELLING_FILES = {
    "fr.aff": ("fr_FR/dictionaries/fr.aff", "c176610cd5dc4846806a65ddd029f422d87978bf58f224aa44222662a16a2de5", 199870),
    "fr.dic": ("fr_FR/dictionaries/fr.dic", "b78a868e31dd6e373b6c3217969afb898a9acde828a5e7ef97308da42218c88c", 1236490),
    "README_dict_fr.txt": ("fr_FR/dictionaries/README_dict_fr.txt", "4a25abf740ad6ba5e8d0cfc0d2ffadc3c13c303f8fe389f323b061a389350f83", 2758),
    "de.aff": ("de/de_DE_frami.aff", "646bf3333ac69c23e9d794533ee5241d6f755c359e8fe10a648f87613743d594", 19067),
    "de.dic": ("de/de_DE_frami.dic", "4ca3c958b0e5545910999bc246f668840bf8ede3df8e5e6790d05edd5a586c38", 4356903),
    "README_dict_de.txt": ("de/README_de_DE_frami.txt", "c141f4f79c428b7348b5012836f4ad3db4d124f288f15effc22696dc876512ae", 752),
    "COPYING_dict_de_GPLv2.txt": ("de/COPYING_GPLv2", "e7431ac20e815b6797369e802f9e4bb1b0082485060d8b096235f035d741bd89", 17992),
    "hu.aff": ("hu_HU/hu_HU.aff", "f3a2748dd535cfde2142ab17d0f7f8e4787b03fb25a60829c69ac8d493db4802", 2316267),
    "hu.dic": ("hu_HU/hu_HU.dic", "97293d670ad4a3b8e7eebef7e25c6e8e939b914c64b6b4672b2bf416b768f990", 1786144),
    "README_dict_hu.txt": ("hu_HU/README_hu_HU.txt", "52b17fc3d53b6935eab747a71894507d702f7f0fde379c819c16cc803005fc84", 1190),
}
WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*", re.UNICODE)


def normalized(text):
    return unicodedata.normalize("NFC", text.replace("’", "'").casefold())


def is_latin_letter(ch):
    codepoint = ord(ch)
    return (codepoint < 0x250 or 0x1e00 <= codepoint <= 0x1eff) and unicodedata.category(ch) in (
        "Lu", "Ll", "Lt", "Lm", "Lo"
    )


def valid_token(word):
    return bool(word) and len(word) <= 64 and all(
        is_latin_letter(ch) or (ch in ("'", "’") and 0 < index < len(word) - 1 and word[index - 1] not in ("'", "’"))
        for index, ch in enumerate(word)
    )


def atomic_write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as target:
            pending = Path(target.name)
            target.write(payload)
        os.chmod(pending, 0o644)
        pending.replace(path)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def download(url, path, sha256, size):
    if path.exists():
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
            raise RuntimeError(f"Preserving unexpected source: {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as target:
            pending = Path(target.name)
            with urlopen(url, timeout=60) as source:
                while chunk := source.read(1024 * 1024):
                    target.write(chunk)
                    if target.tell() > size:
                        raise RuntimeError("Source exceeds expected size")
        if pending.stat().st_size != size or hashlib.sha256(pending.read_bytes()).hexdigest() != sha256:
            raise RuntimeError("Source checksum mismatch; keep the recorded snapshot")
        pending.replace(path)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def split_sentences(path, language):
    training, heldout, seen = [], [], set()
    with bz2.open(path, "rt", encoding="utf-8") as source:
        for line in source:
            columns = line.rstrip("\n").split("\t")
            if len(columns) < 3 or columns[1] != language:
                raise ValueError("Unexpected Tatoeba row")
            runs, current, valid_count = [], [], 0
            for word in WORD.findall(unicodedata.normalize("NFC", columns[2])):
                if valid_token(word):
                    current.append(word)
                    valid_count += 1
                elif current:
                    runs.append(current)
                    current = []
            if current:
                runs.append(current)
            if valid_count < 2:
                continue
            key = " ".join(normalized(word) for run in runs for word in run)
            if key in seen:
                continue
            seen.add(key)
            target = heldout if int(hashlib.sha256(key.encode()).hexdigest(), 16) % 10 == 0 else training
            target.extend(runs)
    return training, heldout


def corpus_notice(path, language):
    authors = set()
    with bz2.open(path, "rt", encoding="utf-8") as source:
        for line in source:
            columns = line.rstrip("\n").split("\t")
            if len(columns) != 6 or columns[1] != language or columns[3] in ("", "\\N"):
                raise ValueError("Detailed corpus requires a named author")
            authors.add(columns[3])
    return ("Tatoeba sentence corpus — https://tatoeba.org\n"
            "License: CC BY 2.0 FR — https://creativecommons.org/licenses/by/2.0/fr/\n"
            "First 50,000 named-owner rows in the official detailed export.\n"
            "Original sentence IDs, authors and text are retained in latin/data/source/.\n"
            "Model derivation: NFC/casefold, tokenization, deduplication and n-gram counts.\n"
            "No warranty is provided. Authors (Tatoeba usernames):\n" + "\n".join(sorted(authors)) + "\n").encode()


def dictionary_payload(name, payload):
    if name not in ("de.aff", "de.dic"):
        return payload
    text = payload.decode("iso-8859-1")
    if name == "de.aff":
        # Hunspell consumes UTF-8 input; the pinned German dictionary uses Latin-1.
        text = text.replace("SET ISO8859-1", "SET UTF-8\nFLAG UTF-8")
    return text.encode("utf-8")


def counts(sentences):
    unigrams, ngrams = Counter(), Counter()
    for tokens in sentences:
        tokens = list(map(normalized, tokens))
        unigrams.update(tokens)
        for index, word in enumerate(tokens):
            for width in (1, 2):
                if index >= width:
                    ngrams[(" ".join(tokens[index-width:index]), word)] += 1
    return unigrams, ngrams


def write_model(path, language, name, sentences):
    unigrams, ngrams = counts(sentences)
    forms = Counter((normalized(word), word) for tokens in sentences for word in tokens)
    display = {}
    for (key, word), count in sorted(forms.items(), key=lambda item: (-item[1], item[0][1])):
        display.setdefault(key, word)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        pending = Path(temp.name)
    try:
        with closing(sqlite3.connect(pending)) as db, db:
            db.executescript("""
                CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE words(word TEXT PRIMARY KEY, display TEXT NOT NULL, count INTEGER NOT NULL) WITHOUT ROWID;
                CREATE TABLE ngrams(context TEXT NOT NULL, word TEXT NOT NULL, count INTEGER NOT NULL,
                                    PRIMARY KEY(context, word)) WITHOUT ROWID;
                CREATE INDEX ranked_context ON ngrams(context, count DESC, word);
            """)
            db.executemany("INSERT INTO metadata VALUES (?,?)", [("format_version", "2"), ("language", language), ("name", name)])
            db.executemany("INSERT INTO words VALUES (?,?,?)", [(word, display[word], count) for word, count in sorted(unigrams.items())])
            db.executemany("INSERT INTO ngrams VALUES (?,?,?)", [(context, word, count) for (context, word), count in sorted(ngrams.items())])
            db.execute("PRAGMA user_version=2")
        os.chmod(pending, 0o644)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)
    return unigrams, ngrams


def evaluate(ngrams, sentences):
    ranked = defaultdict(list)
    for (context, word), count in ngrams.items():
        ranked[context].append((count, word))
    for context in ranked:
        ranked[context] = [word for count, word in sorted(ranked[context], key=lambda item: (-item[0], item[1]))[:5]]
    total = covered = correct = 0
    for tokens in sentences:
        tokens = list(map(normalized, tokens))
        for index in range(1, len(tokens)):
            total += 1
            context = " ".join(tokens[max(0, index-2):index])
            candidates = ranked.get(context) or ranked.get(tokens[index-1], [])
            covered += bool(candidates)
            correct += tokens[index] in candidates
    return {"tokens": total, "covered": covered, "top5_correct": correct,
            "top5_accuracy": round(correct / total, 4) if total else 0}


def main():
    SOURCE.mkdir(parents=True, exist_ok=True)
    DATA.mkdir(parents=True, exist_ok=True)
    report = {"corpus": "Tatoeba per-language exports; pinned CC0 and attributed detailed subsets",
              "source": "https://tatoeba.org", "training": "word unigram + bigram/trigram counts",
              "split": "SHA256(space-joined normalized tokens) modulo 10; 0 is heldout; token-sequence duplicates removed",
              "display": "Most frequent original NFC spelling per normalized word; lookup keys use casefold",
              "languages": {}}
    for language, (code, name, filename, license_name, sha, size) in CORPORA.items():
        file = CORPUS_SOURCE / filename
        if not file.is_file():
            raise FileNotFoundError(f"Missing bundled corpus snapshot: {file}")
        export = f"{code}_sentences_CC0.tsv.bz2" if license_name == "CC0-1.0" else f"{code}_sentences_detailed.tsv.bz2"
        url = f"https://downloads.tatoeba.org/exports/per_language/{code}/{export}"
        download(url, file, sha, size)
        if license_name != "CC0-1.0":
            atomic_write(DATA / f"README_corpus_{language}.txt", corpus_notice(file, code))
        training, heldout = split_sentences(file, code)
        model = DATA / f"{language}.sqlite3"
        unigrams, ngrams = write_model(model, language, name, training)
        report["languages"][language] = {"url": url, "snapshot": filename, "license": license_name, "sha256": sha, "size_bytes": size,
            "training_sentences": len(training), "heldout_sentences": len(heldout),
            "words": len(unigrams), "ngrams": len(ngrams), "evaluation": evaluate(ngrams, heldout),
            "model_sha256": hashlib.sha256(model.read_bytes()).hexdigest(), "model_size_bytes": model.stat().st_size}
    report["spelling"] = {"revision": REVISION, "licenses": {"fr": "MPL-2.0", "de": "GPL-2.0", "hu": "MPL-2.0"},
                          "german_conversion": "ISO-8859-1 to UTF-8; SET and FLAG UTF-8 in affix file", "files": {}}
    for name, (source_path, sha, size) in SPELLING_FILES.items():
        file = SOURCE / name
        url = f"https://raw.githubusercontent.com/LibreOffice/dictionaries/{REVISION}/{source_path}"
        download(url, file, sha, size)
        payload = dictionary_payload(name, file.read_bytes())
        atomic_write(DATA / name, payload)
        report["spelling"]["files"][name] = {"url": url, "sha256": sha, "size_bytes": size,
                                              "output_sha256": hashlib.sha256(payload).hexdigest(), "output_size_bytes": len(payload)}
    atomic_write(DATA / "SOURCES.json", (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode())
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
