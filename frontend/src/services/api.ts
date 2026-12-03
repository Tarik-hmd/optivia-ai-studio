import axios from 'axios'
import { supabase } from './auth'

const API_URL = (import.meta.env.VITE_OPTIVIA_API_URL || 'http://127.0.0.1:8000').replace(/\/$/, '')
export const api = axios.create({ baseURL: API_URL, allowAbsoluteUrls: false })
api.interceptors.request.use(async config => {
  if (config.url === '/health') return config
  const { data } = await supabase?.auth.getSession() ?? { data: { session: null } }
  if (!data.session) throw new Error('Sign in to continue.')
  config.headers.set('Authorization', 'Bearer ' + data.session.access_token)
  return config
})

export async function getMediaTicket(path: string, signal?: AbortSignal): Promise<string> {
  const { data } = await api.post<{ url: string }>('/media/ticket', { path }, { signal })
  return API_URL + data.url
}

export type SourceLanguage = 'auto' | 'en' | 'fr' | 'es' | 'ar' | 'de'

export type ProcessingMode = 'keywords' | 'ai'

export interface Caption { start: number; end: number; text: string; words?: {start:number; end:number; text:string}[] }

export interface Clip {
  editor_url?: string
  clip_index?: number
  captions?: Caption[]
  text: string
  start: number
  end: number
  duration: number
  score: number
  word_count: number
  download_url: string
}

export interface ProcessingResult {
  job_id: string
  source_title?: string
  transcription: {
    text: string
    language?: string
  }
  clips: Clip[]
}

export async function checkHealth(): Promise<boolean> {
  try {
    const response = await api.get('/health', {
      timeout: 3000,
    })
    return response.data.status === 'ok'
  } catch {
    return false
  }
}

export type CropMode = 'center' | 'smart' | 'tracking'
export type Quality = 'fast' | 'quality'
export interface JobProgress { status: string; stage: string; progress: number; eta_seconds?: number | null; completed?: number; total?: number; timings?: Record<string, number>; result?: ProcessingResult; error?: string }

export class JobCancelledError extends Error {}

export async function cancelProcessing(jobId: string) {
  await api.post('/jobs/' + jobId + '/cancel')
}

async function waitForJob(jobId: string, onProgress: (progress: JobProgress) => void, signal?: AbortSignal): Promise<ProcessingResult> {
  for (;;) {
    const { data } = await api.get<JobProgress>('/jobs/' + jobId, { timeout: 15000, signal })
    onProgress(data)
    if (data.status === 'completed' && data.result) return data.result
    if (data.status === 'cancelled') throw new JobCancelledError('Processing cancelled.')
    if (data.status === 'failed') throw new Error(data.error || 'Processing failed')
    await new Promise(resolve => setTimeout(resolve, 1000))
  }
}

export async function processVideo(
  file: File,
  mode: ProcessingMode,
  language: SourceLanguage = 'auto',
  quality: Quality = 'fast',
  onProgress: (progress: JobProgress) => void = () => {},
  cropMode: CropMode = 'center', resolution = 'original', signal?: AbortSignal, onAccepted?: (jobId: string) => void
): Promise<ProcessingResult> {
  const formData = new FormData()

  formData.append('file', file)
  formData.append('mode', mode)
  formData.append('language', language)

  formData.append('quality', quality)
  formData.append('crop_mode', cropMode)
  formData.append('resolution', resolution)
  const response = await api.post<{job_id: string}>('/jobs', formData, {
    signal,
    onUploadProgress: e => onProgress({status:'uploading',stage:'uploading',progress:e.total ? Math.round(5*e.loaded/e.total) : 0})
  })
  onAccepted?.(response.data.job_id)
  return waitForJob(response.data.job_id, onProgress, signal)
}

export async function processUrl(url: string, mode: ProcessingMode, language: SourceLanguage, quality: Quality, onProgress: (progress: JobProgress) => void, cropMode: CropMode, resolution = 'original', signal?: AbortSignal, onAccepted?: (jobId: string) => void): Promise<ProcessingResult> {
  const form = new FormData()
  Object.entries({url, mode, language, quality, crop_mode: cropMode, resolution}).forEach(([key,value]) => form.append(key,value))
  const response = await api.post<{job_id:string}>('/jobs/url', form, { signal })
  onAccepted?.(response.data.job_id)
  return waitForJob(response.data.job_id, onProgress, signal)
}
