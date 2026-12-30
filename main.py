from fastapi import Body, FastAPI, HTTPException, Header, Security, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.security import APIKeyHeader
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field, EmailStr, model_validator
from typing import Dict, List, Optional
import hashlib
import hmac
import json
import os
import threading
import time
import numpy as np
from scipy.optimize import linprog
from db.key_store import (
    PLAN_QUOTAS,
    create_api_key,
    create_b2b_inquiry,
    create_upgrade_request,
    get_key_record,
    increment_usage,
    upgrade_key_plan,
)

app = FastAPI(
    title="GridAPI — Grid, Battery, EV Fleet & Industrial Thermal Optimization",
    description=(
        "24-hour linear programming engines for battery arbitrage, peak shaving, "
        "EV fleet smart charging, and coupled building/chiller thermal optimization."
    ),
    version="1.0.0"
)

API_KEY_NAME = "X-API-Key"
api_key_header = APIKeyHeader(name=API_KEY_NAME, auto_error=False)

def is_legacy_key(api_key: str) -> bool:
    """Return True for the shared env-based key, which is not metered."""
    return api_key == os.getenv("API_KEY", "dev-test-key")

def verify_api_key(api_key: Optional[str] = Security(api_key_header)):
    if not api_key:
        raise HTTPException(
            status_code=401,
            detail="Missing API key. Provide a valid X-API-Key header."
        )
    
    # 1. Check legacy/env key for backward compatibility
    if is_legacy_key(api_key):
        return {"email": "admin@system.local", "usage_count": 0, "monthly_quota": 999999}

    # 2. Check key store database
    record = get_key_record(api_key)
    if not record:
        raise HTTPException(
            status_code=401,
            detail="Invalid API key."
        )
    
    # 3. Check monthly quota
    if record["usage_count"] >= record["monthly_quota"]:
        raise HTTPException(
            status_code=429,
            detail="Monthly quota exceeded."
        )

    return record

class KeyGenerationRequest(BaseModel):
    email: EmailStr

class BillingWebhookRequest(BaseModel):
    api_key: str = Field(..., min_length=1)
    plan: str = Field("pro", description="Target plan: 'free' or 'pro'")

class UpiUpgradeRequest(BaseModel):
    api_key: str = Field(..., min_length=1)
    utr: str = Field(..., pattern=r"^\d{12}$", description="12-digit UPI UTR transaction ID")
    email: EmailStr

class B2bInquiryRequest(BaseModel):
    company_name: str = Field(..., min_length=1, max_length=200, description="Company or project name")
    contact_email: EmailStr = Field(..., description="Email address for follow-up")
    use_case: str = Field(..., min_length=1, max_length=2000, description="Integration scope or project brief")
    utr_reference: str = Field(..., min_length=1, max_length=64, description="UPI UTR / payment reference")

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


# Realistic sample day used by the public landing-page simulator. Visitors can
# override any of these arrays with their own 24-hour profiles.
DEMO_HOURLY_TARIFFS = [
    1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.2, 1.5,
    2.0, 2.5, 2.5, 2.0, 1.5, 1.5, 1.5, 2.0,
    3.0, 3.5, 3.0, 2.0, 1.5, 1.2, 1.0, 1.0,
]
DEMO_HOURLY_LOAD_KWH = [
    10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 15.0, 25.0,
    30.0, 30.0, 25.0, 20.0, 20.0, 20.0, 20.0, 25.0,
    35.0, 40.0, 35.0, 25.0, 15.0, 12.0, 10.0, 10.0,
]
DEMO_HOURLY_SOLAR_KWH = [
    0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 2.0, 5.0,
    10.0, 15.0, 20.0, 25.0, 25.0, 20.0, 15.0, 10.0,
    5.0, 2.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
]


class DemoOptimizationRequest(OptimizationRequest):
    """Public demo payload: every field has a sensible sample default."""

    hourly_tariffs: List[float] = Field(
        default_factory=lambda: list(DEMO_HOURLY_TARIFFS),
        min_length=24,
        max_length=24,
        description="24 hourly electricity rates (defaults to a sample day)",
    )
    hourly_load_kwh: List[float] = Field(
        default_factory=lambda: list(DEMO_HOURLY_LOAD_KWH),
        min_length=24,
        max_length=24,
        description="24 hourly building/grid demand in kWh (defaults to a sample day)",
    )
    hourly_solar_kwh: List[float] = Field(
        default_factory=lambda: list(DEMO_HOURLY_SOLAR_KWH),
        min_length=24,
        max_length=24,
        description="24 hourly solar generation in kWh (defaults to a sample day)",
    )


class IndustrialThermalRequest(BaseModel):
    """Coupled building/chiller RC thermal inertia + battery + solar LP input."""

    hourly_tariffs_per_kwh: List[float] = Field(
        ...,
        min_length=24,
        max_length=24,
        description="24 hourly electricity tariffs (e.g., INR/kWh or USD/kWh)",
    )
    base_load_kw: List[float] = Field(
        ...,
        min_length=24,
        max_length=24,
        description="24 hourly non-HVAC base electrical load in kW",
    )
    outdoor_temp_c: List[float] = Field(
        ...,
        min_length=24,
        max_length=24,
        description="24 hourly outdoor dry-bulb temperature in degrees C",
    )
    solar_kw: List[float] = Field(
        default_factory=lambda: [0.0] * 24,
        min_length=24,
        max_length=24,
        description="24 hourly solar PV generation in kW (defaults to zeros)",
    )
    indoor_temp_c: float = Field(24.0, description="Initial indoor air temperature in deg C")
    thermal_resistance_c_per_kw: float = Field(
        0.5,
        gt=0,
        description="Building envelope thermal resistance in deg C per kW of heat gain",
    )
    thermal_capacitance_kwh_per_c: float = Field(
        25.0,
        gt=0,
        description="Building thermal mass in kWh per deg C",
    )
    chiller_cop: float = Field(3.0, gt=0, description="Chiller coefficient of performance")
    min_temp_c: float = Field(20.0, description="Minimum comfortable indoor temperature in deg C")
    max_temp_c: float = Field(25.0, description="Maximum comfortable indoor temperature in deg C")
    max_chiller_power_kw: float = Field(
        100.0,
        gt=0,
        description="Maximum electrical input power of the chiller in kW",
    )
    battery_capacity_kwh: float = Field(250.0, gt=0, description="Usable battery capacity in kWh")
    max_battery_power_kw: float = Field(
        75.0,
        gt=0,
        description="Maximum battery charge/discharge rate in kW",
    )
    initial_soc_kwh: float = Field(
        0.0,
        ge=0,
        description="Starting battery state of charge in kWh (must not exceed capacity)",
    )
    battery_efficiency: float = Field(
        0.90,
        gt=0,
        le=1.0,
        description="Round-trip battery efficiency (0 < eta <= 1.0)",
    )


DEMO_THERMAL_TARIFFS = list(DEMO_HOURLY_TARIFFS)
DEMO_THERMAL_BASE_LOAD_KW = [
    70.0, 68.0, 66.0, 65.0, 65.0, 68.0, 85.0, 110.0,
    140.0, 160.0, 170.0, 165.0, 155.0, 150.0, 150.0, 160.0,
    180.0, 200.0, 190.0, 170.0, 140.0, 115.0, 95.0, 80.0,
]
DEMO_THERMAL_SOLAR_KW = [
    0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 2.0, 10.0,
    25.0, 45.0, 60.0, 70.0, 72.0, 65.0, 50.0, 32.0,
    15.0, 5.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
]
DEMO_THERMAL_OUTDOOR_TEMP_C = [
    24.0, 24.0, 23.0, 23.0, 23.0, 24.0, 25.0, 27.0,
    29.0, 31.0, 33.0, 34.0, 35.0, 35.0, 34.0, 33.0,
    32.0, 30.0, 29.0, 28.0, 27.0, 26.0, 25.0, 24.0,
]


class DemoIndustrialThermalRequest(IndustrialThermalRequest):
    """Public thermal demo payload: every field defaults to a sample industrial day."""

    hourly_tariffs_per_kwh: List[float] = Field(
        default_factory=lambda: list(DEMO_THERMAL_TARIFFS),
        min_length=24,
        max_length=24,
    )
    base_load_kw: List[float] = Field(
        default_factory=lambda: list(DEMO_THERMAL_BASE_LOAD_KW),
        min_length=24,
        max_length=24,
    )
    outdoor_temp_c: List[float] = Field(
        default_factory=lambda: list(DEMO_THERMAL_OUTDOOR_TEMP_C),
        min_length=24,
        max_length=24,
    )
    solar_kw: List[float] = Field(
        default_factory=lambda: list(DEMO_THERMAL_SOLAR_KW),
        min_length=24,
        max_length=24,
    )
    battery_capacity_kwh: float = Field(250.0, gt=0)
    max_battery_power_kw: float = Field(75.0, gt=0)
    initial_soc_kwh: float = Field(100.0, ge=0)
    battery_efficiency: float = Field(0.90, gt=0, le=1.0)


# --- Multi-scenario stochastic weather/load uncertainty -------------------
# Each scenario carries its own weighted weather, load, solar, and tariff
# profile. The first-stage battery charge/discharge and chiller power schedule
# is shared across every scenario, while indoor temperature and grid import
# are second-stage recourse variables solved jointly by one HiGHS LP.
DEMO_STOCHASTIC_CLEAR_SKY_LOAD_KW = list(DEMO_THERMAL_BASE_LOAD_KW)
DEMO_STOCHASTIC_CLEAR_SKY_SOLAR_KW = list(DEMO_THERMAL_SOLAR_KW)
DEMO_STOCHASTIC_CLEAR_SKY_OUTDOOR_TEMP_C = list(DEMO_THERMAL_OUTDOOR_TEMP_C)

DEMO_STOCHASTIC_CLOUD_LOAD_KW = [
    round(value * 1.04, 2) for value in DEMO_THERMAL_BASE_LOAD_KW
]
DEMO_STOCHASTIC_CLOUD_SOLAR_KW = [
    round(value * (0.45 if 11 <= hour <= 17 else 1.0), 2)
    for hour, value in enumerate(DEMO_THERMAL_SOLAR_KW)
]
DEMO_STOCHASTIC_CLOUD_OUTDOOR_TEMP_C = [
    round(value + 0.5, 2) for value in DEMO_THERMAL_OUTDOOR_TEMP_C
]

DEMO_STOCHASTIC_HEATWAVE_LOAD_KW = [
    round(value * (1.22 if 11 <= hour <= 19 else 1.10), 2)
    for hour, value in enumerate(DEMO_THERMAL_BASE_LOAD_KW)
]
DEMO_STOCHASTIC_HEATWAVE_SOLAR_KW = [
    round(value * 0.92, 2) for value in DEMO_THERMAL_SOLAR_KW
]
DEMO_STOCHASTIC_HEATWAVE_OUTDOOR_TEMP_C = [
    round(value + 3.5, 2) for value in DEMO_THERMAL_OUTDOOR_TEMP_C
]

DEMO_STOCHASTIC_SCENARIOS = [
    {
        "name": "Clear Sky",
        "weight": 0.40,
        "hourly_tariffs": list(DEMO_HOURLY_TARIFFS),
        "base_load_kw": list(DEMO_STOCHASTIC_CLEAR_SKY_LOAD_KW),
        "outdoor_temp_c": list(DEMO_STOCHASTIC_CLEAR_SKY_OUTDOOR_TEMP_C),
        "solar_kw": list(DEMO_STOCHASTIC_CLEAR_SKY_SOLAR_KW),
    },
    {
        "name": "Afternoon Cloud Cover",
        "weight": 0.30,
        "hourly_tariffs": list(DEMO_HOURLY_TARIFFS),
        "base_load_kw": list(DEMO_STOCHASTIC_CLOUD_LOAD_KW),
        "outdoor_temp_c": list(DEMO_STOCHASTIC_CLOUD_OUTDOOR_TEMP_C),
        "solar_kw": list(DEMO_STOCHASTIC_CLOUD_SOLAR_KW),
    },
    {
        "name": "Heatwave Peak Load",
        "weight": 0.30,
        "hourly_tariffs": list(DEMO_HOURLY_TARIFFS),
        "base_load_kw": list(DEMO_STOCHASTIC_HEATWAVE_LOAD_KW),
        "outdoor_temp_c": list(DEMO_STOCHASTIC_HEATWAVE_OUTDOOR_TEMP_C),
        "solar_kw": list(DEMO_STOCHASTIC_HEATWAVE_SOLAR_KW),
    },
]

_STOCHASTIC_SCENARIO_ALIASES = {
    "hourly_tariffs_per_kwh": "hourly_tariffs",
    "electricity_tariffs": "hourly_tariffs",
    "tariffs": "hourly_tariffs",
    "hourly_load_kwh": "base_load_kw",
    "load_kw": "base_load_kw",
    "load_kwh": "base_load_kw",
    "hourly_solar_kwh": "solar_kw",
    "solar_kwh": "solar_kw",
    "outdoor_temperature_c": "outdoor_temp_c",
    "temperature_c": "outdoor_temp_c",
    "temp_c": "outdoor_temp_c",
    "scenario": "name",
    "label": "name",
    "probability": "weight",
    "prob": "weight",
}

_STOCHASTIC_REQUEST_ALIASES = {
    "hourly_tariffs": "hourly_tariffs_per_kwh",
    "hourly_tariffs_per_kwh": "hourly_tariffs_per_kwh",
    "electricity_tariffs": "hourly_tariffs_per_kwh",
    "tariffs": "hourly_tariffs_per_kwh",
    "hourly_load_kwh": "base_load_kw",
    "load_kw": "base_load_kw",
    "load_kwh": "base_load_kw",
    "hourly_solar_kwh": "solar_kw",
    "solar_kwh": "solar_kw",
    "outdoor_temperature_c": "outdoor_temp_c",
    "temperature_c": "outdoor_temp_c",
    "temp_c": "outdoor_temp_c",
    "max_battery_power_kw": "max_power_kw",
    "battery_efficiency": "efficiency",
    "peak_demand_penalty": "worst_case_peak_penalty",
    "peak_penalty": "worst_case_peak_penalty",
    "peak_penalty_per_kw": "worst_case_peak_penalty",
    "demand_charge_per_kw": "worst_case_peak_penalty",
}


def _apply_alias_map(data: Dict, alias_map: Dict[str, str]) -> Dict:
    if not isinstance(data, dict):
        return data
    normalized = dict(data)
    for alias, canonical in alias_map.items():
        if alias in normalized and canonical not in normalized:
            normalized[canonical] = normalized[alias]
    return normalized


class StochasticScenario(BaseModel):
    """One weighted weather/load/tariff realization."""

    name: Optional[str] = Field(None, description="Human-readable scenario label")
    weight: Optional[float] = Field(None, gt=0, description="Scenario probability weight")
    hourly_tariffs: Optional[List[float]] = Field(
        None, min_length=24, max_length=24, description="24 hourly electricity rates"
    )
    base_load_kw: Optional[List[float]] = Field(
        None, min_length=24, max_length=24, description="24 hourly base electrical load in kW"
    )
    outdoor_temp_c: Optional[List[float]] = Field(
        None, min_length=24, max_length=24, description="24 hourly outdoor dry-bulb temperature in C"
    )
    solar_kw: Optional[List[float]] = Field(
        None, min_length=24, max_length=24, description="24 hourly solar PV generation in kW"
    )

    @model_validator(mode="before")
    @classmethod
    def _normalize_scenario_aliases(cls, data):
        return _apply_alias_map(data, _STOCHASTIC_SCENARIO_ALIASES)


class StochasticOptimizationRequest(BaseModel):
    """Shared first-stage battery/chiller dispatch across weighted scenarios."""

    scenarios: List[StochasticScenario] = Field(
        ...,
        min_length=1,
        max_length=20,
        description="Weather/load scenarios with optional weights (normalized to 1.0)",
    )
    # Optional site-wide fallback profiles used by scenarios that omit arrays.
    hourly_tariffs_per_kwh: Optional[List[float]] = Field(
        None, min_length=24, max_length=24
    )
    base_load_kw: Optional[List[float]] = Field(None, min_length=24, max_length=24)
    outdoor_temp_c: Optional[List[float]] = Field(None, min_length=24, max_length=24)
    solar_kw: Optional[List[float]] = Field(None, min_length=24, max_length=24)

    indoor_temp_c: float = Field(24.0, description="Initial indoor air temperature in C")
    thermal_resistance_c_per_kw: float = Field(0.5, gt=0)
    thermal_capacitance_kwh_per_c: float = Field(25.0, gt=0)
    chiller_cop: float = Field(3.0, gt=0)
    min_temp_c: float = Field(20.0)
    max_temp_c: float = Field(25.0)
    max_chiller_power_kw: float = Field(100.0, gt=0)
    battery_capacity_kwh: float = Field(250.0, gt=0)
    max_power_kw: float = Field(75.0, gt=0)
    initial_soc_kwh: float = Field(100.0, ge=0)
    efficiency: float = Field(0.90, gt=0, le=1.0)
    worst_case_peak_penalty: float = Field(
        0.5,
        ge=0,
        description="Penalty in currency per kW applied to the worst-case peak grid demand",
    )

    @model_validator(mode="before")
    @classmethod
    def _normalize_request_aliases(cls, data):
        return _apply_alias_map(data, _STOCHASTIC_REQUEST_ALIASES)


def _default_demo_stochastic_scenarios() -> List[StochasticScenario]:
    return [StochasticScenario(**scenario) for scenario in DEMO_STOCHASTIC_SCENARIOS]


class DemoStochasticRequest(StochasticOptimizationRequest):
    """Public stochastic demo: all fields optional with three sample scenarios."""

    scenarios: List[StochasticScenario] = Field(
        default_factory=_default_demo_stochastic_scenarios,
        min_length=1,
        max_length=20,
    )


class EvVehicle(BaseModel):
    vehicle_id: str = Field(..., min_length=1, max_length=64, description="Unique vehicle or charger identifier")
    energy_needed_kwh: float = Field(..., gt=0, description="Energy required before departure in kWh")
    max_charge_rate_kw: float = Field(..., gt=0, description="Maximum charger power for this vehicle in kW")
    arrival_hour: int = Field(..., ge=0, le=23, description="Hour the vehicle becomes available (0-23)")
    departure_hour: int = Field(
        ...,
        ge=0,
        le=24,
        description=(
            "Deadline hour (0-24). Charging is allowed from arrival up to, but not "
            "including, departure. If departure <= arrival the window wraps midnight; "
            "if arrival == departure the vehicle is available all 24 hours."
        ),
    )


class EvFleetOptimizationRequest(BaseModel):
    electricity_tariffs: List[float] = Field(
        ...,
        min_length=24,
        max_length=24,
        description="24 hourly electricity rates in $/kWh",
    )
    transformer_limit_kw: float = Field(
        ...,
        gt=0,
        description="Maximum aggregate EV charging power per hour in kW",
    )
    base_building_load_kw: List[float] = Field(
        default_factory=lambda: [0.0] * 24,
        min_length=24,
        max_length=24,
        description="24 hourly building load already on the site in kW (defaults to zeros)",
    )
    vehicles: List[EvVehicle] = Field(
        ...,
        min_length=1,
        max_length=100,
        description="EV fleet with energy targets, charger limits, and availability windows",
    )


EV_FLEET_OPENAPI_EXAMPLE = {
    "summary": "Two-EV fleet charging overnight around a 15 kW transformer",
    "value": {
        "electricity_tariffs": [
            0.12, 0.10, 0.09, 0.08, 0.08, 0.09, 0.11, 0.15,
            0.22, 0.28, 0.30, 0.24, 0.18, 0.16, 0.15, 0.17,
            0.25, 0.34, 0.38, 0.32, 0.26, 0.20, 0.16, 0.13,
        ],
        "transformer_limit_kw": 15.0,
        "base_building_load_kw": [
            5, 5, 5, 5, 5, 5, 6, 8, 12, 14, 15, 13,
            11, 10, 10, 11, 14, 16, 15, 12, 9, 8, 7, 6,
        ],
        "vehicles": [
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
    },
}


def _ev_available_hours(arrival_hour: int, departure_hour: int) -> List[int]:
    """Return the charging hours inside a vehicle's availability window."""
    if arrival_hour == departure_hour:
        return list(range(24))
    if arrival_hour < departure_hour:
        return list(range(arrival_hour, departure_hour))
    return list(range(arrival_hour, 24)) + list(range(0, departure_hour))


@app.get("/health")
def health_check():
    return {
        "status": "online",
        "engine": "24h-LP-Optimizer + EV-Fleet-LP + Industrial-Thermal-LP + Stochastic-MultiScenario-LP",
        "version": "1.0.0",
    }

@app.get("/config")
def get_public_config():
    """Expose public billing settings for the developer portal."""
    return {
        "pro_checkout_url": os.getenv("PRO_CHECKOUT_URL", ""),
        "upi_id": os.getenv("PRO_UPI_ID", ""),
    }

@app.get("/", response_class=HTMLResponse)
def serve_developer_portal():
    portal_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "index.html")
    if os.path.exists(portal_path):
        with open(portal_path, "r", encoding="utf-8") as f:
            return f.read()
    return "<h3>Developer Portal HTML not found.</h3>"

@app.get("/embed/calculator", response_class=HTMLResponse)
def serve_embed_calculator():
    """Serve the self-contained iframe widget for solar/battery/chiller savings."""
    embed_path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "static",
        "embed_calculator.html",
    )
    if os.path.exists(embed_path):
        with open(embed_path, "r", encoding="utf-8") as f:
            return f.read()
    return "<h3>Embeddable calculator HTML not found.</h3>"

@app.post("/keys/generate")
def generate_key(req: KeyGenerationRequest):
    record = create_api_key(email=req.email, plan="free")
    return {
        "api_key": record["api_key"],
        "email": record["email"],
        "plan": record["plan"],
        "monthly_quota": record["monthly_quota"],
        "message": "API key generated successfully. Save this key as it will not be shown again."
    }

@app.get("/keys/usage")
def get_usage(record: dict = Security(verify_api_key)):
    # If using legacy dev-test-key, record["email"] might be admin@system.local
    api_key_used = record.get("api_key", "dev-test-key")
    # Fetch fresh from db if present
    db_record = get_key_record(api_key_used)
    if db_record:
        return {
            "email": db_record["email"],
            "plan": db_record.get("plan", "free"),
            "usage_count": db_record["usage_count"],
            "monthly_quota": db_record["monthly_quota"],
            "remaining_quota": db_record["monthly_quota"] - db_record["usage_count"]
        }
    return {
        "email": record["email"],
        "plan": record.get("plan", "free"),
        "usage_count": record["usage_count"],
        "monthly_quota": record["monthly_quota"],
        "remaining_quota": record["monthly_quota"] - record["usage_count"]
    }

@app.post("/billing/webhook")
def billing_webhook(
    req: BillingWebhookRequest,
    x_billing_webhook_secret: Optional[str] = Header(None, alias="X-Billing-Webhook-Secret"),
    billing_webhook_secret: Optional[str] = Header(None, alias="BILLING_WEBHOOK_SECRET"),
    legacy_billing_webhook_secret: Optional[str] = Header(None, alias="Billing-Webhook-Secret"),
):
    """Apply a plan upgrade after a billing provider confirms payment.

    The endpoint is protected by a shared secret so only the billing system can
    change quotas. Local development defaults to ``dev_webhook_secret``.
    """
    expected_secret = os.getenv("BILLING_WEBHOOK_SECRET", "dev_webhook_secret")
    provided_secret = (
        x_billing_webhook_secret
        or billing_webhook_secret
        or legacy_billing_webhook_secret
    )
    if not provided_secret or not hmac.compare_digest(
        provided_secret.encode("utf-8"), expected_secret.encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="Invalid billing webhook secret.")

    if req.plan not in PLAN_QUOTAS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported plan '{req.plan}'. Choose from: {', '.join(PLAN_QUOTAS)}."
        )

    updated = upgrade_key_plan(req.api_key, plan=req.plan)
    if not updated:
        raise HTTPException(status_code=404, detail="API key not found.")

    return {
        "status": "success",
        "message": f"API key upgraded to the {updated['plan']} plan.",
        "api_key": updated["api_key"],
        "plan": updated["plan"],
        "monthly_quota": updated["monthly_quota"],
        "usage_count": updated.get("usage_count", 0),
        "remaining_quota": updated["monthly_quota"] - updated.get("usage_count", 0),
    }

@app.post("/billing/razorpay-webhook")
async def razorpay_webhook(
    request: Request,
    x_razorpay_signature: Optional[str] = Header(None, alias="X-Razorpay-Signature"),
):
    """Upgrade a key after Razorpay confirms a Payment Link payment.

    Razorpay signs the raw request body with the webhook secret. The API key is
    carried in the payment entity's ``notes`` field by the Payment Link.
    """
    secret = os.getenv("RAZORPAY_WEBHOOK_SECRET", "dev_razorpay_secret")
    if not x_razorpay_signature:
        raise HTTPException(status_code=401, detail="Missing Razorpay signature.")

    body = await request.body()
    expected_signature = hmac.new(
        secret.encode("utf-8"), body, hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(
        x_razorpay_signature.encode("utf-8"), expected_signature.encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="Invalid Razorpay signature.")

    try:
        payload = json.loads(body)
        api_key = payload["payload"]["payment"]["entity"]["notes"]["api_key"]
    except (ValueError, KeyError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid Razorpay webhook payload.")

    if not isinstance(api_key, str) or not api_key:
        raise HTTPException(status_code=400, detail="Missing api_key in Razorpay payment notes.")

    updated = upgrade_key_plan(api_key, plan="pro")
    if not updated:
        raise HTTPException(status_code=404, detail="API key not found.")

    return {
        "status": "success",
        "message": "Razorpay payment verified and API key upgraded to the pro plan.",
        "api_key": updated["api_key"],
        "plan": updated["plan"],
        "monthly_quota": updated["monthly_quota"],
        "usage_count": updated.get("usage_count", 0),
        "remaining_quota": updated["monthly_quota"] - updated.get("usage_count", 0),
    }

@app.post("/billing/upi-request")
def submit_upi_upgrade(req: UpiUpgradeRequest):
    """Record a manual UPI payment for admin verification.

    The admin verifies the UTR against the bank/UPI statement and then calls
    ``POST /billing/webhook`` to apply the Pro plan.
    """
    record = get_key_record(req.api_key)
    if not record:
        raise HTTPException(status_code=404, detail="API key not found.")

    if record.get("plan") == "pro":
        raise HTTPException(status_code=400, detail="API key is already on the pro plan.")

    upgrade_request = create_upgrade_request(
        api_key=req.api_key,
        utr=req.utr,
        email=req.email,
    )

    return {
        "status": "pending",
        "message": (
            "UPI upgrade request received. We will verify the UTR and activate "
            "the Pro plan within one business day."
        ),
        "request_id": upgrade_request["request_id"],
        "api_key": upgrade_request["api_key"],
        "utr": upgrade_request["utr"],
        "email": upgrade_request["email"],
        "plan": upgrade_request["plan"],
    }

@app.post("/b2b/inquiry")
def submit_b2b_inquiry(req: B2bInquiryRequest):
    """Save a Custom B2B Integration inquiry for the GridAPI team."""
    inquiry = create_b2b_inquiry(
        company_name=req.company_name.strip(),
        contact_email=str(req.contact_email),
        use_case=req.use_case.strip(),
        utr_reference=req.utr_reference.strip(),
    )
    return {
        "status": "received",
        "message": (
            "B2B integration inquiry received. Our team will confirm your "
            "upfront UPI payment and schedule a kickoff within one business day."
        ),
        "inquiry_id": inquiry["inquiry_id"],
        "company_name": inquiry["company_name"],
        "contact_email": inquiry["contact_email"],
        "use_case": inquiry["use_case"],
        "utr_reference": inquiry["utr_reference"],
    }


def _solve_24h_schedule(req: OptimizationRequest) -> dict:
    """Solve the 24-hour battery/solar LP and return summary + schedule.

    Shared by the authenticated production endpoint and the public demo so both
    always return identical physics and cost accounting.
    """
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
    c = np.concatenate([tariffs, -tariffs])
    bounds = [(0, req.max_power_kw)] * T + [(0, req.max_power_kw)] * T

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


def _solve_industrial_thermal(req: IndustrialThermalRequest) -> dict:
    """Solve the coupled RC-thermal, chiller, solar, and battery LP.

    State dynamics for each hour ``t`` follow a first-order resistor-capacitor
    building model::

        C * (T[t+1] - T[t]) = (T_out[t] - T[t]) / R - COP * chiller_power[t]

    The chiller electrical draw, battery charge/discharge, solar generation, and
    base load are then coupled through the hourly grid-import balance.
    """
    if req.min_temp_c >= req.max_temp_c:
        raise HTTPException(
            status_code=400,
            detail="min_temp_c must be strictly less than max_temp_c.",
        )
    if not (req.min_temp_c <= req.indoor_temp_c <= req.max_temp_c):
        raise HTTPException(
            status_code=400,
            detail="Initial indoor temperature must be between min_temp_c and max_temp_c.",
        )
    if req.initial_soc_kwh > req.battery_capacity_kwh:
        raise HTTPException(
            status_code=400,
            detail="Initial charge cannot exceed battery capacity.",
        )

    T = 24
    tariffs = np.array(req.hourly_tariffs_per_kwh, dtype=float)
    base_load = np.array(req.base_load_kw, dtype=float)
    outdoor = np.array(req.outdoor_temp_c, dtype=float)
    solar = np.array(req.solar_kw, dtype=float)

    resistance = float(req.thermal_resistance_c_per_kw)
    capacitance = float(req.thermal_capacitance_kwh_per_c)
    cop = float(req.chiller_cop)
    eta = float(np.sqrt(req.battery_efficiency))

    # Decision variable layout:
    #   temps[0..24]      (25) indoor temperature state including end-of-day state
    #   chiller[0..23]    (24) electrical chiller power in kW
    #   charge[0..23]     (24) battery charge power in kW
    #   discharge[0..23]  (24) battery discharge power in kW
    #   grid[0..23]       (24) grid import in kW
    temps_off = 0
    chiller_off = 25
    charge_off = 49
    discharge_off = 73
    grid_off = 97
    n_vars = 121

    cost = np.zeros(n_vars)
    cost[grid_off:grid_off + T] = tariffs

    # Thermal RC equality constraints: one per hour transition.
    A_eq = np.zeros((T, n_vars))
    b_eq = np.zeros(T)
    for t in range(T):
        A_eq[t, temps_off + t] = -1.0 + 1.0 / (capacitance * resistance)
        A_eq[t, temps_off + t + 1] = 1.0
        A_eq[t, chiller_off + t] = cop / capacitance
        b_eq[t] = outdoor[t] / (capacitance * resistance)

    A_ub = []
    b_ub = []
    for t in range(T):
        # Battery upper state-of-charge bound.
        row_max = np.zeros(n_vars)
        row_max[charge_off:charge_off + t + 1] = eta
        row_max[discharge_off:discharge_off + t + 1] = -1.0 / eta
        A_ub.append(row_max)
        b_ub.append(req.battery_capacity_kwh - req.initial_soc_kwh)

        # Battery lower state-of-charge bound (never below zero).
        row_min = np.zeros(n_vars)
        row_min[charge_off:charge_off + t + 1] = -eta
        row_min[discharge_off:discharge_off + t + 1] = 1.0 / eta
        A_ub.append(row_min)
        b_ub.append(req.initial_soc_kwh)

        # Grid import covers base load + chiller + battery charging - solar.
        row_grid = np.zeros(n_vars)
        row_grid[chiller_off + t] = 1.0
        row_grid[charge_off + t] = 1.0
        row_grid[discharge_off + t] = -1.0
        row_grid[grid_off + t] = -1.0
        A_ub.append(row_grid)
        b_ub.append(solar[t] - base_load[t])

    bounds = [(req.min_temp_c, req.max_temp_c)] * (T + 1)
    bounds[temps_off] = (req.indoor_temp_c, req.indoor_temp_c)
    bounds += [(0.0, req.max_chiller_power_kw)] * T
    bounds += [(0.0, req.max_battery_power_kw)] * (2 * T)
    bounds += [(0.0, None)] * T

    res = linprog(
        cost,
        A_ub=np.array(A_ub),
        b_ub=np.array(b_ub),
        A_eq=A_eq,
        b_eq=b_eq,
        bounds=bounds,
        method="highs",
    )
    if not res.success:
        status = 400 if getattr(res, "status", None) == 2 else 500
        raise HTTPException(
            status_code=status,
            detail=(
                "Industrial thermal optimization is infeasible. Check chiller "
                "capacity, temperature bounds, and battery limits."
            ),
        )

    sol = res.x
    temps = sol[temps_off:temps_off + T + 1]
    chiller = sol[chiller_off:chiller_off + T]
    charge = sol[charge_off:charge_off + T]
    discharge = sol[discharge_off:discharge_off + T]
    grid_import = sol[grid_off:grid_off + T]

    # Baseline: naive thermostat holds the initial indoor temperature with
    # chiller-only cooling, no thermal pre-cooling, and an idle battery.
    baseline_heat_gain = (outdoor - req.indoor_temp_c) / resistance
    baseline_chiller = np.maximum(0.0, baseline_heat_gain / cop)
    baseline_grid = np.maximum(0.0, base_load + baseline_chiller - solar)
    baseline_cost = float(np.round(np.sum(tariffs * baseline_grid), 2))
    optimized_cost = float(np.round(np.sum(tariffs * grid_import), 2))
    net_savings = float(np.round(baseline_cost - optimized_cost, 2))
    percent_savings = (
        float(np.round((net_savings / baseline_cost) * 100.0, 2))
        if baseline_cost > 0
        else 0.0
    )

    chiller_r = np.round(chiller, 2)
    charge_r = np.round(charge, 2)
    discharge_r = np.round(discharge, 2)
    grid_r = np.round(grid_import, 2)
    temps_r = np.round(temps, 2)

    soc = []
    current_soc = float(req.initial_soc_kwh)
    for t in range(T):
        current_soc = round(
            current_soc + eta * charge_r[t] - (1.0 / eta) * discharge_r[t], 2
        )
        soc.append(current_soc)

    hourly_schedule = [
        {
            "hour": t,
            "tariff": float(tariffs[t]),
            "outdoor_temp_c": float(outdoor[t]),
            "indoor_temp_c": float(temps_r[t]),
            "next_indoor_temp_c": float(temps_r[t + 1]),
            "base_load_kw": float(base_load[t]),
            "solar_kw": float(solar[t]),
            "chiller_power_kw": float(chiller_r[t]),
            "battery_charge_kw": float(charge_r[t]),
            "battery_discharge_kw": float(discharge_r[t]),
            "grid_import_kw": float(grid_r[t]),
            "battery_soc_kwh": soc[t],
        }
        for t in range(T)
    ]

    summary = {
        "baseline_cost": baseline_cost,
        "optimized_cost": optimized_cost,
        "net_savings": net_savings,
        "percent_savings": percent_savings,
        "total_chiller_kwh": float(np.round(chiller_r.sum(), 2)),
        "peak_grid_import_kw": float(np.round(grid_r.max(), 2)),
        "peak_chiller_power_kw": float(np.round(chiller_r.max(), 2)),
        "min_indoor_temp_c": float(np.round(temps[:T].min(), 2)),
        "max_indoor_temp_c": float(np.round(temps[:T].max(), 2)),
    }

    return {
        "summary": summary,
        "baseline_cost": baseline_cost,
        "optimized_cost": optimized_cost,
        "net_savings": net_savings,
        "percent_savings": percent_savings,
        "chiller_power_kw": [float(value) for value in chiller_r],
        "indoor_temp_c": [float(value) for value in temps_r[:T]],
        "battery_charge_kw": [float(value) for value in charge_r],
        "battery_discharge_kw": [float(value) for value in discharge_r],
        "grid_import_kw": [float(value) for value in grid_r],
        "hourly_schedule": hourly_schedule,
    }


def _resolve_stochastic_scenarios(req: StochasticOptimizationRequest) -> List[dict]:
    """Merge scenario profiles with site-wide fallback arrays and normalize weights."""
    if not req.scenarios:
        raise HTTPException(status_code=400, detail="At least one scenario is required.")

    raw_weights = [scenario.weight for scenario in req.scenarios]
    if all(weight is None for weight in raw_weights):
        weights = [1.0] * len(req.scenarios)
    else:
        weights = [1.0 if weight is None else float(weight) for weight in raw_weights]
    weight_sum = float(sum(weights))
    if weight_sum <= 0:
        raise HTTPException(
            status_code=400,
            detail="Scenario weights must sum to a positive value.",
        )
    weights = [weight / weight_sum for weight in weights]

    resolved: List[dict] = []
    for index, scenario in enumerate(req.scenarios):
        name = (scenario.name or f"Scenario {index + 1}").strip() or f"Scenario {index + 1}"
        tariff_values = (
            scenario.hourly_tariffs
            if scenario.hourly_tariffs is not None
            else req.hourly_tariffs_per_kwh
        )
        load_values = (
            scenario.base_load_kw
            if scenario.base_load_kw is not None
            else req.base_load_kw
        )
        outdoor_values = (
            scenario.outdoor_temp_c
            if scenario.outdoor_temp_c is not None
            else req.outdoor_temp_c
        )
        solar_values = (
            scenario.solar_kw
            if scenario.solar_kw is not None
            else (req.solar_kw if req.solar_kw is not None else [0.0] * 24)
        )
        missing = []
        if tariff_values is None:
            missing.append("hourly_tariffs")
        if load_values is None:
            missing.append("base_load_kw")
        if outdoor_values is None:
            missing.append("outdoor_temp_c")
        if missing:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Scenario '{name}' is missing required 24-hour profiles: "
                    + ", ".join(missing)
                    + "."
                ),
            )
        tariffs = np.asarray(tariff_values, dtype=float)
        load = np.asarray(load_values, dtype=float)
        outdoor = np.asarray(outdoor_values, dtype=float)
        solar = np.asarray(solar_values, dtype=float)
        if any(array.shape != (24,) for array in (tariffs, load, outdoor, solar)):
            raise HTTPException(
                status_code=400,
                detail=f"Scenario '{name}' profiles must each contain exactly 24 values.",
            )
        resolved.append(
            {
                "name": name,
                "weight": float(weights[index]),
                "tariffs": tariffs,
                "base_load": load,
                "outdoor": outdoor,
                "solar": solar,
            }
        )
    return resolved


def _solve_stochastic_lp(
    scenarios: List[dict],
    req: StochasticOptimizationRequest,
    peak_penalty: float,
) -> dict:
    """Solve one shared first-stage battery/chiller schedule across scenarios."""
    T = 24
    scenario_count = len(scenarios)
    tariffs = [scenario["tariffs"] for scenario in scenarios]
    base_loads = [scenario["base_load"] for scenario in scenarios]
    outdoors = [scenario["outdoor"] for scenario in scenarios]
    solars = [scenario["solar"] for scenario in scenarios]
    weights = [scenario["weight"] for scenario in scenarios]

    chiller_off = 0
    charge_off = T
    discharge_off = 2 * T
    scenario_offsets = []
    cursor = 3 * T
    for _ in range(scenario_count):
        temps_off = cursor
        grid_off = temps_off + T + 1
        scenario_offsets.append((temps_off, grid_off))
        cursor = grid_off + T
    peak_off = cursor
    n_vars = peak_off + 1

    cost = np.zeros(n_vars)
    for s in range(scenario_count):
        _, grid_off = scenario_offsets[s]
        cost[grid_off:grid_off + T] = weights[s] * tariffs[s]
    cost[peak_off] = float(peak_penalty)

    resistance = float(req.thermal_resistance_c_per_kw)
    capacitance = float(req.thermal_capacitance_kwh_per_c)
    cop = float(req.chiller_cop)
    eta = float(np.sqrt(req.efficiency))

    A_eq = np.zeros((scenario_count * T, n_vars))
    b_eq = np.zeros(scenario_count * T)
    eq_row = 0
    for s in range(scenario_count):
        temps_off, _ = scenario_offsets[s]
        for t in range(T):
            A_eq[eq_row, temps_off + t] = -1.0 + 1.0 / (capacitance * resistance)
            A_eq[eq_row, temps_off + t + 1] = 1.0
            A_eq[eq_row, chiller_off + t] = cop / capacitance
            b_eq[eq_row] = outdoors[s][t] / (capacitance * resistance)
            eq_row += 1

    A_ub_rows = []
    b_ub_values = []

    # Shared battery state-of-charge bounds across the full 24-hour horizon.
    for t in range(T):
        row_max = np.zeros(n_vars)
        row_max[charge_off:charge_off + t + 1] = eta
        row_max[discharge_off:discharge_off + t + 1] = -1.0 / eta
        A_ub_rows.append(row_max)
        b_ub_values.append(req.battery_capacity_kwh - req.initial_soc_kwh)

        row_min = np.zeros(n_vars)
        row_min[charge_off:charge_off + t + 1] = -eta
        row_min[discharge_off:discharge_off + t + 1] = 1.0 / eta
        A_ub_rows.append(row_min)
        b_ub_values.append(req.initial_soc_kwh)

    # Per-scenario power balance: grid covers base + shared chiller + battery net.
    for s in range(scenario_count):
        _, grid_off = scenario_offsets[s]
        for t in range(T):
            row_grid = np.zeros(n_vars)
            row_grid[chiller_off + t] = 1.0
            row_grid[charge_off + t] = 1.0
            row_grid[discharge_off + t] = -1.0
            row_grid[grid_off + t] = -1.0
            A_ub_rows.append(row_grid)
            b_ub_values.append(float(solars[s][t] - base_loads[s][t]))

    # Worst-case peak demand P must dominate every scenario/hour grid import.
    for s in range(scenario_count):
        _, grid_off = scenario_offsets[s]
        for t in range(T):
            row_peak = np.zeros(n_vars)
            row_peak[grid_off + t] = 1.0
            row_peak[peak_off] = -1.0
            A_ub_rows.append(row_peak)
            b_ub_values.append(0.0)

    bounds = [(0.0, req.max_chiller_power_kw)] * T
    bounds += [(0.0, req.max_power_kw)] * (2 * T)
    for _ in range(scenario_count):
        bounds.append((req.indoor_temp_c, req.indoor_temp_c))
        bounds += [(req.min_temp_c, req.max_temp_c)] * T
        bounds += [(0.0, None)] * T
    bounds.append((0.0, None))

    res = linprog(
        cost,
        A_ub=np.asarray(A_ub_rows),
        b_ub=np.asarray(b_ub_values),
        A_eq=A_eq,
        b_eq=b_eq,
        bounds=bounds,
        method="highs",
    )
    if not res.success:
        status = 400 if getattr(res, "status", None) == 2 else 500
        raise HTTPException(
            status_code=status,
            detail=(
                "Stochastic optimization is infeasible. Check scenario profiles, "
                "chiller capacity, temperature comfort bounds, and battery limits."
            ),
        )

    solution = res.x
    chiller = np.round(
        np.clip(solution[chiller_off:chiller_off + T], 0.0, req.max_chiller_power_kw), 2
    )
    charge = np.round(
        np.clip(solution[charge_off:charge_off + T], 0.0, req.max_power_kw), 2
    )
    discharge = np.round(
        np.clip(solution[discharge_off:discharge_off + T], 0.0, req.max_power_kw), 2
    )
    temps = []
    grids = []
    for s in range(scenario_count):
        temps_off, grid_off = scenario_offsets[s]
        temps.append(np.round(solution[temps_off:temps_off + T + 1], 2))
        grids.append(np.round(np.maximum(0.0, solution[grid_off:grid_off + T]), 2))

    soc = []
    current_soc = float(req.initial_soc_kwh)
    for t in range(T):
        current_soc = round(
            current_soc + eta * charge[t] - (1.0 / eta) * discharge[t], 2
        )
        soc.append(current_soc)

    return {
        "chiller_power_kw": chiller,
        "battery_charge_kw": charge,
        "battery_discharge_kw": discharge,
        "battery_soc_kwh": np.asarray(soc, dtype=float),
        "indoor_temp_c": temps,
        "grid_import_kw": grids,
        "worst_case_peak_kw": float(np.round(max(float(np.max(grid)) for grid in grids), 2)),
    }


def _solve_stochastic(req: StochasticOptimizationRequest) -> dict:
    """Solve multi-scenario stochastic dispatch and compare with deterministic."""
    if req.min_temp_c >= req.max_temp_c:
        raise HTTPException(
            status_code=400,
            detail="min_temp_c must be strictly less than max_temp_c.",
        )
    if not (req.min_temp_c <= req.indoor_temp_c <= req.max_temp_c):
        raise HTTPException(
            status_code=400,
            detail="Initial indoor temperature must be between min_temp_c and max_temp_c.",
        )
    if req.initial_soc_kwh > req.battery_capacity_kwh:
        raise HTTPException(
            status_code=400,
            detail="Initial charge cannot exceed battery capacity.",
        )

    scenarios = _resolve_stochastic_scenarios(req)
    scenario_count = len(scenarios)
    T = 24

    risk_solution = _solve_stochastic_lp(
        scenarios, req, float(req.worst_case_peak_penalty)
    )

    # Deterministic benchmark: solve on the probability-weighted average profile
    # with no worst-case peak penalty, then evaluate that fixed schedule under
    # every real scenario.
    average_scenario = {
        "name": "Deterministic Weighted-Average Profile",
        "weight": 1.0,
        "tariffs": sum(
            scenario["weight"] * scenario["tariffs"] for scenario in scenarios
        ),
        "base_load": sum(
            scenario["weight"] * scenario["base_load"] for scenario in scenarios
        ),
        "outdoor": sum(
            scenario["weight"] * scenario["outdoor"] for scenario in scenarios
        ),
        "solar": sum(
            scenario["weight"] * scenario["solar"] for scenario in scenarios
        ),
    }
    deterministic_solution = _solve_stochastic_lp([average_scenario], req, 0.0)

    def _cost(tariffs: np.ndarray, grid: np.ndarray) -> float:
        return float(np.round(np.sum(tariffs * grid), 2))

    baseline_costs = []
    risk_costs = []
    risk_peaks = []
    scenario_breakdown = []
    optimized_grids = risk_solution["grid_import_kw"]
    optimized_temps = risk_solution["indoor_temp_c"]

    for s, scenario in enumerate(scenarios):
        outdoor = scenario["outdoor"]
        base_load = scenario["base_load"]
        solar = scenario["solar"]
        tariff = scenario["tariffs"]
        grid = optimized_grids[s]
        temps = optimized_temps[s]

        baseline_heat_gain = (outdoor - req.indoor_temp_c) / req.thermal_resistance_c_per_kw
        baseline_chiller = np.maximum(0.0, baseline_heat_gain / req.chiller_cop)
        baseline_grid = np.maximum(0.0, base_load + baseline_chiller - solar)
        baseline_cost = _cost(tariff, baseline_grid)
        optimized_cost = _cost(tariff, grid)
        peak_grid = float(np.round(np.max(grid), 2))
        scenario_savings = float(np.round(baseline_cost - optimized_cost, 2))
        scenario_percent = (
            float(np.round((scenario_savings / baseline_cost) * 100.0, 2))
            if baseline_cost > 0
            else 0.0
        )
        baseline_costs.append(baseline_cost)
        risk_costs.append(optimized_cost)
        risk_peaks.append(peak_grid)

        scenario_hourly = []
        for t in range(T):
            scenario_hourly.append(
                {
                    "hour": t,
                    "tariff": float(tariff[t]),
                    "base_load_kw": float(np.round(base_load[t], 2)),
                    "solar_kw": float(np.round(solar[t], 2)),
                    "outdoor_temp_c": float(np.round(outdoor[t], 2)),
                    "indoor_temp_c": float(temps[t]),
                    "next_indoor_temp_c": float(temps[t + 1]),
                    "chiller_power_kw": float(risk_solution["chiller_power_kw"][t]),
                    "battery_charge_kw": float(risk_solution["battery_charge_kw"][t]),
                    "battery_discharge_kw": float(risk_solution["battery_discharge_kw"][t]),
                    "grid_import_kw": float(grid[t]),
                    "battery_soc_kwh": float(risk_solution["battery_soc_kwh"][t]),
                }
            )

        scenario_breakdown.append(
            {
                "name": scenario["name"],
                "scenario": scenario["name"],
                "weight": round(scenario["weight"], 6),
                "probability": round(scenario["weight"], 6),
                "expected_cost": optimized_cost,
                "optimized_cost": optimized_cost,
                "cost": optimized_cost,
                "baseline_cost": baseline_cost,
                "net_savings": scenario_savings,
                "expected_savings": scenario_savings,
                "percent_savings": scenario_percent,
                "peak_grid_import_kw": peak_grid,
                "worst_case_peak_kw": peak_grid,
                "min_indoor_temp_c": float(np.round(np.min(temps[:T]), 2)),
                "max_indoor_temp_c": float(np.round(np.max(temps[:T]), 2)),
                "hourly_schedule": scenario_hourly,
            }
        )

    baseline_expected_cost = float(
        np.round(
            sum(
                scenario["weight"] * baseline_costs[s]
                for s, scenario in enumerate(scenarios)
            ),
            2,
        )
    )
    expected_cost = float(
        np.round(
            sum(
                scenario["weight"] * risk_costs[s]
                for s, scenario in enumerate(scenarios)
            ),
            2,
        )
    )
    worst_case_cost = float(np.round(max(risk_costs), 2))
    expected_savings = float(np.round(baseline_expected_cost - expected_cost, 2))
    percent_savings = (
        float(np.round((expected_savings / baseline_expected_cost) * 100.0, 2))
        if baseline_expected_cost > 0
        else 0.0
    )
    worst_case_peak_kw = float(np.round(max(risk_peaks), 2))
    peak_penalty_cost = float(
        np.round(req.worst_case_peak_penalty * worst_case_peak_kw, 2)
    )
    objective_value = float(np.round(expected_cost + peak_penalty_cost, 2))

    risk_grids = risk_solution["grid_import_kw"]
    risk_temps = risk_solution["indoor_temp_c"]
    risk_schedule = []
    expected_grid_by_hour = []
    worst_grid_by_hour = []
    expected_indoor_by_hour = []
    for t in range(T):
        expected_grid = sum(
            scenario["weight"] * float(risk_grids[s][t])
            for s, scenario in enumerate(scenarios)
        )
        worst_grid = max(float(risk_grids[s][t]) for s in range(scenario_count))
        expected_indoor = sum(
            scenario["weight"] * float(risk_temps[s][t])
            for s, scenario in enumerate(scenarios)
        )
        expected_tariff = sum(
            scenario["weight"] * float(scenario["tariffs"][t])
            for scenario in scenarios
        )
        expected_grid_r = float(np.round(expected_grid, 2))
        worst_grid_r = float(np.round(worst_grid, 2))
        expected_indoor_r = float(np.round(expected_indoor, 2))
        expected_grid_by_hour.append(expected_grid_r)
        worst_grid_by_hour.append(worst_grid_r)
        expected_indoor_by_hour.append(expected_indoor_r)
        risk_schedule.append(
            {
                "hour": t,
                "tariff": float(np.round(expected_tariff, 4)),
                "chiller_power_kw": float(risk_solution["chiller_power_kw"][t]),
                "battery_charge_kw": float(risk_solution["battery_charge_kw"][t]),
                "battery_discharge_kw": float(risk_solution["battery_discharge_kw"][t]),
                "battery_soc_kwh": float(risk_solution["battery_soc_kwh"][t]),
                "expected_grid_import_kw": expected_grid_r,
                "worst_case_grid_import_kw": worst_grid_r,
                "grid_import_kw": expected_grid_r,
                "expected_indoor_temp_c": expected_indoor_r,
                "scenario_grid_import_kw": {
                    scenarios[s]["name"]: float(risk_grids[s][t])
                    for s in range(scenario_count)
                },
                "scenario_indoor_temp_c": {
                    scenarios[s]["name"]: float(risk_temps[s][t])
                    for s in range(scenario_count)
                },
            }
        )

    # Evaluate the deterministic schedule under the actual scenarios.
    det_chiller = deterministic_solution["chiller_power_kw"]
    det_charge = deterministic_solution["battery_charge_kw"]
    det_discharge = deterministic_solution["battery_discharge_kw"]
    det_soc = deterministic_solution["battery_soc_kwh"]
    det_costs = []
    det_peaks = []
    det_grids = []
    det_temps = []
    det_breakdown = []
    for scenario in scenarios:
        det_grid = np.round(
            np.maximum(
                0.0,
                scenario["base_load"]
                + det_chiller
                + det_charge
                - det_discharge
                - scenario["solar"],
            ),
            2,
        )
        det_grids.append(det_grid)
        det_cost = _cost(scenario["tariffs"], det_grid)
        det_costs.append(det_cost)
        det_peak = float(np.round(np.max(det_grid), 2))
        det_peaks.append(det_peak)

        # Simulate the deterministic chiller against this scenario's weather.
        simulated = [float(req.indoor_temp_c)]
        for t in range(T):
            next_temp = (
                simulated[-1]
                - (simulated[-1] - float(scenario["outdoor"][t]))
                / (req.thermal_resistance_c_per_kw * req.thermal_capacitance_kwh_per_c)
                - (req.chiller_cop / req.thermal_capacitance_kwh_per_c)
                * float(det_chiller[t])
            )
            simulated.append(float(np.round(next_temp, 2)))
        det_temps.append(simulated)
        base_cost = next(
            item["baseline_cost"]
            for item in scenario_breakdown
            if item["name"] == scenario["name"]
        )
        det_savings = float(np.round(base_cost - det_cost, 2))
        det_breakdown.append(
            {
                "name": scenario["name"],
                "weight": round(scenario["weight"], 6),
                "cost": det_cost,
                "optimized_cost": det_cost,
                "baseline_cost": base_cost,
                "net_savings": det_savings,
                "peak_grid_import_kw": det_peak,
                "min_indoor_temp_c": float(np.round(min(simulated[:T]), 2)),
                "max_indoor_temp_c": float(np.round(max(simulated[:T]), 2)),
            }
        )

    deterministic_expected_cost = float(
        np.round(
            sum(
                scenario["weight"] * det_costs[s]
                for s, scenario in enumerate(scenarios)
            ),
            2,
        )
    )
    deterministic_worst_case_cost = float(np.round(max(det_costs), 2))
    deterministic_worst_case_peak_kw = float(np.round(max(det_peaks), 2))
    deterministic_expected_savings = float(
        np.round(baseline_expected_cost - deterministic_expected_cost, 2)
    )
    deterministic_percent_savings = (
        float(
            np.round(
                (deterministic_expected_savings / baseline_expected_cost) * 100.0, 2
            )
        )
        if baseline_expected_cost > 0
        else 0.0
    )

    deterministic_schedule = []
    for t in range(T):
        det_expected_grid = float(
            np.round(
                sum(
                    scenario["weight"] * float(det_grids[s][t])
                    for s, scenario in enumerate(scenarios)
                ),
                2,
            )
        )
        det_worst_grid = float(
            np.round(max(float(det_grids[s][t]) for s in range(scenario_count)), 2)
        )
        weighted_tariff = sum(
            scenario["weight"] * float(scenario["tariffs"][t])
            for scenario in scenarios
        )
        deterministic_schedule.append(
            {
                "hour": t,
                "tariff": float(np.round(weighted_tariff, 4)),
                "chiller_power_kw": float(det_chiller[t]),
                "battery_charge_kw": float(det_charge[t]),
                "battery_discharge_kw": float(det_discharge[t]),
                "battery_soc_kwh": float(det_soc[t]),
                "expected_grid_import_kw": det_expected_grid,
                "worst_case_grid_import_kw": det_worst_grid,
                "grid_import_kw": det_expected_grid,
                "scenario_grid_import_kw": {
                    scenarios[s]["name"]: float(det_grids[s][t])
                    for s in range(scenario_count)
                },
                "scenario_indoor_temp_c": {
                    scenarios[s]["name"]: float(det_temps[s][t])
                    for s in range(scenario_count)
                },
            }
        )

    deterministic_payload = {
        "expected_cost": deterministic_expected_cost,
        "worst_case_cost": deterministic_worst_case_cost,
        "baseline_expected_cost": baseline_expected_cost,
        "expected_savings": deterministic_expected_savings,
        "percent_savings": deterministic_percent_savings,
        "worst_case_peak_kw": deterministic_worst_case_peak_kw,
        "peak_penalty": 0.0,
        "hourly_schedule": deterministic_schedule,
        "scenario_breakdown": det_breakdown,
    }

    summary = {
        "expected_cost": expected_cost,
        "worst_case_cost": worst_case_cost,
        "baseline_expected_cost": baseline_expected_cost,
        "expected_savings": expected_savings,
        "percent_savings": percent_savings,
        "net_savings": expected_savings,
        "worst_case_peak_kw": worst_case_peak_kw,
        "peak_penalty": float(req.worst_case_peak_penalty),
        "peak_penalty_cost": peak_penalty_cost,
        "objective_value": objective_value,
        "scenario_count": scenario_count,
        "total_chiller_kwh": float(
            np.round(np.sum(risk_solution["chiller_power_kw"]), 2)
        ),
        "deterministic_expected_cost": deterministic_expected_cost,
        "deterministic_worst_case_cost": deterministic_worst_case_cost,
        "deterministic_worst_case_peak_kw": deterministic_worst_case_peak_kw,
    }

    return {
        "summary": summary,
        "expected_cost": expected_cost,
        "worst_case_cost": worst_case_cost,
        "baseline_expected_cost": baseline_expected_cost,
        "expected_savings": expected_savings,
        "net_savings": expected_savings,
        "percent_savings": percent_savings,
        "worst_case_peak_kw": worst_case_peak_kw,
        "peak_penalty": float(req.worst_case_peak_penalty),
        "peak_penalty_cost": peak_penalty_cost,
        "objective_value": objective_value,
        "chiller_power_kw": [
            float(value) for value in risk_solution["chiller_power_kw"]
        ],
        "battery_charge_kw": [
            float(value) for value in risk_solution["battery_charge_kw"]
        ],
        "battery_discharge_kw": [
            float(value) for value in risk_solution["battery_discharge_kw"]
        ],
        "battery_soc_kwh": [
            float(value) for value in risk_solution["battery_soc_kwh"]
        ],
        "expected_grid_import_kw": expected_grid_by_hour,
        "worst_case_grid_import_kw": worst_grid_by_hour,
        "grid_import_kw": expected_grid_by_hour,
        "indoor_temp_c": expected_indoor_by_hour,
        "hourly_schedule": risk_schedule,
        "risk_hedged_schedule": risk_schedule,
        "scenario_breakdown": scenario_breakdown,
        "deterministic_expected_cost": deterministic_expected_cost,
        "deterministic_worst_case_cost": deterministic_worst_case_cost,
        "deterministic_worst_case_peak_kw": deterministic_worst_case_peak_kw,
        "deterministic_schedule": deterministic_schedule,
        "deterministic": deterministic_payload,
    }


@app.post("/optimize/industrial-thermal")
def optimize_industrial_thermal(
    req: IndustrialThermalRequest,
    record: dict = Security(verify_api_key),
    api_key: Optional[str] = Security(api_key_header),
):
    """Minimize 24h industrial energy cost with coupled thermal inertia + battery."""
    result = _solve_industrial_thermal(req)

    if api_key and not is_legacy_key(api_key):
        increment_usage(api_key)

    return result


@app.post("/optimize/stochastic")
def optimize_stochastic(
    req: StochasticOptimizationRequest,
    record: dict = Security(verify_api_key),
    api_key: Optional[str] = Security(api_key_header),
):
    """Minimize expected cost plus worst-case peak penalty across scenarios."""
    result = _solve_stochastic(req)

    if api_key and not is_legacy_key(api_key):
        increment_usage(api_key)

    return result


@app.post("/optimize/24h")
def optimize_24h_schedule(
    req: OptimizationRequest,
    record: dict = Security(verify_api_key),
    api_key: Optional[str] = Security(api_key_header),
):
    result = _solve_24h_schedule(req)

    # Meter every valid database-backed key exactly once per optimization call.
    # Use the raw header key instead of relying on the record shape returned by
    # the backing store, so both Firestore and SQLite increment reliably.
    if api_key and not is_legacy_key(api_key):
        increment_usage(api_key)

    return result


# --- Public landing-page demo ------------------------------------------------
# The simulator is intentionally unauthenticated so visitors can test the LP in
# one click, but each IP is capped to avoid turning the free demo into a free
# production API.
DEMO_RATE_LIMIT = 20
DEMO_RATE_WINDOW_SECONDS = 3600
_demo_rate_lock = threading.Lock()
_demo_rate_requests: Dict[str, List[float]] = {}


def _demo_client_ip(request: Request) -> str:
    forwarded_for = request.headers.get("x-forwarded-for")
    if forwarded_for:
        return forwarded_for.split(",")[0].strip() or "unknown"
    return request.client.host if request.client else "unknown"


def _enforce_demo_rate_limit(client_ip: str) -> int:
    """Record a demo request and return the remaining allowance for this IP."""
    now = time.time()
    with _demo_rate_lock:
        timestamps = [
            timestamp
            for timestamp in _demo_rate_requests.get(client_ip, [])
            if now - timestamp < DEMO_RATE_WINDOW_SECONDS
        ]

        if len(timestamps) >= DEMO_RATE_LIMIT:
            retry_after = max(
                1,
                int(DEMO_RATE_WINDOW_SECONDS - (now - timestamps[0])) + 1,
            )
            _demo_rate_requests[client_ip] = timestamps
            raise HTTPException(
                status_code=429,
                detail=(
                    "Demo rate limit exceeded: 20 optimizations per hour per IP. "
                    "Generate a free API key for 1,000 calls/month."
                ),
                headers={"Retry-After": str(retry_after)},
            )

        timestamps.append(now)
        _demo_rate_requests[client_ip] = timestamps
        return DEMO_RATE_LIMIT - len(timestamps)


@app.post("/demo/optimize")
def demo_optimize(
    req: DemoOptimizationRequest,
    request: Request,
    response: Response,
):
    """Run the battery/solar LP on sample or custom arrays without an API key."""
    remaining = _enforce_demo_rate_limit(_demo_client_ip(request))
    result = _solve_24h_schedule(req)

    response.headers["X-RateLimit-Limit"] = str(DEMO_RATE_LIMIT)
    response.headers["X-RateLimit-Remaining"] = str(remaining)
    response.headers["X-RateLimit-Window"] = str(DEMO_RATE_WINDOW_SECONDS)

    return {
        **result,
        "demo": True,
        "rate_limit": {
            "limit": DEMO_RATE_LIMIT,
            "remaining": remaining,
            "window_seconds": DEMO_RATE_WINDOW_SECONDS,
        },
    }


@app.post("/demo/industrial-thermal")
def demo_industrial_thermal(
    req: DemoIndustrialThermalRequest,
    request: Request,
    response: Response,
):
    """Run the industrial thermal/chiller LP without an API key."""
    remaining = _enforce_demo_rate_limit(_demo_client_ip(request))
    result = _solve_industrial_thermal(req)

    response.headers["X-RateLimit-Limit"] = str(DEMO_RATE_LIMIT)
    response.headers["X-RateLimit-Remaining"] = str(remaining)
    response.headers["X-RateLimit-Window"] = str(DEMO_RATE_WINDOW_SECONDS)

    return {
        **result,
        "demo": True,
        "rate_limit": {
            "limit": DEMO_RATE_LIMIT,
            "remaining": remaining,
            "window_seconds": DEMO_RATE_WINDOW_SECONDS,
        },
    }


@app.post("/demo/stochastic")
def demo_stochastic(
    req: DemoStochasticRequest,
    request: Request,
    response: Response,
):
    """Run the multi-scenario stochastic LP without an API key."""
    remaining = _enforce_demo_rate_limit(_demo_client_ip(request))
    result = _solve_stochastic(req)

    response.headers["X-RateLimit-Limit"] = str(DEMO_RATE_LIMIT)
    response.headers["X-RateLimit-Remaining"] = str(remaining)
    response.headers["X-RateLimit-Window"] = str(DEMO_RATE_WINDOW_SECONDS)

    return {
        **result,
        "demo": True,
        "rate_limit": {
            "limit": DEMO_RATE_LIMIT,
            "remaining": remaining,
            "window_seconds": DEMO_RATE_WINDOW_SECONDS,
        },
    }


def _build_immediate_charging_matrix(
    vehicles: List[EvVehicle],
    arrival_hours: List[List[int]],
) -> np.ndarray:
    """Build the unoptimized baseline: each EV charges at max rate on arrival.

    The baseline intentionally ignores tariffs and the transformer limit. It
    represents a fleet that simply plugs in and starts charging immediately.
    """
    baseline = np.zeros((len(vehicles), 24), dtype=float)
    for v_index, vehicle in enumerate(vehicles):
        remaining = vehicle.energy_needed_kwh
        for hour in arrival_hours[v_index]:
            if remaining <= 1e-9:
                break
            charge = min(vehicle.max_charge_rate_kw, remaining)
            baseline[v_index, hour] = charge
            remaining -= charge
    return baseline


@app.post("/optimize/ev-fleet")
def optimize_ev_fleet(
    req: EvFleetOptimizationRequest = Body(
        ...,
        openapi_examples={"two_vehicle_fleet": EV_FLEET_OPENAPI_EXAMPLE},
    ),
    record: dict = Security(verify_api_key),
    api_key: Optional[str] = Security(api_key_header),
):
    """Minimize EV fleet charging cost over 24 hours with an LP.

    The solver shifts each vehicle's required energy into the cheapest available
    hours while respecting charger power, arrival/departure windows, and the
    aggregate transformer limit. The baseline is immediate max-rate charging on
    arrival, so ``net_savings`` shows the value of smart charging.
    """
    T = 24
    tariffs = np.array(req.electricity_tariffs, dtype=float)
    base_load = np.array(req.base_building_load_kw, dtype=float)

    # Validate that every vehicle can physically receive its energy inside its
    # availability window. This turns an impossible departure deadline into a
    # clear 400 instead of an opaque solver failure.
    available_hours: List[List[int]] = []
    for vehicle in req.vehicles:
        hours = _ev_available_hours(vehicle.arrival_hour, vehicle.departure_hour)
        max_possible_kwh = vehicle.max_charge_rate_kw * len(hours)
        if vehicle.energy_needed_kwh > max_possible_kwh + 1e-9:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Vehicle '{vehicle.vehicle_id}' cannot meet its energy target "
                    f"within its availability window: needs {vehicle.energy_needed_kwh} kWh "
                    f"but can charge at most {round(max_possible_kwh, 2)} kWh "
                    f"({vehicle.max_charge_rate_kw} kW x {len(hours)} h)."
                ),
            )
        available_hours.append(hours)

    # Meter exactly once per successful authorization, matching /optimize/24h.
    if api_key and not is_legacy_key(api_key):
        increment_usage(api_key)

    vehicle_count = len(req.vehicles)
    variable_count = vehicle_count * T

    # Decision variables: charge[v][t] in kW (== kWh for a one-hour slot).
    cost = np.zeros(variable_count)
    bounds: List[tuple] = []
    for v_index, vehicle in enumerate(req.vehicles):
        allowed = set(available_hours[v_index])
        for t in range(T):
            idx = v_index * T + t
            cost[idx] = tariffs[t]
            bounds.append(
                (0.0, vehicle.max_charge_rate_kw if t in allowed else 0.0)
            )

    # Each vehicle must receive exactly its required energy.
    A_eq = np.zeros((vehicle_count, variable_count))
    for v_index in range(vehicle_count):
        A_eq[v_index, v_index * T:(v_index + 1) * T] = 1.0
    b_eq = np.array([v.energy_needed_kwh for v in req.vehicles], dtype=float)

    # Aggregate EV charging may not exceed the transformer limit in any hour.
    A_ub = np.zeros((T, variable_count))
    for t in range(T):
        for v_index in range(vehicle_count):
            A_ub[t, v_index * T + t] = 1.0
    b_ub = np.full(T, req.transformer_limit_kw, dtype=float)

    res = linprog(
        cost,
        A_ub=A_ub,
        b_ub=b_ub,
        A_eq=A_eq,
        b_eq=b_eq,
        bounds=bounds,
        method="highs",
    )

    if not res.success:
        raise HTTPException(
            status_code=400,
            detail=(
                "EV fleet optimization is infeasible. Check the transformer limit, "
                "vehicle energy targets, and arrival/departure windows."
            ),
        )

    solution = res.x.reshape((vehicle_count, T))
    rounded_solution = np.round(solution, 2)
    optimized_ev_load = solution.sum(axis=0)

    baseline_matrix = _build_immediate_charging_matrix(req.vehicles, available_hours)
    baseline_ev_load = baseline_matrix.sum(axis=0)

    baseline_cost = float(np.round(np.sum(tariffs * (base_load + baseline_ev_load)), 2))
    optimized_cost = float(np.round(np.sum(tariffs * (base_load + optimized_ev_load)), 2))
    net_savings = float(np.round(baseline_cost - optimized_cost, 2))
    savings_pct = (
        float(np.round((net_savings / baseline_cost) * 100, 2))
        if baseline_cost > 0
        else 0.0
    )

    vehicles_out = []
    hourly_charging_schedules: Dict[str, List[float]] = {}
    for v_index, vehicle in enumerate(req.vehicles):
        hourly = [float(value) for value in rounded_solution[v_index]]
        hourly_charging_schedules[vehicle.vehicle_id] = hourly
        vehicles_out.append(
            {
                "vehicle_id": vehicle.vehicle_id,
                "energy_needed_kwh": float(vehicle.energy_needed_kwh),
                "energy_scheduled_kwh": float(np.round(solution[v_index].sum(), 2)),
                "max_charge_rate_kw": float(vehicle.max_charge_rate_kw),
                "arrival_hour": vehicle.arrival_hour,
                "departure_hour": vehicle.departure_hour,
                "hourly_charge_kw": hourly,
                "hourly_charge_kwh": hourly,
            }
        )

    hourly_schedule = []
    for t in range(T):
        per_vehicle = {
            vehicle.vehicle_id: float(rounded_solution[v_index][t])
            for v_index, vehicle in enumerate(req.vehicles)
        }
        hourly_schedule.append(
            {
                "hour": t,
                "tariff": float(tariffs[t]),
                "base_building_load_kw": float(base_load[t]),
                "ev_charge_kw": float(np.round(optimized_ev_load[t], 2)),
                "total_grid_load_kw": float(
                    np.round(base_load[t] + optimized_ev_load[t], 2)
                ),
                "vehicle_charge_kw": per_vehicle,
            }
        )

    summary = {
        "baseline_cost": baseline_cost,
        "optimized_cost": optimized_cost,
        "net_savings": net_savings,
        "savings_percentage": savings_pct,
        "transformer_limit_kw": float(req.transformer_limit_kw),
        "baseline_peak_ev_load_kw": float(np.round(baseline_ev_load.max(), 2)),
        "peak_ev_load_kw": float(np.round(optimized_ev_load.max(), 2)),
        "peak_grid_load_kw": float(
            np.round((base_load + optimized_ev_load).max(), 2)
        ),
    }

    return {
        "summary": summary,
        # Top-level cost fields keep the response convenient for simple clients.
        "baseline_cost": baseline_cost,
        "optimized_cost": optimized_cost,
        "net_savings": net_savings,
        "savings_percentage": savings_pct,
        "vehicles": vehicles_out,
        "hourly_charging_schedules": hourly_charging_schedules,
        "hourly_schedule": hourly_schedule,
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

def test_key_generation_and_quota_enforcement():
    client = TestClient(app)
    
    # 1. Generate key
    gen_res = client.post("/keys/generate", json={"email": "testuser@example.com"})
    assert gen_res.status_code == 200
    gen_data = gen_res.json()
    assert "api_key" in gen_data
    api_key = gen_data["api_key"]
    assert api_key.startswith("gk_live_")

    # 2. Check usage
    usage_res = client.get("/keys/usage", headers={"X-API-Key": api_key})
    assert usage_res.status_code == 200
    usage_data = usage_res.json()
    assert usage_data["email"] == "testuser@example.com"
    assert usage_data["usage_count"] == 0
    assert usage_data["monthly_quota"] == 1000

    # 3. Optimize call and verify usage increment
    tariffs = [1.0] * 24
    loads = [10.0] * 24
    opt_res = client.post("/optimize/24h", json={
        "hourly_tariffs": tariffs,
        "hourly_load_kwh": loads
    }, headers={"X-API-Key": api_key})
    assert opt_res.status_code == 200

    usage_res2 = client.get("/keys/usage", headers={"X-API-Key": api_key})
    assert usage_res2.json()["usage_count"] == 1

@app.get("/legal", response_class=HTMLResponse)
def legal_page():
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>GridAPI — Terms, Privacy, Refund & Contact</title>
<style>
  body { background:#0b0f17; color:#e5e7eb; font-family:Inter,system-ui,sans-serif; max-width:860px; margin:40px auto; padding:0 20px; line-height:1.65; }
  h1, h2 { color:#10b981; }
  section { background:#111827; border:1px solid #1f2937; border-radius:12px; padding:20px 24px; margin-bottom:20px; }
  a { color:#34d399; }
</style>
</head>
<body>
  <p><a href="/">← Back to GridAPI Home</a></p>
  <h1>GridAPI — Legal & Compliance Policies</h1>

      <section id="terms">
        <h2>1. Terms &amp; Conditions (Terms of Service)</h2>
        <p><strong>1.1 Acceptance of Terms:</strong> Welcome to GridAPI ("Company", "we", "our", "us"), operated by Harsh Machkar from Mumbai, Maharashtra, India. By accessing our website, generating an API key, or purchasing any subscription plan, you agree to be bound by these Terms &amp; Conditions.</p>
        <p><strong>1.2 Description of Services:</strong> GridAPI provides cloud-hosted mathematical optimization REST APIs (linear and stochastic dispatch for solar-battery microgrids, EV fleets, and thermal systems), interactive web simulators, and developer documentation.</p>
        <p><strong>1.3 Account &amp; API Key Security:</strong> You are responsible for maintaining the confidentiality of your API keys and account credentials. You agree not to share, resell, reverse-engineer, or exceed the rate limits and monthly request quotas of your selected plan (Free Tier: 1,000 API calls/month; Pro API Tier: $59.00/month for 50,000 API calls/month).</p>
        <p><strong>1.4 Acceptable Use:</strong> You agree not to use GridAPI for any unlawful activity, automated denial-of-service attacks, or unauthorized scraping of our infrastructure. We reserve the right to suspend API keys that violate rate limits or abuse system stability.</p>
        <p><strong>1.5 Intellectual Property:</strong> All optimization solvers, API schemas, documentation, code examples, and branding remain the exclusive intellectual property of GridAPI. Customers retain full ownership of all input data and optimization outputs generated via their API calls.</p>
        <p><strong>1.6 Disclaimer &amp; Limitation of Liability:</strong> GridAPI outputs are provided on an "AS IS" and "AS AVAILABLE" basis for engineering simulation, scheduling, and decision support. You are solely responsible for independent safety verification before applying outputs to physical electrical hardware, inverters, or grid equipment. To the maximum extent permitted by law, GridAPI shall not be liable for indirect, incidental, or consequential damages, and total liability shall not exceed the fees paid by you in the preceding 30 days.</p>
        <p><strong>1.7 Governing Law:</strong> These Terms &amp; Conditions are governed by and construed in accordance with the laws of India, with exclusive jurisdiction in Mumbai, Maharashtra.</p>
    </section>

    <section id="privacy">
        <h2>2. Privacy Policy</h2>
        <p><strong>2.1 Information We Collect:</strong> When you register for an API key, subscribe to a paid plan, or contact support, we collect only essential information: your email address, API key hash, subscription tier, and aggregated API request timestamps/counts for rate-limiting and billing.</p>
        <p><strong>2.2 Statelessness of Optimization Payloads:</strong> Energy load profiles, solar generation forecasts, tariff schedules, EV fleet parameters, and thermal inputs sent to our <code>/optimize/*</code> endpoints are processed transiently in memory to compute your response and are never stored permanently, sold, rented, or used to train third-party models.</p>
        <p><strong>2.3 Payment Processing (Dodo Payments):</strong> All paid subscriptions and taxes are processed securely by our Merchant of Record, Dodo Payments. GridAPI does not collect, process, or store your full credit/debit card numbers, CVV, or bank account credentials on our servers.</p>
        <p><strong>2.4 Data Security &amp; Retention:</strong> API keys are stored using cryptographic hashing in isolated cloud PostgreSQL databases encrypted in transit (HTTPS/TLS) and at rest. We retain account metadata only while your account remains active or as required for statutory tax compliance.</p>
        <p><strong>2.5 Your Rights &amp; Data Deletion:</strong> You may request access to, correction of, or permanent deletion of your account email and API key records at any time by emailing <strong>support@gridapi.dev</strong>. Requests are fulfilled within 7 business days.</p>
    </section>

    <section id="refund">
        <h2>3. Refund &amp; Cancellation Policy</h2>
        <p><strong>3.1 Subscription Cancellation:</strong> You may cancel your GridAPI Pro API ($59.00/month) or Enterprise subscription at any time prior to your next monthly renewal date via your billing portal link or by emailing <strong>support@gridapi.dev</strong>. Upon cancellation, your Pro access continues until the end of the current paid billing cycle, and no further charges will be billed.</p>
        <p><strong>3.2 7-Day Full Refund Eligibility:</strong> First-time subscribers to the Pro API plan are eligible for a 100% full refund within <strong>7 calendar days</strong> of initial payment, provided fewer than <strong>500 API calls</strong> have been consumed during that period.</p>
        <p><strong>3.3 Non-Refundable Cases:</strong> Partial-month refunds are not issued after the 7-day window has passed or once 500 or more API calls have been executed in the billing cycle. Renewal charges are non-refundable once the renewal billing date has passed unless required by applicable consumer law.</p>
        <p><strong>3.4 Custom B2B &amp; Enterprise Integrations:</strong> For custom engineering deployments, the 50% upfront milestone deposit is 100% refundable if canceled prior to project kickoff. Once custom development begins, completed milestone work is non-refundable.</p>
        <p><strong>3.5 How to Request a Refund:</strong> To request an eligible refund, email <strong>support@gridapi.dev</strong> with your registered account email and payment receipt ID. Approved refunds are processed back to your original payment method within <strong>5 to 10 business days</strong> via Dodo Payments.</p>
    </section>

    <section id="contact">
        <h2>4. Contact &amp; Business Information</h2>
        <p><strong>Business / Brand Name:</strong> GridAPI<br/>
        <strong>Proprietor / Founder:</strong> Harsh Machkar<br/>
        <strong>Operating Address:</strong> Jogeshwari East, Mumbai, Maharashtra 400060, India<br/>
        <strong>Customer Support Email:</strong> support@gridapi.dev<br/>
        <strong>Support Response Time:</strong> Within 24 business hours (Monday – Saturday, IST)</p>
    </section>
</body>
</html>"""

