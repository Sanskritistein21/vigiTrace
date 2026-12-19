# Data

## Original data
FDA Adverse Event Reporting System (FAERS), quarterly ASCII release for 2026 Q3 (July to September 2026), 421,404 reports.

- Download: attached to this repository's Release **"FAERS 2026 Q3 data"** (see Releases on the right of the repo page).
- Original source: FDA FAERS Quarterly Data Extract Files, https://fis.fda.gov/extensions/FPD-QDE-FAERS/FPD-QDE-FAERS.html

To use it, put the zip in `data/raw/` and run:

```
python run_all.py load
```

This builds the DuckDB database used by every other step. The database itself (about 2-3 GB) is not stored here because it is too large for GitHub and is rebuilt from the zip in a few seconds.

## Planted copy and answer key
The planted copy is not stored separately. `python run_all.py step2` rebuilds it from the original data with a fixed seed, so it is identical on every run. The answer key it produces is in `results/answer_key/answer_key.csv`.
