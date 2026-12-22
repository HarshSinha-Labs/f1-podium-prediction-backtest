# F1 Podium Prediction Backtest

An interpretable, chronological backtest comparing simple race-result baselines for podium prediction. The project emphasizes leakage control, transparent scoring, and honest limits on what retrospective accuracy can establish.

## What the code does

- Collects race-result data through the Jolpica-F1 API.
- Builds grid, recent-form, and blended ranking baselines.
- Separates development, validation, holdout, and current-season evaluation periods.
- Produces event-level scoring, quality checks, and an Excel review workbook locally.

## Run locally

```powershell
python -m pip install -r requirements.txt
python src\build_backtest.py
python src\build_analysis_assets.py
```

The collection step requires network access. Source caches and generated datasets/workbooks are excluded from this public repository by default; the scripts create them locally. Review the data provider's terms before redistributing generated artifacts.

## Limitations

This is a ranking backtest, not a calibrated win-probability model. Historical results do not establish a causal effect or guarantee future performance. F1 and Jolpica are independent third parties; this project is not official.

## License and data

MIT applies to original project code and documentation only. Third-party data and generated outputs are excluded; see [license scope](LICENSE_SCOPE.md) and the [publication review](GITHUB_PUBLICATION_REVIEW.md).

## Live interactive dashboard

Open the [interactive dashboard](https://harshsinha-labs.github.io/f1-podium-prediction-backtest/) in a browser. The dashboard includes a visible **Data credits** link with source notes and usage limits.


