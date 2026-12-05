# How the README demo was recorded

`docs/images/demo.gif` animates real command output. Nothing in it was typed
by hand or edited: the five files in `outputs/` are the standard output of the
commands shown in the animation, captured on 2026-12-05 with ConvergeLab and
CalculiX ccx 2.21. The animation adds only the typing effect, the prompt and
colours.

## The run

The failed run is the as-submitted baseline of experiment-2 case
`rng05_t4_E0_n2s_p03_min_inc_large`: a thick rubber-like ring (wall 4 mm,
frictionless node-to-surface contact) crushed between platens, submitted with a
large initial increment (0.25) and a large minimum increment (0.05). CalculiX
stopped at 78 % of the load with `*ERROR: increment size smaller than minimum`.

To get the same files, run experiment 2
(`convergelab benchmark --case-set exp2 --work work/exp2`) and copy:

* `work/exp2/runs/rng05_t4_E0_n2s_p03_min_inc_large/baseline/` to `failed_run/`;
* its `job.inp` to `model.inp`;
* a verification context with the case's benchmark spec, its stored reference
  solution and the frozen tolerances to `verification_context.json` (format:
  `examples/verification_context_example.json`).

## Commands (in that directory)

| file | command |
|---|---|
| `outputs/1.txt` | `convergelab analyze failed_run \| head -n 9` |
| `outputs/2.txt` | `convergelab recommend failed_run --deck model.inp \| head -n 6` |
| `outputs/3.txt` | `convergelab preview model.inp --action inc_conservative` |
| `outputs/4.txt` | `convergelab recover model.inp --baseline-run failed_run --verification-context verification_context.json --execute` |
| `outputs/5.txt` | `ls convergelab_runs` |

The CPU time in `4.txt` (1.9 CPU-s) and the run-directory suffix in `5.txt`
change from run to run.

## Rebuilding the GIF

Needs Node.js with Playwright (Chromium) and ffmpeg:

```bash
node docs/demo/make_demo_gif.js
```
