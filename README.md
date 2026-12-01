# Grid & Battery Optimization API

A high-performance 24-hour linear programming engine built with **FastAPI**, **NumPy**, and **SciPy (HiGHS)** for battery energy storage arbitrage, solar self-consumption, and peak shaving.

---

## Project Overview

The **Grid & Battery Optimization API** calculates optimal battery charge and discharge schedules over a 24-hour horizon. By leveraging linear programming, it minimizes electricity procurement costs based on dynamic hourly tariffs, building load profiles, and solar photovoltaic generation while strictly adhering to physical battery constraints (capacity limits, max power ratings, round-trip efficiency, and anti-export rules).

---

## Setup Steps

### 1. Clone & Navigate to Repository
```bash
git clone <repository-url>
cd grid-api
```

### 2. Create and Activate Virtual Environment
```bash
python -m venv venv
# On Windows:
venv\Scripts\activate
# On macOS/Linux:
source venv/bin/activate
```

### 3. Install Dependencies
```bash
pip install -r requirements.txt
```

### 4. Run the API Server

You can run the API locally using Uvicorn:
```bash
uvicorn main:app --reload --port 8000
```
Alternatively, you can use the **live production API** hosted at:
- **API Base URL**: `https://grid-api-3n0j.onrender.com`
- **Interactive API Docs (Swagger UI)**: `https://grid-api-3n0j.onrender.com/docs`

### 5. Run Tests
```bash
pytest
```

---

## API Usage Examples

### 0. Generate an API Key
```bash
curl -X 'POST' \
  'https://grid-api-3n0j.onrender.com/keys/generate' \
  -H 'accept: application/json' \
  -H 'Content-Type: application/json' \
  -d '{"email": "user@example.com"}'
```

### 1. Check Usage & Quota
```bash
curl -X 'GET' \
  'https://grid-api-3n0j.onrender.com/keys/usage' \
  -H 'accept: application/json' \
  -H 'X-API-Key: gk_live_YOUR_API_KEY'
```

### 2. cURL Optimization Example

```bash
curl -X 'POST' \
  'https://grid-api-3n0j.onrender.com/optimize/24h' \
  -H 'accept: application/json' \
  -H 'Content-Type: application/json' \
  -H 'X-API-Key: dev-test-key' \
  -d '{
  "hourly_tariffs": [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.2, 1.5, 2.0, 2.5, 2.5, 2.0, 1.5, 1.5, 1.5, 2.0, 3.0, 3.5, 3.0, 2.0, 1.5, 1.2, 1.0, 1.0],
  "hourly_load_kwh": [10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 15.0, 25.0, 30.0, 30.0, 25.0, 20.0, 20.0, 20.0, 20.0, 25.0, 35.0, 40.0, 35.0, 25.0, 15.0, 12.0, 10.0, 10.0],
  "hourly_solar_kwh": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 2.0, 5.0, 10.0, 15.0, 20.0, 25.0, 25.0, 20.0, 15.0, 10.0, 5.0, 2.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
  "battery_capacity_kwh": 100.0,
  "max_power_kw": 25.0,
  "initial_soc_kwh": 20.0,
  "efficiency": 0.90
}'
```

---

### 2. Python SDK Example

Use the included `GridClient` SDK located in `sdk/grid_client.py`:

```python
from sdk.grid_client import GridClient, GridClientError

# Initialize the client with the live hosted API URL (or http://localhost:8000 for local development)
client = GridClient(base_url="https://grid-api-3n0j.onrender.com", api_key="dev-test-key")

# Check API health
health = client.health_check()
print("API Status:", health)

# Define 24-hour inputs
tariffs = [1.0] * 24  # e.g. constant or varying rates
loads = [15.0] * 24   # e.g. 15 kWh demand per hour
solar = [5.0] * 24    # e.g. 5 kWh solar generation per hour

try:
    result = client.optimize_24h(
        hourly_tariffs=tariffs,
        hourly_load_kwh=loads,
        hourly_solar_kwh=solar,
        battery_capacity_kwh=100.0,
        max_power_kw=25.0,
        initial_soc_kwh=20.0,
        efficiency=0.90
    )
    
    print("\n--- Optimization Summary ---")
    summary = result["summary"]
    print(f"Baseline Cost: ${summary['baseline_cost']:.2f}")
    print(f"Optimized Cost: ${summary['optimized_cost']:.2f}")
    print(f"Net Savings: ${summary['net_savings']:.2f} ({summary['savings_percentage']}%)")

except GridClientError as e:
    print(f"Optimization failed [{e.status_code}]: {e}")
```
