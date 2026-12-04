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

The generated benchmark decks, the test fixtures (real CalculiX outputs on
those decks, see `tests/fixtures/calculix/PROVENANCE.md`) and all results are
produced by this project. CalculiX output files are data produced by running
the program; they are included as test fixtures only.

Using the GPL-licensed solver as a separate executable does not make
ConvergeLab a derivative work of it; if you redistribute `ccx` together with
ConvergeLab, the GPL v2 terms apply to `ccx`.
