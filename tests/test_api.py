"""Kiểm thử API FastAPI bao gồm cả các kịch bản sự cố Giai đoạn 6."""

import pytest
from fastapi.testclient import TestClient

from wildfire import api as api_mod
from wildfire.api import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def _force_demo_mode_in_offline_tests(monkeypatch, tmp_path):
    monkeypatch.setattr(api_mod.pipeline, "requested_mode", "demo")
    monkeypatch.setattr(api_mod.pipeline, "_ee_initialized", False)
    monkeypatch.setattr(api_mod.pipeline, "cache_dir", tmp_path)


def test_health_and_thresholds():
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    t = client.get("/api/thresholds")
    assert t.status_code == 200
    assert "VIIRS NOAA-20 Active Fire" in t.json()["datasets"]["viirs_noaa20"]["name"]


def test_forecast_normal_and_fault_scenarios():
    # Bình thường
    normal = client.get("/api/forecast?lead_days=1&model=combined&scenario=normal")
    assert normal.status_code == 200
    body = normal.json()
    assert body["summary"]["total_forest_cells"] > 50
    assert len(body["wards"]) >= 10
    assert len(body["viirs_hotspots"]) >= 1

    # Thiếu dữ liệu thời tiết -> KHÔNG báo an toàn giả (mọi ô đều là no_data)
    missing = client.get("/api/forecast?lead_days=1&scenario=missing_weather")
    assert missing.status_code == 200
    m_body = missing.json()
    assert m_body["status"] == "NO_DATA_WEATHER"
    assert m_body["summary"]["no_data_cells"] == m_body["summary"]["total_forest_cells"]
    assert all(c["risk_level"] is None for c in m_body["cells"])

    # Mây dày Sentinel-2 -> cảnh báo rõ DEGRADED_CLOUD
    cloud = client.get("/api/forecast?lead_days=1&scenario=heavy_cloud")
    assert cloud.status_code == 200
    assert cloud.json()["status"] == "DEGRADED_CLOUD"

    # Mất kết nối GEE -> báo lỗi rõ ràng
    disc = client.get("/api/forecast?lead_days=1&scenario=gee_disconnected")
    assert disc.status_code == 200
    assert disc.json()["status"] == "ERROR_DISCONNECTED"
    assert disc.json()["summary"]["total_forest_cells"] == 0


def test_evaluation_and_alert_endpoints():
    ev = client.get("/api/evaluation")
    assert ev.status_code == 200
    assert "rf_metrics" in ev.json()
    assert "nesterov_metrics" in ev.json()

    prev = client.get("/api/alerts/preview?lead_days=2")
    assert prev.status_code == 200
    assert "message_text" in prev.json()
