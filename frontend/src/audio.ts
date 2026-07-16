/**
 * Single-mic audio capture: AudioWorklet grabs mic audio, downmixes to mono,
 * and posts 16k/16bit PCM frames (1280 bytes / 40ms) which we stream to the
 * backend over a dedicated WebSocket (/ws/audio/:iid). Server-side ASR
 * (iFlytek RTASR) does transcription + speaker diarization.
 */

const WORKLET_CODE = `
class PCMCapture extends AudioWorkletProcessor {
  constructor() {
    super()
    this.buf = []
    this.bufLen = 0
    this.FRAME = 640 // samples: 40ms @ 16k
  }
  process(inputs) {
    const ch = inputs[0]
    if (!ch || !ch[0]) return true
    // downmix channels
    const n = ch[0].length
    const mono = new Float32Array(n)
    for (let c = 0; c < ch.length; c++) {
      for (let i = 0; i < n; i++) mono[i] += ch[c][i] / ch.length
    }
    this.buf.push(mono)
    this.bufLen += n
    while (this.bufLen >= this.FRAME) {
      const frame = new Float32Array(this.FRAME)
      let filled = 0
      while (filled < this.FRAME) {
        const head = this.buf[0]
        const take = Math.min(head.length, this.FRAME - filled)
        frame.set(head.subarray(0, take), filled)
        filled += take
        if (take === head.length) this.buf.shift()
        else this.buf[0] = head.subarray(take)
      }
      this.bufLen -= this.FRAME
      const pcm = new Int16Array(this.FRAME)
      for (let i = 0; i < this.FRAME; i++) {
        const s = Math.max(-1, Math.min(1, frame[i]))
        pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff
      }
      this.port.postMessage(pcm.buffer, [pcm.buffer])
    }
    return true
  }
}
registerProcessor('pcm-capture', PCMCapture)
`

export interface AudioStreamHandlers {
  onStatus: (status: 'connecting' | 'ready' | 'stopped' | 'error', detail?: string) => void
  onLevel?: (v: number) => void
  onServerMessage?: (msg: any) => void
}

export class AudioStreamer {
  private ctx: AudioContext | null = null
  private stream: MediaStream | null = null
  private ws: WebSocket | null = null
  private node: AudioWorkletNode | null = null
  private stopped = false

  constructor(private interviewId: string, private deviceId: string | undefined,
              private handlers: AudioStreamHandlers) {}

  async start() {
    this.handlers.onStatus('connecting')
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          ...(this.deviceId ? { deviceId: { exact: this.deviceId } } : {}),
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      })
    } catch (e: any) {
      this.handlers.onStatus('error', '无法访问麦克风：' + (e?.message || e))
      return
    }

    // AudioContext at 16k lets the browser do the resampling for us
    this.ctx = new AudioContext({ sampleRate: 16000 })
    const blob = new Blob([WORKLET_CODE], { type: 'application/javascript' })
    const url = URL.createObjectURL(blob)
    try {
      await this.ctx.audioWorklet.addModule(url)
    } finally {
      URL.revokeObjectURL(url)
    }

    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    const ws = new WebSocket(`${proto}://${location.host}/ws/audio/${this.interviewId}`)
    ws.binaryType = 'arraybuffer'
    this.ws = ws

    ws.onmessage = (e) => {
      if (typeof e.data === 'string') {
        try {
          const msg = JSON.parse(e.data)
          if (msg.type === 'asr_ready') this.handlers.onStatus('ready')
          else if (msg.type === 'asr_error') this.handlers.onStatus('error', msg.message)
          this.handlers.onServerMessage?.(msg)
        } catch { /* ignore */ }
      }
    }
    ws.onclose = () => {
      if (!this.stopped) this.handlers.onStatus('error', '音频通道断开')
    }

    await new Promise<void>((resolve, reject) => {
      ws.onopen = () => resolve()
      ws.onerror = () => reject(new Error('音频通道连接失败'))
    }).catch((e) => {
      this.handlers.onStatus('error', e.message)
      this.cleanup()
    })
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return

    const src = this.ctx.createMediaStreamSource(this.stream)
    this.node = new AudioWorkletNode(this.ctx, 'pcm-capture')
    let levelCounter = 0
    this.node.port.onmessage = (e) => {
      const buf = e.data as ArrayBuffer
      if (this.ws && this.ws.readyState === WebSocket.OPEN) this.ws.send(buf)
      // cheap level meter from the PCM itself (every ~5th frame)
      if (this.handlers.onLevel && ++levelCounter % 5 === 0) {
        const pcm = new Int16Array(buf.slice(0))
        let sum = 0
        for (let i = 0; i < pcm.length; i += 4) sum += (pcm[i] / 32768) ** 2
        this.handlers.onLevel(Math.min(1, Math.sqrt(sum / (pcm.length / 4)) * 3))
      }
    }
    src.connect(this.node)
    // worklet output not connected to destination: capture only, no playback
  }

  stop() {
    this.stopped = true
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      try { this.ws.send(JSON.stringify({ type: 'stop' })) } catch { /* ignore */ }
      setTimeout(() => this.ws?.close(), 300)
    } else {
      this.ws?.close()
    }
    this.cleanup()
    this.handlers.onStatus('stopped')
    this.handlers.onLevel?.(0)
  }

  private cleanup() {
    this.node?.disconnect()
    this.node = null
    this.stream?.getTracks().forEach(t => t.stop())
    this.stream = null
    this.ctx?.close()
    this.ctx = null
  }
}
