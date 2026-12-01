import axios from 'axios'

export const API_URL = 'http://127.0.0.1:8000'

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
    const response = await axios.get(`${API_URL}/health`, {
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

export async function processVideo(
  file: File,
  mode: ProcessingMode,
  language: SourceLanguage = 'auto',
  quality: Quality = 'fast',
  onProgress: (progress: JobProgress) => void = () => {},
  cropMode: CropMode = 'center', resolution = 'original'
): Promise<ProcessingResult> {
  const formData = new FormData()

  formData.append('file', file)
  formData.append('mode', mode)
  formData.append('language', language)

  formData.append('quality', quality)
  formData.append('crop_mode', cropMode)
  formData.append('resolution', resolution)
  const response = await axios.post<{job_id: string}>(`${API_URL}/jobs`, formData, {
    onUploadProgress: e => onProgress({status:'uploading',stage:'uploading',progress:e.total ? Math.round(5*e.loaded/e.total) : 0})
  })
  for (;;) {
    const {data} = await axios.get<JobProgress>(`${API_URL}/jobs/${response.data.job_id}`, {timeout: 15000})
    onProgress(data)
    if (data.status === 'completed' && data.result) return data.result
    if (data.status === 'failed') throw new Error(data.error || 'Processing failed')
    await new Promise(resolve => setTimeout(resolve, 1000))
  }
}

export function getClipUrl(path: string): string {
  return `${API_URL}${path}`
}

export async function processUrl(url: string, mode: ProcessingMode, language: SourceLanguage, quality: Quality, onProgress: (progress: JobProgress) => void, cropMode: CropMode, resolution = 'original'): Promise<ProcessingResult> {
  const form = new FormData()
  Object.entries({url, mode, language, quality, crop_mode: cropMode, resolution}).forEach(([key,value]) => form.append(key,value))
  const response = await axios.post<{job_id:string}>(`${API_URL}/jobs/url`, form)
  for (;;) {
    const {data} = await axios.get<JobProgress>(`${API_URL}/jobs/${response.data.job_id}`, {timeout:15000})
    onProgress(data)
    if (data.status === 'completed' && data.result) return data.result
    if (data.status === 'failed') throw new Error(data.error || 'URL import failed')
    await new Promise(resolve => setTimeout(resolve,1000))
  }
}
