import { useEffect, useState, useRef } from 'react'

export default function ScanControl() {
  const [status, setStatus] = useState({ status: 'idle' })
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState(null)

  const lastFinished = useRef(null)

  useEffect(() => {
    let active = true

    async function checkStatus() {
      try {
        const response = await fetch('/api/scan/status')

        if (!response.ok) {
          throw new Error('Unable to retrieve scan status')
        }

        const data = await response.json()

        if (!active) return

        setStatus(data)
        setError(null)

        if (
          ['completed', 'completed_with_errors', 'failed']
            .includes(data.status) &&
          lastFinished.current !== data.job_id
        ) {
          lastFinished.current = data.job_id

          window.dispatchEvent(
            new Event('command-center-refresh')
          )
        }

      } catch (err) {
        if (active) setError(err.message)
      }
    }

    checkStatus()

    const timer = setInterval(checkStatus, 2000)

    return () => {
      active = false
      clearInterval(timer)
    }
  }, [])

  async function startScan() {
    setSubmitting(true)
    setError(null)

    try {
      const response = await fetch('/api/scan', {
        method: 'POST',
        headers: {
          'X-Command-Center-Request': '1'
        }
      })

      if (!response.ok) {
        throw new Error(`Unable to start scan: HTTP ${response.status}`)
      }

      setStatus(await response.json())

    } catch (err) {
      setError(err.message)

    } finally {
      setSubmitting(false)
    }
  }

  const busy = submitting ||
    ['queued', 'running'].includes(status.status)

  return (
    <section className="panel">
      <h2>Manual Network Scan</h2>

      <p>
        Refresh network telemetry, discover devices
        and check monitored equipment.
      </p>

      <button
        onClick={startScan}
        disabled={busy}
        style={{ padding: '12px 24px' }}
      >
        {busy ? 'Scanning...' : 'Scan Now'}
      </button>

      {status.status === 'running' && status.step && (
        <progress
          className="scan-progress"
          value={status.step - 1}
          max={status.total_steps}
          aria-label="Scan progress"
        />
      )}

      {status.message && (
        <p
          className={status.status === 'failed' ? 'error' : undefined}
          style={{ marginTop: '16px' }}
          role="status"
        >
          {status.status === 'running' && status.step &&
            `Step ${status.step} of ${status.total_steps}: `}
          {status.message}
        </p>
      )}

      {status.results?.map(result => (
        <p key={result}>{result}</p>
      ))}

      {status.errors?.map(message => (
        <p className="error" key={message}>{message}</p>
      ))}

      {status.updated_at && (
        <small>
          Last update: {
            new Date(status.updated_at).toLocaleString()
          }
        </small>
      )}

      {error && <p className="error">{error}</p>}
    </section>
  )
}