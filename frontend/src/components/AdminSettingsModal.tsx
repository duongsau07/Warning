import React, { useEffect, useState } from 'react';
import { CheckCircle2, Settings, Upload, X, XCircle } from 'lucide-react';

interface AdminSettingsModalProps {
  open: boolean;
  onClose: () => void;
  onConfigUpdated: () => void;
}

interface AdminStatus {
  data_mode: string;
  gee_project_id: string | null;
  service_account_key_present: boolean;
  service_account_configured: boolean;
  telegram_configured: boolean;
  email_configured: boolean;
  firms_nrt_key_configured: boolean;
  rf_training_source: string;
  custom_boundary: { loaded: boolean; feature_count: number };
  nesterov_profiles: Record<string, { name: string; rain_reset_mm: number; thresholds: number[]; note: string }>;
  cached_forecasts: string[];
  database?: {
    backend: string;
    ward_snapshots_count: number;
    active_subscriptions_count: number;
    alert_logs_count: number;
    field_reports_count: number;
  };
}

export const AdminSettingsModal: React.FC<AdminSettingsModalProps> = ({
  open,
  onClose,
  onConfigUpdated,
}) => {
  const [status, setStatus] = useState<AdminStatus | null>(null);
  const [rainReset, setRainReset] = useState('5');
  const [t1, setT1] = useState('400');
  const [t2, setT2] = useState('1200');
  const [t3, setT3] = useState('3500');
  const [t4, setT4] = useState('8500');
  const [msg, setMsg] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const loadStatus = async () => {
    const res = await fetch('/api/admin/status');
    if (!res.ok) return;
    const data: AdminStatus = await res.json();
    setStatus(data);
    const vn = data.nesterov_profiles?.vietnam;
    if (vn) {
      setRainReset(String(vn.rain_reset_mm));
      setT1(String(vn.thresholds[0]));
      setT2(String(vn.thresholds[1]));
      setT3(String(vn.thresholds[2]));
      setT4(String(vn.thresholds[3]));
    }
  };

  useEffect(() => {
    if (open) {
      setMsg(null);
      loadStatus().catch(() => {});
    }
  }, [open]);

  if (!open) return null;

  const handleSaveThresholds = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setMsg(null);
    try {
      const res = await fetch('/api/admin/thresholds', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          profile_key: 'vietnam',
          rain_reset_mm: Number(rainReset),
          thresholds: [Number(t1), Number(t2), Number(t3), Number(t4)],
        }),
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body.detail || 'Lưu ngưỡng thất bại');
      setMsg('Đã lưu bảng ngưỡng Kiểm lâm Việt Nam và làm mới cache dự báo.');
      await loadStatus();
      onConfigUpdated();
    } catch (err) {
      setMsg(String(err));
    } finally {
      setSaving(false);
    }
  };

  const handleUploadGeojson = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setSaving(true);
    setMsg(null);
    try {
      const text = await file.text();
      const geojson = JSON.parse(text);
      const res = await fetch('/api/admin/boundary', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ geojson }),
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body.detail || 'Tải ranh giới thất bại');
      setMsg(`Đã nạp ranh giới tiểu khu Kiểm lâm (${body.custom_boundary.feature_count} vùng).`);
      await loadStatus();
      onConfigUpdated();
    } catch (err) {
      setMsg(`Lỗi đọc file GeoJSON: ${String(err)}`);
    } finally {
      setSaving(false);
      e.target.value = '';
    }
  };

  const handleResetBoundary = async () => {
    setSaving(true);
    try {
      await fetch('/api/admin/boundary', { method: 'DELETE' });
      setMsg('Đã khôi phục ranh giới TP. Đà Lạt mặc định.');
      await loadStatus();
      onConfigUpdated();
    } finally {
      setSaving(false);
    }
  };

  const StatusRow = ({ label, ok, detail }: { label: string; ok: boolean; detail: string }) => (
    <div
      style={{
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        padding: '7px 10px',
        border: '1px solid #e2e8f0',
        borderRadius: 8,
        fontSize: 12,
      }}
    >
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontWeight: 600 }}>
        {ok ? <CheckCircle2 size={15} color="#16a34a" /> : <XCircle size={15} color="#dc2626" />}
        {label}
      </span>
      <span style={{ color: '#475569', fontSize: 11.5 }}>{detail}</span>
    </div>
  );

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Settings size={18} color="#ea580c" />
            <div>
              <h2 style={{ margin: 0, fontSize: 17 }}>Quản trị & Cấu hình Triển khai Thực tế</h2>
              <div style={{ fontSize: 12, color: '#64748b' }}>
                Trạng thái GEE, ranh giới tiểu khu Kiểm lâm và ngưỡng Nesterov địa phương
              </div>
            </div>
          </div>
          <button type="button" className="btn-outline" style={{ flex: 'none', padding: '6px 10px' }} onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        {status && (
          <div style={{ display: 'grid', gap: 7, marginBottom: 16 }}>
            <StatusRow
              label="Google Earth Engine Project"
              ok={Boolean(status.gee_project_id)}
              detail={status.gee_project_id ? `${status.gee_project_id} (mode=${status.data_mode})` : 'Chưa cấu hình'}
            />
            <StatusRow
              label="Random Forest huấn luyện"
              ok={status.rf_training_source.startsWith('REAL')}
              detail={status.rf_training_source}
            />
            <StatusRow
              label="Ranh giới tiểu khu (GeoJSON)"
              ok={status.custom_boundary.loaded}
              detail={status.custom_boundary.loaded ? `Đã nạp ${status.custom_boundary.feature_count} vùng` : 'Đang dùng khung TP. Đà Lạt mặc định'}
            />
            <StatusRow
              label="Cảnh báo Telegram / Email"
              ok={status.telegram_configured || status.email_configured}
              detail={`Telegram: ${status.telegram_configured ? 'Bật' : 'Chưa cấu hình .env'} · Email: ${status.email_configured ? 'Bật' : 'Chưa cấu hình .env'}`}
            />
            <StatusRow
              label="NASA FIRMS NRT API Key"
              ok={status.firms_nrt_key_configured}
              detail={status.firms_nrt_key_configured ? 'Đang dùng FIRMS NRT API' : 'Đang dùng VIIRS trực tiếp trên GEE'}
            />
            <StatusRow
              label="Cache dự báo sẵn trên đĩa"
              ok={status.cached_forecasts.length > 0}
              detail={`${status.cached_forecasts.length} tệp cache`}
            />
            {status.database && (
              <StatusRow
                label={`Cơ sở dữ liệu (${status.database.backend})`}
                ok={true}
                detail={`${status.database.ward_snapshots_count} bản ghi lịch sử · ${status.database.active_subscriptions_count} đăng ký · ${status.database.field_reports_count} phiếu thực địa`}
              />
            )}
          </div>
        )}

        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
          {/* Nạp ranh giới tiểu khu Kiểm lâm */}
          <div style={{ border: '1px solid #e2e8f0', borderRadius: 10, padding: 12 }}>
            <h3 style={{ margin: '0 0 6px 0', fontSize: 13.5 }}>1. Ranh giới tiểu khu Kiểm lâm (GeoJSON)</h3>
            <p style={{ fontSize: 11.5, color: '#64748b', margin: '0 0 10px 0' }}>
              Tải lên tệp <code>.geojson</code> ranh giới tiểu khu hoặc hiện trạng rừng TP. Đà Lạt từ Chi cục Kiểm lâm để thay thế khung mặc định.
            </p>
            <label
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 6,
                padding: '7px 12px',
                background: '#0f172a',
                color: '#fff',
                borderRadius: 8,
                fontSize: 12,
                fontWeight: 700,
                cursor: 'pointer',
              }}
            >
              <Upload size={14} /> Chọn tệp GeoJSON
              <input type="file" accept=".geojson,.json" style={{ display: 'none' }} onChange={handleUploadGeojson} disabled={saving} />
            </label>
            {status?.custom_boundary.loaded && (
              <button
                type="button"
                className="btn-outline"
                style={{ marginLeft: 8, flex: 'none', padding: '7px 10px' }}
                onClick={handleResetBoundary}
                disabled={saving}
              >
                Khôi phục mặc định
              </button>
            )}
          </div>

          {/* Hiệu chỉnh ngưỡng Nesterov VN */}
          <form onSubmit={handleSaveThresholds} style={{ border: '1px solid #e2e8f0', borderRadius: 10, padding: 12 }}>
            <h3 style={{ margin: '0 0 6px 0', fontSize: 13.5 }}>2. Ngưỡng Nesterov hiệu chỉnh (Việt Nam)</h3>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: 8, fontSize: 11.5 }}>
              <label>
                Mưa reset (mm)
                <input type="number" step="0.5" value={rainReset} onChange={(e) => setRainReset(e.target.value)} style={{ width: '100%', padding: 5, marginTop: 2 }} />
              </label>
              <label>
                Ngưỡng Cấp I→II
                <input type="number" value={t1} onChange={(e) => setT1(e.target.value)} style={{ width: '100%', padding: 5, marginTop: 2 }} />
              </label>
              <label>
                Ngưỡng Cấp II→III
                <input type="number" value={t2} onChange={(e) => setT2(e.target.value)} style={{ width: '100%', padding: 5, marginTop: 2 }} />
              </label>
              <label>
                Ngưỡng Cấp III→IV
                <input type="number" value={t3} onChange={(e) => setT3(e.target.value)} style={{ width: '100%', padding: 5, marginTop: 2 }} />
              </label>
              <label style={{ gridColumn: '1 / -1' }}>
                Ngưỡng Cấp IV→V (Báo động đỏ)
                <input type="number" value={t4} onChange={(e) => setT4(e.target.value)} style={{ width: '100%', padding: 5, marginTop: 2 }} />
              </label>
            </div>
            <button
              type="submit"
              className="btn-solid"
              style={{ marginTop: 10, width: '100%', background: '#ea580c', color: '#fff' }}
              disabled={saving}
            >
              Lưu ngưỡng Kiểm lâm
            </button>
          </form>
        </div>

        {msg && (
          <div style={{ marginTop: 12, padding: '8px 10px', borderRadius: 8, background: '#eff6ff', color: '#1e3a8a', fontSize: 12 }}>
            {msg}
          </div>
        )}
      </div>
    </div>
  );
};
