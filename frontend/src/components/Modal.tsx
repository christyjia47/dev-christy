import { ReactNode } from 'react'

export default function Modal({ title, children, onClose }: {
  title: string
  children: ReactNode
  onClose: () => void
}) {
  return (
    <div className="modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
      <div className="modal">
        <h2>{title}</h2>
        {children}
      </div>
    </div>
  )
}
