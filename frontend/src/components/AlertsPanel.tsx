import React, { useEffect, useState } from 'react';
import { BellRing, CheckCircle2, Plus, Send, Trash2, UserCheck } from 'lucide-react';
import { fetchAlertHistory, fetchAlertPreview, sendAlert } from '../api';
import type {
  AlertHistoryItem,
  AlertPreviewPayload,
  ModelMode,
  NesterovProfile,
  ScenarioMode,
} from '../types';

interface AlertsPanelProps {
  leadDays: number;
  modelMode: ModelMode;
  profile: NesterovProfile;
  scenario: ScenarioMode;
}

interface SubscriptionItem {
  id: number;
  subscriber_name: string;
  role: string;
  channel: string;
  target: string;
  ward_ids: string[];
  min_risk_level: number;
  created_at_ict: string;
}

interface WardOption {
  ward_id: string;
  ward_name: string;
  sub_compartment: string;
}

export const AlertsPanel: React.FC<AlertsPanelProps> = ({
  leadDays,
  modelMode,
  profile,
  scenario,
}) => {
  const [preview, setPreview] = useState<AlertPreviewPayload | null>(null);
  const [history, setHistory] = useState<AlertHistoryItem[]>([]);
  const [subs, setSubs] = useState<SubscriptionItem[]>([]);
  const [wardOpts, setWardOpts] = useState<WardOption[]>([]);

  const [subName, setSubName] = useState('');
  const [subChannel, setSubChannel] = useState<'telegram' | 'email'>('telegram');
  const [subTarget, setSubTarget] = useState('');
  const [subWard, setSubWard] = useState('ALL');
  const [subMinLvl, setSubMinLvl] = useState(4);

  const [sending, setSending] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  const loadSubscriptions = async () => {
    const res = await fetch('/api/subscriptions');
    if (res.ok) {
      const data = await res.json();
      setSubs(data.items ?? []);
      setWardOpts(data.wards ?? []);
    }
  };

  useEffect(() => {
    fetchAlertPreview({ leadDays, model: modelMode, profile, scenario })
      .then(setPreview)
      .catch(() => setPreview(null));
    fetchAlertHistory().then(setHistory).catch(() => {});
    loadSubscriptions().catch(() => {});
  }, [leadDays, modelMode, profile, scenario]);

  const handleDispatch = async (dryRun: boolean) => {
    setSending(true);
    setFeedback(null);
    try {
      const res = await sendAlert({ leadDays, model: modelMode, profile, dryRun });
      const summary = res.delivery_results
        ?.map((r: { channel: string; detail: string; subscriber?: string }) =>
          `${r.subscriber ? `[${r.subscriber}] ` : ''}${r.channel.toUpperCase()}: ${r.detail}`,
        )
        .join(' | ');
      setFeedback(summary || 'Đã ghi nhận nhật ký cảnh báo vào cơ sở dữ liệu.');
      const updated = await fetchAlertHistory();
      setHistory(updated);
    } catch (err) {
      setFeedback(String(err));
    } finally {
      setSending(false);
    }
  };

  const handleCreateSub = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!subName.trim() || !subTarget.trim()) return;
    const res = await fetch('/api/subscriptions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        subscriber_name: subName,
        role: 'Kiểm lâm địa bàn',
        channel: subChannel,
        target: subTarget,
        ward_ids: [subWard],
        min_risk_level: subMinLvl,
      }),
    });
    if (res.ok) {
      setSubName('');
      setSubTarget('');
      setFeedback('Đã lưu đăng ký nhận cảnh báo theo địa bàn vào cơ sở dữ liệu.');
      await loadSubscriptions();
    }
  };

  const handleDeleteSub = async (id: number) => {
    await fetch(`/api/subscriptions/${id}`, { method: 'DELETE' });
    await loadSubscriptions();
  };

  const wardLabel = (wid: string) => {
    if (wid === 'ALL') return 'Toàn TP. Đà Lạt';
    return wardOpts.find((w) => w.ward_id === wid)?.ward_name ?? wid;
  };

  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 8 }}>
        <BellRing size={16} color="#dc2626" />
        <strong style={{ fontSize: 13 }}>Thông báo Email & Telegram (từ Cấp IV)</strong>
      </div>

      {preview && (
        <>
          <div
            style={{
              padding: '8px 10px',
              borderRadius: 8,
              background: preview.triggered ? '#fef2f2' : '#f0fdf4',
              border: `1px solid ${preview.triggered ? '#fecaca' : '#bbf7d0'}`,
              fontSize: 12,
              marginBottom: 10,
            }}
          >
            {preview.triggered ? (
              <span style={{ color: '#991b1b', fontWeight: 700 }}>
                Kích hoạt cảnh báo: {preview.alert_regions.length} khu vực từ Cấp IV trở lên ngày {preview.forecast_date}.
              </span>
            ) : (
              <span style={{ color: '#166534', fontWeight: 700 }}>
                Không có vùng nào từ Cấp IV trở lên cho ngày {preview.forecast_date}.
              </span>
            )}
          </div>

          <div className="alert-preview-box">{preview.message_text}</div>

          <div className="btn-row">
            <button type="button" className="btn-outline" disabled={sending} onClick={() => handleDispatch(true)}>
              Chạy thử (Dry-run)
            </button>
            <button
              type="button"
              className="btn-solid"
              style={{
                background: '#dc2626',
                color: '#fff',
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center',
                gap: 5,
              }}
              disabled={sending}
              onClick={() => handleDispatch(false)}
            >
              <Send size={13} /> Gửi cảnh báo
            </button>
          </div>
        </>
      )}

      {feedback && (
        <div
          style={{
            padding: '8px 10px',
            borderRadius: 8,
            background: '#eff6ff',
            border: '1px solid #bfdbfe',
            fontSize: 11.5,
            color: '#1e3a8a',
            marginBottom: 12,
            display: 'flex',
            gap: 6,
            alignItems: 'center',
          }}
        >
          <CheckCircle2 size={14} />
          <span>{feedback}</span>
        </div>
      )}

      {/* Đăng ký nhận cảnh báo theo từng Xã/Phường */}
      <div style={{ borderTop: '1px solid #e2e8f0', paddingTop: 10, marginTop: 10, marginBottom: 12 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: 12, fontWeight: 700, color: '#0f172a', marginBottom: 6 }}>
          <UserCheck size={14} color="#ea580c" /> Đăng ký nhận tin theo Xã/Phường ({subs.length})
        </div>
        <form onSubmit={handleCreateSub} style={{ display: 'grid', gap: 6, fontSize: 11.5, marginBottom: 8 }}>
          <input
            type="text"
            placeholder="Tên cán bộ / chủ rừng"
            value={subName}
            onChange={(e) => setSubName(e.target.value)}
            required
            style={{ padding: '5px 8px', borderRadius: 6, border: '1px solid #cbd5e1' }}
          />
          <div style={{ display: 'grid', gridTemplateColumns: '0.8fr 1.2fr', gap: 6 }}>
            <select
              value={subChannel}
              onChange={(e) => setSubChannel(e.target.value as 'telegram' | 'email')}
              style={{ padding: '5px 6px', borderRadius: 6, border: '1px solid #cbd5e1' }}
            >
              <option value="telegram">Telegram</option>
              <option value="email">Email</option>
            </select>
            <input
              type="text"
              placeholder={subChannel === 'telegram' ? 'Telegram Chat ID' : 'Email nhận tin'}
              value={subTarget}
              onChange={(e) => setSubTarget(e.target.value)}
              required
              style={{ padding: '5px 8px', borderRadius: 6, border: '1px solid #cbd5e1' }}
            />
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1.3fr 0.7fr auto', gap: 6 }}>
            <select
              value={subWard}
              onChange={(e) => setSubWard(e.target.value)}
              style={{ padding: '5px 6px', borderRadius: 6, border: '1px solid #cbd5e1' }}
            >
              <option value="ALL">Toàn TP. Đà Lạt</option>
              {wardOpts.map((w) => (
                <option key={w.ward_id} value={w.ward_id}>
                  {w.ward_name}
                </option>
              ))}
            </select>
            <select
              value={subMinLvl}
              onChange={(e) => setSubMinLvl(Number(e.target.value))}
              style={{ padding: '5px 6px', borderRadius: 6, border: '1px solid #cbd5e1' }}
            >
              <option value={3}>≥ Cấp III</option>
              <option value={4}>≥ Cấp IV</option>
              <option value={5}>Cấp V</option>
            </select>
            <button
              type="submit"
              className="btn-solid"
              style={{ flex: 'none', background: '#0f172a', color: '#fff', padding: '5px 10px' }}
              title="Thêm người nhận cảnh báo"
            >
              <Plus size={14} />
            </button>
          </div>
        </form>

        {subs.map((s) => (
          <div
            key={s.id}
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              border: '1px solid #e2e8f0',
              borderRadius: 7,
              padding: '6px 8px',
              marginBottom: 5,
              fontSize: 11,
            }}
          >
            <div>
              <strong>{s.subscriber_name}</strong> ({s.channel.toUpperCase()}: {s.target})
              <div style={{ color: '#64748b' }}>
                Vùng: {s.ward_ids.map(wardLabel).join(', ')} · Từ Cấp {s.min_risk_level}
              </div>
            </div>
            <button
              type="button"
              onClick={() => handleDeleteSub(s.id)}
              style={{ border: 'none', background: 'transparent', color: '#dc2626', cursor: 'pointer' }}
              title="Xóa đăng ký"
            >
              <Trash2 size={14} />
            </button>
          </div>
        ))}
      </div>

      <div style={{ fontSize: 12, fontWeight: 700, color: '#334155', marginBottom: 6 }}>
        Nhật ký cảnh báo trong DB ({history.length})
      </div>
      {history.length === 0 ? (
        <div style={{ fontSize: 12, color: '#64748b' }}>Chưa có nhật ký gửi cảnh báo.</div>
      ) : (
        history.slice(0, 6).map((item, idx) => (
          <div
            key={idx}
            style={{
              border: '1px solid #e2e8f0',
              borderRadius: 8,
              padding: '7px 9px',
              marginBottom: 6,
              fontSize: 11.5,
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', fontWeight: 700 }}>
              <span>{item.forecast_date} (D+{item.lead_days})</span>
              <span style={{ color: item.dry_run ? '#0284c7' : '#dc2626' }}>
                {item.dry_run ? 'DRY-RUN' : 'LIVE'}
              </span>
            </div>
            <div style={{ color: '#475569', marginTop: 2 }}>{item.subject}</div>
            <div style={{ color: '#94a3b8', fontSize: 10.5, marginTop: 2 }}>{item.timestamp_ict}</div>
          </div>
        ))
      )}
    </div>
  );
};
