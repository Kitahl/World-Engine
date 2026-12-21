# Private SQLite runtime

World Engine packages the official SQLite 3.53.4 Windows x64 DLL. It is private
to this application; it does not replace Python's or Windows' libraries. Other
platforms and processes that already imported SQLite use their installed runtime.
Unpatched versions use rollback journaling, not vulnerable WAL concurrency.

- Source: https://www.sqlite.org/2026/sqlite-dll-win-x64-3530400.zip
- Upstream ZIP SHA3-256: `deddee963c810d1eeac3ce5e15c7c41da21a1c54d7a39cf54fbf577d2f50de3a`
- DLL SHA-256: `ab57d0437795ecc757cb693f32ea224173fa9856594d95cfa6b5033e645cd1ec`
- Upstream advisory: https://www.sqlite.org/wal.html#walreset
- License: SQLite is public domain; https://www.sqlite.org/copyright.html

The DLL's hash is verified before loading. No executable is downloaded at startup.
Do not delete WAL/SHM files manually: SQLite owns their checkpoint and recovery.
