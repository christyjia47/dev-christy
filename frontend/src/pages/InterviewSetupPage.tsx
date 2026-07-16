import { FormEvent, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, download } from '../api'
import { Interview, Question } from '../types'

let tmpCounter = 0
const tmpId = () => `tmp-${++tmpCounter}`

export default function InterviewSetupPage() {
  const { iid } = useParams()
  const nav = useNavigate()
  const [itv, setItv] = useState<Interview | null>(null)
  const [questions, setQuestions] = useState<Question[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [dirty, setDirty] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    api.get<Interview>(`/api/interviews/${iid}`).then(setItv).catch(e => setError(e.message))
    api.get<Question[]>(`/api/interviews/${iid}/questions`).then(setQuestions).catch(() => {})
  }, [iid])

  if (!itv) return <div className="page">{error ? <div className="error-banner">{error}</div> : '加载中…'}</div>

  const saveInfo = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const fd = new FormData(e.currentTarget)
    try {
      const updated = await api.put<Interview>(`/api/interviews/${iid}`, {
        title: fd.get('title'), objective: fd.get('objective'),
        interviewee_name: fd.get('interviewee_name'),
        interviewee_title: fd.get('interviewee_title'),
        interviewee_role: fd.get('interviewee_role'),
        planned_minutes: Number(fd.get('planned_minutes') || 0),
        language: fd.get('language'), extra_context: fd.get('extra_context'),
      })
      setItv(updated)
      setError('')
    } catch (err: any) { setError(err.message) }
  }

  // ---------- outline operations ----------

  const mutate = (fn: (qs: Question[]) => Question[]) => {
    setQuestions(qs => fn([...qs]))
    setDirty(true)
  }

  const generate = async () => {
    if (questions.length && !confirm('AI 生成会覆盖当前大纲，确认继续？')) return
    setBusy('AI 正在生成大纲…')
    try {
      setQuestions(await api.post<Question[]>(`/api/interviews/${iid}/questions/generate`))
      setDirty(false); setError('')
    } catch (err: any) { setError(err.message) } finally { setBusy('') }
  }

  const importFile = async (f: File) => {
    if (questions.length && !confirm('导入会覆盖当前大纲，确认继续？')) return
    setBusy('正在解析文件…')
    try {
      setQuestions(await api.upload<Question[]>(`/api/interviews/${iid}/questions/import`, f))
      setDirty(false); setError('')
    } catch (err: any) { setError(err.message) } finally { setBusy('') }
  }

  const saveOutline = async () => {
    setBusy('保存中…')
    try {
      const payload = questions.map(q => ({
        id: q.id, parent_id: q.parent_id, text: q.text,
        must_ask: !!q.must_ask, priority: q.priority, is_new: !!q.is_new,
      }))
      setQuestions(await api.put<Question[]>(`/api/interviews/${iid}/questions`, { questions: payload }))
      setDirty(false); setError('')
    } catch (err: any) { setError(err.message) } finally { setBusy('') }
    return true
  }

  const startInterview = async () => {
    if (dirty) await saveOutline()
    if (!questions.length && !confirm('大纲为空，确认直接开始访谈？')) return
    await api.post(`/api/interviews/${iid}/start`)
    nav(`/interviews/${iid}/live`)
  }

  // ordered display list: sections with their children grouped
  const ordered: Question[] = (() => {
    const tops = questions.filter(q => !q.parent_id)
    const kids = (pid: string) => questions.filter(q => q.parent_id === pid)
    const out: Question[] = []
    for (const t of tops) { out.push(t); out.push(...kids(t.id)) }
    const seen = new Set(out.map(q => q.id))
    out.push(...questions.filter(q => !seen.has(q.id)))
    return out
  })()

  const isSection = (q: Question) =>
    questions.some(x => x.parent_id === q.id) || (q as any).is_section === true

  const move = (q: Question, dir: -1 | 1) => mutate(qs => {
    const siblings = qs.filter(x => x.parent_id === q.parent_id)
    const idx = siblings.findIndex(x => x.id === q.id)
    const swap = siblings[idx + dir]
    if (!swap) return qs
    // reorder within the flat array by swapping block positions
    const flatIdx = (id: string) => qs.findIndex(x => x.id === id)
    const block = (id: string) => {
      const start = flatIdx(id)
      let end = start + 1
      while (end < qs.length && qs[end].parent_id === id) end++
      return [start, end] as const
    }
    const [as, ae] = block(q.id)
    const [bs, be] = block(swap.id)
    const a = qs.slice(as, ae), b = qs.slice(bs, be)
    if (dir === -1) return [...qs.slice(0, bs), ...a, ...b, ...qs.slice(ae)]
    return [...qs.slice(0, as), ...b, ...a, ...qs.slice(be)]
  })

  const addQuestion = (parentId: string | null) => mutate(qs => {
    const q: Question = {
      id: tmpId(), parent_id: parentId, order_idx: 0, text: '',
      must_ask: false, priority: 2, status: 'unanswered', answer: '', is_new: false,
    }
    if (parentId) {
      let insertAt = qs.findIndex(x => x.id === parentId) + 1
      while (insertAt < qs.length && qs[insertAt].parent_id === parentId) insertAt++
      qs.splice(insertAt, 0, q)
      return qs
    }
    return [...qs, q]
  })

  const addSection = () => mutate(qs => [...qs, {
    id: tmpId(), parent_id: null, order_idx: 0, text: '新分区',
    must_ask: false, priority: 2, status: 'unanswered', answer: '', is_new: false,
    is_section: true,
  } as unknown as Question])

  const remove = (q: Question) => mutate(qs => qs.filter(x => x.id !== q.id && x.parent_id !== q.id))

  const update = (id: string, patch: Partial<Question>) =>
    mutate(qs => qs.map(x => x.id === id ? { ...x, ...patch } : x))

  return (
    <div className="page">
      <div className="muted" style={{ marginBottom: 10 }}>
        <Link to="/">项目</Link> / <Link to={`/projects/${itv.project_id}`}>{itv.project?.name || '项目'}</Link> / {itv.title}
      </div>
      {error && <div className="error-banner">{error}</div>}

      <div className="card" style={{ marginBottom: 18 }}>
        <h2 style={{ marginBottom: 12 }}>访谈配置</h2>
        <form onSubmit={saveInfo}>
          <div className="form-grid">
            <div className="field"><label>访谈标题<span className="req">*</span></label>
              <input name="title" required defaultValue={itv.title} /></div>
            <div className="field"><label>预计时长（分钟）</label>
              <input name="planned_minutes" type="number" min={0} defaultValue={itv.planned_minutes || ''} /></div>
            <div className="field full"><label>访谈目标<span className="req">*</span></label>
              <textarea name="objective" required defaultValue={itv.objective} /></div>
            <div className="field"><label>受访者姓名</label>
              <input name="interviewee_name" defaultValue={itv.interviewee_name} /></div>
            <div className="field"><label>受访者职位</label>
              <input name="interviewee_title" defaultValue={itv.interviewee_title} /></div>
            <div className="field"><label>在项目中的角色</label>
              <input name="interviewee_role" defaultValue={itv.interviewee_role} /></div>
            <div className="field"><label>访谈语言</label>
              <select name="language" defaultValue={itv.language}>
                <option value="zh-CN">中文（普通话）</option>
                <option value="en-US">English (US)</option>
              </select></div>
            <div className="field full"><label>补充背景（可含预设问题）</label>
              <textarea name="extra_context" defaultValue={itv.extra_context} /></div>
          </div>
          <button type="submit" className="btn">保存访谈信息</button>
        </form>
      </div>

      <div className="card">
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12, flexWrap: 'wrap' }}>
          <h2>问题大纲</h2>
          {dirty && <span className="tag p1">未保存</span>}
          <div style={{ flex: 1 }} />
          <button className="btn" onClick={generate} disabled={!!busy}>✨ AI 生成大纲</button>
          <button className="btn" onClick={() => fileRef.current?.click()} disabled={!!busy}>📤 上传大纲</button>
          <input ref={fileRef} type="file" accept=".md,.markdown,.txt,.docx,.xlsx" hidden
            onChange={e => { const f = e.target.files?.[0]; if (f) importFile(f); e.target.value = '' }} />
          <button className="btn" onClick={() => download(`/api/interviews/${iid}/questions/export.md`)}
            disabled={!questions.length}>📥 导出 Markdown</button>
          <button className="btn" onClick={saveOutline} disabled={!!busy || !dirty}>💾 保存大纲</button>
        </div>
        {busy && <div className="muted" style={{ marginBottom: 10 }}>{busy}</div>}
        <div className="muted" style={{ fontSize: 12, marginBottom: 10 }}>
          支持 Markdown / DOCX / XLSX 上传（列表项后可标 [必答] [P1]~[P3]）。离线编辑流程：导出 → 修改 → 重新上传。
        </div>

        {ordered.length === 0 ? (
          <div className="empty">大纲为空。用「AI 生成大纲」快速起草，或「上传大纲」导入已有问题。</div>
        ) : ordered.map(q => {
          const section = isSection(q)
          return (
            <div key={q.id} className={`q-row ${section ? 'section' : q.parent_id ? 'child' : ''}`}>
              <input className="q-text" value={q.text} placeholder={section ? '分区标题' : '输入问题…'}
                onChange={e => update(q.id, { text: e.target.value })} />
              <div className="controls">
                {!section && (
                  <>
                    <span className={`must-toggle ${q.must_ask ? 'on' : ''}`}
                      onClick={() => update(q.id, { must_ask: !q.must_ask })}
                      title="标记为必答问题">必答</span>
                    <select className="pri-select" value={q.priority}
                      onChange={e => update(q.id, { priority: Number(e.target.value) })}>
                      <option value={1}>P1 高</option><option value={2}>P2 中</option><option value={3}>P3 低</option>
                    </select>
                  </>
                )}
                <button className="icon-btn" title="上移" onClick={() => move(q, -1)}>↑</button>
                <button className="icon-btn" title="下移" onClick={() => move(q, 1)}>↓</button>
                {section && <button className="icon-btn" title="在此分区添加问题" onClick={() => addQuestion(q.id)}>＋</button>}
                <button className="icon-btn" title="删除" onClick={() => remove(q)}>✕</button>
              </div>
            </div>
          )
        })}
        <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
          <button className="btn small" onClick={() => addQuestion(null)}>＋ 添加问题</button>
          <button className="btn small" onClick={addSection}>＋ 添加分区</button>
        </div>
      </div>

      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 20 }}>
        {itv.status === 'done'
          ? <Link className="btn" to={`/interviews/${iid}/summary`}>查看总结</Link>
          : <button className="btn green" style={{ fontSize: 15, padding: '10px 26px' }} onClick={startInterview}>
              🎙️ 开始访谈
            </button>}
      </div>
    </div>
  )
}
