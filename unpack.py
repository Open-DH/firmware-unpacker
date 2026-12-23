#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 OpenDH Contributors
# SPDX-License-Identifier: Apache-2.0
"""Get the three images the OpenDH DevKit's emulator starts from out of your own official update.

    python3 unpack.py PACKAGE OUT

PACKAGE is the folder of a navigation update for the 9.2-inch unit of the 2015-2016 Genesis, or
one above it. OUT is a new directory; it gets boot.raw, rootfs.raw and vmlinuz.

Everything vendor-specific comes from your package: this program contains no key and no factory
code, only SHA-256 values to recognise them. The package is only read. Nothing here can make,
change or sign a package, or connects to a vehicle or a network.
"""
import argparse
import binascii
import hashlib
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET

MANIFEST = ".lge.upgrade.xml"
BOOT, ROOTFS, TOOLS, UPDATER = "HU/images/boot.img", "HU/images/NP/rootfs.img", "essentials", "AppUpgrade"
NEEDED = (MANIFEST, BOOT, ROOTFS, TOOLS, UPDATER)
#: The package's own program that opens its images, and the data block it needs. Both are in every
#: package seen so far; another copy is refused, not tried.
PROGRAM = "decrypt/DecryptToFile"
PROGRAM_SHA = "2f01f8e7c9765aed119d5adaac304b123c995a2f27c71e5625372d299ee07364"
BLOCK_SIZE = 128 << 10
BLOCK_SHA = "e45131721c8325046ab5a19570bf5d3339d0d5d1b04c742cc8e4447b0a0addf8"
BLOCK_HEAD_SHA = "47819e55054e915a623f6c1c86bc55eb09527bf927d0ccc2c26fd33bf368240a"      # of its first 64 bytes, to find it fast
#: Images of the versions tried so far: version -> (DevKit profile, SHA-256 of each file).
KNOWN = {
    "DH.USA.SOP.10.031": ("usa-sop-10.031", {
        "boot.raw": "e17c49f259f9b997558c5b21684a3368eb3b644a5e3295e9695c622cf49eba4a",
        "rootfs.raw": "7735bfbe4265d1b0dd688e57556c94c83d7f657c9262b15969538106e772619c",
        "vmlinuz": "b54722fbb64040f416e4c532630e6bf8219963d24089eaa25eaf838041786e71"}),
    "DH.KOR.SOP.10.065": ("kr-sop-10.065", {
        "boot.raw": "e365fbf36fb187a7ee59b91cc797a0e2830286704af602a9d2749ec9224cd0f2",
        "rootfs.raw": "e593ffe8fe5b01f52c888f0aec2fcc7d2a6896e195d3a90d0a481a93709c8776",
        "vmlinuz": "496d27e133a7ea2584b3cc2abafd58cae4e8dbbca6f68f1537ca3c73fdce19ce"}),
    "DH.MES.SOP.10.014": ("gcc-sop-014", {
        "boot.raw": "de2156ff375dafd518ecf3fc79bb4ca33c7c19ea5c0ff96506b469f3217e55b5",
        "rootfs.raw": "2f8cc6055071b362170af2b22b14ed9607d6855ce736e4289a8f877c82f3ab63",
        "vmlinuz": "5bce7f06739f06a177b344c807951470bd6d9a257d5e54f4180b55e8167e24e7"}),
}
FREE = 6 << 30
CHUNK = 4 << 20
LOADER = "/lib/ld-linux.so.2"


class UnpackError(Exception):
    pass


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def crc32(path):
    c = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            c = binascii.crc32(chunk, c)
    return c & 0xFFFFFFFF


# ---------------------------------------------------------------- the package

def find(path):
    """The package folder: ``path`` or one at most three levels below it."""
    path = os.path.abspath(path)
    if not os.path.isdir(path):
        raise UnpackError("%s is not a folder" % path)
    found = []
    for d, dirs, names in os.walk(path):
        if MANIFEST in (n.lower() for n in names):
            found.append(d)
            dirs[:] = []
        elif d != path and len(os.path.relpath(d, path).split(os.sep)) >= 3:
            dirs[:] = []
        dirs.sort()
    if not found:
        raise UnpackError("no %s in %s: not an update for the 9.2-inch unit, or the hidden files "
                          "were not copied" % (MANIFEST, path))
    if len(found) > 1:
        raise UnpackError("more than one package; name one of: %s" % ", ".join(found))
    return found[0]


def needed_files(root):
    """{name in NEEDED: path}, checked against the package's table. Case does not matter on FAT drives."""
    files = {}
    for d, _dirs, names in os.walk(root):
        for n in names:
            p = os.path.join(d, n)
            files[os.path.relpath(p, root).replace(os.sep, "/").lower()] = p
    lacks = [n for n in NEEDED if n.lower() not in files]
    if lacks:
        raise UnpackError("the package has no %s: a map-only or incomplete download?" % ", ".join(lacks))
    out = {n: files[n.lower()] for n in NEEDED}
    tables = sorted(n for n in files if n.endswith(".ver") and "/" not in n)
    if not tables:
        raise UnpackError("the package has no .ver table, so its files cannot be checked")
    want = {}
    with open(files[tables[0]], encoding="utf-8", errors="replace") as f:
        for line in f:
            c = line.strip().split("|")
            if len(c) >= 6 and c[0] != "+":
                want["/".join(c[0].split("\\")[1:] + [c[1]]).lower()] = (int(c[3]) & 0xFFFFFFFF, int(c[4]))
    for n, p in out.items():
        if n.lower() not in want:
            raise UnpackError("%s is not in the package's table" % n)
        if (crc32(p), os.path.getsize(p)) != want[n.lower()]:
            raise UnpackError("%s is damaged: download or copy it again" % n)
    return out


def version(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        try:
            return (ET.fromstring(f.read().strip()).findtext("version") or "").strip() or "unknown"
        except ET.ParseError as err:
            raise UnpackError("%s cannot be read: %s" % (MANIFEST, err))


# ---------------------------------------------------------------- opening an image

def program_command(program, libc=None):
    """How to start the package's 32-bit program: directly, or with the C library in ``libc``."""
    if not libc:
        if not os.path.exists(LOADER):
            raise UnpackError("this system cannot start 32-bit x86 programs: install the 32-bit C library "
                              "(Ubuntu and Debian: libc6:i386, Fedora: glibc.i686), see README.md")
        return [program]
    libc = os.path.abspath(libc)
    loaders = sorted(n for n in os.listdir(libc) if re.match(r"ld-(linux\.so\.2|2\.\d+\.so)$", n))
    if not loaders:
        raise UnpackError("no ld-linux.so.2 in %s" % libc)
    return [os.path.join(libc, loaders[-1]), "--library-path", libc, program]


def take_program(tools, tmp):
    """The package's own program. One file is read from the archive, by name, and only the known copy runs."""
    out = os.path.join(tmp, "program")
    with tarfile.open(tools) as t:
        m = next((m for m in t if m.isfile() and os.path.normpath(m.name) == PROGRAM), None)
        if m is None:
            raise UnpackError("%s has no %s" % (TOOLS, PROGRAM))
        with t.extractfile(m) as i, open(out, "wb") as o:
            shutil.copyfileobj(i, o)
    if sha256(out) != PROGRAM_SHA:
        raise UnpackError("%s is not the copy this tool knows; it was not run" % PROGRAM)
    os.chmod(out, 0o700)
    return out


def take_block(updater, tmp):
    """The data block that the program needs, from the updater in the same package."""
    with open(updater, "rb") as f:
        data = f.read()
    for o in range(0, len(data) - BLOCK_SIZE + 1, 32):
        if hashlib.sha256(data[o:o + 64]).hexdigest() == BLOCK_HEAD_SHA:
            block = data[o:o + BLOCK_SIZE]
            if hashlib.sha256(block).hexdigest() == BLOCK_SHA:
                out = os.path.join(tmp, "block")
                with open(os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
                    f.write(block)
                return out
    raise UnpackError("this package is made in a way this tool does not know")


def open_image(command, block, image, tmp):
    """Run the package's program on one image. It takes a bare name and writes dec_NAME beside it."""
    link = os.path.join(tmp, "image")
    os.symlink(image, link)
    try:
        r = subprocess.run(command + ["-d", block, "image"], cwd=tmp, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env={"LC_ALL": "C"})
    except OSError as err:
        raise UnpackError("cannot start the package's program: %s" % err)
    finally:
        os.unlink(link)
    out = os.path.join(tmp, "dec_image")
    if r.returncode or not os.path.isfile(out):
        raise UnpackError("the package's program failed (%s): %s" % (
            r.returncode, r.stdout.decode(errors="replace").strip()[-300:]))
    return out


# ---------------------------------------------------------------- partclone image, format 0001

def restore(src, dst):
    """Write the file system that a partclone 0001 image holds; blocks it leaves out stay holes.

    Header of 4160 bytes: magic, file system, format, block size (at 36), then device size, blocks and
    used blocks (at 40). A byte per block says if it is used, then comes "BiTmAgIc", then the used
    blocks, each followed by a running CRC-32. In this format the CRC takes the first byte of
    a block, as many times as the block is long, so it shows a shifted or cut file, not every change.
    """
    size = os.path.getsize(src)
    with open(src, "rb") as f, open(dst, "wb") as out:
        head = f.read(4160)
        if len(head) < 4160 or head[:15] != b"partclone-image" or head[30:34] != b"0001":
            raise UnpackError("the opened image has a format this tool does not know")
        step, = struct.unpack_from("<I", head, 36)
        device, total, used = struct.unpack_from("<QQQ", head, 40)
        if step not in (1024, 2048, 4096) or device != total * step or \
                size != 4160 + total + 8 + used * (step + 4):
            raise UnpackError("the opened image is damaged: its sizes do not fit")
        used_map = f.read(total)
        if f.read(8) != b"BiTmAgIc" or used_map.count(1) != used or used_map.count(0) != total - used:
            raise UnpackError("the opened image is damaged: its block map does not fit")
        crc, at = 0, -1                      # binascii keeps the CRC inverted
        for n in range(used):
            at = used_map.index(1, at + 1)
            data = f.read(step + 4)
            crc = binascii.crc32(data[:1] * step, crc)
            if struct.unpack_from("<I", data, step)[0] != crc ^ 0xFFFFFFFF:
                raise UnpackError("the opened image is damaged at block %d" % at)
            out.seek(at * step)
            out.write(data[:step])
        out.truncate(device)
    with open(dst, "rb") as f:
        f.seek(0x438)
        if f.read(2) != b"\x53\xef":
            raise UnpackError("the result is not an ext file system")


# ---------------------------------------------------------------- the kernel

def debugfs(image, command):
    try:
        return subprocess.run(["debugfs", "-R", command, image], stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL).stdout
    except OSError:
        raise UnpackError("debugfs is missing: install e2fsprogs")


def default_kernel(conf):
    """The file name of the kernel that this extlinux.conf starts by default."""
    first = default = None
    chosen = False
    for line in conf.splitlines():
        w = line.split()
        if not w:
            continue
        key = w[0].lower()
        if key == "label":
            chosen = False
        elif key == "menu" and [x.lower() for x in w[1:]] == ["default"]:
            chosen = True
        elif key == "kernel" and len(w) > 1:
            first = first or w[1]
            if chosen:
                default = default or w[1]
    name = os.path.basename(default or first or "")
    if not re.match(r"^[\w.+-]+$", name):
        raise UnpackError("no kernel in the boot configuration")
    return name


def take_kernel(boot, dst):
    name = default_kernel(debugfs(boot, "cat /extlinux/extlinux.conf").decode(errors="replace"))
    debugfs(boot, 'dump "/%s" "%s"' % (name, dst))
    if os.path.isfile(dst):
        with open(dst, "rb") as f:
            if f.read(0x206)[0x202:] == b"HdrS":
                return name
    raise UnpackError("the kernel %s was not found in the boot image" % name)


# ---------------------------------------------------------------- everything together

def unpack(package, out, libc=None, log=print):
    """Returns (version, profile name or None, {file: SHA-256}, True if they equal the known images)."""
    out = os.path.abspath(out)
    if os.path.lexists(out):
        raise UnpackError("%s exists; name a new directory" % out)
    parent = os.path.dirname(out)
    program_command("", libc)              # stop early when 32-bit programs cannot start
    root = find(package)
    if (parent + os.sep).startswith(root + os.sep):
        raise UnpackError("the output directory is inside the package")
    log("checking the package %s" % root)
    files = needed_files(root)
    ver = version(files[MANIFEST])
    log("version %s" % ver)
    os.makedirs(parent, exist_ok=True)
    if shutil.disk_usage(parent).free < FREE:
        raise UnpackError("%s needs %d GB of free space" % (parent, FREE >> 30))
    # The working directory goes away whatever happens.
    with tempfile.TemporaryDirectory(prefix=".unpack-", dir=parent) as tmp:
        stage = os.path.join(tmp, "images")
        os.mkdir(stage)
        command = program_command(take_program(files[TOOLS], tmp), libc)
        block = take_block(files[UPDATER], tmp)
        for name, dst in ((BOOT, "boot.raw"), (ROOTFS, "rootfs.raw")):
            log("unpacking %s" % name)
            opened = open_image(command, block, files[name], tmp)
            restore(opened, os.path.join(stage, dst))
            os.unlink(opened)
        kernel = take_kernel(os.path.join(stage, "boot.raw"), os.path.join(stage, "vmlinuz"))
        log("kernel %s" % kernel)
        got = {}
        for n in ("boot.raw", "rootfs.raw", "vmlinuz"):
            p = os.path.join(stage, n)
            got[n] = sha256(p)
            os.chmod(p, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        os.rename(stage, out)
    profile, known = KNOWN.get(ver, (None, None))
    return ver, profile, got, got == known


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("package", metavar="PACKAGE", help="the folder of the update, or one above it")
    ap.add_argument("out", metavar="OUT", help="a new directory for boot.raw, rootfs.raw and vmlinuz")
    ap.add_argument("--libc", metavar="DIR", help="a directory with a 32-bit x86 C library (ld-linux.so.2, "
                    "libc.so.6), when the system has none")
    a = ap.parse_args(argv)
    # Debian keeps debugfs in a directory that is not on a user's PATH.
    os.environ["PATH"] = os.pathsep.join([os.environ.get("PATH", os.defpath), "/usr/sbin", "/sbin"])
    try:
        ver, profile, got, same = unpack(a.package, a.out, a.libc)
    except (UnpackError, OSError, ValueError, tarfile.TarError) as err:
        print("error: %s" % err, file=sys.stderr)
        return 1
    out = os.path.abspath(a.out)
    for n in sorted(got):
        print("%s  %s" % (got[n], os.path.join(out, n)))
    if same:
        print("These are the images of the DevKit profile %s." % profile)
        if os.path.basename(out) != profile:
            print("The DevKit looks for them in a directory named %s." % profile)
        return 0
    if profile:
        print("error: these are not the images known for %s; do not use them" % ver, file=sys.stderr)
        return 1
    print("No DevKit profile is known here for %s: make one with `genesisctl profile new`." % ver)
    return 0


if __name__ == "__main__":
    sys.exit(main())
