# SPDX-FileCopyrightText: 2026 OpenDH Contributors
# SPDX-License-Identifier: Apache-2.0
"""unpack.py on made-up packages. No file here comes from a real one.

    python3 -m unittest discover -s tests -v
"""
import binascii
import contextlib
import hashlib
import io
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["PATH"] += os.pathsep + "/usr/sbin" + os.pathsep + "/sbin"

import unpack  # noqa: E402

BLOCK = b"".join(hashlib.sha256(b"%d" % i).digest() for i in range(unpack.BLOCK_SIZE // 32))
#: Stands in for the package's program: "opens" an image by taking the first four bytes off.
PROGRAM = b"""#!/bin/sh
[ "$1" = -d ] && [ -s "$2" ] || exit 9
tail -c +5 "$3" > "dec_$3"
"""
CONF = "default menu.c32\nlabel a\n kernel vmlinuz-old\nlabel b\n menu default\n kernel /vmlinuz-new\n append ro\n"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def partclone(raw, step=1024):
    """A partclone 0001 image of ``raw`` that leaves out the blocks of zeros."""
    blocks = [raw[i:i + step] for i in range(0, len(raw), step)]
    used = [any(b) for b in blocks]
    head = b"partclone-image" + b"EXTFS".ljust(15, b"\0") + b"0001" + b"\0\0"
    head += struct.pack("<IQQQ", step, len(raw), len(blocks), sum(used))
    out, crc = [head.ljust(4160, b"\0"), bytes(used), b"BiTmAgIc"], 0
    for b, u in zip(blocks, used):
        if u:
            crc = binascii.crc32(b[:1] * step, crc)
            out += [b, struct.pack("<I", crc ^ 0xFFFFFFFF)]
    return b"".join(out)


def ext_image(directory, content, mib=4):
    """The bytes of a small ext4 file system with ``content`` {name: bytes}."""
    src, img = os.path.join(directory, "src"), os.path.join(directory, "img")
    for name, data in content.items():
        p = os.path.join(src, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
    subprocess.run(["mkfs.ext4", "-q", "-b", "1024", "-d", src, img, "%dM" % mib], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(img, "rb") as f:
        data = f.read()
    shutil.rmtree(src)
    os.unlink(img)
    return data


class Case(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name

    def path(self, *names):
        return os.path.join(self.dir, *names)

    def put(self, name, data):
        p = self.path(name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def refuses(self, text, call, *args, **kw):
        with self.assertRaisesRegex(unpack.UnpackError, text):
            call(*args, **kw)


class RestoreTest(Case):
    def raw(self):
        raw = bytearray(64 * 1024)
        raw[0x438:0x43A] = b"\x53\xef"
        raw[5000:5008] = b"contents"
        raw[40 * 1024:41 * 1024] = b"z" * 1024
        return bytes(raw)

    def restore(self, data):
        unpack.restore(self.put("in", data), self.path("out"))
        with open(self.path("out"), "rb") as f:
            return f.read()

    def test_gives_back_the_file_system_with_its_empty_end(self):
        for step in (1024, 2048, 4096):
            self.assertEqual(self.restore(partclone(self.raw(), step)), self.raw())

    def test_damage_is_refused(self):
        good = partclone(self.raw())
        self.refuses("sizes", self.restore, good[:-1])
        self.refuses("format", self.restore, b"x" + good[1:])
        self.refuses("format", self.restore, good[:30] + b"0002" + good[34:])
        self.refuses("block map", self.restore, good[:4160] + b"\2" + good[4161:])
        self.refuses("at block", self.restore, good[:-1] + bytes([good[-1] ^ 1]))
        self.refuses("not an ext", self.restore, partclone(b"a" * 8192))


class KernelTest(unittest.TestCase):
    def test_the_default_entry_is_chosen_and_the_first_without_one(self):
        self.assertEqual(unpack.default_kernel(CONF), "vmlinuz-new")
        self.assertEqual(unpack.default_kernel(CONF.replace(" menu default\n", "")), "vmlinuz-old")

    def test_a_strange_name_is_refused(self):
        for conf in ("", "label a\n kernel a\"b\n", "label a\n kernel /\n"):
            with self.assertRaises(unpack.UnpackError):
                unpack.default_kernel(conf)


class PartsTest(Case):
    def test_the_block_is_found_by_its_hash(self):
        with mock.patch.multiple(unpack, BLOCK_SHA=sha(BLOCK), BLOCK_HEAD_SHA=sha(BLOCK[:64])):
            p = unpack.take_block(self.put("a", b"x" * 4096 + BLOCK + b"y" * 99), self.dir)
            with open(p, "rb") as f:
                self.assertEqual(f.read(), BLOCK)
            self.assertEqual(os.stat(p).st_mode & 0o777, 0o600)
            os.unlink(p)
            self.refuses("does not know", unpack.take_block, self.put("b", BLOCK[:-1] + b"?"), self.dir)

    def test_another_program_is_not_run(self):
        with tarfile.open(self.path("tar"), "w") as t:
            t.add(self.put("p", PROGRAM), "./decrypt/DecryptToFile")
        self.refuses("not run", unpack.take_program, self.path("tar"), self.dir)
        with tarfile.open(self.path("tar"), "w") as t:
            t.add(self.path("p"), "other")
        self.refuses("has no", unpack.take_program, self.path("tar"), self.dir)

    def test_the_c_library_is_the_systems_or_the_given_one(self):
        with mock.patch.object(unpack, "LOADER", self.path("absent")):
            self.refuses("libc6:i386", unpack.program_command, "p")
        with mock.patch.object(unpack, "LOADER", self.put("ld", b"")):
            self.assertEqual(unpack.program_command("p"), ["p"])
        self.refuses("no ld-linux", unpack.program_command, "p", self.dir)
        ld = self.put("c/ld-linux.so.2", b"")
        self.assertEqual(unpack.program_command("p", self.path("c")), [ld, "--library-path", self.path("c"), "p"])


@unittest.skipUnless(shutil.which("mkfs.ext4") and shutil.which("debugfs"), "needs e2fsprogs")
class WholeTest(Case):
    """From a package to three images, with a stand-in for the package's program."""

    def setUp(self):
        Case.setUp(self)
        self.kernel = b"\0" * 0x202 + b"HdrS" + b"new"
        self.boot = ext_image(self.dir, {"extlinux/extlinux.conf": CONF.encode(), "vmlinuz-new": self.kernel,
                                         "vmlinuz-old": b"old"})
        self.rootfs = ext_image(self.dir, {"etc/version.txt": b"x"})
        with tarfile.open(self.path("tools"), "w") as t:
            t.add(self.put("program", PROGRAM), "./decrypt/DecryptToFile")
        with open(self.path("tools"), "rb") as f:
            tools = f.read()
        self.files = {
            unpack.MANIFEST: b"<dhavn><version>DH.EUR.SOP.1</version></dhavn>",
            unpack.BOOT: b"ENC:" + partclone(self.boot), unpack.ROOTFS: b"ENC:" + partclone(self.rootfs),
            unpack.TOOLS: tools, unpack.UPDATER: b"u" * 64 + BLOCK}
        self.package()
        for p in (mock.patch.multiple(unpack, PROGRAM_SHA=sha(PROGRAM), BLOCK_SHA=sha(BLOCK),
                                      BLOCK_HEAD_SHA=sha(BLOCK[:64]), FREE=1 << 20, LOADER="/bin/sh"),):
            p.start()
            self.addCleanup(p.stop)

    def package(self):
        rows = ["+|1|V|HM|PKG|5|1"]
        for name, data in self.files.items():
            self.put("in/PKG/" + name, data)
            d, _, n = name.rpartition("/")
            c = binascii.crc32(data)
            rows.append("|".join(["\\".join(["PKG"] + ([d.replace("/", "\\")] if d else [])), n, "1",
                                  str(c - (1 << 32) if c >> 31 else c), str(len(data)), "1"]))
        self.put("in/PKG/PKG.ver", "\r\n".join(rows).encode())

    def run_main(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = unpack.main([self.path("in"), self.path("out", "eur")])
        return code, out.getvalue()

    def left(self):
        return sorted(os.listdir(self.path("out"))) if os.path.isdir(self.path("out")) else []

    def test_three_images_and_nothing_else(self):
        code, text = self.run_main()
        self.assertEqual(code, 0, text)
        self.assertIn("No DevKit profile", text)
        self.assertEqual(self.left(), ["eur"])
        got = {}
        for n in os.listdir(self.path("out", "eur")):
            with open(self.path("out", "eur", n), "rb") as f:
                got[n] = f.read()
        self.assertEqual(got, {"boot.raw": self.boot, "rootfs.raw": self.rootfs, "vmlinuz": self.kernel})
        self.assertIn("exists", self.run_main()[1])           # it never overwrites

    def test_the_result_is_compared_with_the_known_images(self):
        good = {"boot.raw": sha(self.boot), "rootfs.raw": sha(self.rootfs), "vmlinuz": sha(self.kernel)}
        with mock.patch.dict(unpack.KNOWN, {"DH.EUR.SOP.1": ("eur", good)}):
            code, text = self.run_main()
        self.assertEqual((code, "images of the DevKit profile eur" in text), (0, True))
        shutil.rmtree(self.path("out"))
        with mock.patch.dict(unpack.KNOWN, {"DH.EUR.SOP.1": ("eur", dict(good, vmlinuz="0"))}):
            code, text = self.run_main()
        self.assertEqual((code, "do not use them" in text), (1, True))

    def test_problems_stop_it_and_leave_nothing(self):
        self.put("in/PKG/" + unpack.ROOTFS, b"ENC:short")
        self.assertIn("is damaged", self.run_main()[1])
        self.files[unpack.ROOTFS] = b"ENC:not an image"
        self.package()
        code, text = self.run_main()
        self.assertEqual((code, "format" in text), (1, True))
        self.assertEqual(self.left(), [])
        os.unlink(self.path("in/PKG/" + unpack.BOOT))
        self.assertIn("map-only", self.run_main()[1])
        os.unlink(self.path("in/PKG/" + unpack.MANIFEST))
        self.assertIn("hidden files", self.run_main()[1])

    def test_the_package_stays_as_it_was(self):
        def state():
            return sorted((p, os.stat(p).st_mtime_ns) for d, _s, names in os.walk(self.path("in"))
                          for p in [d] + [os.path.join(d, n) for n in names])
        before = state()
        self.assertEqual(self.run_main()[0], 0)
        self.assertEqual(state(), before)


class RepositoryTest(unittest.TestCase):
    def test_it_has_only_text_and_no_network_code(self):
        for d, dirs, names in os.walk(ROOT):
            dirs[:] = [x for x in dirs if x not in (".git", "__pycache__")]
            for n in names:
                with open(os.path.join(d, n), "rb") as f:
                    data = f.read()
                self.assertNotIn(b"\0", data, n)
                self.assertLess(len(data), 64 << 10, n)
        with open(os.path.join(ROOT, "unpack.py")) as f:
            self.assertIsNone(re.search(r"^\s*(import|from)\s+(socket|urllib|http|ftplib)", f.read(), re.M))


if __name__ == "__main__":
    unittest.main()
