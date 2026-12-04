# Examples

| file | what it is |
|---|---|
| `import_log_example.json` | A convergence history in the neutral `convergelab-log-v1` format. Exported from a **real** CalculiX 2.21 run (fixture `increment_below_minimum`); use it as a template when exporting logs of another solver. |
| `budget_strict.yaml` | A per-case recovery budget (attempts, CPU-seconds, per-attempt limit, minimum increment, allowlist). |
| `verification_context_example.json` | The verification context of a benchmark case: the frozen case specification and its refined reference solution. |

```bash
convergelab analyze examples/import_log_example.json --family block
```

```bash
convergelab recommend examples/import_log_example.json --policy B --budget examples/budget_strict.yaml
```

The log-only import adapter never executes anything; for an imported log the
recommendation is advisory and any converged result would be reported as
"converged, verification incomplete".
