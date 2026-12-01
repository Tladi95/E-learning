import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from 'react'
import {
  Link,
  Navigate,
  Route,
  Routes,
  useLocation,
  useNavigate,
  useSearchParams,
} from 'react-router-dom'
import { useAuth } from './auth/useAuth'
import {
  apiRequest,
  ApiError,
  post,
  resourceRequest,
  type AuthUser,
} from './auth/api'

function Brand() {
  return (
    <Link
      to="/"
      aria-label="Okuhle Digital home"
      className="brand-lockup"
    >
      <img
        className="brand-logo"
        src="/okuhle-digital-logo.png"
        alt=""
      />
    </Link>
  )
}

function AuthLayout({
  children,
  eyebrow = 'A place to grow',
}: {
  children: ReactNode
  eyebrow?: string
}) {
  return (
    <main className="auth-page">
      <div className="auth-frame">
        <section className="auth-aside">
          <Brand />
          <div className="aside-copy">
            <span className="eyebrow">{eyebrow}</span>
            <h1>Learning that moves you forward.</h1>
            <p>
              Your next idea, new skill, and big opportunity starts right here.
            </p>
          </div>
          <div className="aside-note">
            <span className="note-dot" />
            A brighter way to learn, together.
          </div>
          <div aria-hidden="true" className="aside-orbit orbit-one" />
          <div aria-hidden="true" className="aside-orbit orbit-two" />
        </section>
        <section className="auth-content">
          <div className="mobile-brand">
            <Brand />
          </div>
          {children}
          <p className="auth-footnote">
            By continuing, you agree to use your account responsibly.
          </p>
        </section>
      </div>
    </main>
  )
}

function Field({
  label,
  type = 'text',
  value,
  onChange,
  autoComplete,
  required = true,
  minLength,
}: {
  label: string
  type?: string
  value: string
  onChange: (value: string) => void
  autoComplete?: string
  required?: boolean
  minLength?: number
}) {
  const id = label.toLowerCase().replace(/[^a-z0-9]+/g, '-')
  return (
    <label className="form-field" htmlFor={id}>
      <span>{label}</span>
      <input
        id={id}
        type={type}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        autoComplete={autoComplete}
        required={required}
        minLength={minLength}
      />
    </label>
  )
}

function Message({ children, kind = 'error' }: { children: ReactNode; kind?: 'error' | 'success' }) {
  return (
    <p className={`form-message ${kind}`} role="status" aria-live="polite">
      {children}
    </p>
  )
}

function usePendingApprovalCount(enabled = true) {
  const [count, setCount] = useState<number | null>(null)
  const [error, setError] = useState('')

  const refresh = useCallback(async () => {
    if (!enabled) return
    try {
      const result = await resourceRequest<{ pending_count: number }>(
        'learning/students/pending-count/',
      )
      setCount(result.pending_count)
      setError('')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not load pending count.')
    }
  }, [enabled])

  useEffect(() => {
    if (!enabled) return
    let active = true
    resourceRequest<{ pending_count: number }>('learning/students/pending-count/')
      .then((result) => {
        if (active) setCount(result.pending_count)
      })
      .catch((caught: unknown) => {
        if (active) {
          setError(caught instanceof Error ? caught.message : 'Could not load pending count.')
        }
      })
    return () => {
      active = false
    }
  }, [enabled])

  return { count, error, refresh }
}

function AdminNavigation({
  pendingCount,
  countError,
  isSuperAdmin,
  onSignOut,
}: {
  pendingCount: number | null
  countError: string
  isSuperAdmin: boolean
  onSignOut: () => void
}) {
  return (
    <nav className="admin-navigation" aria-label="Admin navigation">
      <Link className="text-button" to="/admin">Admin home</Link>
      <Link className="text-button" to="/admin/students">
        Students
        <span
          aria-label={
            pendingCount === null
              ? 'Pending approval count loading'
              : `${pendingCount} students pending approval`
          }
          className="pending-count-badge"
        >
          {pendingCount ?? '…'}
        </span>
      </Link>
      <Link className="text-button" to="/admin/groups">Groups</Link>
      {isSuperAdmin && (
        <>
          <Link className="text-button" to="/admin/admins">Admins</Link>
          <Link className="text-button" to="/admin/settings">My account</Link>
        </>
      )}
      <button className="text-button" type="button" onClick={onSignOut}>Sign out</button>
      {countError && <span className="admin-count-error" role="status">{countError}</span>}
    </nav>
  )
}

function LoadingPage() {
  return (
    <main className="loading-page" role="status">
      <span className="loading-mark" aria-hidden="true" />
      <span>Loading your learning space…</span>
    </main>
  )
}

function destinationFor(user: AuthUser): string {
  if (user.role === 'SUPER_ADMIN' || user.role === 'ADMIN') return '/admin'
  if (user.status === 'ACTIVE') return '/student'
  if (user.status === 'PENDING_APPROVAL') return '/waiting'
  if (user.status === 'UNVERIFIED') return '/verify-email'
  if (user.status === 'REJECTED') return '/declined'
  return '/login'
}

function HomeRedirect() {
  const { user, loading } = useAuth()
  if (loading) return <LoadingPage />
  return <Navigate to={user ? destinationFor(user) : '/login'} replace />
}

function ProtectedRoute({
  children,
  allow,
}: {
  children: ReactNode
  allow: (user: AuthUser) => boolean
}) {
  const { user, loading } = useAuth()
  const location = useLocation()
  if (loading) return <LoadingPage />
  if (!user) {
    return (
      <Navigate
        to="/login"
        replace
        state={{ from: `${location.pathname}${location.search}` }}
      />
    )
  }
  if (!allow(user)) return <Navigate to={destinationFor(user)} replace />
  return <>{children}</>
}

function LoginPage() {
  const [accountType, setAccountType] = useState<'ADMIN' | 'STUDENT'>('STUDENT')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const { setUser, authError } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      const result = await post<{ user: AuthUser }>('login/', {
        email,
        password,
        account_type: accountType,
      })
      setUser(result.user)
      sessionStorage.removeItem('verificationEmail')
      const requestedPath = (
        location.state as { from?: string } | null
      )?.from
      const destination =
        requestedPath?.startsWith('/') && !requestedPath.startsWith('//')
          ? requestedPath
          : destinationFor(result.user)
      navigate(destination, { replace: true })
    } catch (caught) {
      if (caught instanceof ApiError && caught.code === 'email_not_verified') {
        sessionStorage.setItem('verificationEmail', email)
        setError(`${caught.message} Resend a verification link.`)
      } else {
        setError(caught instanceof Error ? caught.message : 'Sign in failed.')
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout eyebrow="Welcome back">
      <div className="form-heading">
        <span className="eyebrow">YOUR LEARNING SPACE</span>
        <h2>Sign in</h2>
        <p>Choose your account type to continue.</p>
      </div>
      <div className="account-tabs" role="tablist" aria-label="Account type">
        {(['STUDENT', 'ADMIN'] as const).map((type) => (
          <button
            key={type}
            className={accountType === type ? 'active' : ''}
            type="button"
            role="tab"
            aria-selected={accountType === type}
            onClick={() => {
              setAccountType(type)
              setError('')
            }}
          >
            {type === 'ADMIN' ? 'Admin' : 'Student'}
          </button>
        ))}
      </div>
      {authError && <Message>{authError}</Message>}
      {error && (
        <Message>
          {error}
          {error.includes('Resend') && (
            <>
              {' '}
              <Link to="/verify-email">Resend it now</Link>
            </>
          )}
        </Message>
      )}
      <form className="auth-form" onSubmit={submit}>
        <Field
          label="Email address"
          type="email"
          value={email}
          onChange={setEmail}
          autoComplete="email"
        />
        <Field
          label="Password"
          type="password"
          value={password}
          onChange={setPassword}
          autoComplete="current-password"
        />
        <div className="form-options">
          <span />
          <Link to="/password-reset">Forgot password?</Link>
        </div>
        <button className="primary-button" disabled={busy} type="submit">
          {busy ? 'Signing in…' : `Sign in as ${accountType === 'ADMIN' ? 'admin' : 'student'}`}
        </button>
      </form>
      {accountType === 'STUDENT' && (
        <p className="form-switch">
          New to Okuhle Digital? <Link to="/signup">Create a student account</Link>
        </p>
      )}
    </AuthLayout>
  )
}

function SignupPage() {
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const navigate = useNavigate()

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      await post('signup/', { name, email, password })
      sessionStorage.setItem('verificationEmail', email)
      navigate('/check-email', { state: { email } })
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 503) {
        sessionStorage.setItem('verificationEmail', email)
        navigate('/check-email', {
          state: {
            email,
            error: 'Your account was created, but the email could not be sent. Try resending below.',
          },
        })
      } else {
        setError(caught instanceof Error ? caught.message : 'Sign up failed.')
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout eyebrow="Start your journey">
      <div className="form-heading">
        <span className="eyebrow">STUDENT SIGN UP</span>
        <h2>Create your account</h2>
        <p>Sign up to access learning materials shared with your groups.</p>
      </div>
      {error && <Message>{error}</Message>}
      <form className="auth-form" onSubmit={submit}>
        <Field label="Full name" value={name} onChange={setName} autoComplete="name" />
        <Field
          label="Email address"
          type="email"
          value={email}
          onChange={setEmail}
          autoComplete="email"
        />
        <Field
          label="Password"
          type="password"
          value={password}
          onChange={setPassword}
          autoComplete="new-password"
          minLength={8}
        />
        <p className="field-hint">Use at least 8 characters and choose a strong password.</p>
        <button className="primary-button" disabled={busy} type="submit">
          {busy ? 'Creating account…' : 'Create student account'}
        </button>
      </form>
      <p className="form-switch">
        Already have an account? <Link to="/login">Sign in</Link>
      </p>
    </AuthLayout>
  )
}

function CheckEmailPage() {
  const location = useLocation()
  const initialState = location.state as { email?: string; error?: string } | null
  const initialEmail =
    initialState?.email ??
    sessionStorage.getItem('verificationEmail') ??
    ''
  const [email, setEmail] = useState(initialEmail)
  const [message, setMessage] = useState('')
  const [error, setError] = useState(initialState?.error ?? '')
  const [busy, setBusy] = useState(false)
  const [cooldown, setCooldown] = useState(0)

  useEffect(() => {
    if (cooldown <= 0) return
    const timer = window.setTimeout(() => setCooldown((value) => value - 1), 1000)
    return () => window.clearTimeout(timer)
  }, [cooldown])

  async function resend(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const result = await post<{ detail: string }>('resend-verification/', { email })
      setMessage(result.detail)
      setCooldown(30)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not resend the link.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout eyebrow="One quick step">
      <div className="form-heading">
        <span className="success-icon" aria-hidden="true">✉</span>
        <span className="eyebrow">CHECK YOUR EMAIL</span>
        <h2>Verify your address</h2>
        <p>
          We sent a verification link to your inbox. Verify your email before
          signing in.
        </p>
      </div>
      {message && <Message kind="success">{message}</Message>}
      {error && <Message>{error}</Message>}
      <form className="auth-form" onSubmit={resend}>
        <Field
          label="Email address"
          type="email"
          value={email}
          onChange={setEmail}
          autoComplete="email"
        />
        <button className="secondary-button" disabled={busy || cooldown > 0} type="submit">
          {busy
            ? 'Sending…'
            : cooldown > 0
              ? `Resend available in ${cooldown}s`
              : 'Resend verification email'}
        </button>
      </form>
      <p className="form-switch">
        <Link to="/login">Return to sign in</Link>
      </p>
    </AuthLayout>
  )
}

function VerifyEmailPage() {
  const [params] = useSearchParams()
  const token = params.get('token')
  const [email, setEmail] = useState(
    () => sessionStorage.getItem('verificationEmail') ?? '',
  )
  const [state, setState] = useState<'working' | 'success' | 'error' | 'resend'>(
    token ? 'working' : 'resend',
  )
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const started = useRef(false)

  useEffect(() => {
    if (!token || started.current) return
    started.current = true
    post<{ detail: string }>('verify-email/', { token })
      .then((result) => {
        setMessage(result.detail)
        setState('success')
      })
      .catch((caught: unknown) => {
        setMessage(caught instanceof Error ? caught.message : 'Verification failed.')
        setState('error')
      })
  }, [token])

  async function resend(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setMessage('')
    try {
      const result = await post<{ detail: string }>('resend-verification/', { email })
      setMessage(result.detail)
      setState('resend')
    } catch (caught) {
      setMessage(caught instanceof Error ? caught.message : 'Could not resend the link.')
    } finally {
      setBusy(false)
    }
  }

  if (state === 'working') {
    return (
      <AuthLayout eyebrow="Confirming your email">
        <div className="form-heading">
          <span className="eyebrow">EMAIL VERIFICATION</span>
          <h2>Verifying your address…</h2>
          <p>Please keep this page open for a moment.</p>
        </div>
      </AuthLayout>
    )
  }

  if (state === 'success') {
    return (
      <AuthLayout eyebrow="You’re all set">
        <div className="form-heading">
          <span className="success-icon" aria-hidden="true">✓</span>
          <span className="eyebrow">EMAIL VERIFIED</span>
          <h2>Email verified</h2>
          <p>Email verified. Your account is waiting for admin approval.</p>
        </div>
        <Link className="primary-button button-link" to="/login">
          Continue to sign in
        </Link>
      </AuthLayout>
    )
  }

  return (
    <AuthLayout eyebrow="Almost there">
      <div className="form-heading">
        <span className="eyebrow">EMAIL VERIFICATION</span>
        <h2>{state === 'error' ? 'This link needs attention' : 'Check your email'}</h2>
        <p>{message || 'Enter your email and we’ll send another verification link.'}</p>
      </div>
      {state === 'error' && <Message>{message}</Message>}
      {state === 'resend' && (
        <form className="auth-form" onSubmit={resend}>
          <Field
            label="Email address"
            type="email"
            value={email}
            onChange={setEmail}
            autoComplete="email"
          />
          <button className="primary-button" disabled={busy} type="submit">
            {busy ? 'Sending…' : 'Resend verification link'}
          </button>
        </form>
      )}
      <p className="form-switch"><Link to="/login">Return to sign in</Link></p>
    </AuthLayout>
  )
}

function AcceptInvitePage() {
  const [params] = useSearchParams()
  const token = params.get('token') ?? ''
  const [password, setPassword] = useState('')
  const [error, setError] = useState(
    token ? '' : 'This invitation link is missing its token.',
  )
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const result = await post<{ detail: string }>('accept-invite/', {
        token,
        password,
      })
      setMessage(result.detail)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not accept invitation.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout eyebrow="Your team is waiting">
      <div className="form-heading">
        <span className="eyebrow">ADMIN INVITATION</span>
        <h2>{message ? 'Invitation accepted' : 'Set your password'}</h2>
        <p>{message || 'Choose a secure password to activate your admin account.'}</p>
      </div>
      {error && <Message>{error}</Message>}
      {!message && (
        <form className="auth-form" onSubmit={submit}>
          <Field
            label="New password"
            type="password"
            value={password}
            onChange={setPassword}
            autoComplete="new-password"
            minLength={8}
          />
          <button className="primary-button" disabled={busy || !token} type="submit">
            {busy ? 'Activating account…' : 'Accept invitation'}
          </button>
        </form>
      )}
      {message && <Link className="primary-button button-link" to="/login">Sign in</Link>}
    </AuthLayout>
  )
}

function PasswordResetPage() {
  const [email, setEmail] = useState('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const result = await post<{ detail: string }>('password-reset/', { email })
      setMessage(result.detail)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not request a reset.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout eyebrow="Account recovery">
      <div className="form-heading">
        <span className="eyebrow">PASSWORD RESET</span>
        <h2>Forgot your password?</h2>
        <p>Enter your account email and we’ll send a reset link if it exists.</p>
      </div>
      {message && <Message kind="success">{message}</Message>}
      {error && <Message>{error}</Message>}
      <form className="auth-form" onSubmit={submit}>
        <Field
          label="Email address"
          type="email"
          value={email}
          onChange={setEmail}
          autoComplete="email"
        />
        <button className="primary-button" disabled={busy} type="submit">
          {busy ? 'Sending…' : 'Send reset link'}
        </button>
      </form>
      <p className="form-switch"><Link to="/login">Return to sign in</Link></p>
    </AuthLayout>
  )
}

function PasswordResetConfirmPage() {
  const [params] = useSearchParams()
  const token = params.get('token') ?? ''
  const [password, setPassword] = useState('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState(
    token ? '' : 'This password reset link is missing its token.',
  )
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const result = await post<{ detail: string }>('password-reset/confirm/', {
        token,
        password,
      })
      setMessage(result.detail)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not reset password.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout eyebrow="Choose a new password">
      <div className="form-heading">
        <span className="eyebrow">PASSWORD RESET</span>
        <h2>{message ? 'Password updated' : 'Set a new password'}</h2>
        <p>{message || 'Choose a secure password for your account.'}</p>
      </div>
      {error && <Message>{error}</Message>}
      {!message && (
        <form className="auth-form" onSubmit={submit}>
          <Field
            label="New password"
            type="password"
            value={password}
            onChange={setPassword}
            autoComplete="new-password"
            minLength={8}
          />
          <button className="primary-button" disabled={busy || !token} type="submit">
            {busy ? 'Saving…' : 'Reset password'}
          </button>
        </form>
      )}
      {message && <Link className="primary-button button-link" to="/login">Sign in</Link>}
    </AuthLayout>
  )
}

function StatusPage({
  heading,
  detail,
  pollForApproval = false,
}: {
  heading: string
  detail: string
  pollForApproval?: boolean
}) {
  const { user, logout, refresh } = useAuth()
  const navigate = useNavigate()
  const [error, setError] = useState('')
  const [accessMessage, setAccessMessage] = useState('')
  const isAdmin = user?.role === 'ADMIN' || user?.role === 'SUPER_ADMIN'
  const pendingApproval = usePendingApprovalCount(isAdmin)

  useEffect(() => {
    if (!user) return
    const endpoint =
      user.role === 'SUPER_ADMIN'
        ? 'super-admin/'
        : user.role === 'ADMIN'
          ? 'admin/'
          : user.status === 'ACTIVE'
            ? 'student/'
            : null
    if (!endpoint) return
    apiRequest<{ user: AuthUser }>(endpoint)
      .then(() => setAccessMessage(''))
      .catch((caught: unknown) => {
        setAccessMessage(
          caught instanceof Error
            ? caught.message
            : 'Your account could not access this area.',
        )
      })
  }, [user])

  useEffect(() => {
    if (!pollForApproval || user?.status !== 'PENDING_APPROVAL') return
    let active = true
    let checking = false
    const checkApproval = async () => {
      if (checking) return
      checking = true
      try {
        const latestUser = await refresh()
        if (active) setError('')
        if (active && latestUser?.status === 'ACTIVE') {
          navigate('/student', { replace: true })
        }
      } catch (caught) {
        if (active) {
          setError(
            caught instanceof Error
              ? `Could not check your approval status: ${caught.message}`
              : 'Could not check your approval status.',
          )
        }
      } finally {
        checking = false
      }
    }
    const timer = window.setInterval(() => void checkApproval(), 15_000)
    return () => {
      active = false
      window.clearInterval(timer)
    }
  }, [navigate, pollForApproval, refresh, user?.status])

  async function signOut() {
    try {
      await logout()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not sign out.')
    }
  }

  return (
    <main className="dashboard-page">
      <header className="dashboard-header">
        <Brand />
        {isAdmin ? (
          <AdminNavigation
            pendingCount={pendingApproval.count}
            countError={pendingApproval.error}
            isSuperAdmin={user?.role === 'SUPER_ADMIN'}
            onSignOut={signOut}
          />
        ) : (
          <button className="text-button" type="button" onClick={signOut}>Sign out</button>
        )}
      </header>
      <section className="dashboard-card">
        <span className="success-icon" aria-hidden="true">✓</span>
        <span className="eyebrow">Okuhle Digital</span>
        <h1>{heading}</h1>
        <p>{detail}</p>
        {user && <p className="dashboard-user">{user.name} · {user.email}</p>}
        {accessMessage && <Message>{accessMessage}</Message>}
        {error && <Message>{error}</Message>}
        {isAdmin && (
          <>
            <Link className="primary-button button-link" to="/admin/students">
              Manage students
            </Link>
            <Link className="secondary-button button-link" to="/admin/groups">
              Manage student groups
            </Link>
          </>
        )}
        {user?.role === 'SUPER_ADMIN' && (
          <>
            <Link className="primary-button button-link" to="/admin/admins">
              Manage admins
            </Link>
            <Link className="secondary-button button-link" to="/admin/settings">
              Change my email or password
            </Link>
          </>
        )}
      </section>
    </main>
  )
}

type StudentGroup = {
  id: number
  name: string
  created_at: string
  student_count: number
}

function AdminGroupsPage() {
  const { logout, user } = useAuth()
  const pendingApproval = usePendingApprovalCount()
  const [groups, setGroups] = useState<StudentGroup[]>([])
  const [name, setName] = useState('')
  const [editingId, setEditingId] = useState<number | null>(null)
  const [editingName, setEditingName] = useState('')
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const loadGroups = useCallback(async () => {
    try {
      const result = await resourceRequest<StudentGroup[]>('learning/groups/')
      setGroups(result)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not load groups.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    let active = true
    resourceRequest<StudentGroup[]>('learning/groups/')
      .then((result) => {
        if (active) setGroups(result)
      })
      .catch((caught: unknown) => {
        if (active) {
          setError(caught instanceof Error ? caught.message : 'Could not load groups.')
        }
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  async function createGroup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaving(true)
    setError('')
    setNotice('')
    try {
      await resourceRequest<StudentGroup>('learning/groups/', {
        method: 'POST',
        body: JSON.stringify({ name }),
      })
      setName('')
      setNotice('Group created.')
      await loadGroups()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not create group.')
    } finally {
      setSaving(false)
    }
  }

  async function renameGroup(event: FormEvent<HTMLFormElement>, groupId: number) {
    event.preventDefault()
    setSaving(true)
    setError('')
    setNotice('')
    try {
      await resourceRequest<StudentGroup>(`learning/groups/${groupId}/`, {
        method: 'PATCH',
        body: JSON.stringify({ name: editingName }),
      })
      setEditingId(null)
      setEditingName('')
      setNotice('Group renamed.')
      await loadGroups()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not rename group.')
    } finally {
      setSaving(false)
    }
  }

  async function deleteGroup(group: StudentGroup) {
    if (!window.confirm(`Delete the group "${group.name}"?`)) return
    setSaving(true)
    setError('')
    setNotice('')
    try {
      await resourceRequest<void>(`learning/groups/${group.id}/`, {
        method: 'DELETE',
      })
      setNotice(`"${group.name}" was deleted.`)
      await loadGroups()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not delete group.')
    } finally {
      setSaving(false)
    }
  }

  async function signOut() {
    try {
      await logout()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not sign out.')
    }
  }

  return (
    <main className="dashboard-page">
      <header className="dashboard-header">
        <Brand />
        <AdminNavigation
          pendingCount={pendingApproval.count}
          countError={pendingApproval.error}
          isSuperAdmin={user?.role === 'SUPER_ADMIN'}
          onSignOut={signOut}
        />
      </header>
      <section className="groups-content">
        <div className="groups-heading">
          <span className="eyebrow">ADMIN TOOLS</span>
          <h1>Student groups</h1>
          <p>Create groups and organize which students can access learning materials.</p>
        </div>
        <form className="group-create" onSubmit={createGroup}>
          <Field
            label="New group name"
            value={name}
            onChange={setName}
            autoComplete="off"
          />
          <button className="primary-button" disabled={saving} type="submit">
            {saving ? 'Saving…' : 'Create group'}
          </button>
        </form>
        {error && <Message>{error}</Message>}
        {notice && <Message kind="success">{notice}</Message>}
        <div className="group-list-heading">
          <h2>All groups</h2>
          <span>{groups.length} {groups.length === 1 ? 'group' : 'groups'}</span>
        </div>
        {loading ? (
          <p className="groups-empty" role="status">Loading groups…</p>
        ) : groups.length === 0 ? (
          <p className="groups-empty">No groups yet. Create your first group above.</p>
        ) : (
          <ul className="group-list">
            {groups.map((group) => (
              <li className="group-row" key={group.id}>
                {editingId === group.id ? (
                  <form
                    className="group-edit"
                    onSubmit={(event) => renameGroup(event, group.id)}
                  >
                    <Field
                      label={`Rename ${group.name}`}
                      value={editingName}
                      onChange={setEditingName}
                      autoComplete="off"
                    />
                    <div className="group-actions">
                      <button className="primary-button compact-button" disabled={saving} type="submit">
                        Save
                      </button>
                      <button
                        className="text-button"
                        disabled={saving}
                        onClick={() => setEditingId(null)}
                        type="button"
                      >
                        Cancel
                      </button>
                    </div>
                  </form>
                ) : (
                  <>
                    <div className="group-details">
                      <h3>{group.name}</h3>
                      <span className="group-count">
                        {group.student_count} {group.student_count === 1 ? 'student' : 'students'}
                      </span>
                    </div>
                    <div className="group-actions">
                      <button
                        className="text-button"
                        disabled={saving}
                        onClick={() => {
                          setEditingId(group.id)
                          setEditingName(group.name)
                          setError('')
                          setNotice('')
                        }}
                        type="button"
                      >
                        Rename
                      </button>
                      <button
                        aria-label={`Delete ${group.name}`}
                        className="danger-button"
                        disabled={saving}
                        onClick={() => void deleteGroup(group)}
                        type="button"
                      >
                        Delete
                      </button>
                    </div>
                  </>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </main>
  )
}

type StudentGroupOption = {
  id: number
  name: string
}

type AdminStudent = {
  id: number
  name: string
  email: string
  email_verified_at: string | null
  groups: StudentGroupOption[]
}

type AdminStudentsData = {
  pending_approval: AdminStudent[]
  active: AdminStudent[]
  unverified: AdminStudent[]
}

const EMPTY_STUDENTS: AdminStudentsData = {
  pending_approval: [],
  active: [],
  unverified: [],
}

function selectedGroupIds(select: HTMLSelectElement): number[] {
  return Array.from(select.selectedOptions, (option) => Number(option.value))
}

function AdminStudentsPage() {
  const { logout, user } = useAuth()
  const pendingApproval = usePendingApprovalCount()
  const [students, setStudents] = useState<AdminStudentsData>(EMPTY_STUDENTS)
  const [groups, setGroups] = useState<StudentGroup[]>([])
  const [pendingSelections, setPendingSelections] = useState<Record<number, number[]>>({})
  const [activeSelections, setActiveSelections] = useState<Record<number, number[]>>({})
  const [loading, setLoading] = useState(true)
  const [savingStudentId, setSavingStudentId] = useState<number | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const applyStudentData = useCallback(
    (data: AdminStudentsData, availableGroups: StudentGroup[]) => {
      setStudents(data)
      setGroups(availableGroups)
      setPendingSelections(
        Object.fromEntries(
          data.pending_approval.map((student) => [
            student.id,
            student.groups.map((group) => group.id),
          ]),
        ),
      )
      setActiveSelections(
        Object.fromEntries(
          data.active.map((student) => [
            student.id,
            student.groups.map((group) => group.id),
          ]),
        ),
      )
    },
    [],
  )

  const loadStudents = useCallback(async () => {
    const [data, availableGroups] = await Promise.all([
      resourceRequest<AdminStudentsData>('learning/students/'),
      resourceRequest<StudentGroup[]>('learning/groups/'),
    ])
    applyStudentData(data, availableGroups)
  }, [applyStudentData])

  useEffect(() => {
    let active = true
    Promise.all([
      resourceRequest<AdminStudentsData>('learning/students/'),
      resourceRequest<StudentGroup[]>('learning/groups/'),
    ])
      .then(([data, availableGroups]) => {
        if (active) applyStudentData(data, availableGroups)
      })
      .catch((caught: unknown) => {
        if (active) {
          setError(caught instanceof Error ? caught.message : 'Could not load students.')
        }
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [applyStudentData])

  async function refreshAfterChange(message: string) {
    setNotice(message)
    await loadStudents()
    await pendingApproval.refresh()
  }

  async function approveStudent(student: AdminStudent) {
    const selected = pendingSelections[student.id] ?? []
    if (selected.length === 0) {
      setError('Choose at least one group before approving a student.')
      return
    }
    setSavingStudentId(student.id)
    setError('')
    setNotice('')
    try {
      await resourceRequest<AdminStudent>(
        `learning/students/${student.id}/approve/`,
        {
          method: 'POST',
          body: JSON.stringify({ groups: selected }),
        },
      )
      await refreshAfterChange(`${student.name} was approved.`)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not approve student.')
    } finally {
      setSavingStudentId(null)
    }
  }

  async function rejectStudent(student: AdminStudent) {
    if (!window.confirm(`Reject ${student.name}'s student account?`)) return
    setSavingStudentId(student.id)
    setError('')
    setNotice('')
    try {
      await resourceRequest<AdminStudent>(
        `learning/students/${student.id}/reject/`,
        { method: 'POST' },
      )
      await refreshAfterChange(`${student.name}'s request was rejected.`)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not reject student.')
    } finally {
      setSavingStudentId(null)
    }
  }

  async function saveActiveGroups(student: AdminStudent) {
    setSavingStudentId(student.id)
    setError('')
    setNotice('')
    try {
      await resourceRequest<AdminStudent>(
        `learning/students/${student.id}/groups/`,
        {
          method: 'PATCH',
          body: JSON.stringify({
            groups: activeSelections[student.id] ?? [],
          }),
        },
      )
      await refreshAfterChange(`Groups updated for ${student.name}.`)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not update groups.')
    } finally {
      setSavingStudentId(null)
    }
  }

  async function removeStudent(student: AdminStudent) {
    const confirmed = window.confirm(
      `Remove ${student.name} from active students? Their account will be marked rejected.`,
    )
    if (!confirmed) {
      return
    }
    setSavingStudentId(student.id)
    setError('')
    setNotice('')
    try {
      await resourceRequest<void>(`learning/students/${student.id}/`, {
        method: 'DELETE',
      })
      await refreshAfterChange(`${student.name} was removed from active students.`)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not remove student.')
    } finally {
      setSavingStudentId(null)
    }
  }

  async function signOut() {
    try {
      await logout()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not sign out.')
    }
  }

  return (
    <main className="dashboard-page">
      <header className="dashboard-header">
        <Brand />
        <AdminNavigation
          pendingCount={pendingApproval.count}
          countError={pendingApproval.error}
          isSuperAdmin={user?.role === 'SUPER_ADMIN'}
          onSignOut={signOut}
        />
      </header>
      <section className="students-content">
        <div className="groups-heading students-heading">
          <span className="eyebrow">ADMIN TOOLS</span>
          <h1>Students</h1>
          <p>Review applications, assign groups, and manage student access.</p>
        </div>
        {error && <Message>{error}</Message>}
        {notice && <Message kind="success">{notice}</Message>}
        {loading ? (
          <p className="groups-empty" role="status">Loading students…</p>
        ) : (
          <>
            <section
              className="student-section"
              aria-labelledby="pending-students-heading"
            >
              <div className="group-list-heading">
                <h2 id="pending-students-heading">Pending approval</h2>
                <span>{students.pending_approval.length}</span>
              </div>
              {students.pending_approval.length === 0 ? (
                <p className="groups-empty">No verified students are waiting for approval.</p>
              ) : (
                <ul className="pending-student-list">
                  {students.pending_approval.map((student) => {
                    const selected = pendingSelections[student.id] ?? []
                    const isSaving = savingStudentId === student.id
                    return (
                      <li className="pending-student-card" key={student.id}>
                        <div className="student-identity">
                          <h3>{student.name}</h3>
                          <span>{student.email}</span>
                          <span className="verified-date">
                            Verified {student.email_verified_at
                              ? new Date(student.email_verified_at).toLocaleString()
                              : 'date unavailable'}
                          </span>
                        </div>
                        <label className="student-group-select">
                          <span>Assign to groups</span>
                          <select
                            aria-label={`Groups for ${student.name}`}
                            disabled={groups.length === 0 || isSaving}
                            multiple
                            onChange={(event) => {
                              const groupIds = selectedGroupIds(event.currentTarget)
                              setPendingSelections((current) => ({
                                ...current,
                                [student.id]: groupIds,
                              }))
                            }}
                            size={Math.min(Math.max(groups.length, 2), 5)}
                            value={selected.map(String)}
                          >
                            {groups.map((group) => (
                              <option key={group.id} value={group.id}>
                                {group.name}
                              </option>
                            ))}
                          </select>
                        </label>
                        <div className="student-actions">
                          <button
                            className="primary-button compact-button"
                            disabled={isSaving || selected.length === 0}
                            onClick={() => void approveStudent(student)}
                            type="button"
                          >
                            {isSaving ? 'Saving…' : 'Approve'}
                          </button>
                          <button
                            className="danger-button"
                            disabled={isSaving}
                            onClick={() => void rejectStudent(student)}
                            type="button"
                          >
                            Reject
                          </button>
                        </div>
                      </li>
                    )
                  })}
                </ul>
              )}
              {groups.length === 0 && students.pending_approval.length > 0 && (
                <p className="students-help">
                  Create a group before approving students.
                </p>
              )}
            </section>

            <section className="student-section" aria-labelledby="active-students-heading">
              <div className="group-list-heading">
                <h2 id="active-students-heading">Active students</h2>
                <span>{students.active.length}</span>
              </div>
              {students.active.length === 0 ? (
                <p className="groups-empty">No active students yet.</p>
              ) : (
                <div className="active-students-table-wrap">
                  <table className="active-students-table">
                    <thead>
                      <tr>
                        <th scope="col">Student</th>
                        <th scope="col">Groups</th>
                        <th scope="col">Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {students.active.map((student) => {
                        const selected = activeSelections[student.id] ?? []
                        const isSaving = savingStudentId === student.id
                        return (
                          <tr key={student.id}>
                            <td>
                              <strong>{student.name}</strong>
                              <span className="student-email">{student.email}</span>
                            </td>
                            <td>
                              <label className="student-group-select">
                                <span className="visually-hidden">Groups for {student.name}</span>
                                <select
                                  aria-label={`Groups for ${student.name}`}
                                  disabled={groups.length === 0 || isSaving}
                                  multiple
                                  onChange={(event) => {
                                    const groupIds = selectedGroupIds(event.currentTarget)
                                    setActiveSelections((current) => ({
                                      ...current,
                                      [student.id]: groupIds,
                                    }))
                                  }}
                                  size={Math.min(Math.max(groups.length, 2), 5)}
                                  value={selected.map(String)}
                                >
                                  {groups.map((group) => (
                                    <option key={group.id} value={group.id}>
                                      {group.name}
                                    </option>
                                  ))}
                                </select>
                              </label>
                            </td>
                            <td>
                              <div className="student-actions">
                                <button
                                  className="primary-button compact-button"
                                  disabled={isSaving}
                                  onClick={() => void saveActiveGroups(student)}
                                  type="button"
                                >
                                  {isSaving ? 'Saving…' : 'Save groups'}
                                </button>
                                <button
                                  className="danger-button"
                                  disabled={isSaving}
                                  onClick={() => void removeStudent(student)}
                                  type="button"
                                >
                                  Remove
                                </button>
                              </div>
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              )}
              {groups.length === 0 && students.active.length > 0 && (
                <p className="students-help">No groups exist. Create one to assign students.</p>
              )}
            </section>

            <section
              className="student-section unverified-section"
              aria-labelledby="unverified-students-heading"
            >
              <div className="group-list-heading">
                <h2 id="unverified-students-heading">Email not verified</h2>
                <span>{students.unverified.length}</span>
              </div>
              {students.unverified.length === 0 ? (
                <p className="groups-empty">No students are waiting to verify their email.</p>
              ) : (
                <ul className="unverified-student-list">
                  {students.unverified.map((student) => (
                    <li key={student.id}>
                      <span>{student.name}</span>
                      <span>{student.email}</span>
                      <span>Email verification pending</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </>
        )}
      </section>
    </main>
  )
}

type ManagedAdmin = {
  id: number
  name: string
  email: string
  status: 'INVITED' | 'ACTIVE'
  last_login: string | null
}

function SuperAdminAdminsPage() {
  const { logout, user } = useAuth()
  const pendingApproval = usePendingApprovalCount()
  const [admins, setAdmins] = useState<ManagedAdmin[]>([])
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [loading, setLoading] = useState(true)
  const [busyAdminId, setBusyAdminId] = useState<number | null>(null)
  const [inviting, setInviting] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const loadAdmins = useCallback(async () => {
    const result = await resourceRequest<ManagedAdmin[]>(
      'auth/super-admin/admins/',
    )
    setAdmins(result)
  }, [])

  useEffect(() => {
    let active = true
    resourceRequest<ManagedAdmin[]>('auth/super-admin/admins/')
      .then((result) => {
        if (active) setAdmins(result)
      })
      .catch((caught: unknown) => {
        if (active) {
          setError(caught instanceof Error ? caught.message : 'Could not load admins.')
        }
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  async function inviteAdmin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setInviting(true)
    setError('')
    setNotice('')
    try {
      const invited = await resourceRequest<ManagedAdmin>(
        'auth/super-admin/admins/',
        {
          method: 'POST',
          body: JSON.stringify({ name, email }),
        },
      )
      setName('')
      setEmail('')
      setNotice(`Invitation sent to ${invited.email}.`)
      await loadAdmins()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not invite admin.')
      if (caught instanceof ApiError && caught.status === 503) {
        try {
          await loadAdmins()
        } catch (loadError) {
          setError(
            `${caught.message} The invite was created, but the admin list could not be refreshed: ` +
              (loadError instanceof Error ? loadError.message : 'unknown error'),
          )
        }
      }
    } finally {
      setInviting(false)
    }
  }

  async function resendInvite(admin: ManagedAdmin) {
    setBusyAdminId(admin.id)
    setError('')
    setNotice('')
    try {
      const result = await resourceRequest<{ detail: string }>(
        `auth/super-admin/admins/${admin.id}/resend/`,
        { method: 'POST' },
      )
      setNotice(`${result.detail} (${admin.email})`)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not resend invite.')
    } finally {
      setBusyAdminId(null)
    }
  }

  async function revokeAdmin(admin: ManagedAdmin) {
    if (!window.confirm(`Revoke access for ${admin.name} (${admin.email})?`)) {
      return
    }
    setBusyAdminId(admin.id)
    setError('')
    setNotice('')
    try {
      await resourceRequest<void>(`auth/super-admin/admins/${admin.id}/`, {
        method: 'DELETE',
      })
      setNotice(`Access revoked for ${admin.email}.`)
      await loadAdmins()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not revoke admin.')
    } finally {
      setBusyAdminId(null)
    }
  }

  async function signOut() {
    try {
      await logout()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not sign out.')
    }
  }

  return (
    <main className="dashboard-page">
      <header className="dashboard-header">
        <Brand />
        <AdminNavigation
          pendingCount={pendingApproval.count}
          countError={pendingApproval.error}
          isSuperAdmin={user?.role === 'SUPER_ADMIN'}
          onSignOut={signOut}
        />
      </header>
      <section className="admin-management-content">
        <div className="groups-heading">
          <span className="eyebrow">SUPER ADMIN TOOLS</span>
          <h1>Manage admins</h1>
          <p>Invite administrators and control their access to Okuhle Digital.</p>
        </div>
        <form className="admin-invite-form" onSubmit={inviteAdmin}>
          <div className="admin-invite-fields">
            <Field
              label="Admin name"
              value={name}
              onChange={setName}
              autoComplete="name"
            />
            <Field
              label="Admin email"
              type="email"
              value={email}
              onChange={setEmail}
              autoComplete="email"
            />
          </div>
          <button className="primary-button" disabled={inviting} type="submit">
            {inviting ? 'Sending invite…' : 'Invite admin'}
          </button>
        </form>
        {error && <Message>{error}</Message>}
        {notice && <Message kind="success">{notice}</Message>}
        <section className="student-section admin-list-section">
          <div className="group-list-heading">
            <h2>Administrators</h2>
            <span>{admins.length}</span>
          </div>
          {loading ? (
            <p className="groups-empty" role="status">Loading admins…</p>
          ) : admins.length === 0 ? (
            <p className="groups-empty">No admins have been invited yet.</p>
          ) : (
            <div className="active-students-table-wrap">
              <table className="admin-management-table">
                <thead>
                  <tr>
                    <th scope="col">Admin</th>
                    <th scope="col">Status</th>
                    <th scope="col">Last login</th>
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {admins.map((admin) => {
                    const isBusy = busyAdminId === admin.id
                    return (
                      <tr key={admin.id}>
                        <td>
                          <strong>{admin.name}</strong>
                          <span>{admin.email}</span>
                        </td>
                        <td>
                          <span className={`admin-status-badge ${admin.status.toLowerCase()}`}>
                            {admin.status === 'INVITED' ? 'Invited' : 'Active'}
                          </span>
                        </td>
                        <td>
                          {admin.last_login ? (
                            <time dateTime={admin.last_login}>
                              {new Date(admin.last_login).toLocaleString()}
                            </time>
                          ) : (
                            'Never'
                          )}
                        </td>
                        <td>
                          <div className="admin-management-actions">
                            {admin.status === 'INVITED' && (
                              <button
                                className="text-button"
                                disabled={isBusy}
                                onClick={() => void resendInvite(admin)}
                                type="button"
                              >
                                {isBusy ? 'Sending…' : 'Resend invite'}
                              </button>
                            )}
                            <button
                              className="danger-button"
                              disabled={isBusy}
                              onClick={() => void revokeAdmin(admin)}
                              type="button"
                            >
                              {isBusy ? 'Updating…' : 'Revoke access'}
                            </button>
                          </div>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </section>
    </main>
  )
}

function SuperAdminSettingsPage() {
  const { logout, user } = useAuth()
  const pendingApproval = usePendingApprovalCount()
  const [currentPassword, setCurrentPassword] = useState('')
  const [newEmail, setNewEmail] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function submitChange(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setNotice('')
    const change: {
      current_password: string
      new_email?: string
      new_password?: string
    } = {
      current_password: currentPassword,
    }
    if (newEmail.trim()) change.new_email = newEmail.trim()
    if (newPassword) change.new_password = newPassword

    try {
      const result = await resourceRequest<{ detail: string }>(
        'auth/super-admin/account/change-request/',
        {
          method: 'POST',
          body: JSON.stringify(change),
        },
      )
      setCurrentPassword('')
      setNewEmail('')
      setNewPassword('')
      setNotice(result.detail)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not request account change.')
    } finally {
      setBusy(false)
    }
  }

  async function signOut() {
    try {
      await logout()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not sign out.')
    }
  }

  return (
    <main className="dashboard-page">
      <header className="dashboard-header">
        <Brand />
        <AdminNavigation
          pendingCount={pendingApproval.count}
          countError={pendingApproval.error}
          isSuperAdmin={user?.role === 'SUPER_ADMIN'}
          onSignOut={signOut}
        />
      </header>
      <section className="admin-management-content">
        <div className="groups-heading">
          <span className="eyebrow">SUPER ADMIN SETTINGS</span>
          <h1>Change my email or password</h1>
          <p>Enter your current password to request a protected account change.</p>
        </div>
        <div className="super-admin-settings-card">
          {error && <Message>{error}</Message>}
          {notice && <Message kind="success">{notice}</Message>}
          <form className="super-admin-settings-form" onSubmit={submitChange}>
            <Field
              label="Current password"
              type="password"
              value={currentPassword}
              onChange={setCurrentPassword}
              autoComplete="current-password"
            />
            <Field
              label="New email"
              type="email"
              value={newEmail}
              onChange={setNewEmail}
              autoComplete="email"
              required={false}
            />
            <Field
              label="New password"
              type="password"
              value={newPassword}
              onChange={setNewPassword}
              autoComplete="new-password"
              required={false}
              minLength={8}
            />
            <p className="field-hint">
              Enter at least one new value. Email changes are confirmed at the new
              address; password-only changes are confirmed at your current email.
            </p>
            <button
              className="primary-button"
              disabled={busy || !currentPassword || (!newEmail.trim() && !newPassword)}
              type="submit"
            >
              {busy ? 'Sending confirmation…' : 'Send confirmation email'}
            </button>
          </form>
        </div>
      </section>
    </main>
  )
}

function SuperAdminChangeConfirmPage() {
  const [searchParams] = useSearchParams()
  const { logout, user } = useAuth()
  const pendingApproval = usePendingApprovalCount()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const token = searchParams.get('token') ?? ''

  async function confirmChange() {
    setBusy(true)
    setError('')
    try {
      const result = await resourceRequest<{
        detail: string
        password_changed: boolean
      }>('auth/super-admin/account/change-confirm/', {
        method: 'POST',
        body: JSON.stringify({ token }),
      })
      setNotice(result.detail)
      setConfirmed(true)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not confirm account change.')
    } finally {
      setBusy(false)
    }
  }

  async function signOut() {
    try {
      await logout()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not sign out.')
    }
  }

  return (
    <main className="dashboard-page">
      <header className="dashboard-header">
        <Brand />
        <AdminNavigation
          pendingCount={pendingApproval.count}
          countError={pendingApproval.error}
          isSuperAdmin={user?.role === 'SUPER_ADMIN'}
          onSignOut={signOut}
        />
      </header>
      <section className="dashboard-card">
        <span className="eyebrow">SUPER ADMIN SETTINGS</span>
        <h1>Confirm account change</h1>
        <p>Confirm the requested change to your super-admin account.</p>
        {error && <Message>{error}</Message>}
        {notice && <Message kind="success">{notice}</Message>}
        {!confirmed && (
          <button
            className="primary-button button-link"
            disabled={busy || !token}
            onClick={() => void confirmChange()}
            type="button"
          >
            {busy ? 'Confirming…' : 'Confirm change'}
          </button>
        )}
        {!token && !confirmed && (
          <Message>The confirmation link does not contain a token.</Message>
        )}
        <Link className="secondary-button button-link" to="/admin">
          Return to admin home
        </Link>
      </section>
    </main>
  )
}

function App() {
  return (
    <Routes>
      <Route path="/" element={<HomeRedirect />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/signup" element={<SignupPage />} />
      <Route path="/check-email" element={<CheckEmailPage />} />
      <Route path="/verify-email" element={<VerifyEmailPage />} />
      <Route path="/accept-invite" element={<AcceptInvitePage />} />
      <Route path="/password-reset" element={<PasswordResetPage />} />
      <Route path="/password-reset/confirm" element={<PasswordResetConfirmPage />} />
      <Route
        path="/admin"
        element={
          <ProtectedRoute allow={(user) => user.role === 'SUPER_ADMIN' || user.role === 'ADMIN'}>
            <StatusPage
              heading="Welcome to your admin space."
              detail="Manage student groups and organize learning materials from your admin space."
            />
          </ProtectedRoute>
        }
      />
      <Route
        path="/admin/groups"
        element={
          <ProtectedRoute allow={(user) => user.role === 'SUPER_ADMIN' || user.role === 'ADMIN'}>
            <AdminGroupsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/admin/students"
        element={
          <ProtectedRoute allow={(user) => user.role === 'SUPER_ADMIN' || user.role === 'ADMIN'}>
            <AdminStudentsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/admin/admins"
        element={
          <ProtectedRoute allow={(user) => user.role === 'SUPER_ADMIN'}>
            <SuperAdminAdminsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/admin/settings/confirm"
        element={
          <ProtectedRoute allow={(user) => user.role === 'SUPER_ADMIN'}>
            <SuperAdminChangeConfirmPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/admin/settings"
        element={
          <ProtectedRoute allow={(user) => user.role === 'SUPER_ADMIN'}>
            <SuperAdminSettingsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/student"
        element={
          <ProtectedRoute allow={(user) => user.role === 'STUDENT' && user.status === 'ACTIVE'}>
            <StatusPage
              heading="Your learning space is ready."
              detail="Materials shared with your groups will appear here."
            />
          </ProtectedRoute>
        }
      />
      <Route
        path="/waiting"
        element={
          <ProtectedRoute allow={(user) => user.role === 'STUDENT' && user.status === 'PENDING_APPROVAL'}>
            <StatusPage
              heading="You’re in the queue."
              detail="Your email is verified. An administrator will review your account, and we’ll check for updates automatically every 15 seconds."
              pollForApproval
            />
          </ProtectedRoute>
        }
      />
      <Route
        path="/declined"
        element={
          <ProtectedRoute allow={(user) => user.role === 'STUDENT' && user.status === 'REJECTED'}>
            <StatusPage
              heading="Request declined."
              detail="Your request to join this learning platform was declined. Contact an administrator if you think this is a mistake."
            />
          </ProtectedRoute>
        }
      />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

export default App
