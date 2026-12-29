"""CLI chạy hằng ngày (GitHub Actions / Cloud Scheduler) xuất bản đồ nguy cơ và gửi cảnh báo."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

from .alerts import dispatch_alerts
from .config import OUTPUT_DIR, ROOT_DIR
from .gee_pipeline import GEEWildfirePipeline
from .ml_model import ml_service

ICT_TZ = timezone(timedelta(hours=7))


def setup_logging(log_file: Path) -> logging.Logger:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("wildfire.daily_job")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(sh)
    logger.addHandler(fh)
    return logger


def main(argv: list[str] | None = None) -> int:
    load_dotenv(ROOT_DIR / ".env", override=True)
    parser = argparse.ArgumentParser(
        description="Chạy dự báo nguy cơ cháy rừng hằng ngày cho Đà Lạt, Lâm Đồng (1-3 ngày tới)."
    )
    parser.add_argument("--mode", choices=["auto", "gee", "demo"], default=None, help="Chế độ nguồn dữ liệu.")
    parser.add_argument("--days", nargs="+", type=int, default=[0, 1, 2, 3], help="Danh sách lead days (0..3).")
    parser.add_argument("--model", choices=["nesterov", "rf", "combined"], default="combined")
    parser.add_argument("--profile", choices=["standard", "vietnam"], default="standard")
    parser.add_argument("--send-alerts", action="store_true", help="Gửi thật qua Telegram/Email nếu có vùng >= Cấp IV.")
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    args = parser.parse_args(argv)

    run_date = datetime.now(ICT_TZ).strftime("%Y-%m-%d")
    log_path = args.output_dir / f"run_{run_date}.log"
    logger = setup_logging(log_path)
    logger.info("Bắt đầu tác vụ dự báo cháy rừng hằng ngày | mode=%s | days=%s", args.mode or "env", args.days)

    pipe = GEEWildfirePipeline(mode=args.mode)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    has_error = False
    for lead in args.days:
        try:
            payload = pipe.get_forecast_with_cache(
                lead_days=lead,
                model_mode=args.model,
                nesterov_profile=args.profile,
                use_cache=True,
                force_refresh=True,
            )
            out_file = args.output_dir / f"forecast_D+{lead}.json"
            out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

            summary = payload["summary"]
            logger.info(
                "Đã xuất %s | ngày=%s | nguồn=%s | ô rừng=%s | ô >= Cấp IV=%s | max cấp=%s",
                out_file.name,
                payload["forecast_date"],
                payload["source_mode"],
                summary["total_forest_cells"],
                summary["alert_cells_iv_v"],
                summary["max_level"],
            )

            if payload["status"] == "ERROR_DISCONNECTED":
                logger.error("Mất kết nối GEE ở D+%s: %s", lead, payload.get("error_message"))
                has_error = True
                continue

            # Chỉ kích hoạt cảnh báo chính cho ngày dự báo D+1 (cảnh báo trước 24h)
            if lead == 1:
                alert_rec = dispatch_alerts(payload, dry_run=not args.send_alerts)
                logger.info(
                    "Cảnh báo D+1: triggered=%s | số vùng=%s | dry_run=%s",
                    alert_rec["triggered"],
                    alert_rec["alert_region_count"],
                    alert_rec["dry_run"],
                )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Lỗi khi chạy dự báo D+%s: %s", lead, exc)
            has_error = True

    # Xuất báo cáo đánh giá mô hình ML vs Nesterov
    eval_path = args.output_dir / "model_evaluation.json"
    eval_path.write_text(json.dumps(ml_service.get_report_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Hoàn tất tác vụ hằng ngày. Báo cáo lưu tại %s", args.output_dir)
    return 1 if has_error else 0


if __name__ == "__main__":
    raise SystemExit(main())
