"""Giai đoạn 5: Hệ thống gửi thông báo cảnh báo cháy rừng qua Telegram & Email (SMTP) từ Cấp IV."""

from __future__ import annotations

import json
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from .config import DISCLAIMER_TEXT, OUTPUT_DIR, RISK_LEVELS, get_env_str
from .database import get_db

ICT_TZ = timezone(timedelta(hours=7))
ALERT_LOG_PATH: Path = OUTPUT_DIR / "alert_log.jsonl"


def extract_alert_regions(forecast_payload: Dict[str, Any], min_level: int = 4) -> List[Dict[str, Any]]:
    """Lọc các xã/phường/tiểu khu có nguy cơ từ Cấp IV (Nguy hiểm) trở lên."""
    wards = forecast_payload.get("wards", [])
    return [
        w
        for w in wards
        if (w.get("risk_level") is not None and w["risk_level"] >= min_level)
        or (w.get("max_risk_level") is not None and w["max_risk_level"] >= min_level and w.get("alert_cells_iv_v", 0) >= 2)
    ]


def format_alert_message(
    forecast_payload: Dict[str, Any],
    alert_regions: List[Dict[str, Any]],
    map_url: Optional[str] = None,
) -> Dict[str, str]:
    """Tạo nội dung tin nhắn cảnh báo chuẩn gồm: vùng, cấp, ngày dự báo và liên kết bản đồ."""
    url = map_url or get_env_str("PUBLIC_APP_URL", "http://localhost:5173")
    f_date = forecast_payload.get("forecast_date", "N/A")
    lead = forecast_payload.get("lead_days", 1)
    mode_tag = "DỮ LIỆU GEE TRỰC TIẾP" if forecast_payload.get("source_mode") == "LIVE_GEE" else "CHẾ ĐỘ DEMO/KIỂM THỬ"

    if not alert_regions:
        subject = f"[Đà Lạt] Không có vùng cháy rừng từ Cấp IV ngày {f_date}"
        body = (
            f"CẬP NHẬT NGUY CƠ CHÁY RỪNG ĐÀ LẠT ({f_date}, D+{lead})\n"
            f"Trạng thái: Không ghi nhận khu vực nào đạt từ Cấp IV trở lên.\n"
            f"Xem bản đồ: {url}"
        )
        return {"subject": subject, "text": body, "telegram_markdown": body}

    max_lvl = max((r.get("max_risk_level") or r.get("risk_level") or 4) for r in alert_regions)
    lvl_meta = RISK_LEVELS.get(max_lvl, RISK_LEVELS[4])
    subject = f"🔥 [CẢNH BÁO CẤP {lvl_meta['roman']}] Nguy cơ cháy rừng Đà Lạt ngày {f_date} ({len(alert_regions)} vùng)"

    lines = [
        f"🔥 CẢNH BÁO SỚM NGUY CƠ CHÁY RỪNG — TP. ĐÀ LẠT, LÂM ĐỒNG",
        f"• Ngày dự báo: {f_date} (trước {lead} ngày) | Nguồn: {mode_tag}",
        f"• Mức cao nhất: Cấp {lvl_meta['roman']} — {lvl_meta['label'].upper()}",
        f"• Số khu vực từ Cấp IV trở lên: {len(alert_regions)}",
        "",
        "📍 Danh sách vùng trọng điểm:",
    ]
    for r in alert_regions[:8]:
        r_lvl = r.get("max_risk_level") or r.get("risk_level")
        r_meta = RISK_LEVELS.get(r_lvl, RISK_LEVELS[4])
        p_str = f"P={r['max_nesterov_p']:.0f}" if r.get("max_nesterov_p") is not None else "P=N/A"
        rf_str = f"RF={r['mean_rf_probability'] * 100:.0f}%" if r.get("mean_rf_probability") is not None else ""
        lines.append(
            f"  - {r['ward_name']} ({r['sub_compartment']}): Cấp {r_meta['roman']} ({r_meta['label']}) | "
            f"{r.get('alert_cells_iv_v', 0)} ô 500m ≥ IV | {p_str} {rf_str}".strip()
        )

    lines.extend([
        "",
        f"🗺 Bản đồ chi tiết: {url}",
        f"ℹ Lưu ý: {DISCLAIMER_TEXT}",
    ])
    text = "\n".join(lines)
    return {"subject": subject, "text": text, "telegram_markdown": text}


def send_telegram_alert(
    message_text: str,
    dry_run: bool = False,
    chat_id_override: Optional[str] = None,
) -> Dict[str, Any]:
    """Gửi tin nhắn cảnh báo tới Telegram Bot (hỗ trợ gửi riêng theo từng Chat ID đăng ký)."""
    token = get_env_str("TELEGRAM_BOT_TOKEN")
    chat_id = (chat_id_override or get_env_str("TELEGRAM_CHAT_ID")).strip()
    if dry_run:
        return {
            "channel": "telegram",
            "target": chat_id or "default",
            "sent": False,
            "dry_run": True,
            "detail": "Chế độ xem trước (dry_run).",
        }
    if not token or not chat_id:
        return {
            "channel": "telegram",
            "target": chat_id or "default",
            "sent": False,
            "dry_run": False,
            "detail": "Chưa cấu hình TELEGRAM_BOT_TOKEN hoặc TELEGRAM_CHAT_ID trong .env.",
        }

    resp = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": message_text, "disable_web_page_preview": False},
        timeout=15,
    )
    ok = resp.status_code == 200 and resp.json().get("ok", False)
    return {
        "channel": "telegram",
        "target": chat_id,
        "sent": ok,
        "dry_run": False,
        "status_code": resp.status_code,
        "detail": "Đã gửi Telegram thành công." if ok else resp.text[:300],
    }


def send_email_alert(
    subject: str,
    message_text: str,
    dry_run: bool = False,
    recipients_override: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Gửi email cảnh báo qua SMTP (hỗ trợ gửi riêng tới từng email đăng ký theo xã)."""
    host = get_env_str("SMTP_HOST")
    port = int(get_env_str("SMTP_PORT", "587") or "587")
    user = get_env_str("SMTP_USER")
    password = get_env_str("SMTP_PASSWORD")
    sender = get_env_str("ALERT_EMAIL_FROM") or user
    recipients = (
        [x.strip() for x in recipients_override if x.strip()]
        if recipients_override is not None
        else [x.strip() for x in get_env_str("ALERT_EMAIL_TO").split(",") if x.strip()]
    )

    if dry_run:
        return {
            "channel": "email",
            "target": ", ".join(recipients) or "default",
            "sent": False,
            "dry_run": True,
            "detail": "Chế độ xem trước (dry_run).",
        }
    if not host or not sender or not recipients:
        return {
            "channel": "email",
            "target": ", ".join(recipients) or "default",
            "sent": False,
            "dry_run": False,
            "detail": "Chưa cấu hình đầy đủ SMTP_HOST / ALERT_EMAIL_FROM / ALERT_EMAIL_TO trong .env.",
        }

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg.set_content(message_text)

    with smtplib.SMTP(host, port, timeout=15) as server:
        server.starttls()
        if user and password:
            server.login(user, password)
        server.send_message(msg)

    return {
        "channel": "email",
        "target": ", ".join(recipients),
        "sent": True,
        "dry_run": False,
        "detail": f"Đã gửi email tới {len(recipients)} địa chỉ.",
    }


def dispatch_alerts(
    forecast_payload: Dict[str, Any],
    channels: Optional[List[str]] = None,
    min_level: int = 4,
    dry_run: bool = True,
) -> Dict[str, Any]:
    """Đánh giá dự báo, gửi cảnh báo chung + gửi riêng tới từng cán bộ kiểm lâm đã đăng ký theo xã và lưu DB."""
    selected = channels or ["telegram", "email"]
    regions = extract_alert_regions(forecast_payload, min_level=min_level)
    formatted = format_alert_message(forecast_payload, regions)
    now_ict = datetime.now(ICT_TZ).strftime("%Y-%m-%d %H:%M:%S ICT")

    results: List[Dict[str, Any]] = []
    if regions:
        if "telegram" in selected:
            try:
                results.append(send_telegram_alert(formatted["telegram_markdown"], dry_run=dry_run))
            except Exception as exc:  # noqa: BLE001
                results.append({"channel": "telegram", "sent": False, "dry_run": dry_run, "detail": str(exc)})
        if "email" in selected:
            try:
                results.append(send_email_alert(formatted["subject"], formatted["text"], dry_run=dry_run))
            except Exception as exc:  # noqa: BLE001
                results.append({"channel": "email", "sent": False, "dry_run": dry_run, "detail": str(exc)})

    # Gửi cảnh báo cá nhân hóa theo danh sách đăng ký trong Database
    try:
        subscribers = get_db().list_subscriptions(active_only=True)
    except Exception:  # noqa: BLE001
        subscribers = []

    all_wards = forecast_payload.get("wards", [])
    for sub in subscribers:
        watched_ids = set(sub.get("ward_ids", ["ALL"]))
        sub_min = int(sub.get("min_risk_level", 4))
        matched = [
            w
            for w in all_wards
            if ("ALL" in watched_ids or w["ward_id"] in watched_ids)
            and ((w.get("max_risk_level") or w.get("risk_level") or 0) >= sub_min)
        ]
        if not matched:
            continue
        sub_msg = format_alert_message(forecast_payload, matched)
        ch = sub["channel"]
        if ch == "telegram" and "telegram" in selected:
            res = send_telegram_alert(sub_msg["telegram_markdown"], dry_run=dry_run, chat_id_override=sub["target"])
            res["subscriber"] = sub["subscriber_name"]
            results.append(res)
        elif ch == "email" and "email" in selected:
            res = send_email_alert(sub_msg["subject"], sub_msg["text"], dry_run=dry_run, recipients_override=[sub["target"]])
            res["subscriber"] = sub["subscriber_name"]
            results.append(res)

    record = {
        "timestamp_ict": now_ict,
        "forecast_date": forecast_payload.get("forecast_date"),
        "lead_days": forecast_payload.get("lead_days"),
        "triggered": len(regions) > 0,
        "alert_region_count": len(regions),
        "alert_regions": [
            {"ward_name": r["ward_name"], "risk_level": r.get("max_risk_level") or r.get("risk_level")}
            for r in regions
        ],
        "subject": formatted["subject"],
        "message_preview": formatted["text"],
        "dry_run": dry_run,
        "delivery_results": results,
    }

    try:
        get_db().save_alert_log(record)
    except Exception:  # noqa: BLE001
        ALERT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with ALERT_LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    return record


def read_alert_history(limit: int = 20) -> List[Dict[str, Any]]:
    """Đọc nhật ký cảnh báo gần nhất từ Database (fallback về file JSONL nếu cần)."""
    try:
        return get_db().list_alert_logs(limit=limit)
    except Exception:  # noqa: BLE001
        if not ALERT_LOG_PATH.exists():
            return []
        lines = ALERT_LOG_PATH.read_text(encoding="utf-8").splitlines()
        items: List[Dict[str, Any]] = []
        for line in reversed(lines[-limit:]):
            try:
                items.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return items
