/** Interview room WebSocket with auto-reconnect. */

export class InterviewSocket {
  private ws: WebSocket | null = null
  private url: string
  private closed = false
  private queue: string[] = []
  onMessage: (msg: any) => void = () => {}
  onOpen: () => void = () => {}
  onClose: () => void = () => {}

  constructor(interviewId: string, role: 'consultant' | 'client', name: string) {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    this.url = `${proto}://${location.host}/ws/interviews/${interviewId}` +
      `?role=${role}&name=${encodeURIComponent(name || '')}`
    this.connect()
  }

  private connect() {
    if (this.closed) return
    const ws = new WebSocket(this.url)
    this.ws = ws
    ws.onopen = () => {
      for (const m of this.queue.splice(0)) ws.send(m)
      this.onOpen()
    }
    ws.onmessage = (e) => {
      try { this.onMessage(JSON.parse(e.data)) } catch { /* ignore */ }
    }
    ws.onclose = () => {
      this.onClose()
      if (!this.closed) setTimeout(() => this.connect(), 1500)
    }
    ws.onerror = () => ws.close()
  }

  send(msg: object) {
    const data = JSON.stringify(msg)
    if (this.ws && this.ws.readyState === WebSocket.OPEN) this.ws.send(data)
    else this.queue.push(data)
  }

  close() {
    this.closed = true
    this.ws?.close()
  }

  get connected() { return this.ws?.readyState === WebSocket.OPEN }
}
