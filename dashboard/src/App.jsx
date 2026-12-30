import { useEffect, useState } from 'react'
import {
  BrowserRouter, Routes, Route,
  NavLink, Link, useParams
} from 'react-router-dom'

import {
  LineChart, Line, XAxis, YAxis, Tooltip,
  ResponsiveContainer, CartesianGrid, Legend
} from 'recharts'

import ScanControl from './ScanControl.jsx'

import SpeedTest from './SpeedTest.jsx'

const CATEGORIES = [
  'Uncategorized', 'Network', 'Computer',
  'Mobile', 'Server', 'Smart Home',
  'Camera', 'Printer', 'Media', 'Other'
]

async function request(url, options = {}) {
  const response = await fetch(url, options)

  if (!response.ok) {
    throw new Error(`HTTP ${response.status}: ${url}`)
  }

  return response.json()
}

function formatTime(timestamp) {
  return timestamp
    ? new Date(timestamp).toLocaleString()
    : '—'
}

function milliseconds(value) {
  return value == null ? '—' : Number(value).toFixed(2)
}

function recentlySeen(device) {
  return Date.now() -
    new Date(device.last_seen).getTime() < 900000
}

function probeStatus(device) {
  if (!device.monitor_enabled) return 'Not monitored'
  if (!device.last_checked) return 'Awaiting check'
  if (device.checked_ip !== device.ip) return 'IP changed'

  if (
    Date.now() -
    new Date(device.last_checked).getTime() > 300000
  ) {
    return 'Stale measurement'
  }

  if (device.check_error) return 'Check error'

  return device.icmp_reachable === 1
    ? 'Responding'
    : 'No ICMP response'
}

function withTimeLabel(rows) {
  return rows.map(row => ({
    ...row,
    time: new Date(row.timestamp).toLocaleTimeString(
      [], { hour: '2-digit', minute: '2-digit' }
    )
  }))
}

function MetricCard({ label, value, unit, layer }) {
  return (
    <div className="metric">
      <span className="layer">{layer}</span>
      <p>{label}</p>
      <h2>{value ?? '—'} <small>{unit}</small></h2>
    </div>
  )
}

function MonitoringToggle({ device, onToggle, busy }) {
  return (
    <label className="monitor-toggle">
      <input
        type="checkbox"
        checked={Boolean(device.monitor_enabled)}
        disabled={busy !== null}
        onChange={event =>
          onToggle(device, event.target.checked)
        }
      />
      Monitor device
    </label>
  )
}

function StatusBadge({ device }) {
  const status = probeStatus(device)

  const color =
    status === 'Responding' ? 'success' :
    status === 'No ICMP response' ? 'danger' :
    'neutral'

  return (
    <span className={`status ${color}`}>
      {status}
    </span>
  )
}

function Overview({ latest, history, devices }) {
  const monitoredCount = devices.filter(
    device => device.monitor_enabled
  ).length

  return (
    <>
      <div className="page-heading">
        <h1>Network Overview</h1>
        <p>Real-time network performance and health</p>
      </div>

      <section className="metrics">
        <MetricCard label="Ethernet Link"
          value={latest?.ethernet?.speed_mbps}
          unit="Mbps" layer="L1 · Physical" />

        <MetricCard label="Gateway Latency"
          value={milliseconds(latest?.gateway?.avg_ms)}
          unit="ms" layer="L3 · Network" />

        <MetricCard label="Primary Latency"
          value={milliseconds(latest?.primary?.avg_ms)}
          unit="ms" layer="L3 · Network" />

        <MetricCard label="Packet Loss"
          value={latest?.primary?.packet_loss_pct}
          unit="%" layer="L3 · Network" />

        <MetricCard label="DNS Resolution"
          value={milliseconds(latest?.dns?.resolution_ms)}
          unit="ms" layer="L7 · Application" />

        <MetricCard label="Known Devices"
          value={devices.length}
          unit="devices" layer="L2 / L3" />

        <MetricCard label="Recently Seen"
          value={devices.filter(recentlySeen).length}
          unit="devices" layer="L2 / L3" />

        <MetricCard label="Monitored Devices"
          value={monitoredCount}
          unit="devices" layer="L3 · ICMP" />
      </section>

      <section className="panel">
        <h2>Latency History</h2>
        <p>Last 60 measurements</p>

        <ResponsiveContainer width="100%" height={300}>
          <LineChart data={history}>
            <CartesianGrid
              stroke="#263244"
              strokeDasharray="3 3"
            />

            <XAxis dataKey="time" stroke="#94a3b8" />
            <YAxis stroke="#94a3b8" unit="ms" />
            <Tooltip />
            <Legend />

            <Line dataKey="gateway_ms"
              name="Gateway" stroke="#34d399"
              dot={false} strokeWidth={2} />

            <Line dataKey="primary_ms"
              name="Primary" stroke="#38bdf8"
              dot={false} strokeWidth={2} />

            <Line dataKey="secondary_ms"
              name="Secondary" stroke="#a78bfa"
              dot={false} strokeWidth={2} />
          </LineChart>
        </ResponsiveContainer>
      </section>

      <SpeedTest />
      <ScanControl />
    </>
  )
}

function Devices({ devices, onToggle, busy }) {
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState('All')

  const filtered = devices.filter(device => {
    const matchesSearch = [
      device.name,
      device.ip,
      device.mac,
      device.manufacturer,
      device.category
    ].some(value =>
      String(value ?? '')
        .toLowerCase()
        .includes(search.toLowerCase())
    )

    return matchesSearch &&
      (category === 'All' || device.category === category)
  })

  return (
    <>
      <div className="page-heading">
        <h1>Devices</h1>
        <p>{devices.length} discovered devices</p>
      </div>

      <div className="filters">
        <input
          type="search"
          placeholder="Search devices..."
          value={search}
          onChange={event => setSearch(event.target.value)}
        />

        <select
          value={category}
          onChange={event => setCategory(event.target.value)}
        >
          <option value="All">All categories</option>

          {CATEGORIES.map(item => (
            <option key={item} value={item}>
              {item}
            </option>
          ))}
        </select>
      </div>

      <div className="device-grid">
        {filtered.map(device => (
          <article className="device-card" key={device.mac}>
            <div className="device-card-heading">
              <div>
                <h3>{device.name || 'Unnamed Device'}</h3>
                <p>{device.ip}</p>
              </div>

              <span className="category">
                {device.category || 'Uncategorized'}
              </span>
            </div>

            <StatusBadge device={device} />

            <dl>
              <dt>Manufacturer</dt>
              <dd>{device.manufacturer || 'Unknown'}</dd>

              <dt>MAC Address</dt>
              <dd>{device.mac}</dd>

              <dt>Latency</dt>
              <dd>
                {probeStatus(device) === 'Responding'
                  ? `${milliseconds(device.latency_ms)} ms`
                  : '—'}
              </dd>

              <dt>Last Seen</dt>
              <dd>{formatTime(device.last_seen)}</dd>
            </dl>

            <div className="device-actions">
              <MonitoringToggle
                device={device}
                onToggle={onToggle}
                busy={busy}
              />

              <Link
                className="button"
                to={`/devices/${encodeURIComponent(device.mac)}`}
              >
                View Details
              </Link>
            </div>
          </article>
        ))}
      </div>

      {filtered.length === 0 && <p>No matching devices.</p>}
    </>
  )
}

function DeviceDetails({
  device, onToggle, busy, onUpdate
}) {
  const [history, setHistory] = useState([])
  const [draft, setDraft] = useState(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)
  const [historyError, setHistoryError] = useState(null)

  useEffect(() => {
    let active = true

    async function loadHistory() {
      try {
        const result = await request(
          `/api/devices/${encodeURIComponent(device.mac)}/history?limit=60`
        )

        if (active) {
          setHistory(withTimeLabel(result))
          setHistoryError(null)
        }
      } catch (err) {
        if (active) setHistoryError(err.message)
      }
    }

    loadHistory()
    const timer = setInterval(loadHistory, 15000)

    return () => {
      active = false
      clearInterval(timer)
    }
  }, [device.mac])

  async function saveDevice(event) {
    event.preventDefault()
    setSaving(true)
    setError(null)

    try {
      const updated = await request(
        `/api/devices/${encodeURIComponent(device.mac)}`,
        {
          method: 'PATCH',
          headers: {
            'Content-Type': 'application/json',
            'X-Command-Center-Request': '1'
          },
          body: JSON.stringify(draft)
        }
      )

      onUpdate(updated)
      setDraft(null)

    } catch (err) {
      setError(err.message)

    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <Link className="back-link" to="/devices">
        ← Back to Devices
      </Link>

      <div className="page-heading">
        <h1>{device.name || 'Unnamed Device'}</h1>
        <p>{device.ip} · {device.manufacturer}</p>
      </div>

      <section className="metrics">
        <MetricCard label="Latency"
          value={probeStatus(device) === 'Responding'
            ? milliseconds(device.latency_ms) : '—'}
          unit="ms" layer="L3 · ICMP" />

        <MetricCard label="Packet Loss"
          value={probeStatus(device) === 'Responding' ||
            probeStatus(device) === 'No ICMP response'
              ? device.packet_loss_pct : null}
          unit="%" layer="L3 · ICMP" />

        <MetricCard label="Stored Checks"
          value={history.length}
          unit="recent checks" layer="History" />
      </section>

      <section className="panel">
        <h2>Device Configuration</h2>

        <StatusBadge device={device} />

        <dl>
          <dt>MAC Address</dt>
          <dd>{device.mac}</dd>

          <dt>Category</dt>
          <dd>{device.category}</dd>

          <dt>First Seen</dt>
          <dd>{formatTime(device.first_seen)}</dd>

          <dt>Last Seen</dt>
          <dd>{formatTime(device.last_seen)}</dd>

          <dt>Last Checked</dt>
          <dd>{formatTime(device.last_checked)}</dd>
        </dl>

        <div className="device-actions">
          <MonitoringToggle
            device={device}
            onToggle={onToggle}
            busy={busy}
          />

          <button onClick={() => setDraft({
            name: device.name || '',
            category: device.category || 'Uncategorized'
          })}>
            Edit Device
          </button>
        </div>

        {draft && (
          <form className="edit-form" onSubmit={saveDevice}>
            {error && <p className="error">{error}</p>}

            <label htmlFor="name">Device Name</label>
            <input
              id="name"
              value={draft.name}
              maxLength={80}
              disabled={saving}
              onChange={event => setDraft(current => ({
                ...current,
                name: event.target.value
              }))}
            />

            <label htmlFor="category">Category</label>
            <select
              id="category"
              value={draft.category}
              disabled={saving}
              onChange={event => setDraft(current => ({
                ...current,
                category: event.target.value
              }))}
            >
              {CATEGORIES.map(item => (
                <option key={item}>{item}</option>
              ))}
            </select>

            <div className="device-actions">
              <button type="submit" disabled={saving}>
                {saving ? 'Saving...' : 'Save Changes'}
              </button>

              <button
                type="button"
                disabled={saving}
                onClick={() => setDraft(null)}
              >
                Cancel
              </button>
            </div>
          </form>
        )}
      </section>

      <section className="panel">
        <h2>Device Latency History</h2>

        {historyError && (
          <p className="error">{historyError}</p>
        )}

        {!history.length ? (
          <p>No measurements recorded yet.</p>
        ) : (
          <>
            <p>
              {history.filter(row => row.reachable === 1).length}
              {' of '}
              {history.length}
              {' checks returned an ICMP response.'}
            </p>

            <ResponsiveContainer width="100%" height={280}>
              <LineChart data={history}>
                <CartesianGrid
                  stroke="#263244"
                  strokeDasharray="3 3"
                />

                <XAxis dataKey="time" stroke="#94a3b8" />
                <YAxis stroke="#94a3b8" unit="ms" />
                <Tooltip />

                <Line
                  dataKey="avg_ms"
                  name="Device latency"
                  stroke="#38bdf8"
                  strokeWidth={2}
                  dot={false}
                  connectNulls={false}
                />
              </LineChart>
            </ResponsiveContainer>

            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Device Name</th>
                    <th>Timestamp</th>
                    <th>Latency</th>
                    <th>Packet Loss</th>
                    <th>Response</th>
                  </tr>
                </thead>

                <tbody>
                  {[...history].reverse().map((row, index) => (
                    <tr key={`${row.timestamp}-${index}`}>
                      <td>{row.device_name}</td>
                      <td>{formatTime(row.timestamp)}</td>
                      <td>{milliseconds(row.avg_ms)} ms</td>
                      <td>{row.packet_loss_pct ?? '—'}%</td>
                      <td>
                        {row.error ? 'Check error' :
                          row.reachable ? 'Responding' :
                          'No ICMP response'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>
    </>
  )
}

function DeviceRoute({ devices, loaded, ...props }) {
  const { mac } = useParams()

  const device = devices.find(
    item => item.mac === mac
  )

  if (!device) {
    return <p>{loaded ? 'Device not found.' : 'Loading device...'}</p>
  }

  return (
    <DeviceDetails
      key={device.mac}
      device={device}
      {...props}
    />
  )
}

function CommandCenter() {
  const [latest, setLatest] = useState(null)
  const [history, setHistory] = useState([])
  const [devices, setDevices] = useState([])
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(null)
  const [monitorError, setMonitorError] = useState(null)
  const [lastRefresh, setLastRefresh] = useState(() => Date.now())

  useEffect(() => {
    let active = true

    async function load() {
      try {
        const [latestData, historyData, deviceData] =
          await Promise.all([
            request('/api/latest'),
            request('/api/history?limit=60'),
            request('/api/devices')
          ])

        if (!active) return

        setLatest(latestData)
        setHistory(withTimeLabel(historyData))
        setDevices(deviceData)
        setLoaded(true)
        setError(null)
        setLastRefresh(Date.now())

      } catch (err) {
        if (active) setError(err.message)
      }
    }

    load()
    const timer = setInterval(load, 15000)
    window.addEventListener('command-center-refresh', load)

    return () => {
      active = false
      clearInterval(timer)
      window.removeEventListener('command-center-refresh', load)
    }
  }, [])

  function updateLocalDevice(updated) {
    setDevices(current =>
      current.map(device =>
        device.mac === updated.mac
          ? { ...device, ...updated }
          : device
      )
    )
  }

  async function toggleMonitoring(device, enabled) {
    setBusy(device.mac)
    setMonitorError(null)

    try {
      const updated = await request(
        `/api/devices/${encodeURIComponent(device.mac)}/monitoring`,
        {
          method: 'PATCH',
          headers: {
            'Content-Type': 'application/json',
            'X-Command-Center-Request': '1'
          },
          body: JSON.stringify({ enabled })
        }
      )

      updateLocalDevice(updated)

    } catch (err) {
      setMonitorError(err.message)

    } finally {
      setBusy(null)
    }
  }

  const healthy = !error && latest &&
    latest.gateway?.reachable &&
    latest.primary?.reachable &&
    latest.secondary?.reachable &&
    latest.dns?.resolved &&
    lastRefresh -
    new Date(latest.timestamp).getTime() < 150000

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          Command Center
          <small>Network Operations</small>
        </div>

        <nav>
          <NavLink to="/" end>Overview</NavLink>
          <NavLink to="/devices">Devices</NavLink>
        </nav>

        <div className={
          `status ${healthy ? 'success' : 'danger'}`
        }>
          {healthy ? 'Probes healthy' : 'Check status'}
        </div>
      </aside>

      <main className="main-content">
        {error && <p className="error">{error}</p>}
        {monitorError && <p className="error">{monitorError}</p>}

        <Routes>
          <Route path="/" element={
            <Overview latest={latest}
              history={history} devices={devices} />
          } />

          <Route path="/devices" element={
            <Devices devices={devices}
              onToggle={toggleMonitoring} busy={busy} />
          } />

          <Route path="/devices/:mac" element={
            <DeviceRoute
              devices={devices}
              loaded={loaded}
              onToggle={toggleMonitoring}
              busy={busy}
              onUpdate={updateLocalDevice}
            />
          } />

          <Route path="*" element={<p>Page not found.</p>} />
        </Routes>

        <footer>
          Last network measurement: {formatTime(latest?.timestamp)}
        </footer>
      </main>
    </div>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <CommandCenter />
    </BrowserRouter>
  )
}