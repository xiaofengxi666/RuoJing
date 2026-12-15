type Props = {
  homeRequest?: string
  value: string
  onChange: (value: string) => void
  disabled: boolean
  live?: boolean
}

export default function TemplateChanges({ homeRequest, value, onChange, disabled, live }: Props) {
  return <>
    <label>
      {!live && '其他改造要求'}
      <textarea aria-label={live ? 'AI 改造要求' : '其他改造要求'} rows={3} value={value} maxLength={2000}
        disabled={disabled} onChange={event => onChange(event.target.value)}
        placeholder={live ? '例如，增加第二关，保留这一关的玩法。' : '例如，把场景改为太空站，保留原有操作方式。'} />
    </label>
    {homeRequest && !value.trim() && (homeRequest.length <= 2000
      ? <button type="button" className="text-button use-home-request" disabled={disabled}
          onClick={() => onChange(homeRequest)}>带入首页需求</button>
      : <small className="muted">首页需求超过 2000 字，请在这里填写精简版。</small>)}
    {live && <small>保存时只写入草稿，发送后才会开始制作。</small>}
  </>
}
