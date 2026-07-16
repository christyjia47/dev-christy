import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, download } from '../api'
import { Interview } from '../types'
import { Markdown } from '../md'

export default function SummaryPage() {
  const { iid } = useParams()
  const [itv, setItv] = useState<Interview | null>(null)
  const [md, setMd] = useState('')
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    api.get<Interview>(`/api/interviews/${iid}`).then(setItv).catch(e => setError(e.message))
    api.get<{ content_md: string }>(`/api/interviews/${iid}/summary`)
      .then(s => setMd(s.content_md || '')).catch(() => {})
  }, [iid])

  const generate = async () => {
    if (md && !confirm('重新生成会覆盖当前总结（含手工编辑），确认继续？')) return
    setBusy(true); setError('')
    try {
      const r = await api.post<{ content_md: string }>(`/api/interviews/${iid}/summary/generate`)
      setMd(r.content_md)
    } catch (e: any) { setError(e.message) } finally { setBusy(false) }
  }

  const saveEdit = async () => {
    await api.put(`/api/interviews/${iid}/summary`, { content_md: draft })
    setMd(draft); setEditing(false)
  }

  if (!itv) return <div className="page">{error ? <div className="error-banner">{error}</div> : '加载中…'}</div>

  return (
    <div className="page">
      <div className="muted" style={{ marginBottom: 10 }}>
        <Link to="/">项目</Link> / <Link to={`/projects/${itv.project_id}`}>{itv.project?.name || '项目'}</Link> / {itv.title} / 总结
      </div>
      {error && <div className="error-banner">{error}</div>}

      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 14, flexWrap: 'wrap' }}>
        <div>
          <h1>访谈总结</h1>
          <div className="muted">
            {itv.title} ・ 受访者：{itv.interviewee_name || '—'}
            {itv.status !== 'done' && <span style={{ color: 'var(--amber)' }}> ・ 访谈尚未结束</span>}
          </div>
        </div>
        <div style={{ flex: 1 }} />
        {itv.status !== 'done' && <Link className="btn" to={`/interviews/${iid}/live`}>返回工作台</Link>}
        <button className="btn primary" onClick={generate} disabled={busy}>
          {busy ? '生成中…' : md ? '🔄 重新生成总结' : '✨ 生成访谈总结'}
        </button>
        {md && !editing && (
          <>
            <button className="btn" onClick={() => { setDraft(md); setEditing(true) }}>✏️ 编辑</button>
            <button className="btn" onClick={() => download(`/api/interviews/${iid}/summary/export.md`)}>📥 导出 Markdown</button>
          </>
        )}
      </div>

      {editing ? (
        <div className="card">
          <textarea className="md-editor" value={draft} onChange={e => setDraft(e.target.value)} />
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 10 }}>
            <button className="btn" onClick={() => setEditing(false)}>取消</button>
            <button className="btn primary" onClick={saveEdit}>保存</button>
          </div>
        </div>
      ) : md ? (
        <div className="card"><Markdown text={md} /></div>
      ) : (
        <div className="card empty">
          还没有总结。点击「生成访谈总结」，AI 将基于完整转录和已归档的问题-答案生成结构化总结。
        </div>
      )}
    </div>
  )
}
