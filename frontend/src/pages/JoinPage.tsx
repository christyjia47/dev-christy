import { useEffect, useRef, useState } from 'react'
import { useParams } from 'react-router-dom'
import { api } from '../api'
import { Interview, Utterance } from '../types'
import { InterviewSocket } from '../ws'
import { SpeechCapture, speechSupported } from '../speech'

/** Interviewee-side page: mic + own transcript view only. */
export default function JoinPage() {
  const { iid } = useParams()
  const [itv, setItv] = useState<Interview | null>(null)
  const [micOn, setMicOn] = useState(false)
  const [status, setStatus] = useState('')
  const [wsOk, setWsOk] = useState(false)
  const [recent, setRecent] = useState<Utterance[]>([])
  const [ended, setEnded] = useState(false)
  const sockRef = useRef<InterviewSocket | null>(null)
  const speechRef = useRef<SpeechCapture | null>(null)

  useEffect(() => {
    api.get<Interview>(`/api/interviews/${iid}`).then(i => {
      setItv(i)
      if (i.status === 'done') setEnded(true)
    }).catch(() => setStatus('访谈不存在'))
    const sock = new InterviewSocket(iid!, 'client', '受访者')
    sockRef.current = sock
    sock.onOpen = () => setWsOk(true)
    sock.onClose = () => setWsOk(false)
    sock.onMessage = (msg: any) => {
      if (msg.type === 'transcript' && msg.utterance.role === 'client') {
        setRecent(r => [...r.slice(-6), msg.utterance])
      } else if (msg.type === 'interview_ended') {
        setEnded(true)
        speechRef.current?.stop()
        setMicOn(false)
      }
    }
    return () => { speechRef.current?.stop(); sock.close() }
  }, [iid])

  const toggle = () => {
    if (micOn) {
      speechRef.current?.stop()
      setMicOn(false)
      return
    }
    const cap = new SpeechCapture(itv?.language || 'zh-CN',
      (text, isFinal) => sockRef.current?.send({ type: 'utterance', role: 'client', text, is_final: isFinal }),
      (s, detail) => { setStatus(detail || ''); if (s === 'error') setMicOn(false) })
    speechRef.current = cap
    cap.start()
    setMicOn(true)
  }

  return (
    <div className="join-page">
      <h1>🎙️ {itv?.title || '访谈'}</h1>
      <div className="muted">
        {ended ? '访谈已结束，感谢您的参与！' : '点击下方按钮开启麦克风，您的发言会实时转录给顾问。'}
      </div>
      {!speechSupported && <div className="error-banner">当前浏览器不支持语音识别，请使用 Chrome 或 Edge。</div>}
      {!ended && (
        <button className={`mic-circle ${micOn ? 'on' : ''}`} onClick={toggle}>
          {micOn ? '🎙️' : '🔇'}
        </button>
      )}
      <div className="muted" style={{ fontSize: 13 }}>
        <span className={`dot ${wsOk ? 'on' : 'off'}`} />{wsOk ? '已连接' : '连接中…'}
        {micOn && <span style={{ marginLeft: 12 }}><span className="dot rec" />正在聆听</span>}
      </div>
      {status && <div className="error-banner">{status}</div>}
      <div style={{ maxWidth: 480, width: '100%' }}>
        {recent.map(u => (
          <div key={u.id} className="utt client">
            <span className="who">我</span><span>{u.text}</span>
          </div>
        ))}
      </div>
    </div>
  )
}
