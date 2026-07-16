import { FormEvent, useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api'
import { Project } from '../types'
import Modal from '../components/Modal'

export default function ProjectsPage() {
  const [projects, setProjects] = useState<Project[]>([])
  const [showCreate, setShowCreate] = useState(false)
  const [error, setError] = useState('')
  const nav = useNavigate()

  const load = () => api.get<Project[]>('/api/projects').then(setProjects).catch(e => setError(e.message))
  useEffect(() => { load() }, [])

  const onCreate = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const fd = new FormData(e.currentTarget)
    try {
      const p = await api.post<Project>('/api/projects', {
        name: fd.get('name'), client_name: fd.get('client_name'),
        industry: fd.get('industry'), background: fd.get('background'),
      })
      setShowCreate(false)
      nav(`/projects/${p.id}`)
    } catch (err: any) { setError(err.message) }
  }

  const onDelete = async (p: Project) => {
    if (!confirm(`确认删除项目「${p.name}」？该项目下的所有访谈数据也会被删除。`)) return
    await api.del(`/api/projects/${p.id}`)
    load()
  }

  return (
    <div className="page">
      <div style={{ display: 'flex', alignItems: 'center', marginBottom: 18 }}>
        <div>
          <h1>项目</h1>
          <div className="muted">管理咨询项目与访谈</div>
        </div>
        <div style={{ flex: 1 }} />
        <button className="btn primary" onClick={() => setShowCreate(true)}>＋ 创建项目</button>
      </div>
      {error && <div className="error-banner">{error}</div>}
      <div className="card" style={{ padding: 0 }}>
        {projects.length === 0 ? (
          <div className="empty">还没有项目，点击右上角「创建项目」开始。</div>
        ) : (
          <table className="list">
            <thead>
              <tr><th>项目名称</th><th>客户名称</th><th>行业</th><th>访谈数</th><th>最近访谈</th><th style={{ width: 90 }}></th></tr>
            </thead>
            <tbody>
              {projects.map(p => (
                <tr key={p.id}>
                  <td><Link to={`/projects/${p.id}`} style={{ fontWeight: 600 }}>{p.name}</Link></td>
                  <td>{p.client_name}</td>
                  <td>{p.industry || '—'}</td>
                  <td>{p.interview_count ?? 0}</td>
                  <td className="muted">{p.last_interview_at ? new Date(p.last_interview_at * 1000).toLocaleString('zh-CN') : '—'}</td>
                  <td><button className="btn small danger" onClick={() => onDelete(p)}>删除</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {showCreate && (
        <Modal title="创建项目" onClose={() => setShowCreate(false)}>
          <form onSubmit={onCreate}>
            <div className="field"><label>项目名称<span className="req">*</span></label>
              <input name="name" required placeholder="如：某消费品集团渠道战略评估" /></div>
            <div className="field"><label>客户名称<span className="req">*</span></label>
              <input name="client_name" required placeholder="如：ABC 集团" /></div>
            <div className="field"><label>行业</label>
              <input name="industry" placeholder="如：快消 / 制造 / 金融" /></div>
            <div className="field"><label>项目背景</label>
              <textarea name="background" placeholder="项目背景、研究范围、关键假设……（用于 AI 生成大纲）" /></div>
            <div className="modal-actions">
              <button type="button" className="btn" onClick={() => setShowCreate(false)}>取消</button>
              <button type="submit" className="btn primary">创建</button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  )
}
