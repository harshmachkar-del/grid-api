from typing import List, Dict, Any, Optional
import requests

class GridClientError(Exception):
    """Custom exception raised for Grid API errors."""
    def __init__(self, message: str, status_code: Optional[int] = None, response_body: Optional[Any] = None):
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body


class GridClient:
    """Official Python SDK client for the GridAPI optimization service."""

    def __init__(self, base_url: str = "https://grid-api-3n0j.onrender.com", api_key: str = "dev-test-key", timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.session = requests.Session()
        if self.api_key:
            self.session.headers.update({"X-API-Key": self.api_key})

    def health_check(self) -> Dict[str, Any]:
        """Check API health status."""
        url = f"{self.base_url}/health"
        try:
            response = self.session.get(url, timeout=self.timeout)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            status_code = getattr(e.response, "status_code", None)
            body = getattr(e.response, "text", None)
            raise GridClientError(f"Health check failed: {e}", status_code=status_code, response_body=body)

    def optimize_24h(
        self,
        hourly_tariffs: List[float],
        hourly_load_kwh: List[float],
        hourly_solar_kwh: Optional[List[float]] = None,
        battery_capacity_kwh: float = 100.0,
        max_power_kw: float = 25.0,
        initial_soc_kwh: float = 20.0,
        efficiency: float = 0.90
    ) -> Dict[str, Any]:
        """
        Run 24-hour linear programming optimization for battery arbitrage and peak shaving.

        Parameters:
        - hourly_tariffs: List of 24 hourly electricity rates.
        - hourly_load_kwh: List of 24 hourly building/grid demand in kWh.
        - hourly_solar_kwh: List of 24 hourly solar generation in kWh (defaults to zeros).
        - battery_capacity_kwh: Total usable battery capacity in kWh.
        - max_power_kw: Max charge/discharge rate per hour in kW.
        - initial_soc_kwh: Starting battery charge in kWh.
        - efficiency: Round-trip battery efficiency (0.0 to 1.0).

        Returns:
        - Dictionary containing optimization summary and hourly schedule.
        """
        payload: Dict[str, Any] = {
            "hourly_tariffs": hourly_tariffs,
            "hourly_load_kwh": hourly_load_kwh,
            "battery_capacity_kwh": battery_capacity_kwh,
            "max_power_kw": max_power_kw,
            "initial_soc_kwh": initial_soc_kwh,
            "efficiency": efficiency
        }

        if hourly_solar_kwh is not None:
            payload["hourly_solar_kwh"] = hourly_solar_kwh

        url = f"{self.base_url}/optimize/24h"
        try:
            response = self.session.post(url, json=payload, timeout=self.timeout)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            status_code = getattr(e.response, "status_code", None)
            body = getattr(e.response, "text", None)
            raise GridClientError(f"Optimization request failed: {e}", status_code=status_code, response_body=body)

    def optimize_ev_fleet(
        self,
        electricity_tariffs: List[float],
        transformer_limit_kw: float,
        vehicles: List[Dict[str, Any]],
        base_building_load_kw: Optional[List[float]] = None,
    ) -> Dict[str, Any]:
        """
        Optimize smart charging for an EV fleet over 24 hours.

        Parameters:
        - electricity_tariffs: List of 24 hourly electricity rates in $/kWh.
        - transformer_limit_kw: Maximum aggregate EV charging power per hour.
        - vehicles: List of vehicle dictionaries. Each must contain:
            vehicle_id, energy_needed_kwh, max_charge_rate_kw,
            arrival_hour, and departure_hour.
        - base_building_load_kw: Optional list of 24 hourly building loads in kW.
          These loads are included in cost accounting but are not added to the
          EV transformer limit.

        Returns:
        - Dictionary containing cost summary, per-vehicle hourly charging
          schedules, and an hour-by-hour fleet schedule.
        """
        payload: Dict[str, Any] = {
            "electricity_tariffs": electricity_tariffs,
            "transformer_limit_kw": transformer_limit_kw,
            "vehicles": vehicles,
        }
        if base_building_load_kw is not None:
            payload["base_building_load_kw"] = base_building_load_kw

        url = f"{self.base_url}/optimize/ev-fleet"
        try:
            response = self.session.post(url, json=payload, timeout=self.timeout)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            status_code = getattr(e.response, "status_code", None)
            body = getattr(e.response, "text", None)
            raise GridClientError(
                f"EV fleet optimization request failed: {e}",
                status_code=status_code,
                response_body=body,
            )

    def optimize_industrial_thermal(
        self,
        hourly_tariffs_per_kwh: List[float],
        base_load_kw: List[float],
        outdoor_temp_c: List[float],
        solar_kw: Optional[List[float]] = None,
        **thermal_params: Any,
    ) -> Dict[str, Any]:
        """Solve the coupled RC thermal, chiller, solar, and battery LP over 24 hours."""
        payload: Dict[str, Any] = {
            "hourly_tariffs_per_kwh": hourly_tariffs_per_kwh,
            "base_load_kw": base_load_kw,
            "outdoor_temp_c": outdoor_temp_c,
        }
        if solar_kw is not None:
            payload["solar_kw"] = solar_kw
        payload.update(thermal_params)

        url = f"{self.base_url}/optimize/industrial-thermal"
        try:
            response = self.session.post(url, json=payload, timeout=self.timeout)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            status_code = getattr(e.response, "status_code", None)
            body = getattr(e.response, "text", None)
            raise GridClientError(
                f"Industrial thermal optimization request failed: {e}",
                status_code=status_code,
                response_body=body,
            )

    def optimize_stochastic(
        self,
        scenarios: List[Dict[str, Any]],
        hourly_tariffs_per_kwh: Optional[List[float]] = None,
        battery_capacity_kwh: float = 250.0,
        max_power_kw: float = 75.0,
        initial_soc_kwh: float = 100.0,
        efficiency: float = 0.90,
        worst_case_peak_penalty: float = 0.5,
        **stochastic_params: Any,
    ) -> Dict[str, Any]:
        """
        Optimize a shared battery and chiller schedule across weighted scenarios.

        Each scenario dictionary can supply ``name``, ``weight``, and 24-hour
        ``hourly_tariffs``, ``base_load_kw``, ``outdoor_temp_c``, and ``solar_kw``
        profiles. The solver minimizes expected electricity cost plus a
        worst-case peak demand penalty and returns expected savings, a
        scenario-by-scenario breakdown, and deterministic-vs-risk-hedged
        hourly schedules.
        """
        payload: Dict[str, Any] = {
            "scenarios": scenarios,
            "battery_capacity_kwh": battery_capacity_kwh,
            "max_power_kw": max_power_kw,
            "initial_soc_kwh": initial_soc_kwh,
            "efficiency": efficiency,
            "worst_case_peak_penalty": worst_case_peak_penalty,
        }
        if hourly_tariffs_per_kwh is not None:
            payload["hourly_tariffs_per_kwh"] = hourly_tariffs_per_kwh

        alias_canonical = {
            "max_battery_power_kw": "max_power_kw",
            "battery_efficiency": "efficiency",
            "peak_demand_penalty": "worst_case_peak_penalty",
            "peak_penalty": "worst_case_peak_penalty",
            "peak_penalty_per_kw": "worst_case_peak_penalty",
            "demand_charge_per_kw": "worst_case_peak_penalty",
        }
        for alias, canonical in alias_canonical.items():
            if alias in stochastic_params:
                payload.pop(canonical, None)
        payload.update(stochastic_params)

        url = f"{self.base_url}/optimize/stochastic"
        try:
            response = self.session.post(url, json=payload, timeout=self.timeout)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            status_code = getattr(e.response, "status_code", None)
            body = getattr(e.response, "text", None)
            raise GridClientError(
                f"Stochastic optimization request failed: {e}",
                status_code=status_code,
                response_body=body,
            )

    def submit_b2b_inquiry(
        self,
        company_name: str,
        contact_email: str,
        use_case: str,
        utr_reference: str,
    ) -> Dict[str, Any]:
        """Submit a Custom B2B Integration inquiry after an upfront UPI payment."""
        payload = {
            "company_name": company_name,
            "contact_email": contact_email,
            "use_case": use_case,
            "utr_reference": utr_reference,
        }
        url = f"{self.base_url}/b2b/inquiry"
        try:
            response = self.session.post(url, json=payload, timeout=self.timeout)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            status_code = getattr(e.response, "status_code", None)
            body = getattr(e.response, "text", None)
            raise GridClientError(
                f"B2B inquiry request failed: {e}",
                status_code=status_code,
                response_body=body,
            )
