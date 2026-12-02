<div align="center">

# ⚡ Grid & Battery Optimization API

**Battery arbitrage, solar self-consumption, and peak shaving — solved optimally in a single API call.**

[![Live API](https://img.shields.io/badge/Live_API-online-2ea44f?style=flat-square&logo=render&logoColor=white)](https://grid-api-3n0j.onrender.com)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.100%2B-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow?style=flat-square)](LICENSE)

### [🚀 Launch the Live Developer Portal](https://grid-api-3n0j.onrender.com) &nbsp;·&nbsp; [📘 Interactive Swagger Docs](https://grid-api-3n0j.onrender.com/docs)

*Free tier: **1,000 optimization calls/month**. Pro: **50,000 calls/month for $29/mo**. No credit card to start — generate a free key with one request, then upgrade in the portal when you need more headroom.*

</div>

---

## The problem: your battery is leaving money on the table

Electricity prices are not flat. Utilities and wholesale markets charge **cheap off-peak rates at night** and **2–5× more during the evening peak**. At the same time, rooftop solar floods the grid with free energy at midday — often when you can't use it and export credits are at their lowest.

A battery solves both problems, **but only if it charges and discharges at the right hours**. Simple timers and rule-of-thumb schedules routinely:

- Charge during expensive hours instead of cheap ones
- Leave solar energy unabsorbed at midday
- Discharge before the peak actually arrives
- Violate real battery limits — capacity, power rating, round-trip efficiency, or export rules

**Grid API replaces guesswork with a true optimum.** Send 24 hours of tariffs, load, and solar generation. Get back the exact hour-by-hour charge/discharge schedule that minimizes your grid bill while respecting every physical constraint.

Under the hood it solves:

```text
minimize    Σ tariff[t] × (net_load[t] + charge[t] − discharge[t])
subject to  state-of-charge limits, max power, round-trip efficiency,
            and no battery export back to the grid
```

---

## Before vs. after: a real day, solved by the live engine

A commercial site with a **100 kWh usable battery**, **25 kW** max charge/discharge, **90%** round-trip efficiency, and a typical duck-curve solar profile:

| Scenario | What's installed | Grid cost / day |
| :--- | :--- | ---: |
| No assets | Grid only | $949.90 |
| Before optimization | Solar array, no battery | $668.00 |
| **After Grid API** | **Same solar + battery, optimized** | **$451.75** |

> ### 💰 The optimization dividend
> **$216.25 saved per day** versus the exact same solar array without a battery — a **32.4% lower grid bill**.
>
> Against no assets at all, the optimized system saves **$498.15/day (52.4%)** — roughly **$78,900/year** on an unchanged daily profile.

**Where the battery moves energy:**

| Window | Tariff | Battery action |
| :--- | ---: | :--- |
| 00:00 – 05:00 | $1.00 – $1.20 | Charge from the grid at off-peak rates |
| 08:00 – 10:00 | $2.00 – $2.50 | Discharge into the morning peak |
| 12:00 – 13:00 | $1.50 | Absorb surplus solar instead of exporting it |
| 16:00 – 19:00 | $2.00 – $3.50 | Discharge into the evening peak |

<sub>Illustrative run against `POST /optimize/24h` with 24 hourly tariffs of $1.00–$3.50/kWh, load of 10–40 kWh/h, and solar of 0–25 kWh/h. Real savings depend on your tariff structure, load shape, and battery. Annualized figure assumes a constant daily profile.</sub>

---

## Why developers choose Grid API

- **Globally optimal, not heuristic.** A linear program solved with SciPy's **HiGHS** engine — no hand-tuned rules.
- **Physics-aware.** Capacity, max power, round-trip efficiency, state of charge, and initial SoC are enforced.
- **Anti-export built in.** The battery can never discharge more than the building's net load.
- **Solar-aware.** Solar is netted against load automatically, so self-consumption is maximized before grid draw.
- **Fast and deterministic.** One request returns a complete 24-hour schedule in milliseconds.
- **Multi-tenant by design.** Self-serve API keys, per-key usage metering, and monthly quotas.
- **Runs anywhere.** Use the hosted API, or self-host with SQLite or Firestore.

---

## Quickstart

### 1. Get a free API key

```bash
curl -s -X POST https://grid-api-3n0j.onrender.com/keys/generate \
  -H "Content-Type: application/json" \
  -d '{"email": "you@company.com"}'
```

Copy the `gk_live_...` value from the response.

### 2. Run your first optimization in 10 lines

> From the repo root (the SDK lives in `sdk/grid_client.py`). Install the one dependency with `pip install requests`.

```python
from sdk.grid_client import GridClient

client = GridClient(api_key="gk_live_...", base_url="https://grid-api-3n0j.onrender.com")
tariffs = [1,1,1,1,1,1,1.2,1.5,2,2.5,2.5,2,1.5,1.5,1.5,2,3,3.5,3,2,1.5,1.2,1,1]
loads   = [10,10,10,10,10,10,15,25,30,30,25,20,20,20,20,25,35,40,35,25,15,12,10,10]
solar   = [0,0,0,0,0,0,2,5,10,15,20,25,25,20,15,10,5,2,0,0,0,0,0,0]
result = client.optimize_24h(tariffs, loads, solar, battery_capacity_kwh=100.0,
                             max_power_kw=25.0, initial_soc_kwh=20.0, efficiency=0.90)
print(result["summary"])
# {'baseline_cost': 668.0, 'optimized_cost': 451.75, 'net_savings': 216.25, 'savings_percentage': 32.37}
```

The response also includes `hourly_schedule`: 24 rows with tariff, load, solar, charge, discharge, net grid draw, and battery state of charge.

---

## cURL examples

### Generate an API key

```bash
curl -X POST 'https://grid-api-3n0j.onrender.com/keys/generate' \
  -H 'accept: application/json' \
  -H 'Content-Type: application/json' \
  -d '{"email": "user@example.com"}'
```

```json
{
  "api_key": "gk_live_xxxxxxxxxxxxxxxxxxxxxxxx",
  "email": "user@example.com",
  "plan": "free",
  "monthly_quota": 1000,
  "message": "API key generated successfully. Save this key as it will not be shown again."
}
```

### Run a 24-hour optimization

```bash
curl -X POST 'https://grid-api-3n0j.onrender.com/optimize/24h' \
  -H 'accept: application/json' \
  -H 'Content-Type: application/json' \
  -H 'X-API-Key: gk_live_YOUR_API_KEY' \
  -d '{
    "hourly_tariffs":   [1.0,1.0,1.0,1.0,1.0,1.0,1.2,1.5,2.0,2.5,2.5,2.0,1.5,1.5,1.5,2.0,3.0,3.5,3.0,2.0,1.5,1.2,1.0,1.0],
    "hourly_load_kwh":  [10,10,10,10,10,10,15,25,30,30,25,20,20,20,20,25,35,40,35,25,15,12,10,10],
    "hourly_solar_kwh": [0,0,0,0,0,0,2,5,10,15,20,25,25,20,15,10,5,2,0,0,0,0,0,0],
    "battery_capacity_kwh": 100.0,
    "max_power_kw": 25.0,
    "initial_soc_kwh": 20.0,
    "efficiency": 0.90
  }'
```

```json
{
  "summary": {
    "baseline_cost": 668.0,
    "optimized_cost": 451.75,
    "net_savings": 216.25,
    "savings_percentage": 32.37
  },
  "hourly_schedule": [
    {
      "hour": 0,
      "tariff": 1.0,
      "load_kwh": 10.0,
      "solar_kwh": 0.0,
      "net_load_kwh": 10.0,
      "charge_kwh": 9.33,
      "discharge_kwh": 0.0,
      "net_grid_kwh": 19.33,
      "battery_soc_kwh": 28.85
    }
  ]
}
```

<sub>The `hourly_schedule` above is truncated — the real response contains all 24 hours. The live API is hosted on Render's free tier, so the first request after an idle period may take ~30 seconds to wake the service.</sub>

---

## API reference

| Method | Endpoint | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | — | Service status, engine, and version |
| `POST` | `/keys/generate` | — | Create a free key (1,000 calls/month) |
| `GET` | `/keys/usage` | `X-API-Key` | Plan, usage count, quota, and remaining calls |
| `GET` | `/config` | — | Public billing settings (`pro_checkout_url`, `upi_id`) |
| `POST` | `/billing/webhook` | `BILLING_WEBHOOK_SECRET` | Upgrade a key's plan and monthly quota (admin) |
| `POST` | `/billing/razorpay-webhook` | `X-Razorpay-Signature` | Automated Razorpay Payment Link upgrade |
| `POST` | `/billing/upi-request` | — | Submit a manual UPI UTR upgrade request |
| `POST` | `/optimize/24h` | `X-API-Key` | Solve the 24-hour battery schedule |
| `GET` | `/` | — | Live developer portal |
| `GET` | `/docs` | — | Interactive Swagger UI |

### Plan tiers

| Plan | Price | Monthly calls |
| :--- | ---: | ---: |
| Free | $0/mo | 1,000 |
| Pro | $29/mo | 50,000 |

### `POST /billing/webhook`

Protected by the `X-Billing-Webhook-Secret` header (or `BILLING_WEBHOOK_SECRET`). The secret defaults to `dev_webhook_secret` for local development.

```bash
curl -X POST 'http://localhost:8000/billing/webhook' \
  -H 'Content-Type: application/json' \
  -H 'X-Billing-Webhook-Secret: dev_webhook_secret' \
  -d '{"api_key": "gk_live_YOUR_API_KEY", "plan": "pro"}'
```

The response confirms the new `plan` and `monthly_quota` (50,000 for Pro). This is the admin endpoint used after manually verifying a UPI payment.

### `POST /billing/razorpay-webhook`

Razorpay signs the raw request body with `RAZORPAY_WEBHOOK_SECRET` (defaults to `dev_razorpay_secret` for local development) and sends the hex digest in `X-Razorpay-Signature`. The API key must be present in the payment notes:

```json
{
  "payload": {
    "payment": {
      "entity": {
        "notes": { "api_key": "gk_live_YOUR_API_KEY" }
      }
    }
  }
}
```

A valid signature upgrades the key to Pro automatically.

### `POST /billing/upi-request`

Manual fallback for UPI payments. The request is stored in the `upgrade_requests` Firestore collection (or SQLite table) with a `pending` status:

```bash
curl -X POST 'http://localhost:8000/billing/upi-request' \
  -H 'Content-Type: application/json' \
  -d '{"api_key": "gk_live_YOUR_API_KEY", "utr": "123456789012", "email": "you@example.com"}'
```

The admin verifies the 12-digit UTR and then calls `POST /billing/webhook` to activate Pro.

### `GET /config`

Returns the public checkout settings used by the developer portal:

```json
{ "pro_checkout_url": "https://rzp.io/l/...", "upi_id": "gridapi@upi" }
```

Set `PRO_CHECKOUT_URL` for Razorpay Checkout and/or `PRO_UPI_ID` for the manual UPI fallback. Pro is **₹2,499 / $29 per month**.

### `POST /optimize/24h` request body

| Field | Type | Required | Default | Description |
| :--- | :--- | :---: | :---: | :--- |
| `hourly_tariffs` | `float[24]` | ✅ | — | Hourly electricity price (e.g. $/kWh or ₹/kWh) |
| `hourly_load_kwh` | `float[24]` | ✅ | — | Hourly building/grid demand in kWh |
| `hourly_solar_kwh` | `float[24]` | — | `[0.0] × 24` | Hourly solar generation in kWh |
| `battery_capacity_kwh` | `float` | — | `100.0` | Usable battery capacity in kWh |
| `max_power_kw` | `float` | — | `25.0` | Max charge/discharge rate per hour |
| `initial_soc_kwh` | `float` | — | `20.0` | Starting state of charge in kWh |
| `efficiency` | `float` | — | `0.90` | Round-trip efficiency (0 < η ≤ 1.0) |

### Error responses

| Status | Meaning |
| :---: | :--- |
| `401` | Missing or invalid `X-API-Key` |
| `422` | Validation error (arrays must contain exactly 24 values) |
| `429` | Monthly quota exceeded |
| `400` | Initial SoC exceeds battery capacity |
| `500` | Solver failed to converge |

---

## Run it locally

```bash
git clone https://github.com/harshmachkar-del/grid-api.git
cd grid-api

python -m venv venv
source venv/bin/activate        # macOS / Linux
venv\Scripts\activate           # Windows

pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

- Local API: `http://localhost:8000`
- Local docs: `http://localhost:8000/docs`
- Local development key: `dev-test-key`

Run the test suite:

```bash
pytest
```

### Project layout

```text
grid-api/
├── main.py              # FastAPI app, routes, and the 24h LP model
├── db/
│   └── key_store.py     # API keys, quotas, SQLite/Firestore backends
├── sdk/
│   └── grid_client.py   # Official Python client (GridClient)
├── static/
│   └── index.html       # Live developer portal
├── tests/               # API and key-store tests
└── requirements.txt
```

### Tech stack

**FastAPI** · **Pydantic v2** · **NumPy** · **SciPy / HiGHS** · **Uvicorn** · **SQLite** · **Firebase Firestore**

---

## Contributing

Issues and pull requests are welcome. If you're changing the optimizer, please include a test that demonstrates the before/after behavior and run `pytest` before opening a PR.

## License

Released under the [MIT License](LICENSE).
