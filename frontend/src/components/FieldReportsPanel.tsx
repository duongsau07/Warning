import React, { useEffect, useState } from 'react';
import { ClipboardCheck, Download, MapPin, Send } from 'lucide-react';
import type { GridCell } from '../types';

interface FieldReportItem {
  id: number;
  reported_at_ict: string;
  reporter_name: string;
  ward_name: string;
  sub_compartment: string;
  lat: number;
  lon: number;
  verification_status: string;
  estimated_area_ha: number | null;
  risk_level_at_time: number | null;
  notes: string;
}

interface FieldReportsPanelProps {
  selectedCell: GridCell | null;
}

const STATUS_META: Record<string, { label: string; color: string; bg: string }> = {
  confirmed_wildfire: { label: '🔥 Cháy rừng thật', color: '#991b1b', bg: '#fee2e2' },
  controlled_burn: { label: '🪵 Đốt thực bì có kiểm soát', color: '#92400e', bg: '#fef3c7' },
  false_alarm: { label: '❌ Báo nhầm (nhà kính/rác)', color: '#334155', bg: '#e2e8f0' },
  investigating: { label: '🔍 Đang xác minh thực địa', color: '#1e40af', bg: '#dbeafe' },
};

export const FieldReportsPanel: React.FC<FieldReportsPanelProps> = ({ selectedCell }) => {
  const [reports, setReports] = useState<FieldReportItem[]>([]);
  const [reporterName, setReporterName] = useState('');
  const [wardName, setWardName] = useState(selectedCell?.ward_name ?? 'Phường 3 (Đèo Prenn)');
  const [subComp, setSubComp] = useState(selectedCell?.sub_compartment ?? '');
  const [lat, setLat] = useState(String(selectedCell?.lat ?? 11.9404));
  const [lon, setLon] = useState(String(selectedCell?.lon ?? 108.4583));
  const [status, setStatus] = useState('confirmed_wildfire');
  const [areaHa, setAreaHa] = useState('');
  const [notes, setNotes] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  const loadReports = async () => {
    const res = await fetch('/api/reports?limit=30');
    if (res.ok) {
      const data = await res.json();
      setReports(data.items ?? []);
    }
  };

  useEffect(() => {
    loadReports().catch(() => {});
  }, []);

  useEffect(() => {
    if (selectedCell) {
      setWardName(selectedCell.ward_name);
      setSubComp(selectedCell.sub_compartment);
      setLat(selectedCell.lat.toFixed(5));
      setLon(selectedCell.lon.toFixed(5));
    }
  }, [selectedCell]);

  const handleUseGps = () => {
    if (!navigator.geolocation) {
      setFeedback('Trình duyệt không hỗ trợ GPS.');
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLat(pos.coords.latitude.toFixed(5));
        setLon(pos.coords.longitude.toFixed(5));
        setFeedback('Đã điền tọa độ GPS hiện tại.');
      },
      () => setFeedback('Không lấy được GPS — hãy bật quyền vị trí trên thiết bị.'),
      { enableHighAccuracy: true, timeout: 8000 },
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reporterName.trim() || !wardName.trim()) {
      setFeedback('Vui lòng nhập tên cán bộ và khu vực.');
      return;
    }
    setSubmitting(true);
    setFeedback(null);
    try {
      const res = await fetch('/api/reports', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          reporter_name: reporterName,
          ward_id: selectedCell?.ward_id ?? null,
          ward_name: wardName,
          sub_compartment: subComp,
          lat: Number(lat),
          lon: Number(lon),
          verification_status: status,
          estimated_area_ha: areaHa ? Number(areaHa) : null,
          risk_level_at_time: selectedCell?.risk_level ?? null,
          notes,
        }),
      });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Lưu phiếu thất bại');
      }
      setNotes('');
      setAreaHa('');
      setFeedback('Đã lưu phiếu xác minh thực địa vào cơ sở dữ liệu.');
      await loadReports();
    } catch (err) {
      setFeedback(String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontWeight: 700, fontSize: 13 }}>
          <ClipboardCheck size={16} color="#0f766e" /> Phiếu xác minh thực địa
        </span>
        <a
          href="/api/reports/export.csv"
          download="dalat_field_fire_reports.csv"
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: 4,
            fontSize: 11,
            fontWeight: 700,
            color: '#0f766e',
            textDecoration: 'none',
          }}
        >
          <Download size={12} /> Xuất CSV huấn luyện
        </a>
      </div>

      <p style={{ fontSize: 11.5, color: '#64748b', margin: '0 0 10px 0' }}>
        Cán bộ kiểm lâm ghi nhận xác minh điểm nhiệt VIIRS tại hiện trường. Dữ liệu được lưu vào DB để đối chiếu cuối mùa khô và huấn luyện lại mô hình ML.
      </p>

      <form onSubmit={handleSubmit} style={{ border: '1px solid #e2e8f0', borderRadius: 10, padding: 10, marginBottom: 12, background: '#f8fafc' }}>
        <div style={{ display: 'grid', gap: 7, fontSize: 11.5 }}>
          <input
            type="text"
            placeholder="Tên cán bộ kiểm lâm / chủ rừng *"
            value={reporterName}
            onChange={(e) => setReporterName(e.target.value)}
            required
            style={{ padding: '6px 8px', borderRadius: 6, border: '1px solid #cbd5e1' }}
          />
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }}>
            <input
              type="text"
              placeholder="Xã / Phường *"
              value={wardName}
              onChange={(e) => setWardName(e.target.value)}
              required
              style={{ padding: '6px 8px', borderRadius: 6, border: '1px solid #cbd5e1' }}
            />
            <input
              type="text"
              placeholder="Tiểu khu (VD: TK 158A)"
              value={subComp}
              onChange={(e) => setSubComp(e.target.value)}
              style={{ padding: '6px 8px', borderRadius: 6, border: '1px solid #cbd5e1' }}
            />
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr auto', gap: 6 }}>
            <input
              type="number"
              step="0.00001"
              value={lat}
              onChange={(e) => setLat(e.target.value)}
              placeholder="Vĩ độ"
              style={{ padding: '6px 8px', borderRadius: 6, border: '1px solid #cbd5e1' }}
            />
            <input
              type="number"
              step="0.00001"
              value={lon}
              onChange={(e) => setLon(e.target.value)}
              placeholder="Kinh độ"
              style={{ padding: '6px 8px', borderRadius: 6, border: '1px solid #cbd5e1' }}
            />
            <button
              type="button"
              className="btn-outline"
              style={{ flex: 'none', padding: '5px 8px', fontSize: 11 }}
              onClick={handleUseGps}
              title="Lấy tọa độ GPS hiện tại"
            >
              <MapPin size={12} /> GPS
            </button>
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1.4fr 0.8fr', gap: 6 }}>
            <select
              value={status}
              onChange={(e) => setStatus(e.target.value)}
              style={{ padding: '6px 8px', borderRadius: 6, border: '1px solid #cbd5e1' }}
            >
              <option value="confirmed_wildfire">🔥 Cháy rừng thật</option>
              <option value="controlled_burn">🪵 Đốt thực bì có kiểm soát</option>
              <option value="false_alarm">❌ Báo nhầm (nhà kính / rác)</option>
              <option value="investigating">🔍 Đang kiểm tra</option>
            </select>
            <input
              type="number"
              step="0.1"
              min="0"
              placeholder="Diện tích (ha)"
              value={areaHa}
              onChange={(e) => setAreaHa(e.target.value)}
              style={{ padding: '6px 8px', borderRadius: 6, border: '1px solid #cbd5e1' }}
            />
          </div>
          <textarea
            rows={2}
            placeholder="Ghi chú thực địa (kiểu rừng, nguyên nhân nghi ngờ, lực lượng xử lý...)"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            style={{ padding: '6px 8px', borderRadius: 6, border: '1px solid #cbd5e1', resize: 'vertical' }}
          />
          <button
            type="submit"
            className="btn-solid"
            disabled={submitting}
            style={{
              background: '#0f766e',
              color: '#ffffff',
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: 6,
            }}
          >
            <Send size={13} /> {submitting ? 'Đang lưu...' : 'Gửi phiếu xác minh'}
          </button>
        </div>
      </form>

      {feedback && (
        <div style={{ padding: '7px 9px', borderRadius: 8, background: '#ecfdf5', color: '#065f46', fontSize: 11.5, marginBottom: 10 }}>
          {feedback}
        </div>
      )}

      <div style={{ fontSize: 12, fontWeight: 700, color: '#334155', marginBottom: 6 }}>
        Báo cáo thực địa đã lưu ({reports.length})
      </div>
      {reports.length === 0 ? (
        <div style={{ fontSize: 11.5, color: '#64748b' }}>Chưa có phiếu xác minh thực địa nào.</div>
      ) : (
        reports.map((r) => {
          const meta = STATUS_META[r.verification_status] ?? STATUS_META.investigating;
          return (
            <div key={r.id} style={{ border: '1px solid #e2e8f0', borderRadius: 8, padding: '8px 10px', marginBottom: 7, fontSize: 11.5 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                <strong>{r.ward_name}</strong>
                <span style={{ background: meta.bg, color: meta.color, padding: '2px 7px', borderRadius: 999, fontSize: 10.5, fontWeight: 700 }}>
                  {meta.label}
                </span>
              </div>
              <div style={{ color: '#475569', marginTop: 3 }}>
                {r.reporter_name} · {r.reported_at_ict}
                {r.estimated_area_ha !== null ? ` · ~${r.estimated_area_ha} ha` : ''}
              </div>
              {r.notes && <div style={{ color: '#334155', marginTop: 3 }}>{r.notes}</div>}
            </div>
          );
        })
      )}
    </div>
  );
};
