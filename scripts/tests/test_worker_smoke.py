"""The release's check of the speech worker, against stand-ins for the worker."""

import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

SMOKE = Path(__file__).resolve().parents[1] / "ci" / "worker_smoke.py"

# Answers as orukeet_worker.py does, and notes what it installed for which device.
WORKER = """\
    import json, os, sys
    from pathlib import Path
    note = Path(os.environ.get("CAPSLAP_ORUKEET_CACHE", ".")) / "installation.json"
    TRACE = "\\n".join(f"{n} libsomething.dylib 0x0000 some_function + 1" for n in range(300))
    def crash(why):
        sys.stderr.write(why + "\\n" + TRACE + "\\n")
        sys.stderr.flush()
        os.abort()
    def install():
        if not note.is_file():
            note.parent.mkdir(parents=True, exist_ok=True)
            note.write_text(json.dumps({"device": "metal", "model": "m"}))
        return json.loads(note.read_text())["device"]
    def answer(request, **result):
        print(json.dumps({"id": request["id"], "result": result}), flush=True)
    for line in sys.stdin:
        request = json.loads(line)
        if request.get("action") == "smoke":
            answer(request, samples=32000)
        elif request.get("action") == "install":
            INSTALL
            install()
            answer(request, ready=True)
        else:
            if install() == "metal":
                crash("ggml_metal_op_encode: error: unsupported op 'PAD'")
            TRANSCRIBE
            answer(request, text="", segments=[])
"""


class TheCheckOfTheSpeechWorker(unittest.TestCase):
    def check(self, *options, install="pass", transcribe="pass"):
        code = textwrap.dedent(WORKER)
        code = code.replace("INSTALL", install).replace("TRANSCRIBE", transcribe)
        with tempfile.TemporaryDirectory() as directory:
            worker = Path(directory) / "worker"
            worker.write_text(f"#!{sys.executable}\n{code}")
            worker.chmod(0o755)
            return subprocess.run(
                [sys.executable, str(SMOKE), str(worker), *options],
                capture_output=True,
                text=True,
                cwd=directory,
                timeout=60,
            )

    def test_a_build_machine_without_a_real_graphics_chip_does_not_fail_it(self):
        done = self.check("--model")
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_a_worker_that_cannot_load_or_transcribe_fails_it_and_says_why(self):
        for broken in ("install", "transcribe"):
            why = f"dlopen error: {broken} has no valid signature"
            done = self.check("--model", **{broken: f"crash({why!r})"})
            self.assertEqual(done.returncode, 1, broken)
            self.assertIn(why, done.stdout)
            self.assertIn("::error::", done.stdout)

    def test_without_the_model_nothing_is_downloaded(self):
        done = self.check(install="crash('no')", transcribe="crash('no')")
        self.assertEqual(done.returncode, 0, done.stdout)


if __name__ == "__main__":
    unittest.main()
