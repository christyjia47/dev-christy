export interface Project {
  id: string
  name: string
  client_name: string
  industry: string
  background: string
  created_at: number
  last_interview_at?: number | null
  interview_count?: number
  interviews?: Interview[]
}

export interface Interview {
  id: string
  project_id: string
  title: string
  objective: string
  interviewee_name: string
  interviewee_title: string
  interviewee_role: string
  planned_minutes: number
  language: string
  extra_context: string
  status: 'draft' | 'live' | 'paused' | 'done'
  started_at: number | null
  ended_at: number | null
  created_at: number
  project?: Project
}

export type QStatus = 'unanswered' | 'partial' | 'answered' | 'skipped'

export interface Question {
  id: string
  interview_id?: string
  parent_id: string | null
  order_idx: number
  text: string
  must_ask: number | boolean
  priority: number
  status: QStatus
  answer: string
  is_new: number | boolean
  evidence?: string[]
}

export type SpeakerRole = 'consultant' | 'client' | 'unknown'

export interface Utterance {
  id: string
  interview_id: string
  role: SpeakerRole
  speaker_name: string
  speaker_label?: string
  text: string
  ts: number
  seq: number
}

export interface Note {
  id: string
  interview_id: string
  question_id: string | null
  text: string
  created_at: number
}

export interface Stats {
  total: number
  answered: number
  covered: number
  must_total: number
  must_answered: number
  must_covered: number
  new_questions: number
  planned_minutes: number
  started_at: number | null
}

export interface Recommendation extends Question {
  score: number
  reason: string
}

export interface LiveState {
  questions: Question[]
  stats: Stats
  recommendations: Recommendation[]
  current_topic_qid: string | null
  speaker_roles?: Record<string, 'consultant' | 'client'>
  interview_status: string
}
