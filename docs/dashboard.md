# Dashboard (secondary interface)

`convergelab dashboard --results results/benchmark_results.json --db work/benchmark/convergelab.sqlite --out results/dashboard.html`
writes **one static HTML file** with its data embedded: no server, no network
requests, no external scripts or fonts. Open it in a local browser.

Content: headline tiles; verified recoveries per policy (bars, value at the
tip, hover tooltip with the 95 % interval); verified recoveries versus budget
(lines with legend, crosshair tooltip; direct end labels only when they do not
collide); the policy table and the action matrix (table views of everything
plotted); a case table filtered by family and policy, whose rows open the full
decision trail with each recommendation card.

Colour: categorical slots 1-4 of the reference data-viz palette, validated
with the palette validator (light: worst adjacent CVD delta E 11.8, normal
vision 23.8; dark: 11.1 / 21.1). Three light-mode slots are below 3:1
contrast against the surface, so every plotted value is also available as
text (direct labels and tables). Text never uses series colours. Light and
dark themes follow the OS setting; the toggle overrides it.

The CLI and the Python API do not depend on the dashboard.
