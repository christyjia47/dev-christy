import { FormEvent, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import { Interview, Project } from '../types'
import Modal from '../components/Modal'

const STATUS_LABEL: Record<string, string> = {
  draft: '待开始', live: '进行中', paused: '已暂停', done: '已结束',
}

export default function ProjectDetailPage() {
  const { pid } = useParams()
  const nav = useNavigate()
  const [project, setProject] = useState<Project | null>(null)
  const [showEdit, setShowEdit] = useState(false)
  const [showCreate, setShowCreate] = useState(false)
  const [error, setError] = useState('')

  const load = () => api.get<Project>(`/api/projects/${pid}`).then(setProject).catch(e => setError(e.message))
  useEffect(() => { load() }, [pid])

  if (!project) return <div className="page">{error ? <div className="error-banner">{error}</div> : '加载中…'}</div>

  const onEdit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const fd = new FormData(e.currentTarget)
    await api.put(`/api/projects/${pid}`, {
      name: fd.get('name'), client_name: fd.get('client_name'),
      industry: fd.get('industry'), background: fd.get('background'),
    })
    setShowEdit(false); load()
  }

  const onCreateInterview = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const fd = new FormData(e.currentTarget)
    try {
      const itv = await api.post<Interview>(`/api/projects/${pid}/interviews`, {
        title: fd.get('title'), objective: fd.get('objective'),
        interviewee_name: fd.get('interviewee_name'),
        interviewee_title: fd.get('interviewee_title'),
        interviewee_role: fd.get('interviewee_role'),
        planned_minutes: Number(fd.get('planned_minutes') || 0),
        language: fd.get('language'), extra_context: fd.get('extra_context'),
      })
      nav(`/interviews/${itv.id}/setup`)
    } catch (err: any) { setError(err.message) }
  }

  const onDeleteInterview = async (itv: Interview) => {
    if (!confirm(`确认删除访谈「${itv.title}」及其全部记录？`)) return
    await api.del(`/api/interviews/${itv.id}`)
    load()
  }

  const linkFor = (itv: Interview) =>
    itv.status === 'done' ? `/interviews/${itv.id}/summary`
      : itv.status === 'draft' ? `/interviews/${itv.id}/setup`
        : `/interviews/${itv.id}/live`

  return (
    <div className="page">
      <div className="muted" style={{ marginBottom: 10 }}>
        <Link to="/">项目</Link> / {project.name}
      </div>
      {error && <div className="error-banner">{error}</div>}
      <div className="card" style={{ marginBottom: 18 }}>
        <div style={{ display: 'flex', alignItems: 'flex-start' }}>
          <div>
            <h1>{project.name}</h1>
            <div className="muted">客户：{project.client_name}{project.industry ? ` ・ 行业：${project.industry}` : ''}</div>
            {project.background && <p style={{ marginBottom: 0, whiteSpace: 'pre-wrap' }}>{project.background}</p>}
          </div>
          <div style={{ flex: 1 }} />
          <button className="btn" onClick={() => setShowEdit(true)}>编辑客户信息</button>
        </div>
      </div>

      <div style={{ display: 'flex', alignItems: 'center', marginBottom: 12 }}>
        <h2>访谈列表</h2>
        <div style={{ flex: 1 }} />
        <button className="btn primary" onClick={() => setShowCreate(true)}>＋ 创建访谈</button>
      </div>
      <div className="card" style={{ padding: 0 }}>
        {!project.interviews?.length ? (
          <div className="empty">还没有访谈，点击「创建访谈」开始准备。</div>
        ) : (
          <table className="list">
            <thead><tr><th>访谈标题</th><th>受访者</th><th>状态</th><th>预计时长</th><th>创建时间</th><th style={{ width: 90 }}></th></tr></thead>
            <tbody>
              {project.interviews.map(itv => (
                <tr key={itv.id}>
                  <td><Link to={linkFor(itv)} style={{ fontWeight: 600 }}>{itv.title}</Link></td>
                  <td>{itv.interviewee_name || '—'}{itv.interviewee_title ? `（${itv.interviewee_title}）` : ''}</td>
                  <td><span className={`tag status-${itv.status === 'done' ? 'answered' : itv.status === 'draft' ? 'unanswered' : 'partial'}`}>{STATUS_LABEL[itv.status]}</span></td>
                  <td>{itv.planned_minutes ? `${itv.planned_minutes} 分钟` : '—'}</td>
                  <td className="muted">{new Date(itv.created_at * 1000).toLocaleString('zh-CN')}</td>
                  <td><button className="btn small danger" onClick={() => onDeleteInterview(itv)}>删除</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {showEdit && (
        <Modal title="编辑客户信息" onClose={() => setShowEdit(false)}>
          <form onSubmit={onEdit}>
            <div className="field"><label>项目名称<span className="req">*</span></label>
              <input name="name" required defaultValue={project.name} /></div>
            <div className="field"><label>客户名称<span className="req">*</span></label>
              <input name="client_name" required defaultValue={project.client_name} /></div>
            <div className="field"><label>行业</label>
              <input name="industry" defaultValue={project.industry} /></div>
            <div className="field"><label>项目背景</label>
              <textarea name="background" defaultValue={project.background} /></div>
            <div className="modal-actions">
              <button type="button" className="btn" onClick={() => setShowEdit(false)}>取消</button>
              <button type="submit" className="btn primary">保存</button>
            </div>
          </form>
        </Modal>
      )}

      {showCreate && (
        <Modal title="创建访谈" onClose={() => setShowCreate(false)}>
          <form onSubmit={onCreateInterview}>
            <div className="field"><label>访谈标题<span className="req">*</span></label>
              <input name="title" required placeholder="如：与销售总监的渠道现状访谈" /></div>
            <div className="field"><label>访谈目标<span className="req">*</span></label>
              <textarea name="objective" required placeholder="本次访谈想要弄清楚什么？（用于 AI 生成大纲和实时归档）" /></div>
            <div className="form-grid">
              <div className="field"><label>受访者姓名</label><input name="interviewee_name" /></div>
              <div className="field"><label>受访者职位</label><input name="interviewee_title" /></div>
              <div className="field"><label>在项目中的角色</label><input name="interviewee_role" placeholder="如：关键信息人 / 决策者" /></div>
              <div className="field"><label>预计时长（分钟）</label><input name="planned_minutes" type="number" min={0} placeholder="60" /></div>
              <div className="field"><label>访谈语言</label>
                <select name="language" defaultValue="zh-CN">
                  <option value="zh-CN">中文（普通话）</option>
                  <option value="en-US">English (US)</option>
                </select>
              </div>
            </div>
            <div className="field"><label>补充背景（可含预设问题）</label>
              <textarea name="extra_context" placeholder="事先确定要问的问题、注意事项等，AI 生成大纲时会纳入" /></div>
            <div className="modal-actions">
              <button type="button" className="btn" onClick={() => setShowCreate(false)}>取消</button>
              <button type="submit" className="btn primary">创建并配置大纲</button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  )
}
