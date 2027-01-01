<div align="center">

# ⚡ GridAPI — Grid, Battery, EV Fleet & Industrial Thermal Optimization API

**Battery arbitrage, solar self-consumption, peak shaving, EV fleet smart charging, and coupled industrial HVAC/chiller pre-cooling — solved optimally in a single API call.**

[![Live API](https://img.shields.io/badge/Live_API-online-2ea44f?style=flat-square&logo=render&logoColor=white)](https://grid-api-3n0j.onrender.com)
[![Version](https://img.shields.io/badge/GridAPI-v1.0.0-10b981?style=flat-square)](https://grid-api-3n0j.onrender.com/health)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.100%2B-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow?style=flat-square)](LICENSE)

### [🚀 Launch the Live Developer Portal](https://grid-api-3n0j.onrender.com) &nbsp;·&nbsp; [📘 Interactive Swagger Docs](https://grid-api-3n0j.onrender.com/docs)

*Current release: **v1.0.0** — adds a Multi-Scenario Stochastic Optimization Engine (`POST /optimize/stochastic` and public `POST /demo/stochastic`) that solves one shared battery and chiller dispatch across weighted weather/load scenarios while minimizing expected electricity cost plus a worst-case peak demand penalty. Free tier: **1,000 optimization calls/month**. Pro API: **50,000 calls/month for ₹4,999 / $59/mo**. Need a white-label calculator, Home Assistant (HACS) integration, or dedicated deployment? **Custom B2B integration: ₹35,000 / $450 one-time** (50% upfront = ₹17,500 via UPI). **Enterprise Multi-Site License: ₹95,000 / $1,150/mo** with unlimited calls + SLA. No credit card to start — generate a free key with one request, then upgrade in the portal when you need more headroom.*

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

The same engine now also answers a second question: **when should an entire EV fleet charge?** Send each vehicle's energy target, charger rating, and arrival/departure window plus your transformer limit. Grid API returns a cost-minimizing schedule that never exceeds site capacity and always meets every departure deadline:

```text
minimize    Σ tariff[t] × (base_building_load[t] + Σ EV_charge[vehicle][t])
subject to  energy_needed[vehicle] delivered inside its arrival/departure window,
            EV_charge[vehicle][t] ≤ max_charge_rate[vehicle],
            Σ EV_charge[vehicle][t] ≤ transformer_limit_kw for every hour t
```

The engine includes a third coupled optimization problem: **industrial HVAC and chiller pre-cooling with building thermal inertia**. Send outdoor temperature, RC building parameters, chiller COP, base load, solar generation, battery capacity, and hourly tariffs. The LP co-optimizes chiller power, indoor temperature, battery charge/discharge, and grid imports over 24 hours:

```text
minimize    Σ tariff[t] × grid_import[t]
subject to  C · (T[t+1] − T[t]) = (T_out[t] − T[t]) / R − COP × chiller_power[t]
            min_temp_c ≤ T[t] ≤ max_temp_c for every hour t
            0 ≤ chiller_power[t] ≤ max_chiller_power_kw
            battery SoC, efficiency, and power limits
            grid_import[t] ≥ base_load_kw[t] + chiller_power[t]
                            + battery_charge_kw[t] − battery_discharge_kw[t] − solar_kw[t]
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

### EV fleet smart charging: same day, no new hardware

A depot with two vans on a **15 kW transformer** would normally plug in and charge the moment each vehicle arrives — often during the most expensive hours. `POST /optimize/ev-fleet` keeps both departure deadlines but moves energy into cheaper slots:

| Vehicle | Arrival → departure | Energy needed | Baseline behaviour | Optimized behaviour |
| :--- | :---: | ---: | :--- | :--- |
| `van-01` | 00:00 → 08:00 | 30 kWh @ 7 kW | Charges immediately at 00:00 | Uses the cheapest available hours before 08:00 |
| `van-02` | 17:00 → 24:00 | 24 kWh @ 6 kW | Starts charging at 17:00 peak | Waits for cheaper late-evening hours before 24:00 |

The response includes `baseline_cost`, `optimized_cost`, `net_savings`, `savings_percentage`, a 24-hour charging array for every vehicle, and an hour-by-hour fleet schedule. The transformer limit is enforced for the **sum of all EVs** in every hour, so adding vehicles cannot silently overload the site.

### Industrial Thermal & HVAC MILP physics: pre-cool cheap, coast through peaks

`POST /optimize/industrial-thermal` solves the coupled thermal-electrical schedule in a single HiGHS LP/MILP call. It returns:

- `chiller_power_kw`, `indoor_temp_c`, `battery_charge_kw`, `battery_discharge_kw`, and `grid_import_kw` (each a 24-value hourly array)
- `baseline_cost`, `optimized_cost`, `net_savings`, and `percent_savings`
- `hourly_schedule[]` with outdoor indoor temperatures, RC transition temperatures, battery SoC, chiller draw, and grid import per hour

Typical inputs are `indoor_temp_c`, `outdoor_temp_c[24]`, `thermal_resistance_c_per_kw`, `thermal_capacitance_kwh_per_c`, `chiller_cop`, `min_temp_c`, `max_temp_c`, plus `solar_kw[24]`, `base_load_kw[24]`, `battery_capacity_kwh`, and `hourly_tariffs_per_kwh[24]`. The baseline is a naive thermostat that holds the initial indoor temperature with an idle battery, so `net_savings` measures the value of thermal pre-cooling plus battery dispatch.

A live one-click version is available in the portal’s **Live Industrial Thermal & Chiller Simulator** tab and via the public rate-limited endpoint `POST /demo/industrial-thermal` (no API key, 20 runs/hour/IP).

### Stochastic Weather & Load Uncertainty: one risk-hedged schedule

`POST /optimize/stochastic` extends the coupled battery + chiller model to **N weighted weather/load/tariff scenarios** such as Clear Sky, Afternoon Cloud Cover, and Heatwave Peak Load. One LP solved with SciPy / HiGHS chooses a **shared first-stage battery charge/discharge and chiller power schedule**, plus scenario-specific indoor temperatures and grid imports, minimizing:

```text
minimize    Σ scenario weight[s] × Σ tariff[s][t] × grid_import[s][t]
            + worst_case_peak_penalty × P
subject to  shared battery SoC, power, and efficiency limits
            shared chiller limits and RC thermal dynamics in every scenario
            min_temp_c ≤ indoor_temp[s][t] ≤ max_temp_c in every scenario
            grid_import[s][t] ≤ P for every scenario and hour
```

The response includes `expected_cost`, `worst_case_cost`, `baseline_expected_cost`, `expected_savings`, `percent_savings`, `worst_case_peak_kw`, `scenario_breakdown`, and a risk-hedged 24-hour `hourly_schedule`. It also returns a deterministic weighted-average benchmark (`deterministic_schedule` and `deterministic` metrics) so you can compare expected cost against worst-case protection.

A live one-click version is available in the portal’s **Stochastic Weather & Load Uncertainty Simulator** tab and via the public rate-limited endpoint `POST /demo/stochastic` (no API key, 20 runs/hour/IP).

---

## Why developers choose Grid API

- **Globally optimal, not heuristic.** A linear program solved with SciPy's **HiGHS** engine — no hand-tuned rules.
- **Physics-aware.** Capacity, max power, round-trip efficiency, state of charge, and initial SoC are enforced.
- **Anti-export built in.** The battery can never discharge more than the building's net load.
- **Solar-aware.** Solar is netted against load automatically, so self-consumption is maximized before grid draw.
- **EV-fleet aware.** A second LP schedule charges every vehicle in the cheapest available hours while respecting transformer capacity and departure deadlines.
- **Thermal-aware.** A third coupled LP models building/chiller RC thermal inertia, pre-cools during cheap hours, and keeps indoor temperatures inside the comfort band.
- **Fast and deterministic.** One request returns a complete 24-hour schedule in milliseconds.
- **Multi-tenant by design.** Self-serve API keys, per-key usage metering, and monthly quotas shared by both optimization endpoints.
- **Runs anywhere.** Use the hosted API, or self-host with SQLite or Firestore.

---

## Quickstart

### Install from PyPI

```bash
pip install gridapi-engine
```

```python
from gridapi import GridClient

client = GridClient(api_key="gk_live_YOUR_API_KEY")
print(client.health_check())
```

The distribution is published on PyPI as **`gridapi-engine`** (v1.0.0) and imports as **`gridapi`**. The repo-local `sdk.grid_client` import path remains supported for backward compatibility.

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

### 3. Smart-charge an EV fleet under a transformer limit

```python
from sdk.grid_client import GridClient

client = GridClient(api_key="gk_live_...", base_url="https://grid-api-3n0j.onrender.com")

fleet = client.optimize_ev_fleet(
    electricity_tariffs=tariffs,          # same 24 hourly rates
    transformer_limit_kw=15.0,
    base_building_load_kw=loads,          # optional existing site load
    vehicles=[
        {
            "vehicle_id": "van-01",
            "energy_needed_kwh": 30.0,
            "max_charge_rate_kw": 7.0,
            "arrival_hour": 0,
            "departure_hour": 8,
        },
        {
            "vehicle_id": "van-02",
            "energy_needed_kwh": 24.0,
            "max_charge_rate_kw": 6.0,
            "arrival_hour": 17,
            "departure_hour": 24,
        },
    ],
)
print(fleet["summary"])
# {'baseline_cost': ..., 'optimized_cost': ..., 'net_savings': ..., 'savings_percentage': ...}
for vehicle in fleet["vehicles"]:
    print(vehicle["vehicle_id"], vehicle["hourly_charge_kw"])
```

`vehicles` gives you a 24-value charging array per EV, while `hourly_schedule` gives the fleet-wide view: tariff, base building load, total EV charging, and total grid load for each hour. The transformer limit applies to the **aggregate EV charging** in each hour.

### 4. Optimize across weather & load uncertainty

```python
from gridapi import GridClient

client = GridClient(api_key="gk_live_...", base_url="https://grid-api-3n0j.onrender.com")

result = client.optimize_stochastic(
    scenarios=[
        {
            "name": "Clear Sky",
            "weight": 0.5,
            "hourly_tariffs": tariffs,
            "base_load_kw": loads,
            "outdoor_temp_c": [24.0] * 24,
            "solar_kw": solar,
        },
        {
            "name": "Heatwave Peak Load",
            "weight": 0.35,
            "hourly_tariffs": tariffs,
            "base_load_kw": [value * 1.2 for value in loads],
            "outdoor_temp_c": [30.0] * 24,
            "solar_kw": [value * 0.9 for value in solar],
        },
    ],
    worst_case_peak_penalty=0.5,
)
print(result["expected_cost"], result["worst_case_cost"], result["expected_savings"])
for scenario in result["scenario_breakdown"]:
    print(scenario["name"], scenario["weight"], scenario["optimized_cost"])
```

Scenario weights are normalized automatically. The shared first-stage schedule is returned in `hourly_schedule`, while `deterministic_schedule` and `deterministic` show the benchmark from optimizing the weighted-average profile.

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

### Run an EV fleet smart-charging optimization

```bash
curl -X POST 'https://grid-api-3n0j.onrender.com/optimize/ev-fleet' \
  -H 'accept: application/json' \
  -H 'Content-Type: application/json' \
  -H 'X-API-Key: gk_live_YOUR_API_KEY' \
  -d '{
    "electricity_tariffs": [0.12,0.10,0.09,0.08,0.08,0.09,0.11,0.15,0.22,0.28,0.30,0.24,0.18,0.16,0.15,0.17,0.25,0.34,0.38,0.32,0.26,0.20,0.16,0.13],
    "transformer_limit_kw": 15.0,
    "base_building_load_kw": [5,5,5,5,5,5,6,8,12,14,15,13,11,10,10,11,14,16,15,12,9,8,7,6],
    "vehicles": [
      {
        "vehicle_id": "van-01",
        "energy_needed_kwh": 30.0,
        "max_charge_rate_kw": 7.0,
        "arrival_hour": 0,
        "departure_hour": 8
      },
      {
        "vehicle_id": "van-02",
        "energy_needed_kwh": 24.0,
        "max_charge_rate_kw": 6.0,
        "arrival_hour": 17,
        "departure_hour": 24
      }
    ]
  }'
```

```json
{
  "summary": {
    "baseline_cost": 60.8,
    "optimized_cost": 57.19,
    "net_savings": 3.61,
    "savings_percentage": 5.94,
    "transformer_limit_kw": 15.0,
    "baseline_peak_ev_load_kw": 7.0,
    "peak_ev_load_kw": 7.0,
    "peak_grid_load_kw": 16.0
  },
  "vehicles": [
    {
      "vehicle_id": "van-01",
      "energy_needed_kwh": 30.0,
      "energy_scheduled_kwh": 30.0,
      "max_charge_rate_kw": 7.0,
      "arrival_hour": 0,
      "departure_hour": 8,
      "hourly_charge_kw": [0.0, 2.0, 7.0, 7.0, 7.0, 7.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    }
  ],
  "hourly_schedule": [
    {
      "hour": 4,
      "tariff": 0.08,
      "base_building_load_kw": 5.0,
      "ev_charge_kw": 7.0,
      "total_grid_load_kw": 12.0,
      "vehicle_charge_kw": {"van-01": 7.0, "van-02": 0.0}
    }
  ]
}
```

<sub>The example response is truncated for readability; the real response contains all 24 hours, both vehicles, and the full `hourly_charging_schedules` map.</sub>

---

## Try it live: public demo simulators

The landing page includes three interactive tabs below the hero:

1. **Live 24h Battery & Solar Savings Simulator** — click **Run Live Optimization** to solve the battery/solar LP on a realistic sample day, or paste custom 24-hour tariff, load, and solar arrays. It calls `POST /demo/optimize`.
2. **Live Industrial Thermal & Chiller Simulator** — click **Run Thermal Optimization** to run the coupled RC thermal + chiller + battery LP with default industrial profiles or your own outdoor temperature, base load, solar, and tariff arrays. It calls `POST /demo/industrial-thermal`.
3. **Stochastic Weather & Load Uncertainty Simulator** — click **Run Stochastic Optimization** to solve one shared battery + chiller dispatch across Clear Sky, Afternoon Cloud Cover, and Heatwave Peak Load scenarios, comparing deterministic and risk-hedged schedules. It calls `POST /demo/stochastic`.

Both public endpoints are rate-limited to **20 requests per hour per IP** (shared per-IP bucket):

```bash
curl -X POST 'https://grid-api-3n0j.onrender.com/demo/industrial-thermal' \
  -H 'Content-Type: application/json' \
  -d '{}'
```

Every field is optional; an empty JSON body runs the built-in industrial sample day. The response includes `chiller_power_kw`, `indoor_temp_c`, `battery_charge_kw`, `battery_discharge_kw`, `grid_import_kw`, `baseline_cost`, `optimized_cost`, `net_savings`, `percent_savings`, `hourly_schedule`, a `rate_limit` block, and `X-RateLimit-*` headers. When the IP cap is exceeded the endpoint returns `429` with a `Retry-After` header.

---

## Embed Free Solar & Chiller Calculator

`GET /embed/calculator` serves a lightweight, mobile-friendly, self-contained HTML widget designed to embed cleanly inside an iframe on any solar EPC or commercial energy website. Visitors select **₹ INR** or **$ USD**, a preset tariff profile (**MSEDCL / Maharashtra Commercial ToD**, **Standard Commercial ToD**, or **Industrial Chiller**), solar kW, battery kWh, and daily load. Clicking **Calculate Exact Savings** calls `POST /demo/optimize` or `POST /demo/industrial-thermal` and displays Before vs. After daily and annual savings with a "Powered by GridAPI" link and a Custom B2B Setup (₹35,000) call to action.

```html
<iframe src="https://grid-api-3n0j.onrender.com/embed/calculator" title="GridAPI Solar, Battery & Chiller Savings Calculator" width="100%" height="760" style="border:0;border-radius:16px;" loading="lazy"></iframe>
```

The developer portal also includes an **Embed Free Solar & Chiller Calculator** section with a live iframe preview and a one-click copy button for the embed code.

---

## API reference

| Method | Endpoint | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | — | Service status, engine list, and v1.0.0 version |
| `GET` | `/embed/calculator` | — | Self-contained embeddable solar, battery & chiller savings calculator widget |
| `POST` | `/keys/generate` | — | Create a free key (1,000 calls/month) |
| `GET` | `/keys/usage` | `X-API-Key` | Plan, usage count, quota, and remaining calls |
| `GET` | `/config` | — | Public billing settings (`pro_checkout_url`, `upi_id`) |
| `POST` | `/demo/optimize` | — | Public 24h battery/solar LP demo (20 requests/hour/IP) |
| `POST` | `/demo/industrial-thermal` | — | Public thermal/chiller LP demo (20 requests/hour/IP) |
| `POST` | `/demo/stochastic` | — | Public multi-scenario stochastic LP demo (20 requests/hour/IP) |
| `POST` | `/billing/webhook` | `BILLING_WEBHOOK_SECRET` | Upgrade a key's plan and monthly quota (admin) |
| `POST` | `/billing/razorpay-webhook` | `X-Razorpay-Signature` | Automated Razorpay Payment Link upgrade |
| `POST` | `/billing/upi-request` | — | Submit a manual UPI UTR upgrade request |
| `POST` | `/b2b/inquiry` | — | Save a Custom B2B Integration inquiry (Firestore or SQLite fallback) |
| `POST` | `/optimize/24h` | `X-API-Key` | Solve the 24-hour battery schedule |
| `POST` | `/optimize/ev-fleet` | `X-API-Key` | Minimize EV fleet charging cost under a transformer limit |
| `POST` | `/optimize/industrial-thermal` | `X-API-Key` | Coupled RC thermal, chiller, solar, and battery LP |
| `POST` | `/optimize/stochastic` | `X-API-Key` | Multi-scenario stochastic battery + chiller LP with worst-case peak penalty |
| `GET` | `/` | — | Live developer portal |
| `GET` | `/docs` | — | Interactive Swagger UI |

### Plan tiers

| Plan | Price | Monthly calls |
| :--- | ---: | ---: |
| Free | ₹0 / $0/mo | 1,000 |
| Pro API | ₹4,999 / $59/mo | 50,000 |
| Custom B2B Integration | ₹35,000 / $450 one-time | Custom scope |
| Enterprise Multi-Site License | ₹95,000 / $1,150/mo | Unlimited + SLA |
| Industrial / Data Center & VPP SLA | ₹2,05,000 / $2,500/mo | Dedicated solver + 99.99% SLA |

**Custom B2B Integration** covers a white-label solar/EV tariff calculator, Home Assistant integration, or dedicated API setup. Billing is **50% upfront via UPI** (₹17,500 / $225) with the balance due on delivery. The **Enterprise Multi-Site License** includes unlimited calls and an SLA for multi-site portfolios.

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

### 100% GridAPI-branded B2B cashflow & scannable UPI QR pipeline

Both the **Pro API** (₹4,999 / $59/mo) and **Custom B2B Integration** (₹35,000 / $450; 50% upfront = ₹17,500) modals on the developer portal dynamically generate a crisp scannable UPI QR code from `/config`:

```text
upi://pay?pa=<PRO_UPI_ID>&pn=GridAPI&am=<amount>&cu=INR&tn=GridAPI-B2B-Order
```

Merchant name (`pn`) is always **GridAPI**, currency is `INR`, and order note is `GridAPI-B2B-Order`. The QR updates automatically with the live amount (Pro API ₹4,999; B2B upfront ₹17,500) and is rendered as a high-contrast 200×200 QR inside a white card, with the raw UPI ID and generated URI displayed as fallbacks.

After paying, B2B clients submit their project brief and UTR through the modal. `POST /b2b/inquiry` stores the lead in the `b2b_inquiries` Firestore collection and falls back to the local SQLite `b2b_inquiries` table when Firebase credentials are absent:

```bash
curl -X POST 'http://localhost:8000/b2b/inquiry' \
  -H 'Content-Type: application/json' \
  -d '{
    "company_name": "Acme Energy Pvt Ltd",
    "contact_email": "ops@acme-energy.example",
    "use_case": "White-label solar and battery calculator",
    "utr_reference": "123456789012"
  }'
```

The response includes `status: "received"`, a unique `inquiry_id`, and the stored inquiry fields.

### `GET /config`

Returns the public checkout settings used by the developer portal:

```json
{ "pro_checkout_url": "https://rzp.io/l/...", "upi_id": "gridapi@upi" }
```

Set `PRO_CHECKOUT_URL` for Razorpay Checkout and/or `PRO_UPI_ID` for the manual UPI fallback. Pro API is **₹4,999 / $59 per month**.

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

### `POST /optimize/ev-fleet` request body

| Field | Type | Required | Default | Description |
| :--- | :--- | :---: | :---: | :--- |
| `electricity_tariffs` | `float[24]` | ✅ | — | Hourly electricity price in $/kWh |
| `transformer_limit_kw` | `float` | ✅ | — | Max **aggregate EV charging power** in any hour |
| `base_building_load_kw` | `float[24]` | — | `[0.0] × 24` | Existing site load included in cost accounting and output |
| `vehicles` | `object[]` | ✅ | — | 1–100 EVs to schedule |
| `vehicles[].vehicle_id` | `string` | ✅ | — | Unique vehicle or charger identifier |
| `vehicles[].energy_needed_kwh` | `float` | ✅ | — | Energy that must be delivered before departure |
| `vehicles[].max_charge_rate_kw` | `float` | ✅ | — | Maximum charger power for this vehicle |
| `vehicles[].arrival_hour` | `int` | ✅ | — | Hour the vehicle becomes available (0–23) |
| `vehicles[].departure_hour` | `int` | ✅ | — | Deadline hour (0–24). Charging stops before this hour; if it is ≤ arrival the window wraps midnight |

**Response:** `summary` contains `baseline_cost` (immediate max-rate charging on arrival), `optimized_cost`, `net_savings`, `savings_percentage`, and peak-load diagnostics. `vehicles[]` contains a 24-value `hourly_charge_kw` array per EV, and `hourly_schedule[]` contains the fleet-wide hour-by-hour grid view. The same summary fields are also exposed at the top level for convenience.

### `POST /optimize/industrial-thermal` request body

| Field | Type | Required | Default | Description |
| :--- | :--- | :---: | :---: | :--- |
| `hourly_tariffs_per_kwh` | `float[24]` | ✅ | — | Hourly electricity price (₹/kWh or $/kWh) |
| `base_load_kw` | `float[24]` | ✅ | — | Non-HVAC base electrical load in kW |
| `outdoor_temp_c` | `float[24]` | ✅ | — | Hourly outdoor dry-bulb temperature in °C |
| `solar_kw` | `float[24]` | — | `[0.0] × 24` | Hourly solar PV generation in kW |
| `indoor_temp_c` | `float` | — | `24.0` | Initial indoor temperature (°C); must be inside comfort band |
| `thermal_resistance_c_per_kw` | `float` | — | `0.5` | Building envelope RC resistance R (°C/kW) |
| `thermal_capacitance_kwh_per_c` | `float` | — | `25.0` | Building thermal mass capacitance C (kWh/°C) |
| `chiller_cop` | `float` | — | `3.0` | Chiller coefficient of performance |
| `min_temp_c` | `float` | — | `20.0` | Minimum comfortable indoor temperature (°C) |
| `max_temp_c` | `float` | — | `25.0` | Maximum comfortable indoor temperature (°C) |
| `max_chiller_power_kw` | `float` | — | `100.0` | Chiller electrical input limit (kW) |
| `battery_capacity_kwh` | `float` | — | `250.0` | Usable battery capacity (kWh) |
| `max_battery_power_kw` | `float` | — | `75.0` | Battery charge/discharge power limit (kW) |
| `initial_soc_kwh` | `float` | — | `0.0` | Starting battery charge (kWh; must not exceed capacity) |
| `battery_efficiency` | `float` | — | `0.90` | Round-trip battery efficiency (0–1) |

**Response:** top-level `chiller_power_kw[24]`, `indoor_temp_c[24]`, `battery_charge_kw[24]`, `battery_discharge_kw[24]`, `grid_import_kw[24]`, `baseline_cost`, `optimized_cost`, `net_savings`, `percent_savings`, plus `summary` and `hourly_schedule[]`.

### `POST /optimize/stochastic` request body

| Field | Type | Required | Default | Description |
| :--- | :--- | :---: | :---: | :--- |
| `scenarios` | `object[]` | ✅ | — | 1–20 weighted weather/load/tariff scenarios |
| `scenarios[].name` | `string` | — | `Scenario N` | Scenario label used in `scenario_breakdown` |
| `scenarios[].weight` | `float` | — | equal weights | Relative probability weight (normalized to sum to 1.0) |
| `scenarios[].hourly_tariffs` | `float[24]` | ✅* | — | 24 hourly electricity rates; falls back to top-level `hourly_tariffs_per_kwh` |
| `scenarios[].base_load_kw` | `float[24]` | ✅* | — | 24 hourly base electrical load in kW; falls back to top-level `base_load_kw` |
| `scenarios[].outdoor_temp_c` | `float[24]` | ✅* | — | 24 hourly outdoor dry-bulb temperature in °C; falls back to top-level array |
| `scenarios[].solar_kw` | `float[24]` | — | `[0.0] × 24` | 24 hourly solar PV generation in kW |
| `worst_case_peak_penalty` | `float` | — | `0.5` | Currency per kW penalty on the worst-case grid peak |
| `battery_capacity_kwh` | `float` | — | `250.0` | Shared usable battery capacity in kWh |
| `max_power_kw` | `float` | — | `75.0` | Shared battery charge/discharge power limit in kW |
| `initial_soc_kwh` | `float` | — | `100.0` | Starting battery charge in kWh |
| `efficiency` | `float` | — | `0.90` | Round-trip battery efficiency (0–1) |
| `indoor_temp_c`, `thermal_resistance_c_per_kw`, `thermal_capacitance_kwh_per_c`, `chiller_cop`, `min_temp_c`, `max_temp_c`, `max_chiller_power_kw` | `float` | — | thermal defaults | Same coupled RC thermal physics as `/optimize/industrial-thermal` |

\*Can be omitted on a scenario when the corresponding site-wide fallback array is supplied at the top level.

**Response:** top-level `expected_cost`, `worst_case_cost`, `baseline_expected_cost`, `expected_savings`, `percent_savings`, `worst_case_peak_kw`, `scenario_breakdown[]`, `hourly_schedule[]`, `risk_hedged_schedule[]`, `deterministic_schedule[]`, and a `deterministic` comparison block, plus a `summary` mirror.

All four production optimization endpoints share the same `X-API-Key` authentication, monthly quota check, and atomic usage increment.

### Error responses

| Status | Meaning |
| :---: | :--- |
| `401` | Missing or invalid `X-API-Key` |
| `422` | Validation error (arrays must contain exactly 24 values) |
| `429` | Monthly quota exceeded |
| `400` | Invalid schedule: initial SoC exceeds capacity, initial indoor temp outside bounds, an EV cannot meet its deadline, missing scenario profiles, or thermal/fleet/stochastic optimization is infeasible |
| `500` | Optimization solver failed to converge |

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
├── main.py              # FastAPI app, battery LP + EV fleet LP + industrial thermal LP + stochastic LP
├── pyproject.toml       # PyPI package metadata (gridapi-engine v1.0.0, imports as gridapi)
├── gridapi/
│   ├── __init__.py      # Public SDK exports: GridClient, GridClientError, __version__
│   └── client.py        # Official GridClient implementation
├── db/
│   └── key_store.py     # API keys, quotas, B2B inquiries, SQLite/Firestore backends
├── sdk/
│   └── grid_client.py   # Backward-compatible re-export of gridapi.GridClient
├── static/
│   ├── index.html       # Live developer portal (v1.0.0, stochastic tab, thermal tab, UPI QR modals, embed section, HACS card)
│   └── embed_calculator.html # Self-contained iframe widget served at GET /embed/calculator
├── tests/               # API, billing, key-store, EV fleet, thermal, B2B & package tests
└── requirements.txt
```

### Tech stack

**FastAPI** · **Pydantic v2** · **NumPy** · **SciPy / HiGHS** · **Uvicorn** · **SQLite** · **Firebase Firestore**

---

## Contributing

Issues and pull requests are welcome. If you're changing the optimizer, please include a test that demonstrates the before/after behavior and run `pytest` before opening a PR.

## License

Released under the [MIT License](LICENSE).
