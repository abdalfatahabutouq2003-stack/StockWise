# StockWise

StockWise is a Flask/SQLite inventory management and industrial engineering analytics prototype for small retail businesses in Jordan.

## Demonstration account

- Email: `demo@stockwise.local`
- Password: `StockWise123!`

The seeded inventory is clearly marked as demonstration data. Production credentials are not hardcoded: the demo account is created only when a new database is initialized.

## Run locally

Requires Python 3.10+.

```powershell
python -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
python app.py
```

Open `http://localhost:5000`.

For a persistent custom database location:

```powershell
$env:DATABASE_URL="C:\data\stockwise.db"
$env:SECRET_KEY="a-long-random-secret"
python app.py
```

## Test

```powershell
pytest -q
```

## Features

Authentication, isolated business workspaces, product and supplier CRUD, purchases, sales, inventory movements, low-stock and expiration monitoring, ABC analysis, reorder points, EOQ, dead-stock reporting, dashboard KPIs, filtered reports, printing, and CSV export.
