# Dr. House manufacturing backend

Python 3.10+ prototype for explaining manufacturing incidents and estimating equipment failure risk from historical observations. The backend includes a command-line interface, a local HTTP API, a configurable catalog, and synthetic examples. The bundled catalog runs with the Python standard library.

## Web workspace

From this directory:

```sh
python local_workspace.py --port 8765
```

Open http://127.0.0.1:8765 (or http://localhost:8765). The server serves `workspace_ui/` and the analysis API on localhost only. Add `--no-browser` to skip opening a browser tab.

## Run the demos

From this directory:

```sh
python -m dr_house diagnose --incident demo/incident.json --csv demo/operations.csv demo/materials.csv
python -m dr_house forecast --request demo/forecast.json --csv demo/drive-history.csv
python -m unittest discover -s tests -v
```

The diagnosis demo starts with a training-related hypothesis. A shift record rules it out and the material lot `B17` becomes the lead. Removing the `lot-feed` row removes the direct link to Line 3 and makes the verdict provisional. Move `pressure-after` to before the incident and add a `production_stop` event on another line served by the same asset to test a competing cross-link.

The forecast demo gives 6 failures in 10 comparable rising-trend episodes and 7 in 20 episodes overall. Set the live `vibration` and `current` readings to constant values within each sensor metric to switch to the stable comparison group. Delete a live sensor series to see the missing-data state.

### Test competing explanations

```sh
python -m dr_house diagnose --incident demo/crossover-incident.json --csv demo/crossover-follows-lot.csv --top 1
python -m dr_house diagnose --incident demo/crossover-incident.json --csv demo/crossover-stays-on-line.csv --top 1
python -m dr_house diagnose --incident demo/crossover-incident.json --csv demo/crossover-incomplete.csv --top 1
```

The first input supports a material-lot explanation. The second supports a line-specific explanation and contradicts the starting lot hypothesis. The third leaves the verdict provisional because the receiving line lacks a matching lot-assignment record. With `--top 1`, the API still returns the lower-ranked alternatives and their hypothesis tests in `alternative_assessments`.

## Input contract

Each CSV contains `id,at,kind,source`. IDs are unique across files. Use ISO 8601 timestamps with an offset or `Z`. The optional `reliability` column is a value from 0 to 1 and defaults to 1. Blank fields are missing values. Additional fields depend on the event kind and the catalog. See the `demo` files for examples.

| Event | Relevant fields |
|---|---|
| `material_use` | `line`, `product`, `lot` |
| `storage_assignment`, `ambient`, `lab_test` | Storage `lot` and `zone`, ambient `zone` and `metric`, lab `lot`, `metric` and `above_limit` |
| `quality` | `line`, `product`, `lot`, and scrap percent in `value` or the counts `produced` and `scrap` |
| `staffing` | `line`, `trainees`, and `covers_incident`, which must indicate verified coverage for the required-condition check |
| `sensor` | `asset`, `mode`, `metric`, `value` and historical `episode` where applicable |
| `forecast_episode`, `failure` | `asset`, `mode`, `episode`, plus `observed_until` for the episode marker or `failure_type` for the failure |
| `past_case` | `product`, catalog template ID in `cause`, and `confirmed` |

An incident supplies `at`, `line`, and symptoms as a list or a mapping to relative importance. Supply `product` wherever a template compares comparable production. `starting_hypothesis` is an optional template or candidate ID. The incident timestamp is the diagnosis evidence cutoff. Its supplied offset determines `local_hour` and `weekday` for catalog rules. The forecast request supplies `at`, `asset`, and `mode`.

## Extending the catalog

`dr_house/catalog.yaml` uses JSON syntax, which is supported by YAML 1.2. The same reader accepts plain JSON and can load block-style YAML if PyYAML is installed. Use `python -m dr_house --catalog path/to/catalog.yaml diagnose ...` to provide another catalog.

- A template can define an `anchor` event selector, `bind` fields to its variables, and `joins` that bind data from related events. A single template can instantiate multiple candidates. A template without an anchor is evaluated once per incident.
- Selectors match an event kind, explicit `where` comparisons, and a time window relative to the incident, anchor, or named join. `$incident.line`, `$lot`, and `$storage.id` illustrate incident, bound, and joined references. `context` supports incident context comparisons such as weekday. `during_anchor` restricts evidence to the interval before the next matching anchor. `before_anchor` requires evidence to precede the anchor.
- Required conditions distinguish met, refuted, and unknown. The three parallel models produce signed, source-weighted contributions. `group` lets rules represent alternative evidence for the same fact. The engine counts a reused event once per direction and can award a separate cross-domain interaction for linked evidence from distinct models and sources.
- Template `tests` describe predictions with `select` and `assert`. They report supporting, opposing or insufficient observations with event IDs. The lot and line templates also use the paired lot-exchange test. Known recipe or operating-mode differences or a concurrent process change can leave that test inconclusive.
- Historical frequency gives a capped prior bonus. Observed evidence, symptom coverage, required data, prediction tests and separation between leading candidates control the provisional verdict. `rating_share` is a normalized ranking score. `key_evidence` reruns the diagnosis after omitting eligible supporting records, up to `max_key_evidence_checks` (40 by default). `next_check` shows the configured practical checks for the leading alternatives.
- Forecast profiles define a target failure, sensor slope thresholds, lookback, alert threshold and horizon. The forecast uses completed, non-overlapping historical episodes for the same asset and mode with the same rising-sensor pattern. Episode markers define the time at which each historical prediction would have been made. `observed_until` defines label coverage, including episodes with no failure. Rates and Wilson intervals describe the matching historical sample.

## API

```sh
python -m dr_house serve --port 8000
```

| Request | JSON body |
|---|---|
| `GET /health` | — |
| `POST /diagnose` | `{ "incident": { ... }, "events": [ ... ], "top": 4 }` |
| `POST /forecast` | `{ "request": { ... }, "events": [ ... ] }` |

Each `events` object uses the same field names as the CSV. To simulate a scenario, adjust readings, timestamps, staffing, or source reliability and send the request again. The API binds to localhost by default. The examples and thresholds are synthetic and intended for evaluation of prototype behavior. Plant deployment requires checking data joins, rules and forecasts against actual plant records.
