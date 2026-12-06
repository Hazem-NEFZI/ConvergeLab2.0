# The local app (`convergelab app`)

A dashboard that runs on your own computer: check a deck before running it, follow a
run's early-warning score live, diagnose a failed run, run the recovery loop, and, in the
**Lab**, run every other ConvergeLab workflow (benchmarks, datasets, training, held-out
evaluation, policy comparison, reports, exports, solver checks). It is a small Python web
server and one page of plain JavaScript. There is no build step, no external library, and
no network request leaves the computer.

```bash
convergelab app
```

The command prints a session URL and opens it in your browser. Useful options:

| option | effect |
|---|---|
| `--no-execute` | analysis only: the app never starts a solver |
| `--runs DIR` | parent directory of the run directories the app creates (default `convergelab_runs`) |
| `--models DIR` | use another model bundle (for example one you trained with `convergelab train`) |
| `--port N` | first port to try on 127.0.0.1 (the next ones are tried if it is busy) |
| `--no-browser` | print the URL without opening a browser |

## Views

| view | what it shows | command-line equivalent |
|---|---|---|
| **Overview** | session state: models (frozen or custom), solver, held-out status of each model | `convergelab models` |
| **Check deck** | rule checks of the numerical settings, the failure-risk score, what drives it, a preview of each suggested change | `convergelab check deck.inp` |
| **Diagnose run** | failure category with its evidence, chance of recovery, the next step of policies A, B and D, the early-warning history, the ranked numerical changes | `convergelab diagnose run_dir` |
| **Run & recover** | starts CalculiX on a deck with a live early-warning chart and a Stop button; or runs the recovery loop (policy A, B or D) attempt by attempt; or watches a run started elsewhere | `convergelab watch run_dir`, `convergelab recover deck.inp --execute` |
| **Models** | for each model: what it predicts, cross-validation against its baselines, reliability diagram, operating point, candidates, inputs; the held-out experiments and the policy results | `convergelab models --all` |
| **Lab** | every other command, run as a background job with its live output, its exact command line, its outputs and a Stop button; the choice of the models the app scores with | see below |

Every score shows:

* a band (low, moderate, high, very high for a failure risk; likely to very unlikely for
  recovery) and the score on a 0 to 1 meter;
* **its held-out status**: *better than every baseline*, *not shown better*, *worse* or
  *pending*. The status applies only to the exact model files that were tested (their
  SHA-256 must match). A custom bundle therefore always shows *pending*;
* the inputs that pushed it toward failure (red) or toward success (blue);
* the inputs outside the training range, and the inputs that were missing.

## Lab

Each tool of the Lab is one `convergelab` command. The page shows the exact command, so
you can repeat it in a terminal or a script.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/app-lab-dark.png">
  <img src="images/app-lab-light.png" width="900" alt="Lab: a finished smoke benchmark with its command, outputs, next steps and output.">
</picture>

| group | tool | command |
|---|---|---|
| Make data | Run a benchmark (starts the solver) | `convergelab benchmark` |
| | Import a run | `convergelab import` |
| | Build a training dataset | `convergelab dataset` |
| Models | Train models (needs `pip install -e ".[train]"`) | `convergelab train` |
| | Held-out evaluation | `convergelab holdout` |
| Results | Compare recovery policies | `convergelab compare` |
| | Write the report | `convergelab report` |
| | Write the static dashboard | `convergelab dashboard` |
| | Export a table to CSV | `convergelab export` |
| Solver | Verify the solver (starts the solver) | `convergelab stage1` |
| | Adapter capabilities | `convergelab info` |

When a tool finishes, the page offers the next step with the paths filled in: a finished
benchmark leads to *Build a training dataset*, a dataset to *Train models*, trained models
to *Use these models in the app* or *Held-out evaluation*.

**Your own models.** *Models used by the app* switches every score of the app to another
model folder, and back to the shipped models. Models you trained have no held-out result
of their own, so their scores show *pending* until you evaluate them.

**Rules.**

* The page sends the values of a fixed list of fields. The server checks each value and
  builds the command itself; it never runs a command line or a shell. Every path is made
  absolute, so no value can be read as an option.
* Outputs go to new paths only. A tool whose output file or folder already exists is
  refused, so earlier results are never overwritten. A benchmark work folder is the one
  exception: give the folder of an interrupted benchmark to resume it. The runner then
  runs only what is missing.
* One job runs at a time. A tool running next to a benchmark would slow its solver runs
  and could change which of them reach their time limit.
* *Stop* ends the command and every solver process it started. The command and its worker
  processes are stopped first, so a stopped solver run is never recorded as a result.
  Closing the app (Ctrl+C) stops a running job in the same way.
* Tools that start the solver need the confirmation box, and are unavailable with
  `--no-execute`. The shipped, frozen models can never be the output of training.

## Security

The app can start solver processes, so it is guarded like a local admin tool:

* it listens on 127.0.0.1 only;
* each session has a random token. The token reaches the browser in the URL *fragment*,
  which browsers never send to a server. The page keeps it in session storage and removes
  it from the address bar. Every API request must carry it;
* requests with another `Host` header (DNS rebinding) or a foreign `Origin` are refused.
  `POST` requests must be JSON, and no CORS headers are ever sent;
* a strict Content-Security-Policy allows only the app's own script and style sheet. The
  page builds every element through the DOM API, never from HTML strings;
* a solver starts only after you tick the confirmation box, and never when the app was
  started with `--no-execute`;
* Lab tools run `python -m convergelab` with arguments the server builds from checked
  fields, without a shell (see *Lab* above);
* uploaded files must have whitelisted names and endings. Each upload goes to a new
  directory inside a temporary folder that is deleted when the app stops. Every run gets
  a new run directory, and your deck is only read.

## What the app never does

It never changes friction, materials, loads, contact definitions, tolerances or
stabilization, and never switches a static analysis to dynamics. It never overwrites a
deck or an earlier run directory. It sends nothing off the computer.

## Limits

The scores come from models trained on synthetic contact-compression benchmarks run with
CalculiX 2.21 (see [model_cards.md](model_cards.md)). On other models they are rough
indications, and the app lists every input outside the training range. The app can stop
only the solvers it started itself. For a solver started elsewhere, use
`convergelab watch run_dir --pid PID --stop-above 0.95`.
