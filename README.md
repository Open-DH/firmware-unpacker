# OpenDH firmware unpacker

The [OpenDH DevKit](https://github.com/Open-DH/DevKit) lets you write apps for the 9.2-inch touch head
unit of the 2015-2016 Hyundai Genesis (DH) and test them in an emulator on your computer. For that the
emulator needs the head unit's own software. This tool gets it out of the official navigation update
that you downloaded for your car, so that independently written programs can be made to work with it.

It makes three files: `boot.raw`, `rootfs.raw` and `vmlinuz`.

- **It contains no firmware, no key and no factory code**, and cannot supply any. It has SHA-256 values to
  recognise files, and uses what is inside your own package.
- **It works on your own official package only**, and only reads it.
- It cannot make, change or sign a package, and it does not connect to a car or to the internet.

## What you need

- A complete official update for the 9.2-inch unit. The DevKit's
  [import guide](https://github.com/Open-DH/DevKit/blob/main/docs/import.md) says how to download and check one.
- 6 GB of free space, Python 3.9 or newer, `debugfs`, and a system that can start 32-bit x86 programs.

| Your computer | Setup |
|---|---|
| Ubuntu, Debian | the commands below |
| Windows | [WSL 2 with Ubuntu](https://github.com/Open-DH/DevKit/blob/main/docs/getting-started.md#windows), then the commands below in its window |
| Mac | [a Debian virtual machine](https://github.com/Open-DH/DevKit/blob/main/docs/getting-started.md#macos), then the commands below in it. On Apple silicon also `sudo apt install qemu-user qemu-user-binfmt` |
| Fedora | `sudo dnf install git python3 e2fsprogs glibc.i686` |

```sh
sudo dpkg --add-architecture i386
sudo apt update
sudo apt install git python3 e2fsprogs libc6:i386
```

## Use

```sh
git clone https://github.com/Open-DH/firmware-unpacker.git
cd firmware-unpacker
python3 unpack.py /path/to/genesis-update ~/genesis-images/usa-sop-10.031
```

The first argument is the folder of the update or one above it. The second is a new directory; name it
after the DevKit profile, because the DevKit looks for the files there. On Windows and in a virtual machine
use a directory in the Linux home, not a shared or Windows one. It takes a few minutes and ends like
this:

```text
These are the images of the DevKit profile usa-sop-10.031.
```

Then, in the DevKit:

```sh
export OPENDH_QEMU_ASSETS=~/genesis-images
./genesisctl profile check usa-sop-10.031
```

Keep the images to yourself. They are the manufacturer's property, and so is the update: use them only as
far as the law and the terms you accepted allow, and never attach them, or files from them, to an issue
or a pull request.

## Versions

| Software | Region | DevKit profile |
|---|---|---|
| `DH.USA.SOP.10.031` | North America | `usa-sop-10.031` |
| `DH.KOR.SOP.10.065` | Korea | `kr-sop-10.065` |
| `DH.MES.SOP.10.014` | Middle East | `gcc-sop-014` |

For these the tool compares the result with known hashes. Another version of the same unit is unpacked if
its package is made the same way; then
[make a profile](https://github.com/Open-DH/DevKit/blob/main/docs/regions.md#add-a-region) for it. If it is made in
another way, the tool stops and says so. It does not guess.

## How it works

1. It compares the five files it needs with the size and CRC-32 table in the package.
2. The images in the package are encrypted. The package also has the manufacturer's program that opens
   them and the data this program needs. The tool recognises both by their SHA-256 and runs the program on
   your computer. It refuses any other copy.
3. The result is a partclone image. The tool writes out the file system it holds.
4. It copies the kernel that the boot configuration starts by default, prints the SHA-256 of the three
   files and removes everything else it made.

## Messages

| It says | What to do |
|---|---|
| `cannot start 32-bit x86 programs` | Install the 32-bit C library as above. If your system has none, put `ld-linux.so.2` and `libc.so.6` of any 32-bit x86 Linux in a directory and add `--libc DIR` |
| `no .lge.upgrade.xml` | It is an update for another unit, or the hidden files were not copied |
| `the package has no ...` | A map-only or incomplete download. Take the full update |
| `is damaged` | Download or copy the file again |
| `is not the copy this tool knows`, `made in a way this tool does not know` | A version nobody has tried. Open an issue with the version and the message, without files |
| `Permission denied` | The output is on a drive that cannot run programs. Use a directory in your home |

## License and names

Copyright 2026 OpenDH Contributors. The code is licensed under [Apache-2.0](LICENSE), the documentation
under [CC BY 4.0](LICENSES/CC-BY-4.0.txt); code samples inside it are Apache-2.0. The OpenDH name and logo are
not licensed: [names and logos](TRADEMARKS.md).

These licenses cover this repository only. They give no right to any firmware, factory program or image
that you use with it.

OpenDH is not affiliated with or endorsed by Hyundai, Genesis or LG.
