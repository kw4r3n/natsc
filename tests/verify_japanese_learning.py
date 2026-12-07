#!/usr/bin/env python3
"""Verify genuine Fcitx candidate learning across independent Mozc processes."""

import argparse
import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from smoke_model import scorer_socket as get_scorer_socket


ROOT = Path(__file__).resolve().parents[1]
CASES = (("koushou", "公証"), ("hashi", "箸"), ("kikan", "機関"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=ROOT / "build/benchmark/probe_japanese_learning")
    parser.add_argument("--addon-root", type=Path, default=ROOT / "build/smoke")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--dictionary-command", type=Path)
    args = parser.parse_args()
    scorer_socket = get_scorer_socket()
    if scorer_socket.exists():
        raise RuntimeError("Stop the local scorer before the Mozc-only learning probe")
    binary = args.binary.resolve(strict=True)
    addon_root = args.addon_root.resolve(strict=True)
    addon = (addon_root / "addon/natsc.so").resolve(strict=True)
    addon_sha = digest(addon)
    destination = ROOT / "build/benchmark"
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="japanese-learning-", dir=destination) as run_dir:
        run = Path(run_dir)

        def invoke(name, profile, reading, selected=None):
            command = [str(binary), str(addon_root), str(profile), reading]
            if selected is not None:
                command.append(selected)
            completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=30)
            (run / (name + ".log")).write_text(completed.stdout + completed.stderr)
            completed.check_returncode()
            rows = [json.loads(line.removeprefix("RESULT ")) for line in completed.stdout.splitlines() if line.startswith("RESULT ")]
            assert len(rows) == (7 if reading == "--dictionary-command" else 2 if selected else 1), rows
            if reading == "--dictionary-command":
                assert ".history.db.tmp" in completed.stderr and "Can't save user history data" in completed.stderr, completed.stderr
            return rows

        results = []
        for reading, selected in CASES:
            profile = run / (reading + "-trained")
            control = invoke(reading + "-control", run / (reading + "-control"), reading)[0]
            before, after = invoke(reading + "-train", profile, reading, selected)
            restart = invoke(reading + "-restart", profile, reading)[0]
            assert before["candidates"] == control["candidates"]
            assert selected in before["candidates"] and before["candidates"][0] != selected
            assert after["candidates"][0] == restart["candidates"][0] == selected
            assert after["preedit"] == restart["preedit"] == selected
            files = {path.name: path.stat().st_size for path in sorted((profile / "natsc").iterdir()) if path.is_file()}
            assert files.get("segment.db", 0) > 0 and files.get("boundary.db", 0) > 0
            results.append({"romaji": reading, "selected": selected, "initial_rank_1_based": before["candidates"].index(selected) + 1,
                            "before": before, "after_selection": after, "fresh_process_same_profile": restart,
                            "fresh_profile_control": control, "persisted_files_bytes": files})
        dictionary_result = None
        if args.dictionary_command:
            executable = args.dictionary_command.resolve(strict=True)
            profile = run / "dictionary-live-reload"
            rows = invoke("dictionary-live-reload", profile, "--dictionary-command", str(executable))
            phases = {row["phase"]: row for row in rows}
            word = "検証用Natsc登録語"
            assert word not in phases["before_dictionary_add"]["candidates"]
            assert word in phases["after_dictionary_add"]["candidates"]
            assert word not in phases["after_dictionary_remove"]["candidates"]
            assert phases["before_pending_selection"]["candidates"][0] != "公証"
            assert phases["after_failed_history_save"]["candidates"][0] == "公証"
            assert phases["after_dictionary_reload_learning"]["candidates"][0] == "公証"
            history_bytes = (profile / "natsc/.history.db").stat().st_size
            assert history_bytes > 0
            restart = invoke("dictionary-live-reload-restart", profile, "koushou")[0]
            assert restart["candidates"][0] == restart["preedit"] == "公証"
            dictionary_result = {"same_process": rows, "fresh_process_pending_choice": restart,
                                 "history_save_failure_injected_and_observed": True,
                                 "history_absent_until_fault_removed": True,
                                 "history_created_after_fault_removed_bytes": history_bytes,
                                 "cli_sha256": digest(executable)}
        assert digest(addon) == addon_sha, "Addon changed during the run; rerun against one fixed build"
        report = {"date": datetime.date.today().isoformat(), "result": "passed", "method": "Real Fcitx testfrontend key input, candidate selection + Enter, instance.save() -> Mozc SYNC_DATA, independent-process restart",
                  "addon_sha256": addon_sha, "probe_sha256": digest(binary), "log_directory": str(run.relative_to(ROOT)),
                  "scope": "Explicit Japanese conversion with no surrounding document text; no AI result was adopted",
                  "scorer_socket_absent": True,
                  "cases": results,
                  "dictionary_live_reload": dictionary_result,
                  "not_checked": ["all homophones and document contexts", "general application daily use", "AI candidate ranking interaction"]}
        rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.write_text(rendered)
        print(rendered, end="")


if __name__ == "__main__":
    main()
