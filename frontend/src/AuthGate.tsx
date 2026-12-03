import { useEffect, useState, useSyncExternalStore } from 'react'
import type { FormEvent, ReactNode } from 'react'
import type { Session } from '@supabase/supabase-js'
import App from './App'
import Landing from './Landing'
import { supabase } from './services/auth'
import { api } from './services/api'
import { useAccountPlan } from './services/useAccountPlan'

const inputClass = 'studio-input w-full'
const routes = new Set(['login', 'register', 'recover', 'reset-password', 'account', 'studio'])

function subscribe(callback: () => void) {
  window.addEventListener('hashchange', callback)
  return () => window.removeEventListener('hashchange', callback)
}

function navigate(route: string) {
  window.location.hash = route
}

function AccountPage({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="min-h-screen bg-obsidian px-6 py-12 text-offwhite">
      <div className="studio-panel mx-auto max-w-md space-y-5 p-7">
        <a href="#home" className="font-display text-xl font-semibold">optivia.</a>
        <h1 className="font-display text-3xl">{title}</h1>
        {children}
      </div>
    </main>
  )
}

export default function AuthGate() {
  const page = useSyncExternalStore(subscribe, () => window.location.hash.slice(1))
  const [session, setSession] = useState<Session | null>(null)
  const [loading, setLoading] = useState(Boolean(supabase))
  const [recovery, setRecovery] = useState(false)
  const [notice, setNotice] = useState('')
  const [authCallback] = useState(() => {
    const query = new URLSearchParams(window.location.search)
    return query.has('code') || query.has('error') || window.location.hash.startsWith('#error=')
  })

  useEffect(() => {
    if (!supabase) return
    const { data: { subscription } } = supabase.auth.onAuthStateChange((event, next) => {
      setSession(next)
      setLoading(false)
      if (event === 'PASSWORD_RECOVERY') {
        setRecovery(true)
        navigate('reset-password')
      }
      if (event === 'SIGNED_OUT') setRecovery(false)
    })
    let active = true
    if (authCallback) {
      void supabase.auth.initialize().then(({ error }) => {
        if (error && active) {
          setNotice('This email link could not be opened. Sign in or request a new recovery link.')
          navigate('login')
        }
      })
    }
    return () => {
      active = false
      subscription.unsubscribe()
    }
  }, [authCallback])

  if (loading) return <AccountPage title="Opening Optivia"><p role="status">Checking your session…</p></AccountPage>
  if (!routes.has(page) && !recovery) return <Landing onStart={() => navigate(session ? 'studio' : 'login')} />
  if (!supabase) return <AccountPage title="Sign-in unavailable"><p>Configure the Supabase project URL and publishable key to open the studio.</p></AccountPage>
  const auth = supabase.auth

  async function logout() {
    const { error } = await auth.signOut({ scope: 'local' })
    if (error) throw error
    setNotice('')
    navigate('login')
  }

  if (recovery || page === 'reset-password') {
    return <AuthForm key="reset" mode="reset-password" onSubmit={async (_, password) => {
      if (!session) throw new Error('Request a new recovery link and open it in the same browser.')
      const { error } = await auth.updateUser({ password })
      if (error) throw error
      await logout()
      setRecovery(false)
      setNotice('Password updated. Sign in with your new password.')
      return ''
    }} />
  }

  if (session && (page === 'studio' || page === 'account')) {
    if (page === 'account') return <Settings key={session.user.id} email={session.user.email ?? ''} logout={logout} />
    return <App key={session.user.id} email={session.user.email ?? ''} onLogout={logout} />
  }

  if (session) return <AccountPage title="You’re signed in"><a href="#studio" className="primary-action">Open studio</a></AccountPage>
  const mode = page === 'register' || page === 'recover' ? page : 'login'
  return <AuthForm key={mode} mode={mode} notice={notice} onSubmit={async (email, password) => {
    const redirect = new URL(window.location.pathname, window.location.origin).href
    if (mode === 'recover') {
      const { error } = await auth.resetPasswordForEmail(email, { redirectTo: redirect })
      if (error) throw error
      return 'If the address is registered, check your inbox for a recovery link.'
    }
    if (mode === 'register') {
      const { data, error } = await auth.signUp({ email, password, options: { emailRedirectTo: redirect } })
      if (error) throw error
      if (data.session) {
        navigate('studio')
        return ''
      }
      return 'Check your email for a verification link.'
    }
    const { error } = await auth.signInWithPassword({ email, password })
    if (error) throw error
    setNotice('')
    navigate('studio')
    return ''
  }} />
}

type Mode = 'login' | 'register' | 'recover' | 'reset-password'
const titles = { login: 'Sign in', register: 'Create an account', recover: 'Request a recovery link', 'reset-password': 'Set a new password' }

function AuthForm({ mode, onSubmit, notice }: { mode: Mode; onSubmit: (email: string, password: string) => Promise<string>; notice?: string }) {
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    setBusy(true)
    setError('')
    setMessage('')
    try {
      setMessage(await onSubmit(String(values.get('email') ?? '').trim(), String(values.get('password') ?? '')))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Account request failed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AccountPage title={titles[mode]}>
      <form className="space-y-4" onSubmit={submit}>
        {mode !== 'reset-password' && <label className="block text-sm">Email<input className={inputClass} name="email" type="email" autoComplete="email" required /></label>}
        {mode !== 'recover' && <label className="block text-sm">Password<input className={inputClass} name="password" type="password" autoComplete={mode === 'login' ? 'current-password' : 'new-password'} minLength={mode === 'login' ? undefined : 8} required /></label>}
        <button className="primary-action disabled:opacity-50" disabled={busy}>{busy ? 'Please wait…' : titles[mode]}</button>
      </form>
      {error && <p role="alert" className="text-sm text-red-300">{error}</p>}
      {(message || notice) && <p role="status" className="text-sm text-nardo">{message || notice}</p>}
      <nav className="flex flex-wrap gap-4 text-sm text-nardo">
        {mode !== 'login' && <a href="#login">Sign in</a>}
        {mode !== 'register' && <a href="#register">Create account</a>}
        {mode !== 'recover' && <a href="#recover">Forgot password?</a>}
      </nav>
    </AccountPage>
  )
}

function Settings({ email, logout }: { email: string; logout: () => Promise<void> }) {
  const [name, setName] = useState('')
  const plan = useAccountPlan()
  const [status, setStatus] = useState('')
  const [ready, setReady] = useState(false)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    void api.get<{ display_name: string }>('/account/profile', { signal: controller.signal }).then(({ data }) => {
      setName(data.display_name)
      setReady(true)
    }).catch(() => { if (!controller.signal.aborted) setStatus('Could not load your profile.') })
    return () => controller.abort()
  }, [])

  return <AccountPage title="Account settings">
    <p className="break-all text-nardo">{email}</p>
    {plan && <p className="text-sm text-nardo">Plan: {plan === 'pro' ? 'Pro' : 'Free'}</p>}
    <form className="space-y-4" onSubmit={async event => {
      event.preventDefault()
      setSaving(true)
      try {
        const { data } = await api.patch<{ display_name: string }>('/account/profile', { display_name: name })
        setName(data.display_name)
        setStatus('Profile saved.')
      } catch {
        setStatus('Could not save your profile.')
      } finally {
        setSaving(false)
      }
    }}>
      <label className="block text-sm">Display name<input className={inputClass} maxLength={80} value={name} onChange={event => setName(event.target.value)} disabled={!ready || saving} /></label>
      <button className="primary-action disabled:opacity-50" disabled={!ready || saving}>Save profile</button>
    </form>
    {status && <p role="status" className="text-sm text-nardo">{status}</p>}
    <nav className="flex flex-wrap gap-4 text-sm">
      <a href="#studio">Back to studio</a><a href="#reset-password">Change password</a>
      <button onClick={() => void logout().catch(() => setStatus('Could not sign out.'))}>Sign out</button>
    </nav>
  </AccountPage>
}
