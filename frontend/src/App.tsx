import { useEffect, useRef, useState } from 'react'
import {
  LayoutDashboard,
  FolderOpen,
  Film,
  Plus,
  UploadCloud,
  ScanLine,
  ArrowUpRight,
  Clock,
  LoaderCircle,
  CheckCircle2,
  AlertCircle,
  Sparkles,
  X,
  Menu,
  Ellipsis,
  Cpu,
  Trash2,
} from 'lucide-react'
import { motion } from 'motion/react'
import axios from 'axios'
import { PrivateDownload, PrivateVideo } from './PrivateMedia'
import Editor from './Editor'
import StudioSearch from './StudioSearch'
import { useAccountPlan } from './services/useAccountPlan'

import {
  checkHealth,
  cancelProcessing,
  JobCancelledError,
  processVideo,
  processUrl,
  api,
} from './services/api'

import type {
  Clip,
  ProcessingMode,
  SourceLanguage,
  ProcessingResult,
  Quality,
  CropMode,
  JobProgress,
} from './services/api'

type Page = 'Overview' | 'Projects' | 'My clips'

interface Project {
  name: string
  result: ProcessingResult
}

function App({ email, onLogout }: { email: string; onLogout: () => Promise<void> }) {
  const plan = useAccountPlan()
  const [sort, setSort] = useState('score')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState<Page>('Overview')
  const [online, setOnline] = useState(false)
  const [sourceUrl, setSourceUrl] = useState('')
  const [source, setSource] = useState<{ file: File; preview: string } | null>(null)
  const { file, preview } = source ?? { file: null, preview: '' }
  const [mode, setMode] =
    useState<ProcessingMode>('keywords')
  const [resolution, setResolution] = useState('original')
  const [cropMode, setCropMode] = useState<CropMode>('center')
  const [quality, setQuality] = useState<Quality>('fast')
  const [progress, setProgress] = useState<JobProgress | null>(null)
  const [processing, setProcessing] = useState(false)
  const [cancelling, setCancelling] = useState(false)
  const [jobNotice, setJobNotice] = useState('')
  const [error, setError] = useState('')
  const [dragging, setDragging] = useState(false)
  const [mobileMenu, setMobileMenu] = useState(false)
  const [projects, setProjects] = useState<Project[]>([])
  const [projectFilter, setProjectFilter] = useState('all')
  const [language, setLanguage] = useState<SourceLanguage>('auto')
  const [storageError, setStorageError] = useState('')
  const [selectedClip, setSelectedClip] =
    useState<Clip | null>(null)

  const jobRequest = useRef<AbortController | null>(null)
  const currentJob = useRef<string | null>(null)
  const cancelOnAcceptance = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    void api.get<Project[]>('/projects', { signal: controller.signal }).then(({ data }) => {
      if (!controller.signal.aborted) {
        setProjects(previous => [...previous, ...data.filter(item => !previous.some(existing => existing.result.job_id === item.result.job_id))])
      }
    }).catch(() => { if (!controller.signal.aborted) setStorageError('Could not load your account projects.') })
    return () => {
      controller.abort()
      jobRequest.current?.abort()
    }
  }, [])

  const inputRef = useRef<HTMLInputElement>(null)
  const importHeading = useRef<HTMLHeadingElement>(null)
  const pendingImportFocus = useRef(false)

  useEffect(() => {
    if (page === 'Overview' && pendingImportFocus.current) {
      pendingImportFocus.current = false
      importHeading.current?.focus()
    }
  }, [page])

  function openImport() {
    setMobileMenu(false)
    if (page === 'Overview') {
      importHeading.current?.focus()
    } else {
      pendingImportFocus.current = true
      setPage('Overview')
    }
  }

  function openProject(jobId: string, clip?: Clip) {
    setProjectFilter(jobId)
    setSearch('')
    setPage('My clips')
    setSelectedClip(clip ?? null)
  }

  useEffect(() => {
    const refresh = async () => {
      setOnline(await checkHealth())
    }

    void refresh()
    const interval = setInterval(refresh, 10000)

    return () => clearInterval(interval)
  }, [])

  const sourceRef = useRef<typeof source>(null)

  useEffect(() => () => {
    if (sourceRef.current) URL.revokeObjectURL(sourceRef.current.preview)
  }, [])

  function setFile(nextFile: File | null) {
    const current = sourceRef.current
    if ((current?.file ?? null) === nextFile) return
    const next = nextFile ? { file: nextFile, preview: URL.createObjectURL(nextFile) } : null
    if (current) URL.revokeObjectURL(current.preview)
    sourceRef.current = next
    setSource(next)
  }

  async function removeProject(id: string) {
    if (!window.confirm('Remove this project from your history?')) return
    try {
      await api.delete('/projects/' + id)
      setProjects(previous => previous.filter(p => p.result.job_id !== id))
      setProjectFilter('all')
      setSelectedClip(null)
    } catch {
      setError('Could not remove the project.')
    }
  }

  const visibleClips = projects.filter(p => projectFilter === 'all' || p.result.job_id === projectFilter).flatMap(p => p.result.clips).filter(c => c.text.toLowerCase().includes(search.toLowerCase())).sort((a,b) => sort === 'duration' ? b.duration-a.duration : sort === 'time' ? a.start-b.start : b.score-a.score)

  const allClips = projects.flatMap(
    project => project.result.clips
  )

  const totalDuration = allClips.reduce(
    (sum, clip) => sum + clip.duration,
    0
  )

  function selectFile(newFile: File) {
    setError('')

    if (!newFile.name.toLowerCase().endsWith('.mp4')) {
      setError('Please select an MP4 video.')
      return
    }

    if (newFile.size > 2048 * 1024 * 1024) {
      setError('Your video exceeds the 2 GB limit.')
      return
    }

    setSourceUrl('')
    setFile(newFile)
  }

  async function requestCancellation(jobId: string, request: AbortController) {
    try {
      await cancelProcessing(jobId)
    } catch (reason) {
      if (jobRequest.current !== request || request.signal.aborted) return
      setCancelling(false)
      if (!axios.isAxiosError(reason) || reason.response?.status !== 409) {
        setError('Could not cancel processing. Please try again.')
      }
    }
  }

  function cancelCurrentJob() {
    const request = jobRequest.current
    if (!request || cancelling) return
    if (currentJob.current) {
      setCancelling(true)
      void requestCancellation(currentJob.current, request)
    } else if (file && (progress?.progress ?? 0) < 5) {
      request.abort()
      jobRequest.current = null
      setProcessing(false)
      setJobNotice('Upload cancelled.')
    } else {
      cancelOnAcceptance.current = true
      setCancelling(true)
    }
  }

  async function generate() {
    if ((!file && !sourceUrl.trim()) || processing) return

    const request = new AbortController()
    jobRequest.current = request
    currentJob.current = null
    cancelOnAcceptance.current = false
    setCancelling(false)
    setJobNotice('')
    setProgress(null)
    function accepted(jobId: string) {
      currentJob.current = jobId
      if (cancelOnAcceptance.current) void requestCancellation(jobId, request)
    }
    setProcessing(true)
    setError('')

    try {
      const result = file ? await processVideo(file, mode, language, quality, setProgress, cropMode, resolution, request.signal, accepted) : await processUrl(sourceUrl.trim(), mode, language, quality, setProgress, cropMode, resolution, request.signal, accepted)
      if (request.signal.aborted) return

      setProjects(previous => [
        { name: result.source_title || file?.name || 'Imported video', result: { ...result, transcription: { text: "", language: result.transcription.language } } },
        ...previous.filter(project => project.result.job_id !== result.job_id),
      ])

      setFile(null)
      setSourceUrl('')
      setProjectFilter(result.job_id)
      setSearch('')
      setPage('My clips')
    } catch (err) {
      if (request.signal.aborted) return
      if (err instanceof JobCancelledError) {
        setJobNotice(err.message)
      } else if (axios.isAxiosError(err)) {
        const detail = err.response?.data?.detail

        setError(
          typeof detail === 'string'
            ? detail
            : 'Unable to process your video.'
        )
      } else {
        setError(err instanceof Error ? err.message : 'An unexpected error occurred.')
      }
    } finally {
      if (jobRequest.current === request) {
        jobRequest.current = null
        currentJob.current = null
        setProcessing(false)
        setCancelling(false)
      }
    }
  }

  const navigation = [
    { name: 'Overview' as const, icon: LayoutDashboard },
    { name: 'Projects' as const, icon: FolderOpen },
    { name: 'My clips' as const, icon: Film },
  ]

  return (
    <div className="min-h-screen bg-obsidian text-offwhite">

      {/* Sidebar */}
      <aside className={`
        fixed inset-y-0 left-0 z-40 w-64
        flex-col border-r border-steel bg-graphite p-5
        ${mobileMenu ? 'flex' : 'hidden'} md:flex
      `}>
        <div className="mb-12 flex items-center gap-3">
          <div className="rounded-lg bg-silver p-2 text-obsidian">
            <ScanLine size={23} />
          </div>

          <div>
            <h1 className="font-display text-2xl font-bold tracking-tight">
              optivia.
            </h1>
            <p className="text-[10px] tracking-[0.3em] text-nardo">
              AI STUDIO
            </p>
          </div>
        </div>

        <button
          onClick={openImport}
          className="mb-10 flex items-center justify-center
          gap-2 rounded-lg bg-silver px-4 py-3
          text-sm font-semibold text-obsidian hover:bg-offwhite"
        >
          <Plus size={18} />
          New project
        </button>

        <p className="mb-4 text-[10px] font-semibold
          tracking-[0.2em] text-muted">
          WORKSPACE
        </p>

        <nav className="space-y-2">
          {navigation.map(item => (
            <button
              key={item.name}
              onClick={() => {
                setPage(item.name)
                if (item.name === 'My clips') { setProjectFilter('all'); setSearch('') }
                setMobileMenu(false)
              }}
              className={`flex w-full items-center gap-3
                rounded-lg px-3 py-3 text-sm
                ${page === item.name
                  ? 'bg-steel text-offwhite'
                  : 'text-muted hover:bg-carbon hover:text-offwhite'
                }`}
            >
              <item.icon size={18} />
              {item.name}
            </button>
          ))}
        </nav>

        <div className="mt-auto border-t border-steel pt-5">
          {plan && <a href="#account" className="studio-panel mb-4 flex items-center justify-between p-3 text-sm hover:bg-carbon">
            <span>{plan === 'pro' ? 'Pro plan' : 'Free plan'}</span><ArrowUpRight size={16} aria-hidden="true" />
          </a>}
          <button className="mb-5 text-xs text-nardo hover:text-offwhite" onClick={() => { window.location.hash = 'home' }}>← Back to website</button>
          <div className="flex items-center gap-2 text-xs">
            <span className={`h-2 w-2 rounded-full ${
              online ? 'bg-emerald-400' : 'bg-red-400'
            }`} />
            {online ? 'Engine online' : 'Engine offline'}
          </div>
          <p className="mt-3 text-[10px] tracking-widest text-muted">
            OPTIVIA / VERSION 3.0.1
          </p>
        </div>
      </aside>

      {mobileMenu && <button aria-label="Close menu" onClick={() => setMobileMenu(false)} className="fixed inset-0 z-30 bg-black/60 md:hidden" />}
      {/* Main workspace */}
      <main className="min-h-screen md:ml-64">

        <header className="flex h-18 items-center
          justify-between border-b border-steel px-6 lg:px-10">

          <div className="flex items-center gap-3">
            <button
              className="md:hidden"
              onClick={() => setMobileMenu(!mobileMenu)}
              aria-label="Toggle menu"
            >
              <Menu size={22} />
            </button>

            <span className="text-xs tracking-widest text-muted">
              WORKSPACE / {page.toUpperCase()}
            </span>
          </div>

          <div className="flex items-center gap-2 sm:gap-4">
          <StudioSearch projects={projects} disabled={Boolean(selectedClip || mobileMenu)} onSelect={openProject} />
          <details className="relative text-sm">
            <summary className="cursor-pointer rounded-full border border-steel px-3 py-1">Account</summary>
            <div className="absolute right-0 z-30 mt-2 w-64 space-y-3 rounded-lg border border-steel bg-graphite p-4">
              <p className="break-all text-nardo">{email}</p>
              <a className="block" href="#account">Account settings</a>
              <button onClick={() => void onLogout().catch(() => setError('Could not sign out.'))}>Sign out</button>
            </div>
          </details>
          </div>
        </header>

        <div className="mx-auto max-w-7xl p-6 lg:p-10">

          {storageError && <p role="alert" className="mb-4 text-sm text-amber-300">{storageError}</p>}
          {error && (
            <div className="mb-6 flex items-center gap-3
              rounded-lg border border-red-900 bg-red-950/30
              p-4 text-sm text-red-300">
              <AlertCircle size={18} />
              <span className="flex-1">{error}</span>
              <button onClick={() => setError('')}>
                <X size={16} />
              </button>
            </div>
          )}

          {jobNotice && <p role="status" className="mb-4 text-sm text-nardo">{jobNotice}</p>}
          {processing && (
            <div className="mb-6 flex items-center gap-4
              rounded-xl border border-steel bg-carbon p-5">
              <LoaderCircle className="animate-spin text-nardo" />
              <div className="flex-1">
                <div className="flex justify-between"><p className="font-medium capitalize">{progress?.stage || 'Uploading'}</p><span>{progress?.progress ?? 0}%</span></div>
                <div className="mt-3 h-2 rounded-full bg-steel" role="progressbar" aria-label="Video processing progress" aria-valuenow={progress?.progress ?? 0}><div className="h-2 rounded-full bg-silver transition-all" style={{width: `${progress?.progress ?? 0}%`}} /></div>
                <p className="mt-2 text-xs text-muted">{progress?.stage === 'exporting' ? `${progress.completed ?? 0}/${progress.total ?? 0} clips · ${progress.eta_seconds == null ? 'Estimating time' : `~${progress.eta_seconds}s remaining for export`}` : 'Stage-based progress · timing varies by video'}</p>
              </div>
              <button type="button" disabled={cancelling} onClick={cancelCurrentJob}
                className="rounded-lg border border-steel px-3 py-2 text-sm text-nardo disabled:opacity-50">
                {cancelling ? 'Cancelling...' : 'Cancel'}
              </button>
            </div>
          )}

          {page === 'Overview' && (
            <motion.div
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
            >
              <p className="mb-4 text-xs tracking-[0.25em] text-nardo">
                INTELLIGENT CONTENT CREATION
              </p>

              <h2 className="font-display text-4xl
                font-semibold tracking-tight lg:text-6xl">
                What are we
                <span className="block text-nardo">creating today?</span>
              </h2>

              <p className="mb-10 mt-4 text-sm text-muted">
                Transform long-form content into powerful short videos.
              </p>

              <div className="mb-6 flex items-center justify-between gap-3"><h3 ref={importHeading} tabIndex={-1} className="eyebrow">01 / NEW PROJECT</h3><span className="text-xs text-muted">MP4 · 2 GB max</span></div>
              <div className="grid items-start gap-6 xl:grid-cols-[1.25fr_1fr]">
              <div>
              {/* Upload area */}
              <div
                onDragOver={event => {
                  event.preventDefault()
                  setDragging(true)
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={event => {
                  event.preventDefault()
                  setDragging(false)
                  const dropped = event.dataTransfer.files[0]
                  if (dropped && !processing) selectFile(dropped)
                }}
                className={`rounded-xl border border-dashed
                  bg-graphite p-10 text-center transition-colors
                  ${dragging ? 'border-silver' : 'border-nardo/40'}`}
              >
                <input
                  ref={inputRef}
                  type="file"
                  accept=".mp4,video/mp4"
                  className="hidden"
                  onChange={event => {
                    const selected = event.target.files?.[0]
                    if (selected) selectFile(selected)
                    event.target.value = ''
                  }}
                />

                <div className="mx-auto mb-5 flex h-16 w-16
                  items-center justify-center rounded-2xl
                  border border-steel bg-carbon">
                  {file
                    ? <CheckCircle2 size={28} className="text-silver" />
                    : <UploadCloud size={28} className="text-nardo" />
                  }
                </div>

                <h3 className="font-display text-xl font-semibold">
                  {file ? file.name : 'Import your footage'}
                </h3>

                <p className="mb-6 mt-2 text-xs text-muted">
                  {file
                    ? `${(file.size / 1024 / 1024).toFixed(1)} MB`
                    : 'Drag and drop your video · MP4 · Max 2 GB'}
                </p>

                <button
                  disabled={processing}
                  onClick={() => inputRef.current?.click()}
                  className="rounded-lg bg-silver px-6 py-3
                    text-sm font-semibold text-obsidian
                    hover:bg-offwhite"
                >
                  {file ? 'Change video' : 'Browse files'}
                </button>
              </div>

              <div className="mt-4 rounded-xl border border-steel bg-graphite p-4">
                <label htmlFor="source-url" className="block text-sm font-medium">Or import from YouTube</label>
                <input id="source-url" type="url" disabled={processing} value={sourceUrl} onChange={e => {setSourceUrl(e.target.value); setFile(null)}} placeholder="https://www.youtube.com/watch?v=..." className="mt-2 w-full rounded-lg border border-steel bg-carbon p-3 text-sm" />
                <p className="mt-2 text-xs text-muted">Only import videos you own or have permission to use. Public videos, max 2 GB.</p>
              </div>
              {file && preview && <div className="mt-4 rounded-xl border border-steel bg-graphite p-4">
                <div className="mb-3 flex items-center justify-between"><h3 className="font-semibold">Source preview</h3><button disabled={processing} onClick={() => setFile(null)} aria-label="Remove video"><X size={18}/></button></div>
                <video key={preview} src={preview} controls preload="metadata" className="mx-auto max-h-80 w-full rounded-lg bg-black object-contain" />
              </div>}
              </div>
              {/* Generation settings */}
              <div className="studio-panel p-6">
                <h3 className="mb-5 font-display text-lg font-semibold">
                  Generation settings
                </h3>

                <div className="grid gap-3 sm:grid-cols-2">
                  {([
                    {
                      value: 'keywords',
                      label: 'Standard engine',
                      description: 'Local keyword-based scoring',
                      icon: Cpu,
                    },
                    {
                      value: 'ai',
                      label: 'AI engine',
                      description: 'Advanced semantic scoring',
                      icon: Sparkles,
                    },
                  ] as const).map(option => (
                    <button
                      key={option.value}
                      disabled={processing}
                      onClick={() => setMode(option.value)}
                      className={`rounded-lg border p-4 text-left
                        ${mode === option.value
                          ? 'border-nardo bg-carbon'
                          : 'border-steel hover:bg-carbon'
                        }`}
                    >
                      <option.icon size={20} className="mb-3 text-nardo" />
                      <p className="text-sm font-semibold">{option.label}</p>
                      <p className="mt-1 text-xs text-muted">
                        {option.description}
                      </p>
                    </button>
                  ))}
                </div>

                <label className="mt-5 block text-sm font-medium" htmlFor="quality">Processing speed</label>
                <select id="quality" disabled={processing} value={quality} onChange={e => setQuality(e.target.value as Quality)} className="mt-2 w-full rounded-lg border border-steel bg-carbon p-3 text-sm"><option value="fast">Fast — GPU with CPU fallback</option><option value="quality">High quality — CPU, beam 5</option></select>
                <label className="mt-5 block text-sm font-medium" htmlFor="resolution">Export resolution</label><select id="resolution" disabled={processing} value={resolution} onChange={e=>setResolution(e.target.value)} className="mt-2 w-full rounded-lg border border-steel bg-carbon p-3 text-sm"><option value="original">Original detail (no upscale)</option><option value="1280">HD 720 × 1280</option><option value="1920">Full HD 1080 × 1920</option><option value="2560">QHD 1440 × 2560</option><option value="3840">4K 2160 × 3840</option></select><p className="text-xs text-muted mt-2">Higher resolution may upscale the source and increase render time.</p><label className="mt-5 block text-sm font-medium" htmlFor="crop-mode">Vertical framing</label>
                <select id="crop-mode" disabled={processing} value={cropMode} onChange={e => setCropMode(e.target.value as CropMode)} className="mt-2 w-full rounded-lg border border-steel bg-carbon p-3 text-sm"><option value="center">Center crop — fastest</option><option value="smart">Smart crop — main face</option><option value="tracking">Face tracking — dynamic framing</option></select>
                <label className="mt-5 block text-sm font-medium" htmlFor="language">Source language</label>
                <select id="language" disabled={processing} value={language} onChange={e => setLanguage(e.target.value as SourceLanguage)} className="mt-2 w-full rounded-lg border border-steel bg-carbon p-3 text-sm">
                  <option value="auto">Auto detect</option><option value="en">English</option><option value="fr">French</option><option value="es">Spanish</option><option value="ar">Arabic</option><option value="de">German</option>
                </select>
                <p className="mt-4 text-xs text-muted">
                  Up to 5 clips · 10–60 seconds · 9:16 · Subtitles
                </p>

                <button
                  disabled={(!file && !sourceUrl.trim()) || processing || !online}
                  onClick={generate}
                  className="mt-6 flex w-full items-center
                    justify-center gap-2 rounded-lg bg-silver
                    py-3 text-sm font-semibold text-obsidian
                    hover:bg-offwhite"
                >
                  {processing
                    ? <LoaderCircle size={18} className="animate-spin" />
                    : <Sparkles size={18} />}
                  {processing ? 'Generating...' : 'Generate clips'}
                </button>
              </div>

              </div>
              {/* Statistics */}
              <div className="mt-8 grid gap-4 sm:grid-cols-3">
                {[
                  { label: 'Projects', value: projects.length, icon: FolderOpen },
                  { label: 'Clips generated', value: allClips.length, icon: Film },
                  { label: 'Content generated', value: `${Math.round(totalDuration)}s`, icon: Clock },
                ].map(stat => (
                  <div key={stat.label} className="rounded-xl
                    border border-steel bg-graphite p-5">
                    <stat.icon size={20} className="mb-4 text-nardo" />
                    <p className="text-xs text-muted">{stat.label}</p>
                    <p className="mt-2 font-display text-3xl font-semibold">
                      {stat.value}
                    </p>
                  </div>
                ))}
              </div>
              <div className="mt-10 flex items-center justify-between"><h3 className="font-display text-xl">Recent projects</h3><button className="text-sm text-nardo" onClick={() => setPage('Projects')}>View all →</button></div>
              <div className="mt-4 space-y-3">
                {projects.length === 0 && <p className="studio-panel p-6 text-sm text-muted">Your first project will appear here.</p>}
                {projects.slice(0, 3).map(project => (
                  <div key={project.result.job_id} className="studio-panel flex items-center gap-2 p-4">
                    <button className="flex min-w-0 flex-1 items-center gap-4 text-left" onClick={() => openProject(project.result.job_id)}>
                      <Film className="shrink-0 text-nardo" />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate">{project.name}</span>
                        <span className="text-xs text-muted">{project.result.clips.length} clips ? {project.result.transcription.language || 'Auto'}</span>
                      </span>
                      <ArrowUpRight size={18} />
                    </button>
                    <details className="relative">
                      <summary aria-label={'Actions for ' + project.name} className="cursor-pointer list-none rounded-lg p-2 text-nardo hover:bg-carbon [&::-webkit-details-marker]:hidden">
                        <Ellipsis size={18} aria-hidden="true" />
                      </summary>
                      <div className="absolute right-0 z-10 mt-1 w-44 space-y-1 rounded-lg border border-steel bg-graphite p-1 text-sm">
                        <button className="w-full rounded px-2 py-1 text-left hover:bg-carbon" onClick={() => openProject(project.result.job_id)}>View clips</button>
                        <button className="w-full rounded px-2 py-1 text-left hover:bg-carbon" onClick={event => {
                          const menu = event.currentTarget.closest('details')
                          if (menu) menu.open = false
                          void removeProject(project.result.job_id)
                        }}>Remove from history</button>
                      </div>
                    </details>
                  </div>
                ))}
              </div>
            </motion.div>
          )}

          {page === 'Projects' && (
            <div>
              <h2 className="mb-8 font-display text-3xl font-semibold">
                Your projects
              </h2>

              {projects.length === 0 && (
                <div className="rounded-xl border border-steel
                  p-16 text-center text-muted">
                  No projects yet.
                </div>
              )}

              <div className="space-y-3">
                {projects.map(project => (
                  <div key={project.result.job_id}
                    className="flex items-center justify-between
                      rounded-xl border border-steel bg-graphite p-5">
                    <div className="flex items-center gap-4">
                      <FolderOpen className="text-nardo" />
                      <div>
                        <p className="font-medium">{project.name}</p>
                        <p className="mt-1 text-xs text-muted">
                          {project.result.clips.length} clips generated
                        </p>
                      </div>
                    </div>

                    <button
                      onClick={() => openProject(project.result.job_id)}
                      aria-label="View clips"
                    >
                      <ArrowUpRight size={20} />
                    </button>
                    <button className="ml-3 text-muted hover:text-red-300" aria-label={`Remove project ${project.name} from history`} onClick={() => removeProject(project.result.job_id)}><Trash2 size={18}/></button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {page === 'My clips' && (
            <div>
              <h2 className="font-display text-3xl font-semibold">
                Your clips
              </h2>

              <p className="mb-8 mt-2 text-sm text-muted">
                {visibleClips.length} clips generated
              </p>
              <select aria-label="Filter by project" value={projectFilter} onChange={e => setProjectFilter(e.target.value)} className="mb-6 w-full max-w-sm rounded-lg border border-steel bg-carbon p-3 text-sm"><option value="all">All projects</option>{projects.map(p => <option key={p.result.job_id} value={p.result.job_id}>{p.name}</option>)}</select>

              <div className="mb-6 flex flex-wrap gap-3"><input aria-label="Search transcripts" placeholder="Search clip transcripts..." value={search} onChange={e=>setSearch(e.target.value)} className="studio-input flex-1"/><select aria-label="Sort clips" value={sort} onChange={e=>setSort(e.target.value)} className="studio-input"><option value="score">Highest score</option><option value="duration">Longest first</option><option value="time">Source order</option></select></div>
              {visibleClips.length === 0 && (
                <div className="rounded-xl border border-steel
                  p-16 text-center text-muted">
                  No clips available yet.
                </div>
              )}

              <div className="grid gap-6 sm:grid-cols-2 xl:grid-cols-3">
                {visibleClips.map(clip => (
                  <div
                    key={clip.download_url}
                    className="overflow-hidden rounded-xl
                      border border-steel bg-graphite"
                  >
                    <PrivateVideo
                      path={clip.download_url}
                      controls
                      preload="metadata"
                      className="aspect-[9/16] max-h-[420px] w-full bg-black object-contain"
                    />

                    <div className="p-4">
                      <div className="mb-3 flex justify-between text-xs">
                        <span className="text-nardo">
                          {clip.duration.toFixed(1)}s
                        </span>
                        <span>Score: {clip.score}</span>
                      </div>

                      <p className="mb-4 line-clamp-3 text-sm text-silver">
                        {clip.text}
                      </p>

                      <div className="flex gap-2">
                        <button
                          onClick={() => setSelectedClip(clip)}
                          className="flex-1 rounded-lg border
                            border-steel py-2 text-xs hover:bg-carbon"
                        >
                          Details
                        </button>

                        <PrivateDownload
                          path={clip.download_url}
                          className="flex flex-1 items-center justify-center
                            gap-2 rounded-lg bg-silver py-2
                            text-xs font-semibold text-obsidian"
                        >
                          Export
                        </PrivateDownload>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

        </div>
      </main>

      {/* Clip details */}
      {selectedClip?.editor_url && <Editor key={selectedClip.download_url} clip={selectedClip} onClose={() => setSelectedClip(null)} />}
      {selectedClip && !selectedClip.editor_url && (
        <div className="fixed inset-0 z-50 flex items-center
          justify-center bg-black/80 p-5 backdrop-blur-sm">

          <div className="max-h-[90vh] w-full max-w-lg
            overflow-y-auto rounded-xl border border-steel
            bg-graphite p-6">

            <div className="mb-5 flex items-center justify-between">
              <h3 className="font-display text-xl font-semibold">
                Clip details (legacy — regenerate to edit)
              </h3>
              <button onClick={() => setSelectedClip(null)}>
                <X size={20} />
              </button>
            </div>

            <PrivateVideo
              path={selectedClip.download_url}
              controls
              className="mx-auto max-h-[45vh] rounded-lg"
            />

            <div className="my-5 grid grid-cols-3 gap-3 text-sm">
              <div>Start: {selectedClip.start.toFixed(1)}s</div>
              <div>End: {selectedClip.end.toFixed(1)}s</div>
              <div>Score: {selectedClip.score}</div>
            </div>

            <p className="text-sm leading-relaxed text-silver">
              {selectedClip.text}
            </p>
          </div>
        </div>
      )}
    </div>
  )
}

export default App
