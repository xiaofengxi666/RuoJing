import type { ShieldFeedback } from '../../pixel-effects'

export default function ShieldFeedbackSettings({ value, onChange, busy }: {
  value: ShieldFeedback; onChange: (next: ShieldFeedback) => void; busy: boolean
}) {
  return <fieldset className="pfx-settings pfx-shield-settings" disabled={busy}><legend>游戏反馈</legend>
    <label className="pfx-setting-row">触发事件<select value={value.event} onChange={e => onChange({ ...value, event: e.target.value as ShieldFeedback['event'] })}>
      <option value="shield_hit">护盾受击</option><option value="wave_blocked">格挡海浪</option></select></label>
    <label className="pfx-setting-row">角色挂点<select value={value.attachment} onChange={e => onChange({ ...value, attachment: e.target.value as ShieldFeedback['attachment'] })}>
      <option value="Chest">胸前</option><option value="ShieldHand">持盾手</option></select></label>
    <label className="pfx-setting-row">受击音色<select value={value.sound} onChange={e => onChange({ ...value, sound: e.target.value as ShieldFeedback['sound'] })}>
      <option value="crystal">晶体</option><option value="metal">金属</option><option value="silent">静音</option></select></label>
    <label className="pfx-setting-row">音量<input aria-label="音量" disabled={value.sound === 'silent'} type="range" min={-40} max={0} step={1} value={value.volume_db} onChange={e => onChange({ ...value, volume_db: +e.target.value })}/><output>{value.volume_db} dB</output></label>
    <label className="pfx-setting-row">镜头震幅<input aria-label="镜头震幅" type="range" min={0} max={0.25} step={0.01} value={value.camera_shake} onChange={e => onChange({ ...value, camera_shake: +e.target.value })}/><output>{value.camera_shake.toFixed(2)} m</output></label>
  </fieldset>
}
