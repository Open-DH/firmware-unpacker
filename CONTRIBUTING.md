# Contributing

- Run `python3 -m unittest discover -s tests -v`. The tests make their own data and need no update
  package.
- For a change to `unpack.py`, also run it on your own package and give the version, and whether the
  result matched, in the pull request.
- Python 3.9 or newer, standard library only.
- **Scope.** The tool gets the three images the emulator needs out of an official package that the user
  has. Changes that make, change or sign packages, get around a check in a vehicle, or download
  firmware are out of scope.
- **Never commit** firmware, files from a package, images, a key, vendor code or decompiled code. SHA-256
  values of files are fine.

For a new version of the software, open a pull request that adds its line to `KNOWN` in `unpack.py`, with
the three hashes that the tool printed.

## License of your contribution

You keep the copyright in your work. By contributing you license it under the license of the file you
change, as the [README](README.md#license-and-names) gives it. New source files start with the two `SPDX`
lines that the other files have. There is no contributor license agreement.

**Sign off every commit** with `git commit -s`. It adds a line with your name and address:

    Signed-off-by: Your Name <you@example.com>

With it you agree to the [Developer Certificate of Origin 1.1](DCO.txt): you wrote the change, or have
the right to submit it under that license. A pseudonym and a GitHub no-reply address are fine.

**Say in the pull request where it came from:** copied or adapted code with its author and license (GPL,
AGPL and code without a license cannot be accepted), whether you used an AI tool, and how you learned a
fact about the format, for example "read from my own package". Describe it in your own words.
