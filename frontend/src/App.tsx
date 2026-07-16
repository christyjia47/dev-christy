import { useEffect, useState } from 'react'
import { Link, Outlet } from 'react-router-dom'
import { api } from './api'

export default function App() {
  const [mode, setMode] = useState<string>('')
  useEffect(() => {
    api.get<{ llm_mode: string; model: string | null }>('/api/config')
      .then(c => setMode(c.llm_mode === 'mock' ? '离线演示模式 (Mock LLM)' : `LLM: ${c.model}`))
      .catch(() => {})
  }, [])
  return (
    <>
      <div className="topbar">
        <Link to="/" className="brand">🎙️ Interview <span>Assistant</span></Link>
        <div className="spacer" />
        {mode && <span className="badge-mode">{mode}</span>}
      </div>
      <Outlet />
    </>
  )
}
