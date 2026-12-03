import { useEffect, useState } from 'react'
import { getMediaTicket } from './api'

export function useMediaUrl(path?: string) {
  const [request, setRequest] = useState(0)
  const [result, setResult] = useState<{ path: string; request: number; url?: string; error?: string }>()
  const current = result?.path === path && result?.request === request ? result : undefined
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    void getMediaTicket(path, controller.signal).then(url => {
      if (!controller.signal.aborted) setResult({ path, request, url })
    }).catch(() => {
      if (!controller.signal.aborted) setResult({ path, request, error: 'Could not open private media.' })
    })
    return () => controller.abort()
  }, [path, request])
  return { url: current?.url, error: current?.error, retry: () => setRequest(value => value + 1) }
}
