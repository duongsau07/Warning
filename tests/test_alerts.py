"""Kiểm thử lọc vùng cảnh báo từ Cấp IV và định dạng thông báo Telegram / Email."""

from wildfire.alerts import dispatch_alerts, extract_alert_regions, format_alert_message
from wildfire.gee_pipeline import GEEWildfirePipeline


def test_alert_formatting_and_dry_run():
    pipe = GEEWildfirePipeline(mode="demo")
    payload = pipe.run_forecast(lead_days=2, model_mode="nesterov", reference_date="2026-03-15")
    regions = extract_alert_regions(payload, min_level=4)
    assert len(regions) > 0

    msg = format_alert_message(payload, regions, map_url="https://dalat-fire.example.org")
    assert "CẤP" in msg["subject"].upper()
    assert "2026-03-17" in msg["text"]
    assert "https://dalat-fire.example.org" in msg["text"]

    rec = dispatch_alerts(payload, channels=["telegram", "email"], dry_run=True)
    assert rec["triggered"] is True
    assert rec["dry_run"] is True
    assert len(rec["delivery_results"]) == 2
    assert all(r["dry_run"] is True for r in rec["delivery_results"])
