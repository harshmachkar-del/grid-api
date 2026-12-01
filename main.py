from fastapi import FastAPI, HTTPException, Header, Security
from fastapi.security import APIKeyHeader
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field
from typing import List, Optional
import os
import numpy as np
from scipy.optimize import linprog

app = FastAPI(
    title="Grid & Battery Optimization API",
    description="24-hour linear programming engine for battery arbitrage and peak shaving.",
    version="0.2.0"
)

API_KEY_NAME = "X-API-Key"
api_key_header = APIKeyHeader(name=API_KEY_NAME, auto_error=False)

def verify_api_key(api_key: Optional[str] = Security(api_key_header)):
    expected_key = os.getenv("API_KEY", "dev-test-key")
    if api_key != expected_key:
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API key. Provide a valid X-API-Key header."
        )
    return api_key

class OptimizationRequest(BaseModel):
    hourly_tariffs: List[float] = Field(..., min_length=24, max_length=24, description="24 hourly electricity rates (e.g., INR/kWh or USD/kWh)")
    hourly_load_kwh: List[float] = Field(..., min_length=24, max_length=24, description="24 hourly building/grid demand in kWh")
    hourly_solar_kwh: List[float] = Field(
        default_factory=lambda: [0.0] * 24,
        min_length=24,
        max_length=24,
        description="24 hourly solar generation in kWh (defaults to all zeros)"
    )
    battery_capacity_kwh: float = Field(100.0, gt=0, description="Total usable battery capacity in kWh")
    max_power_kw: float = Field(25.0, gt=0, description="Max charge/discharge rate per hour in kW")
    initial_soc_kwh: float = Field(20.0, ge=0, description="Starting battery charge in kWh")
    efficiency: float = Field(0.90, gt=0, le=1.0, description="Round-trip battery efficiency (0.0 to 1.0)")

@app.get("/")
def health_check():
    return {"status": "online", "engine": "24h-LP-Optimizer", "version": "0.2.0"}

@app.post("/optimize/24h")
def optimize_24h_schedule(req: OptimizationRequest, api_key: str = Security(verify_api_key)):
    if req.initial_soc_kwh > req.battery_capacity_kwh:
        raise HTTPException(status_code=400, detail="Initial charge cannot exceed battery capacity.")

    T = 24
    tariffs = np.array(req.hourly_tariffs)
    loads = np.array(req.hourly_load_kwh)
    solar = np.array(req.hourly_solar_kwh)
    
    # Net building load after solar generation reduces load
    net_loads = np.maximum(0.0, loads - solar)
    eta = np.sqrt(req.efficiency)

    # Decision variables: [charge_0..23, discharge_0..23] (48 variables total)
    # Objective: Minimize total grid electricity cost = sum(tariff[t] * (net_load[t] + charge[t] - discharge[t]))
    # Ignoring constant sum(tariff[t] * net_load[t]), we minimize: sum(tariff[t] * charge[t] - tariff[t] * discharge[t])
    c = np.concatenate([tariffs, -tariffs])

    # Bounds: 0 <= charge[t] <= max_power_kw, 0 <= discharge[t] <= max_power_kw
    bounds = [(0, req.max_power_kw)] * T + [(0, req.max_power_kw)] * T

    # Inequality constraints (A_ub @ x <= b_ub):
    # 1) State of Charge (SoC) at every hour t <= battery_capacity_kwh:
    #    initial_soc + sum_{k=0..t}(eta * charge[k] - (1/eta) * discharge[k]) <= capacity
    # 2) State of Charge (SoC) at every hour t >= 0:
    #    -sum_{k=0..t}(eta * charge[k] - (1/eta) * discharge[k]) <= initial_soc
    # 3) Grid export prevention (cannot discharge more than net building load):
    #    discharge[t] - charge[t] <= net_load[t]

    A_ub = []
    b_ub = []

    for t in range(T):
        # Upper SoC bound
        row_max = np.zeros(2 * T)
        row_max[:t+1] = eta
        row_max[T:T+t+1] = -1.0 / eta
        A_ub.append(row_max)
        b_ub.append(req.battery_capacity_kwh - req.initial_soc_kwh)

        # Lower SoC bound (>= 0)
        row_min = np.zeros(2 * T)
        row_min[:t+1] = -eta
        row_min[T:T+t+1] = 1.0 / eta
        A_ub.append(row_min)
        b_ub.append(req.initial_soc_kwh)

        # Prevent exporting back to grid beyond net load
        row_load = np.zeros(2 * T)
        row_load[t] = -1.0
        row_load[T + t] = 1.0
        A_ub.append(row_load)
        b_ub.append(net_loads[t])

    res = linprog(c, A_ub=np.array(A_ub), b_ub=np.array(b_ub), bounds=bounds, method="highs")

    if not res.success:
        raise HTTPException(status_code=500, detail="Optimization solver failed to converge.")

    charge = np.round(res.x[:T], 2)
    discharge = np.round(res.x[T:], 2)

    # Calculate hourly State of Charge and costs
    soc = []
    current_soc = req.initial_soc_kwh
    for t in range(T):
        current_soc = round(current_soc + eta * charge[t] - (1.0 / eta) * discharge[t], 2)
        soc.append(current_soc)

    baseline_cost = float(np.round(np.sum(tariffs * net_loads), 2))
    optimized_grid_draw = net_loads + charge - discharge
    optimized_cost = float(np.round(np.sum(tariffs * optimized_grid_draw), 2))
    savings = float(np.round(baseline_cost - optimized_cost, 2))
    savings_pct = float(np.round((savings / baseline_cost) * 100, 2)) if baseline_cost > 0 else 0.0

    schedule = [
        {
            "hour": t,
            "tariff": float(tariffs[t]),
            "load_kwh": float(loads[t]),
            "solar_kwh": float(solar[t]),
            "net_load_kwh": float(net_loads[t]),
            "charge_kwh": float(charge[t]),
            "discharge_kwh": float(discharge[t]),
            "net_grid_kwh": float(np.round(optimized_grid_draw[t], 2)),
            "battery_soc_kwh": soc[t]
        }
        for t in range(T)
    ]

    return {
        "summary": {
            "baseline_cost": baseline_cost,
            "optimized_cost": optimized_cost,
            "net_savings": savings,
            "savings_percentage": savings_pct
        },
        "hourly_schedule": schedule
    }


def test_optimization_with_solar():
    client = TestClient(app)
    tariffs = [1.0] * 24
    loads = [10.0] * 24
    solar = [5.0] * 24  # 5 kWh solar every hour reduces net load to 5 kWh

    response = client.post("/optimize/24h", json={
        "hourly_tariffs": tariffs,
        "hourly_load_kwh": loads,
        "hourly_solar_kwh": solar,
        "battery_capacity_kwh": 50.0,
        "max_power_kw": 10.0,
        "initial_soc_kwh": 10.0,
        "efficiency": 0.9
    }, headers={"X-API-Key": "dev-test-key"})
    assert response.status_code == 200
    data = response.json()
    assert "summary" in data
    assert "hourly_schedule" in data
    assert data["hourly_schedule"][0]["solar_kwh"] == 5.0
    assert data["hourly_schedule"][0]["net_load_kwh"] == 5.0
