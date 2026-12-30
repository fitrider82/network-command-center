import { useEffect, useState } from 'react'

import {
  ResponsiveContainer,
  LineChart,
  CartesianGrid,
  XAxis,
  YAxis,
  Tooltip,
  Legend,
  Line
} from 'recharts'

export default function SpeedTest() {
  const [history, setHistory] = useState([])
  const [running, setRunning] = useState(false)
  const [error, setError] = useState(null)

  async function loadHistory() {
    const response = await fetch('/api/speedtest/history')

    if (!response.ok) {
      throw new Error('Unable to retrieve speed history')
    }

    return response.json()
  }

  useEffect(() => {
    let active = true

    async function refresh() {
      try {
        const data = await loadHistory()

        if (active) setHistory(data)

      } catch (err) {
        if (active) setError(err.message)
      }
    }

    refresh()

    const timer = setInterval(refresh, 30000)

    return () => {
      active = false
      clearInterval(timer)
    }
  }, [])

  async function startTest() {
    setRunning(true)
    setError(null)

    try {
      const response = await fetch('/api/speedtest/run', {
        method: 'POST',
        headers: {
          'X-Command-Center-Request': '1'
        }
      })

      if (!response.ok) {
        const data = await response.json()
        throw new Error(data.detail || 'Speed test failed')
      }

      setHistory(await loadHistory())

    } catch (err) {
      setError(err.message)

    } finally {
      setRunning(false)
    }
  }

  const latest = history.at(-1)

  const chartData = history.map(row => ({
    ...row,
    time: new Date(row.timestamp).toLocaleString([], {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit'
    })
  }))

  return (
    <section className="panel">
      <h2>Internet Speed</h2>

      <div className="metrics">
        <div className="metric">
          <p>Download</p>
          <h2>
            {latest?.download_mbps ?? '—'}
            <small> Mbps</small>
          </h2>
        </div>

        <div className="metric">
          <p>Upload</p>
          <h2>
            {latest?.upload_mbps ?? '—'}
            <small> Mbps</small>
          </h2>
        </div>

        <div className="metric">
          <p>Test Latency</p>
          <h2>
            {latest?.ping_ms ?? '—'}
            <small> ms</small>
          </h2>
        </div>
      </div>

      <button
        onClick={startTest}
        disabled={running}
      >
        {running ? 'Testing connection...' : 'Run Speed Test'}
      </button>

      {error && <p className="error">{error}</p>}

      {latest && (
        <p style={{ marginTop: '14px' }}>
          Last test: {new Date(latest.timestamp).toLocaleString()}
          {' · '}
          {latest.server}
        </p>
      )}

      {history.length > 0 && (
        <ResponsiveContainer width="100%" height={280}>
          <LineChart data={chartData}>
            <CartesianGrid
              stroke="#263244"
              strokeDasharray="3 3"
            />

            <XAxis dataKey="time" stroke="#94a3b8" />
            <YAxis stroke="#94a3b8" unit=" Mbps" />
            <Tooltip />
            <Legend />

            <Line
              dataKey="download_mbps"
              name="Download"
              stroke="#34d399"
              strokeWidth={2}
            />

            <Line
              dataKey="upload_mbps"
              name="Upload"
              stroke="#38bdf8"
              strokeWidth={2}
            />
          </LineChart>
        </ResponsiveContainer>
      )}
    </section>
  )
}