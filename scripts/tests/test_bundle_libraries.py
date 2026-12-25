"""The check that every library a packaged app refers to is in it.

A release build failed on the signed app: Voikko's own libraries had been left
out, as others of the same name lay beside it. It looked for them elsewhere."""

import runpy
import struct
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECK = ROOT / "scripts/ci/check_bundle_libraries.py"
NEEDS, WEAK, RPATH = 0xC, 0x80000018, 0x8000001C


def mach_o(*commands: tuple[int, str]) -> bytes:
    """A Mac library with only a header and these load commands."""
    body = b""
    for command, text in commands:
        name = 12 if command == RPATH else 24
        raw = text.encode() + b"\0"
        size = (name + len(raw) + 7) // 8 * 8
        head = struct.pack("<3I", command, size, name).ljust(name, b"\0")
        body += (head + raw).ljust(size, b"\0")
    header = struct.pack("<4s6I", b"\xcf\xfa\xed\xfe", 0x0100000C, 0, 6, 0, 0, 0)
    header = header[:16] + struct.pack("<4I", len(commands), len(body), 0, 0)
    return header + body


def fat(arm: bytes) -> bytes:
    """The same in a file for two processors, the other one first."""
    other = mach_o((NEEDS, "/not/for/this/mac.dylib"))
    first, second = 4096, 8192
    head = struct.pack(">4sI", b"\xca\xfe\xba\xbe", 2)
    head += struct.pack(">5I", 0x01000007, 3, first, len(other), 12)
    head += struct.pack(">5I", 0x0100000C, 0, second, len(arm), 12)
    return head.ljust(first, b"\0") + other.ljust(second - first, b"\0") + arm


class BundleLibraries(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = Path(directory.name) / "A.app"
        self.put("MacOS/A", mach_o((RPATH, "@executable_path/../Frameworks")))

    def put(self, name, content):
        path = self.app / "Contents" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def missing(self, *left_out):
        check = runpy.run_path(str(CHECK))["missing"]
        return check(self.app, lambda name: name in left_out)

    def test_a_library_beside_is_not_found_when_it_is_looked_for_elsewhere(self):
        voikko = mach_o((NEEDS, "@rpath/libh.dylib"), (RPATH, "@loader_path/../.."))
        self.put("Frameworks/voikko/lib/libv.dylib", voikko)
        self.put("Frameworks/voikko/lib/libh.dylib", mach_o())
        self.assertEqual(
            self.missing(),
            ["Contents/Frameworks/voikko/lib/libv.dylib needs @rpath/libh.dylib"],
        )
        self.put("Frameworks/libh.dylib", mach_o())
        self.assertEqual(self.missing(), [])
        self.assertEqual(self.missing("voikko/lib/libh.dylib"), [])
        self.assertEqual(len(self.missing("libh.dylib")), 1)

    def test_the_program_s_own_search_path_counts(self):
        self.put("Frameworks/x/lib.so", mach_o((NEEDS, "@rpath/libh.dylib")))
        self.put("Frameworks/libh.dylib", mach_o())
        self.assertEqual(self.missing(), [])

    def test_a_library_of_the_mac_that_built_it_is_missing(self):
        self.put("Frameworks/a.dylib", mach_o((NEEDS, "/opt/homebrew/lib/b.dylib")))
        self.assertEqual(len(self.missing()), 1)

    def test_macos_has_its_own_and_a_weak_one_may_be_missing(self):
        self.put(
            "Frameworks/a.dylib",
            mach_o((NEEDS, "/usr/lib/libSystem.B.dylib"), (WEAK, "@rpath/no.dylib")),
        )
        self.assertEqual(self.missing(), [])

    def test_a_file_for_two_processors_is_read(self):
        self.put("Frameworks/a.dylib", fat(mach_o((NEEDS, "@rpath/no.dylib"))))
        self.assertEqual(len(self.missing()), 1)


if __name__ == "__main__":
    unittest.main()
