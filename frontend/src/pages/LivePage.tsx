import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import { Interview, LiveState, Note, Question, SpeakerRole, Utterance } from '../types'
import { InterviewSocket } from '../ws'
import { AudioStreamer } from '../audio'
import { SpeechCapture, listAudioDevices, speechSupported } from '../speech'
import Modal from '../components/Modal'

function fmtClock(sec: number): string {
  const neg = sec < 0
  sec = Math.abs(Math.round(sec))
  const m = Math.floor(sec / 60), s = sec % 60
  return `${neg ? '-' : ''}${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

const ROLE_LABEL: Record<string, string> = { consultant: '顾问', client: '受访者' }

export default function LivePage() {
  const { iid } = useParams()
  const nav = useNavigate()
  const [itv, setItv] = useState<Interview | null>(null)
  const [asrProvider, setAsrProvider] = useState<string>('webspeech')
  const [state, setState] = useState<LiveState | null>(null)
  const [utterances, setUtterances] = useState<Utterance[]>([])
  const [interim, setInterim] = useState<{ role: string; speaker_label?: string; text: string } | null>(null)
  const [notes, setNotes] = useState<Note[]>([])
  const [micOn, setMicOn] = useState(false)
  const [micStatus, setMicStatus] = useState('')
  const [wsOk, setWsOk] = useState(false)
  const [now, setNow] = useState(Date.now())
  const [noteDraft, setNoteDraft] = useState('')
  const [manualQ, setManualQ] = useState('')
  const [showEnd, setShowEnd] = useState(false)
  const [showEvidence, setShowEvidence] = useState<Question | null>(null)
  const [level, setLevel] = useState(0)
  const [devices, setDevices] = useState<{ inputs: MediaDeviceInfo[]; outputs: MediaDeviceInfo[] }>({ inputs: [], outputs: [] })
  const [inputDev, setInputDev] = useState('')
  const [error, setError] = useState('')

  const sockRef = useRef<InterviewSocket | null>(null)
  const speechRef = useRef<SpeechCapture | null>(null)
  const audioRef = useRef<AudioStreamer | null>(null)
  const transcriptEndRef = useRef<HTMLDivElement>(null)

  const serverAsr = asrProvider !== 'webspeech'

  // ---------- bootstrap ----------
  useEffect(() => {
    let sock: InterviewSocket | null = null
    api.get<{ asr_provider: string }>('/api/config')
      .then(c => setAsrProvider(c.asr_provider)).catch(() => {})
    api.get<Interview>(`/api/interviews/${iid}`).then(async i => {
      setItv(i)
      if (i.status === 'draft') setItv(await api.post<Interview>(`/api/interviews/${iid}/start`))
      if (i.status === 'done') { nav(`/interviews/${iid}/summary`); return }
      api.get<Utterance[]>(`/api/interviews/${iid}/transcript`).then(setUtterances)
      api.get<Note[]>(`/api/interviews/${iid}/notes`).then(setNotes)
      sock = new InterviewSocket(iid!, 'consultant', '顾问')
      sockRef.current = sock
      sock.onOpen = () => setWsOk(true)
      sock.onClose = () => setWsOk(false)
      sock.onMessage = (msg: any) => {
        if (msg.type === 'state') {
          setState(msg)
          if (msg.speaker_roles) applySpeakerRoles(msg.speaker_roles)
        } else if (msg.type === 'transcript') {
          setUtterances(u => [...u, msg.utterance]); setInterim(null)
        } else if (msg.type === 'transcript_interim') {
          setInterim({ role: msg.role, speaker_label: msg.speaker_label, text: msg.text })
        } else if (msg.type === 'speaker_roles') {
          applySpeakerRoles(msg.speaker_roles)
        } else if (msg.type === 'asr_error') {
          setMicStatus(msg.message)
        } else if (msg.type === 'note') setNotes(n => [...n, msg.note])
        else if (msg.type === 'interview_ended') nav(`/interviews/${iid}/summary`)
      }
    }).catch(e => setError(e.message))
    listAudioDevices().then(setDevices).catch(() => {})
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => {
      clearInterval(t)
      speechRef.current?.stop()
      audioRef.current?.stop()
      sock?.close()
    }
  }, [iid])

  const applySpeakerRoles = (roles: Record<string, 'consultant' | 'client'>) => {
    setUtterances(us => us.map(u =>
      u.speaker_label && roles[u.speaker_label] && u.role !== roles[u.speaker_label]
        ? { ...u, role: roles[u.speaker_label] } : u))
  }

  // auto-scroll transcript
  useEffect(() => {
    transcriptEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [utterances.length, interim?.text])

  // ---------- mic ----------
  const toggleMic = async () => {
    if (micOn) {
      speechRef.current?.stop()
      audioRef.current?.stop()
      audioRef.current = null
      setMicOn(false); setLevel(0)
      return
    }
    setMicStatus('')
    if (serverAsr) {
      const streamer = new AudioStreamer(iid!, inputDev || undefined, {
        onStatus: (s, detail) => {
          if (s === 'error') { setMicStatus(detail || '音频链路异常'); setMicOn(false) }
          else if (s === 'ready') setMicStatus('')
          else if (s === 'connecting') setMicStatus('正在连接转写服务…')
        },
        onLevel: setLevel,
      })
      audioRef.current = streamer
      setMicOn(true)
      await streamer.start()
    } else {
      const cap = new SpeechCapture(itv?.language || 'zh-CN',
        (text, isFinal) => {
          sockRef.current?.send({ type: 'utterance', role: 'consultant', text, is_final: isFinal })
        },
        (status, detail) => {
          setMicStatus(detail || '')
          if (status === 'error') setMicOn(false)
        })
      speechRef.current = cap
      cap.start()
      setMicOn(true)
    }
  }

  // ---------- actions ----------
  const qAction = (qid: string, action: 'answered' | 'skipped' | 'unanswered') =>
    sockRef.current?.send({ type: 'question_action', question_id: qid, action })

  const cycleSpeakerRole = (u: Utterance) => {
    if (!u.speaker_label) return
    const next: SpeakerRole = u.role === 'consultant' ? 'client' : 'consultant'
    sockRef.current?.send({ type: 'set_speaker_role', speaker_label: u.speaker_label, role: next })
  }

  const addNote = () => {
    if (!noteDraft.trim()) return
    sockRef.current?.send({ type: 'note', text: noteDraft.trim() })
    setNoteDraft('')
  }

  const addManualQ = () => {
    if (!manualQ.trim()) return
    sockRef.current?.send({ type: 'add_question', text: manualQ.trim() })
    setManualQ('')
  }

  const pauseResume = async () => {
    if (!itv) return
    const action = itv.status === 'paused' ? 'resume' : 'pause'
    setItv(await api.post<Interview>(`/api/interviews/${iid}/${action}`))
  }

  const endInterview = async () => {
    speechRef.current?.stop()
    audioRef.current?.stop()
    setShowEnd(false)
    await api.post(`/api/interviews/${iid}/end`)
    nav(`/interviews/${iid}/summary`)
  }

  // ---------- derived ----------
  const stats = state?.stats
  const elapsed = itv?.started_at ? (now / 1000 - itv.started_at) : 0
  const planned = (itv?.planned_minutes || 0) * 60
  const remaining = planned > 0 ? planned - elapsed : null
  const timerDanger = remaining !== null && remaining < planned * 0.2

  const questions = state?.questions || []
  const children = useMemo(() => {
    const m = new Map<string | null, Question[]>()
    for (const q of questions) {
      const k = q.parent_id || null
      if (!m.has(k)) m.set(k, [])
      m.get(k)!.push(q)
    }
    return m
  }, [questions])
  const isSection = (q: Question) => (children.get(q.id) || []).length > 0
  const rec = state?.recommendations?.[0]
  const uttById = useMemo(() => new Map(utterances.map(u => [u.id, u])), [utterances])

  if (error) return <div className="page"><div className="error-banner">{error}</div></div>
  if (!itv) return <div className="page">加载中…</div>

  const speakerChip = (u: Utterance) => {
    const label = ROLE_LABEL[u.role] || `说话人${u.speaker_label || '?'}`
    const cls = u.role === 'consultant' ? 'consultant' : u.role === 'client' ? 'client' : 'unknown'
    return (
      <span className={`who ${cls}`}
        title={u.speaker_label ? '点击切换该说话人的角色（顾问/受访者）' : undefined}
        style={u.speaker_label ? { cursor: 'pointer' } : undefined}
        onClick={() => cycleSpeakerRole(u)}>
        {label}
      </span>
    )
  }

  const renderQuestion = (q: Question) => (
    <div key={q.id} id={`q-${q.id}`}
      className={`q-live ${state?.current_topic_qid === q.id ? 'current' : ''}`}>
      <div className="q-title">
        <span className={`tag status-${q.status}`}>
          {{ answered: '已回答', partial: '回答不足', skipped: '跳过', unanswered: '未回答' }[q.status]}
        </span>
        <span className="text">{q.text}</span>
        {!!q.must_ask && <span className="tag must">必答</span>}
        {!!q.is_new && <span className="tag new">新增</span>}
        {q.priority === 1 && <span className="tag p1">P1</span>}
      </div>
      {q.answer && <div className="answer">{q.answer}</div>}
      {(q.evidence?.length || 0) > 0 && (
        <div className="evidence">
          <a onClick={e => { e.preventDefault(); setShowEvidence(q) }} href="#">
            查看证据发言（{q.evidence!.length}）
          </a>
        </div>
      )}
      <div className="q-actions">
        {q.status !== 'answered' && (
          <button className="btn small" onClick={() => qAction(q.id, 'answered')}>✓ 已充分回答</button>
        )}
        {q.status !== 'skipped' && q.status !== 'answered' && (
          <button className="btn small ghost" onClick={() => qAction(q.id, 'skipped')}>跳过</button>
        )}
        {(q.status === 'answered' || q.status === 'skipped') && (
          <button className="btn small ghost" onClick={() => qAction(q.id, 'unanswered')}>重置状态</button>
        )}
      </div>
    </div>
  )

  return (
    <>
      <div className="live-grid">
        {/* ------- top: transcript ------- */}
        <div className="pane pane-transcript">
          <div className="pane-head">
            <h3>实时转录</h3>
            <span className="muted" style={{ fontSize: 12 }}>
              {serverAsr
                ? '单机模式：一支麦克风收录双方，AI 自动区分说话人（点击说话人标签可手动纠正）'
                : `双设备模式：受访者加入链接 ${location.origin}/join/${iid}`}
            </span>
            <div style={{ flex: 1 }} />
            {!serverAsr && (
              <button className="btn small ghost"
                onClick={() => navigator.clipboard.writeText(`${location.origin}/join/${iid}`)}>复制加入链接</button>
            )}
          </div>
          <div className="pane-body">
            {utterances.length === 0 && !interim && (
              <div className="empty" style={{ padding: '14px 0' }}>
                开启麦克风后开始实时转录{serverAsr ? '（讯飞实时转写 + 说话人分离）' : ''}。
              </div>
            )}
            {utterances.map(u => (
              <div key={u.id} className={`utt ${u.role}`}>
                {speakerChip(u)}
                <span><span className="seq">U{u.seq}</span>{u.text}</span>
              </div>
            ))}
            {interim && (
              <div className={`utt interim ${interim.role}`}>
                <span className={`who ${interim.role}`}>
                  {ROLE_LABEL[interim.role] || `说话人${interim.speaker_label || '?'}`}
                </span>
                <span>{interim.text}…</span>
              </div>
            )}
            <div ref={transcriptEndRef} />
          </div>
        </div>

        {/* ------- bottom-left: outline ------- */}
        <div className="pane">
          <div className="pane-head">
            <h3>问题大纲</h3>
            <div style={{ flex: 1 }} />
            <input value={manualQ} onChange={e => setManualQ(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && addManualQ()}
              placeholder="手工添加问题，回车确认"
              style={{ border: '1px solid var(--border)', borderRadius: 6, padding: '4px 8px', fontSize: 12, width: 220 }} />
          </div>
          <div className="pane-body">
            {(children.get(null) || []).map(top => isSection(top) ? (
              <div key={top.id}>
                <div className="q-live section-head">{top.text}</div>
                {(children.get(top.id) || []).map(renderQuestion)}
              </div>
            ) : renderQuestion(top))}
          </div>
        </div>

        {/* ------- bottom-right: copilot ------- */}
        <div className="pane">
          <div className="pane-head"><h3>AI 副驾</h3></div>
          <div className="pane-body">
            <div className="statbar">
              <div className="stat">
                <div className={`v timer ${timerDanger ? 'danger' : ''}`}>
                  {remaining !== null ? fmtClock(remaining) : fmtClock(elapsed)}
                </div>
                <div className="k">{remaining !== null ? '剩余时间' : '已进行'}</div>
              </div>
              <div className="stat"><div className="v">{stats ? `${stats.covered}/${stats.total}` : '—'}</div><div className="k">已覆盖问题</div></div>
              <div className={`stat ${stats && stats.must_answered < stats.must_total && timerDanger ? 'warn' : ''}`}>
                <div className="v">{stats ? `${stats.must_answered}/${stats.must_total}` : '—'}</div><div className="k">必答已回答</div>
              </div>
              <div className="stat"><div className="v">{stats?.new_questions ?? 0}</div><div className="k">新增问题</div></div>
            </div>

            {rec ? (
              <div className="copilot-next">
                <div className="label">建议下一题</div>
                <div className="q">{rec.text}</div>
                <div className="why">{rec.reason}</div>
                <div style={{ marginTop: 8, display: 'flex', gap: 6 }}>
                  <button className="btn small" onClick={() => {
                    document.getElementById(`q-${rec.id}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' })
                  }}>在大纲中定位</button>
                  <button className="btn small ghost" onClick={() => qAction(rec.id, 'skipped')}>跳过此题</button>
                </div>
              </div>
            ) : (
              <div className="muted" style={{ marginBottom: 12 }}>暂无推荐（所有问题已覆盖或大纲为空）。</div>
            )}

            {(state?.recommendations || []).slice(1).map(r => (
              <div key={r.id} className="copilot-alt">
                {r.text}
                <div className="why">{r.reason}</div>
              </div>
            ))}

            <div style={{ marginTop: 16 }}>
              <h3 style={{ marginBottom: 8 }}>手工笔记</h3>
              <div style={{ display: 'flex', gap: 6 }}>
                <input value={noteDraft} onChange={e => setNoteDraft(e.target.value)}
                  onKeyDown={e => e.key === 'Enter' && addNote()}
                  placeholder="记录要点，回车保存"
                  style={{ flex: 1, border: '1px solid var(--border)', borderRadius: 6, padding: '6px 10px', fontSize: 13 }} />
                <button className="btn small" onClick={addNote}>保存</button>
              </div>
              {notes.map(n => (
                <div key={n.id} style={{ fontSize: 13, padding: '6px 2px', borderBottom: '1px solid #eef0f4' }}>
                  📝 {n.text}
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* ------- bottom bar ------- */}
      <div className="bottombar">
        <button className={`btn small ${micOn ? 'green' : ''}`} onClick={toggleMic}>
          {micOn ? '🎙️ 麦克风开' : '🎙️ 开启麦克风'}
        </button>
        <div className="level-meter"><div style={{ width: `${level * 100}%` }} /></div>
        <select value={inputDev} onChange={e => setInputDev(e.target.value)} disabled={micOn}
          style={{ border: '1px solid var(--border)', borderRadius: 6, fontSize: 12, padding: '3px 6px', maxWidth: 180 }}>
          <option value="">默认麦克风</option>
          {devices.inputs.map(d => <option key={d.deviceId} value={d.deviceId}>{d.label || '麦克风'}</option>)}
        </select>
        <span className="muted">
          {serverAsr ? 'ASR：讯飞实时转写（说话人分离）' : 'ASR：浏览器识别（单说话人）'}
        </span>
        {!serverAsr && !speechSupported && <span style={{ color: 'var(--red)' }}>浏览器不支持语音识别，请用 Chrome/Edge</span>}
        {micStatus && <span style={{ color: 'var(--red)' }}>{micStatus}</span>}
        <div style={{ flex: 1 }} />
        <span><span className={`dot ${wsOk ? 'on' : 'off'}`} />房间{wsOk ? '已连接' : '连接中…'}</span>
        <span><span className={`dot ${micOn ? 'rec' : 'off'}`} />{itv.status === 'paused' ? '已暂停' : micOn ? '录制中' : '未录制'}</span>
        <button className="btn small" onClick={pauseResume}>
          {itv.status === 'paused' ? '▶ 继续访谈' : '⏸ 暂停访谈'}
        </button>
        <button className="btn small danger" onClick={() => setShowEnd(true)}>⏹ 结束访谈</button>
      </div>

      {showEnd && (
        <Modal title="结束访谈" onClose={() => setShowEnd(false)}>
          <p>结束后将停止转录，并可生成访谈总结。确认结束？</p>
          <div className="modal-actions">
            <button className="btn" onClick={() => setShowEnd(false)}>取消</button>
            <button className="btn danger" onClick={endInterview}>结束访谈</button>
          </div>
        </Modal>
      )}

      {showEvidence && (
        <Modal title={`证据发言：${showEvidence.text}`} onClose={() => setShowEvidence(null)}>
          {(showEvidence.evidence || []).map(uid => {
            const u = uttById.get(uid)
            return u ? (
              <div key={uid} className={`utt ${u.role}`}>
                <span className={`who ${u.role}`}>{ROLE_LABEL[u.role] || `说话人${u.speaker_label || '?'}`}</span>
                <span><span className="seq">U{u.seq}</span>{u.text}</span>
              </div>
            ) : null
          })}
          <div className="modal-actions">
            <button className="btn" onClick={() => setShowEvidence(null)}>关闭</button>
          </div>
        </Modal>
      )}
    </>
  )
}
