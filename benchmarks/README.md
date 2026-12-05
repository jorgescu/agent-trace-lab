# Empirical checks

Evaluate the 26 scripted cases at eight consecutive seeds. The benchmark independently reads expected terminal states, allowed tools and intended SQLite effects. Denominators are fixture trials and dispatches. Generated token counts are simulated. No provider billing is involved.

From a clean checkout, use the toolchain in the existing CI workflow. Use a new output file for every invocation. The fixture records the default seed and repetition counts.

```sh
python -m pip install --require-hashes -r ci/requirements.txt && uv sync --locked
.venv/bin/python benchmarks/run.py --out measurements.json
```

The JSON contains source revision, workload and fixture digests, raw observations, host timing samples where measured, environment and UTC start. Synthetic inputs are privately supplied or generated for the project. The run makes no distribution grant.
