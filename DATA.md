# Data

## Original data
This project uses the FDA Adverse Event Reporting System (FAERS) quarterly data for July to September 2026 (2026 Q3), 421,404 reports.

The data files are not uploaded to this repository because they are too large for GitHub. Download them from the FDA:

- FAERS Quarterly Data Extract Files: https://fis.fda.gov/extensions/FPD-QDE-FAERS/FPD-QDE-FAERS.html
- Choose **2026 Q3, ASCII** (`faers_ascii_2026q3.zip`).

## Loading the data
1. Unzip the file.
2. Put the `.txt` files from the `ASCII` and `Deleted` folders into `data/raw/`.
3. From the project folder, run:

```
python run_all.py load
```

This is the first step. It loads the FDA files into a local DuckDB database (`data/faers.duckdb`). The database is not stored here either, because it is about 2-3 GB, but this command rebuilds it in a few seconds.

The remaining steps (planting errors, Stream A, vigiTrace, investigate and evaluate) are explained in the **Run it** section of the README.

## Planted copy and answer key
The planted copy of the data is not stored separately. Step 2 (`python run_all.py step2`) builds it from the original data with a fixed seed, so it comes out the same every time. The answer key it creates is saved in `results/answer_key/answer_key.csv`.
