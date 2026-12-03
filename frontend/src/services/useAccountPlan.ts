import { useEffect, useState } from 'react'
import { api } from './api'

export function useAccountPlan() {
  const [plan, setPlan] = useState<'free' | 'pro' | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    void api.get<{ plan: 'free' | 'pro' }>('/account/plan', { signal: controller.signal }).then(({ data }) => {
      if (!controller.signal.aborted) setPlan(data.plan)
    }).catch(() => undefined)
    return () => controller.abort()
  }, [])

  return plan
}
