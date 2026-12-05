# Dashboard (secondary interface)

`convergelab dashboard --results results/benchmark_results.json --db work/benchmark/convergelab.sqlite --out results/dashboard.html`
writes **one static HTML file** with its data embedded: no server, no network
requests, no external scripts or fonts. Open it in a local browser.

![Dashboard, experiment 2](images/dashboard-light.png)

Content:

* headline tiles;
* verified recoveries per policy (bars, value at the tip, hover tooltip), with
  a sentence computed from the data when A, B and C all reach the oracle bound;
* the budget sweep, switchable between verified recoveries and CPU-s spent
  (lines with legend, crosshair tooltip; direct end labels only when they do
  not collide; overlapping lines are named under the chart);
* the policy table and the action matrix (table views of everything plotted);
* a case table filtered by family and policy, with the final state as a status
  label. Selecting a row (click or Enter) opens its decision trail: every
  attempt with its action, verification outcome, CPU cost, the reason it was
  ranked, its support, expected cost and the rules that fired, plus the raw
  stored record. The first case of the filter is selected on load.

![Decision trail of one case](images/cases-light.png)

Colour: categorical slots 1-4 of the reference data-viz palette, validated
with the palette validator (light: worst adjacent CVD delta E 11.8, normal
vision 23.8; dark: 11.1 / 21.1). Three light-mode slots are below 3:1
contrast against the surface, so every plotted value is also available as
text (direct labels and tables). Text never uses series colours. Status labels (verified, rejected, did not
converge, verification incomplete) use separate green / red / grey / amber
tints, always with the state written out, so colour is never the only cue. Light and
dark themes follow the OS setting; the toggle overrides it.

The CLI and the Python API do not depend on the dashboard.

## Website copies

The project website (`docs/index.html`, served by GitHub Pages from the `docs/`
folder) links to copies of both dashboards with a link back to the home page:

```bash
convergelab dashboard --results results/benchmark_results.json --db work/benchmark/convergelab.sqlite --out docs/app/experiment-1.html --back-link ../
```

```bash
convergelab dashboard --results results/exp2/benchmark_results.json --db work/exp2/convergelab.sqlite --out docs/app/experiment-2.html --back-link ../
```
