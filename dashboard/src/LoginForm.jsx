import { useState } from 'react'

export default function LoginForm({
  onAuthenticated,
  initialError
}) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState(initialError)

  async function login(event) {
    event.preventDefault()
    setSubmitting(true)
    setError(null)

    try {
      const response = await fetch('/api/auth/login', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-Command-Center-Request': '1'
        },
        body: JSON.stringify({ username, password })
      })
      const result = await response.json()

      if (!response.ok) {
        throw new Error(result.detail || 'Unable to sign in')
      }

      onAuthenticated()
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <main className="login-page">
      <form className="login-card" onSubmit={login} method="post">
        <div className="brand">
          Command Center
          <small>Network Operations</small>
        </div>

        <h1>Sign in</h1>
        <p>Your session stays signed in securely for 30 days.</p>

        <label htmlFor="username">Username</label>
        <input
          id="username"
          name="username"
          type="text"
          autoComplete="username"
          autoCapitalize="none"
          spellCheck="false"
          required
          value={username}
          disabled={submitting}
          onChange={event => setUsername(event.target.value)}
        />

        <label htmlFor="password">Password</label>
        <input
          id="password"
          name="password"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          disabled={submitting}
          onChange={event => setPassword(event.target.value)}
        />

        {error && <p className="error" role="alert">{error}</p>}

        <button type="submit" disabled={submitting}>
          {submitting ? 'Signing in...' : 'Sign in'}
        </button>
      </form>
    </main>
  )
}
