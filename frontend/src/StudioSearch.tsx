import { useEffect, useRef, useState } from 'react'
import { Film, FolderOpen, Search, X } from 'lucide-react'
import type { Clip, ProcessingResult } from './services/api'

type Match =
  | { kind: 'Project'; name: string; job: string }
  | { kind: 'Clip'; name: string; job: string; clip: Clip }

interface Props {
  projects: { name: string; result: ProcessingResult }[]
  disabled: boolean
  onSelect: (jobId: string, clip?: Clip) => void
}

export default function StudioSearch({ projects, disabled, onSelect }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [query, setQuery] = useState('')
  const term = query.trim().toLowerCase()
  const matchingProjects: Match[] = []
  const matchingClips: Match[] = []
  for (const project of projects) {
    const job = project.result.job_id
    if (project.name.toLowerCase().includes(term)) {
      matchingProjects.push({ kind: 'Project', name: project.name, job })
    }
    if (!term) continue
    for (const clip of project.result.clips) {
      if (clip.text.toLowerCase().includes(term)) {
        matchingClips.push({ kind: 'Clip', name: project.name, job, clip })
      }
    }
  }
  const matches = term
    ? [...matchingProjects.slice(0, 6), ...matchingClips.slice(0, 8)]
    : matchingProjects.slice(0, 5)

  useEffect(() => {
    function keyboard(event: KeyboardEvent) {
      if (disabled || !(event.ctrlKey || event.metaKey) || event.altKey || event.key.toLowerCase() !== 'k') return
      event.preventDefault()
      if (dialog.current && !dialog.current.open) dialog.current.showModal()
    }
    window.addEventListener('keydown', keyboard)
    return () => window.removeEventListener('keydown', keyboard)
  }, [disabled])

  function activate(match: Match) {
    dialog.current?.close()
    onSelect(match.job, match.kind === 'Clip' ? match.clip : undefined)
  }

  return <>
    <button type="button" className="flex items-center gap-2 rounded-full border border-steel px-3 py-1 text-sm text-nardo"
      aria-label="Search projects and clips" aria-keyshortcuts="Control+k Meta+k" disabled={disabled}
      onClick={() => dialog.current?.showModal()}>
      <Search size={16} aria-hidden="true" />
      <span className="hidden sm:inline">Search</span>
      <kbd className="hidden text-xs text-muted md:inline">{navigator.platform.startsWith('Mac') ? '⌘K' : 'Ctrl+K'}</kbd>
    </button>
    <dialog ref={dialog} onClose={() => setQuery('')} aria-labelledby="studio-search-title"
      className="fixed inset-x-4 top-[15vh] mx-auto max-h-[75vh] w-[calc(100%-2rem)] max-w-lg rounded-xl border border-steel bg-graphite p-4 text-offwhite backdrop:bg-black/70">
      <h2 id="studio-search-title" className="sr-only">Search projects and clips</h2>
      <div className="flex items-center gap-3">
        <input aria-label="Search projects and clips" value={query} onChange={event => setQuery(event.target.value)}
          placeholder="Search projects, clips…"
          className="studio-input min-w-0 flex-1"
          onKeyDown={event => {
            if (event.key === 'Enter' && matches[0]) {
              event.preventDefault()
              activate(matches[0])
            }
          }} />
        <button type="button" aria-label="Close search" onClick={() => dialog.current?.close()}><X size={20} /></button>
      </div>
      {matches.length ? <ul className="mt-4 space-y-1">
        {matches.map(match => (
          <li key={match.kind === 'Clip' ? match.clip.download_url : match.job}>
            <button type="button" className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left hover:bg-carbon"
              onClick={() => activate(match)}>
              {match.kind === 'Clip' ? <Film size={18} className="shrink-0 text-nardo" /> : <FolderOpen size={18} className="shrink-0 text-nardo" />}
              <span className="min-w-0">
                <span className="block truncate">{match.kind === 'Clip' ? match.clip.text : match.name}</span>
                <span className="block truncate text-xs text-muted">{match.kind === 'Clip' ? match.name + ' · Clip' : 'Project'}</span>
              </span>
            </button>
          </li>
        ))}
      </ul> : <p role="status" className="mt-4 px-3 text-sm text-muted">{term ? 'No matching projects or clips.' : 'No projects yet.'}</p>}
    </dialog>
  </>
}
