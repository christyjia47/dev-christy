/**
 * Web Speech API wrapper: continuous recognition with auto-restart.
 * Chrome/Edge implement SpeechRecognition (webkit prefix); recognition uses
 * the system default microphone.
 */

type ResultHandler = (text: string, isFinal: boolean) => void
type StatusHandler = (status: 'listening' | 'stopped' | 'error', detail?: string) => void

const SR: any =
  (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition

export const speechSupported = !!SR

export class SpeechCapture {
  private rec: any = null
  private running = false
  private lang: string
  private onResult: ResultHandler
  private onStatus: StatusHandler

  constructor(lang: string, onResult: ResultHandler, onStatus: StatusHandler) {
    this.lang = lang || 'zh-CN'
    this.onResult = onResult
    this.onStatus = onStatus
  }

  start() {
    if (!SR) {
      this.onStatus('error', '当前浏览器不支持 Web Speech API，请使用 Chrome 或 Edge')
      return
    }
    if (this.running) return
    this.running = true
    this.spawn()
  }

  private spawn() {
    const rec = new SR()
    this.rec = rec
    rec.lang = this.lang
    rec.continuous = true
    rec.interimResults = true
    rec.onresult = (e: any) => {
      let interim = ''
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i]
        const text = r[0].transcript.trim()
        if (!text) continue
        if (r.isFinal) this.onResult(text, true)
        else interim += text
      }
      if (interim) this.onResult(interim, false)
    }
    rec.onerror = (e: any) => {
      if (e.error === 'not-allowed' || e.error === 'service-not-allowed') {
        this.running = false
        this.onStatus('error', '麦克风权限被拒绝，请在浏览器地址栏允许麦克风访问')
      }
      // 'no-speech' / 'network' / 'aborted': onend fires next and we restart
    }
    rec.onend = () => {
      // Chrome stops recognition periodically; restart while we're supposed to run
      if (this.running) {
        setTimeout(() => { if (this.running) this.spawn() }, 250)
      } else {
        this.onStatus('stopped')
      }
    }
    try {
      rec.start()
      this.onStatus('listening')
    } catch {
      // start() throws if called while already started; retry shortly
      setTimeout(() => { if (this.running) this.spawn() }, 500)
    }
  }

  stop() {
    this.running = false
    try { this.rec?.stop() } catch { /* ignore */ }
    this.onStatus('stopped')
  }

  get isRunning() { return this.running }
}

/** Enumerate audio devices for the device pickers (labels need mic permission). */
export async function listAudioDevices(): Promise<{ inputs: MediaDeviceInfo[]; outputs: MediaDeviceInfo[] }> {
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    stream.getTracks().forEach(t => t.stop())
  } catch { /* proceed without labels */ }
  const devices = await navigator.mediaDevices.enumerateDevices()
  return {
    inputs: devices.filter(d => d.kind === 'audioinput'),
    outputs: devices.filter(d => d.kind === 'audiooutput'),
  }
}

/** Mic level meter: returns a stop function. onLevel receives 0..1. */
export async function startLevelMeter(
  deviceId: string | undefined,
  onLevel: (v: number) => void,
): Promise<() => void> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: deviceId ? { deviceId: { exact: deviceId } } : true,
  })
  const ctx = new AudioContext()
  const src = ctx.createMediaStreamSource(stream)
  const analyser = ctx.createAnalyser()
  analyser.fftSize = 256
  src.connect(analyser)
  const buf = new Uint8Array(analyser.frequencyBinCount)
  let raf = 0
  const tick = () => {
    analyser.getByteTimeDomainData(buf)
    let sum = 0
    for (let i = 0; i < buf.length; i++) {
      const v = (buf[i] - 128) / 128
      sum += v * v
    }
    onLevel(Math.min(1, Math.sqrt(sum / buf.length) * 3))
    raf = requestAnimationFrame(tick)
  }
  tick()
  return () => {
    cancelAnimationFrame(raf)
    stream.getTracks().forEach(t => t.stop())
    ctx.close()
  }
}
