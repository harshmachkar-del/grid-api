from pathlib import Path

from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_embed_calculator_serves_self_contained_branded_widget():
    response = client.get("/embed/calculator")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    body = response.text

    # Self-contained: no external scripts, stylesheets, or CDN dependencies.
    assert "<style>" in body
    assert "<script>" in body
    assert "<script src=" not in body
    assert "<link" not in body
    assert "cdn." not in body

    # Inputs, presets, and calculate action from the spec.
    assert "Calculate Exact Savings" in body
    assert 'id="currency"' in body
    assert "₹ INR" in body
    assert "$ USD" in body
    assert 'id="tariff-profile"' in body
    assert "MSEDCL / Maharashtra Commercial ToD" in body
    assert "Standard Commercial ToD" in body
    assert "Industrial Chiller" in body
    assert 'id="solar-kw"' in body
    assert 'id="battery-kwh"' in body
    assert 'id="daily-load"' in body

    # Both public demo engines back the widget.
    assert "/demo/optimize" in body
    assert "/demo/industrial-thermal" in body

    # Before/after daily & annual output fields.
    assert 'id="before-daily"' in body
    assert 'id="after-daily"' in body
    assert 'id="savings-daily"' in body
    assert 'id="savings-annual"' in body
    assert "Daily cost" in body
    assert "Daily savings" in body
    assert "Annual" in body or "365 days" in body

    # GridAPI branding and B2B upgrade links.
    assert "Powered by GridAPI" in body
    assert 'href="https://grid-api-3n0j.onrender.com"' in body
    assert "Want this white-labeled for your company? Book Custom B2B Setup (₹35,000)" in body


def test_embed_calculator_profiles_convert_currency_and_call_thermal_engine():
    body = client.get("/embed/calculator").text
    assert "const INR_PER_USD = 83;" in body
    assert "TARIFF_PROFILES" in body
    assert "msedcl:" in body
    assert "commercial:" in body
    assert "industrial:" in body
    assert "mode: 'thermal'" in body
    assert "hourly_tariffs_per_kwh" in body
    assert "hourly_tariffs:" in body
    assert "savings * 365" in body
    assert "baseline * 365" in body
    assert "optimized * 365" in body


def test_portal_has_embed_section_with_live_iframe_preview_and_copy_button():
    response = client.get("/")
    assert response.status_code == 200
    body = response.text

    assert 'id="embed-calculator"' in body
    assert "Embed Free Solar &amp; Chiller Calculator" in body
    assert 'id="embed-calculator-preview"' in body
    assert 'src="/embed/calculator"' in body
    assert "Copy <iframe> Embed Code" in body
    assert 'href="https://grid-api-3n0j.onrender.com"' in body
    assert "https://grid-api-3n0j.onrender.com/embed/calculator" in body
    assert "function copyEmbedCode()" in body


def test_portal_pricing_tiers_and_upi_qr_amounts_updated():
    body = client.get("/").text

    # Four upgraded pricing tiers.
    for expected in (
        "Free",
        "₹0 / $0",
        "1,000 optimization calls / month",
        "Pro API",
        "₹4,999 / $59",
        "50,000",
        "Custom B2B Integration",
        "₹35,000 / $450",
        "₹17,500",
        "Enterprise Multi-Site License",
        "₹95,000 / $1,150",
        "Unlimited",
        "SLA",
    ):
        assert expected in body

    # Dynamic UPI QR builder uses the new Pro and B2B upfront amounts.
    assert "PRO_UPI_AMOUNT = '4999'" in body
    assert "B2B_UPFRONT_UPI_AMOUNT = '17500'" in body
    assert "buildUpiUri(upiId, PRO_UPI_AMOUNT, 'GridAPI-B2B-Order')" in body
    assert "buildUpiUri(upiId, B2B_UPFRONT_UPI_AMOUNT, 'GridAPI-B2B-Order')" in body
    assert "₹4,999" in body
    assert "₹17,500" in body

    # Version badge and README metadata are aligned at v0.9.2.
    assert "v0.9.2" in body
    root = Path(__file__).resolve().parents[1]
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "v0.9.2" in readme
    assert "0.9.0" not in readme
    assert "GET /embed/calculator" in readme
    assert "₹4,999 / $59" in readme
    assert "₹95,000 / $1,150" in readme


def test_health_reports_v092():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["version"] == "0.9.2"
