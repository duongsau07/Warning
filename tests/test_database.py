"""Kiểm thử tầng cơ sở dữ liệu (SQLAlchemy SQLite/PostgreSQL): lịch sử xã, đăng ký cảnh báo, phiếu thực địa & cài đặt."""

from pathlib import Path

from fastapi.testclient import TestClient

from wildfire import api as api_mod
from wildfire import database as db_mod
from wildfire.api import app
from wildfire.database import WildfireDatabase
from wildfire.gee_pipeline import GEEWildfirePipeline


def test_database_crud_snapshots_subscriptions_reports_and_settings(tmp_path: Path):
    db = WildfireDatabase(database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}")

    # 1. Lưu & truy vấn lịch sử dự báo xã/phường (upsert không trùng)
    pipe = GEEWildfirePipeline(mode="demo", cache_dir=tmp_path / "cache")
    payload = pipe.run_forecast(lead_days=1, model_mode="nesterov", reference_date="2026-03-15")
    saved1 = db.save_ward_snapshots(payload)
    saved2 = db.save_ward_snapshots(payload)
    assert saved1 == len(payload["wards"])
    assert saved2 == len(payload["wards"])
    assert db.get_stats()["ward_snapshots_count"] == len(payload["wards"])

    # 2. Đăng ký nhận cảnh báo theo xã/phường
    sub = db.create_subscription(
        subscriber_name="Nguyễn Văn Kiểm Lâm",
        role="Kiểm lâm xã Xuân Trường",
        channel="telegram",
        target="123456789",
        ward_ids=["DL-XTR"],
        min_risk_level=4,
    )
    assert sub["id"] > 0
    assert len(db.list_subscriptions(active_only=True)) == 1
    assert db.delete_subscription(sub["id"]) is True
    assert len(db.list_subscriptions()) == 0

    # 3. Phiếu xác minh điểm cháy thực địa & xuất CSV huấn luyện ML
    rep = db.create_field_report(
        reporter_name="Trần Minh Rừng",
        ward_id="DL-P03",
        ward_name="Phường 3 (Đèo Prenn)",
        sub_compartment="TK 158A",
        lat=11.9035,
        lon=108.4420,
        verification_status="confirmed_wildfire",
        estimated_area_ha=1.5,
        risk_level_at_time=4,
        notes="Cháy thực bì dưới tán thông 3 lá, đã khoanh vùng dập tắt.",
    )
    assert rep["verification_status"] == "confirmed_wildfire"
    csv_text = db.export_field_reports_csv()
    assert "confirmed_wildfire" in csv_text
    assert "Phường 3 (Đèo Prenn)" in csv_text

    # 4. Cài đặt bền vững (ngưỡng / ranh giới)
    db.set_setting("custom_boundary", {"type": "FeatureCollection", "features": []})
    assert db.get_setting("custom_boundary")["type"] == "FeatureCollection"
    db.delete_setting("custom_boundary")
    assert db.get_setting("custom_boundary") is None


def test_subscription_and_field_report_api_endpoints(monkeypatch, tmp_path: Path):
    test_db = WildfireDatabase(database_url=f"sqlite:///{(tmp_path / 'api.db').as_posix()}")
    monkeypatch.setattr(db_mod, "_db_singleton", test_db)
    monkeypatch.setattr(api_mod.pipeline, "requested_mode", "demo")
    monkeypatch.setattr(api_mod.pipeline, "_ee_initialized", False)
    monkeypatch.setattr(api_mod.pipeline, "cache_dir", tmp_path / "cache")

    client = TestClient(app)

    # Tạo & lấy đăng ký cảnh báo
    r_sub = client.post(
        "/api/subscriptions",
        json={
            "subscriber_name": "Hạt Kiểm lâm Đà Lạt",
            "channel": "email",
            "target": "kiemlam@lamdong.gov.vn",
            "ward_ids": ["DL-TN", "DL-TH"],
            "min_risk_level": 4,
        },
    )
    assert r_sub.status_code == 200
    sub_id = r_sub.json()["id"]
    assert len(client.get("/api/subscriptions").json()["items"]) == 1

    # Gửi phiếu xác minh thực địa & tải CSV
    r_rep = client.post(
        "/api/reports",
        json={
            "reporter_name": "Cán bộ A",
            "ward_name": "Xã Tà Nung",
            "lat": 11.915,
            "lon": 108.352,
            "verification_status": "false_alarm",
            "notes": "Khói đốt rác nông nghiệp gần nhà kính.",
        },
    )
    assert r_rep.status_code == 200
    r_csv = client.get("/api/reports/export.csv")
    assert r_csv.status_code == 200
    assert "false_alarm" in r_csv.text

    # Xóa đăng ký
    assert client.delete(f"/api/subscriptions/{sub_id}").status_code == 200

    # Trạng thái DB trong /api/admin/status
    st = client.get("/api/admin/status").json()
    assert "database" in st
    assert st["database"]["field_reports_count"] == 1
