from pathlib import Path

import gridapi
from gridapi import GridClient, GridClientError


def test_gridapi_package_exports_client_and_version():
    assert gridapi.__version__ == "1.0.0"
    assert gridapi.GridClient is GridClient
    assert gridapi.GridClientError is GridClientError

    client = GridClient(base_url="https://example.test/", api_key="gk_live_test")
    assert client.base_url == "https://example.test"
    assert client.session.headers["X-API-Key"] == "gk_live_test"
    assert hasattr(client, "optimize_24h")
    assert hasattr(client, "optimize_ev_fleet")
    assert hasattr(client, "optimize_industrial_thermal")
    assert hasattr(client, "optimize_stochastic")
    assert hasattr(client, "submit_b2b_inquiry")


def test_sdk_grid_client_remains_backward_compatible():
    from sdk.grid_client import GridClient as LegacyGridClient
    from sdk.grid_client import GridClientError as LegacyGridClientError

    assert LegacyGridClient is GridClient
    assert LegacyGridClientError is GridClientError


def test_pyproject_packages_gridapi_engine_v090():
    root = Path(__file__).resolve().parents[1]
    pyproject = root / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    assert 'name = "gridapi-engine"' in text
    assert 'version = "1.0.0"' in text
    assert 'include = ["gridapi*"]' in text

    readme = (root / "README.md").read_text(encoding="utf-8")
    html = (root / "static" / "index.html").read_text(encoding="utf-8")
    assert "pip install gridapi-engine" in readme
    assert "pip install gridapi-engine" in html
    assert "from gridapi import GridClient" in readme
    assert "from gridapi import GridClient" in html
    assert "pip install gridapi\n" not in readme
