"""Start the packaged speech worker and have it read a sound file.

    worker_smoke.py path/to/orukeet-worker [--model]

--model also has it download the speech runtime and the model (about 700 MB), load
both, and transcribe. That shows that the signed worker may load what it downloads.

It transcribes on the processor. The build machines are virtual Macs whose graphics
chip cannot do all that the model asks for, and the runtime aborts there
(ggml_metal_op_encode). So transcribing on a real Mac's graphics chip is not tested
here."""

import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

RATE = 16_000
SAYS_WHY = ("error", "unsupported", "assert", "abort", "exception")


def ask(worker: list[str], requests: list[dict], cache: Path) -> dict:
    """The worker's answers by their id; what it said goes to the log."""
    done = subprocess.run(
        worker,
        input="".join(json.dumps(request) + "\n" for request in requests),
        capture_output=True,
        text=True,
        errors="replace",
        timeout=900,
        env=os.environ | {"CAPSLAP_ORUKEET_CACHE": str(cache)},
    )
    said = done.stderr.splitlines()
    # A crash ends in a long list of functions; the reason comes before it.
    why = [line for line in said if any(word in line.lower() for word in SAYS_WHY)]
    print(done.stdout, f"exit code {done.returncode}", *why[:20], sep="\n")
    print("the end of what it said:", *said[-40:], sep="\n")
    answers = {}
    for line in done.stdout.splitlines():
        if line.startswith("{"):
            answer = json.loads(line)
            answers[answer["id"]] = answer.get("result", {})
    return answers


def transcribe_on_the_processor(cache: Path) -> None:
    """Change the worker's note of what it installed, so that it does."""
    note = cache / "installation.json"
    installed = json.loads(note.read_text(encoding="utf-8"))
    print("installed for:", installed["device"])
    note.write_text(json.dumps(installed | {"device": "cpu"}), encoding="utf-8")


def check(worker: list[str], with_model: bool, directory: Path) -> str:
    """What the worker failed to do; empty when all went well."""
    audio, cache = directory / "tone.wav", directory / "cache"
    with wave.open(str(audio), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        tone = (int(9000 * math.sin(i / 6)) for i in range(2 * RATE))
        file.writeframes(b"".join(struct.pack("<h", value) for value in tone))
    requests = [{"id": 1, "action": "smoke", "audio": str(audio)}]
    if with_model:
        requests.append({"id": 2, "action": "install"})
    answers = ask(worker, requests, cache)
    if answers.get(1, {}).get("samples", 0) < RATE:
        return "read a sound file"
    if not with_model:
        return ""
    if not answers.get(2, {}).get("ready"):
        return "load the runtime and the model it downloads"
    transcribe_on_the_processor(cache)
    answers = ask(worker, [{"id": 3, "audio": str(audio)}], cache)
    return "" if "text" in answers.get(3, {}) else "transcribe"


def main() -> int:
    worker, *options = sys.argv[1:]
    with tempfile.TemporaryDirectory() as directory:
        failed = check([worker, "--worker"], "--model" in options, Path(directory))
    print(f"::error::The speech worker could not {failed}" if failed else "worker OK")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
