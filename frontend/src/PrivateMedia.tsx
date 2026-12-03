import { useState } from 'react'
import type { ComponentProps } from 'react'
import { Download } from 'lucide-react'
import { getMediaTicket } from './services/api'
import { useMediaUrl } from './services/useMediaUrl'

export function PrivateVideo({ path, ...props }: { path?: string } & Omit<ComponentProps<'video'>, 'src'>) {
  const { url, error, retry } = useMediaUrl(path)
  const [failedUrl, setFailedUrl] = useState<string>()
  return <>
    <video {...props} src={url} onError={() => setFailedUrl(url)} />
    {(error || url && failedUrl === url) && <button className="p-2 text-sm text-red-300" onClick={retry}>Reload preview</button>}
  </>
}

export function PrivateDownload({ path, className, children }: { path: string; className?: string; children: React.ReactNode }) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  async function download() {
    setBusy(true)
    setFailed(false)
    try {
      const url = await getMediaTicket(path)
      const link = document.createElement('a')
      link.href = url
      link.download = ''
      link.referrerPolicy = 'no-referrer'
      document.body.append(link)
      link.click()
      link.remove()
    } catch {
      setFailed(true)
    } finally {
      setBusy(false)
    }
  }
  return <button type="button" className={className} disabled={busy} onClick={() => void download()}>
    <Download size={15} />{busy ? 'Preparing…' : failed ? 'Retry download' : children}
  </button>
}
