"""Kiểm thử các tính năng GEE Production: cache đĩa, làm mới API, FIRMS NRT API và GEE Tile URLs."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from wildfire import api as api_mod
from wildfire.api import app
from wildfire.firms_loader import fetch_firms_nrt_viirs_noaa20
from wildfire.gee_pipeline import GEEWildfirePipeline

client = TestClient(app)


def test_admin_status_and_threshold_endpoints(monkeypatch):
    monkeypatch.setattr(api_mod.pipeline, "requested_mode", "demo")
    monkeypatch.setattr(api_mod.pipeline, "_ee_initialized", False)

    st = client.get("/api/admin/status")
    assert st.status_code == 200
    assert "rf_training_source" in st.json()
    assert "custom_boundary" in st.json()

    bad = client.post("/api/admin/thresholds", json={"profile_key": "vietnam", "rain_reset_mm": 5.0, "thresholds": [500, 100, 300, 900]})
    assert bad.status_code == 400


def test_forecast_disk_cache_hit_and_force_refresh(monkeypatch, tmp_path: Path):
    from wildfire import database as db_mod
    from wildfire.database import WildfireDatabase

    monkeypatch.setattr(db_mod, "_db_singleton", WildfireDatabase(f"sqlite:///{(tmp_path / 'cache_test.db').as_posix()}"))
    pipe = GEEWildfirePipeline(mode="demo", cache_dir=tmp_path)

    # Lần đầu: miss cache và ghi xuống đĩa
    first = pipe.get_forecast_with_cache(lead_days=1, model_mode="combined", nesterov_profile="standard")
    assert first["cache_info"]["hit"] is False
    assert "gee_tiles" in first
    assert first["gee_tiles"]["available"] is False

    # Lần hai: đọc ngay từ cache (< 50 ms)
    second = pipe.get_forecast_with_cache(lead_days=1, model_mode="combined", nesterov_profile="standard")
    assert second["cache_info"]["hit"] is True
    assert second["forecast_date"] == first["forecast_date"]

    # Force refresh: bỏ qua cache cũ và tính mới
    refreshed = pipe.get_forecast_with_cache(
        lead_days=1, model_mode="combined", nesterov_profile="standard", force_refresh=True
    )
    assert refreshed["cache_info"]["hit"] is False


def test_gee_tile_layer_builder_extracts_xyz_urls():
    class FakeFetcher:
        def __init__(self, url: str) -> None:
            self.url_format = url

    class FakeImage:
        def __init__(self, name: str) -> None:
            self.name = name

        def clip(self, _roi):
            return self

        def updateMask(self, _mask):
            return self

        def getMapId(self, _vis):
            return {"tile_fetcher": FakeFetcher(f"https://earthengine.googleapis.com/v1/tiles/{self.name}/{{z}}/{{x}}/{{y}}")}

    tiles = GEEWildfirePipeline._build_gee_tile_layers(
        s2_rgb=FakeImage("s2rgb"),
        s2_ndmi=FakeImage("ndmi"),
        risk_raster=FakeImage("nesterov"),
        forest_mask="mask",
        roi="roi",
    )
    assert tiles["available"] is True
    assert tiles["layers"]["sentinel2_rgb"]["url"].endswith("/s2rgb/{z}/{x}/{y}")
    assert tiles["layers"]["ndmi"]["url"].endswith("/ndmi/{z}/{x}/{y}")
    assert tiles["layers"]["nesterov_raster"]["url"].endswith("/nesterov/{z}/{x}/{y}")


def test_fetch_firms_nrt_viirs_noaa20_parses_csv():
    sample_csv = (
        "latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,confidence,version,bright_ti5,frp,daynight\n"
        "11.912,108.442,330.1,0.4,0.4,2026-12-29,0615,N20,h,2.0NRT,295.0,12.7,D\n"
    )
    mock_resp = MagicMock()
    mock_resp.text = sample_csv
    mock_resp.raise_for_status.return_value = None

    with patch("wildfire.firms_loader.requests.get", return_value=mock_resp) as mock_get:
        pts = fetch_firms_nrt_viirs_noaa20(days=2, map_key="FAKE_KEY")
        mock_get.assert_called_once()
        assert len(pts) == 1
        assert pts[0]["confidence"] == "high"
        assert pts[0]["frp_mw"] == 12.7
        assert "13:15 ICT" in pts[0]["observed_ict"]


def test_api_refresh_endpoint(monkeypatch):
    monkeypatch.setattr(api_mod.pipeline, "requested_mode", "demo")
    monkeypatch.setattr(api_mod.pipeline, "_ee_initialized", False)
    r = client.post("/api/forecast/refresh?lead_days=1&model=combined&profile=standard")
    assert r.status_code == 200
    body = r.json()
    assert body["cache_info"]["hit"] is False
    assert "gee_tiles" in body
