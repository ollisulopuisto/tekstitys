"""Start the packaged speech worker and have it read a sound file.

    worker_smoke.py path/to/orukeet-worker [--model]

--model also downloads the model (about 700 MB) and transcribes with it, which
shows that the signed worker can load the speech runtime it downloads."""

import json
import math
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

RATE = 16_000


def main() -> int:
    worker, *options = sys.argv[1:]
    with tempfile.TemporaryDirectory() as directory:
        audio = Path(directory) / "tone.wav"
        with wave.open(str(audio), "wb") as file:
            file.setnchannels(1)
            file.setsampwidth(2)
            file.setframerate(RATE)
            tone = (int(9000 * math.sin(i / 6)) for i in range(2 * RATE))
            file.writeframes(b"".join(struct.pack("<h", value) for value in tone))
        requests = [{"id": 1, "action": "smoke", "audio": str(audio)}]
        if "--model" in options:
            requests.append({"id": 2, "audio": str(audio)})
        done = subprocess.run(
            [worker, "--worker"],
            input="".join(json.dumps(request) + "\n" for request in requests),
            capture_output=True,
            text=True,
            timeout=900,
        )
    print(done.stdout, done.stderr[-3000:], sep="\n")
    answers = {}
    for line in done.stdout.splitlines():
        if line.startswith("{"):
            answer = json.loads(line)
            answers[answer["id"]] = answer
    ok = answers.get(1, {}).get("result", {}).get("samples", 0) >= RATE
    if len(requests) == 2:
        ok = ok and "text" in answers.get(2, {}).get("result", {})
    print(
        "worker OK" if ok else "::error::The speech worker did not answer as expected"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
