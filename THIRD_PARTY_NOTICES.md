# Third-party notices

ConvergeLab itself is BSD-3-Clause (see `LICENSE`). It does **not** vendor,
link or redistribute any third-party code. Dependencies and tools:

| Component | Version used for the results in this repository | Licence | How it is used |
|---|---|---|---|
| CalculiX CrunchiX (`ccx`) | 2.21 (Debian/Ubuntu package `calculix-ccx 2.21-1`) | GNU GPL v2 | External executable started as a separate process (`ccx -i job`). Not linked, not shipped. Install it yourself (e.g. `apt install calculix-ccx`). |
| CalculiX test examples (`contact1.inp`, `contact1.dat.ref`) | from package `calculix-ccx-test` 2.11 | GNU GPL v2 | Read at test time from the installed package location (stage-1 check). **Not copied into this repository.** |
| CalculiX manual (`ccx_2.11.pdf`/HTML) | 2.11 | GNU GPL v2 / documentation of the package | Read locally while developing; cited, not copied. |
| PyYAML | 6.0.3 | MIT | Runtime dependency (configuration files). |
| pytest | 9.1.1 | MIT | Test dependency only. |
| SQLite (via Python's `sqlite3`) | bundled with Python 3.13 | public domain | Local database. |
| Python | 3.13 | PSF License | Runtime. |

Development and demo-generation tools (not needed to install or run ConvergeLab):

| Component | Version used | Licence | How it is used |
|---|---|---|---|
| Node.js | 22.23.5 | MIT (bundled components under their own licences) | Runs `docs/demo/make_demo_gif.js`, which renders `docs/images/demo.gif`. |
| Playwright | 1.63.0 | Apache-2.0 | Used by `docs/demo/make_demo_gif.js` to render the demo frames in a headless Chromium browser; also used to capture the README screenshots in `docs/images/`. |
| FFmpeg | 6.1.1 (Ubuntu package `ffmpeg 7:6.1.1-3ubuntu5`) | LGPL v2.1 or later; this build is configured with `--enable-gpl`, so GPL v2 or later applies to it | External executable called by `docs/demo/make_demo_gif.js` to encode the frames into `docs/images/demo.gif`. Not shipped. |

The generated benchmark decks, the test fixtures (real CalculiX outputs on
those decks, see `tests/fixtures/calculix/PROVENANCE.md`) and all results are
produced by this project. CalculiX output files are data produced by running
the program; they are included as test fixtures only.

ConvergeLab invokes a separately installed CalculiX executable through its
command-line interface and exchanges input and output files. This repository
does not distribute CalculiX. Anyone redistributing CalculiX must comply with
its applicable GPL licence.
