import { useEffect, useRef, useState } from 'react'

const WATCHDOG_MS = 10000
const RECONNECT_MS = 3000

function mergeDevices(current, state) {
  // A stale snapshot is older than what /api/devices already returned.
  if (state.stale && current.length) return current

  const live = new Map(state.devices.map(device => [device.mac, device]))
  const known = new Set(current.map(device => device.mac))

  return [
    ...current.map(device => ({ ...device, ...live.get(device.mac) })),
    ...state.devices.filter(device => !known.has(device.mac))
  ]
}

export default function useLiveMonitoring(setDevices) {
  const [monitoring, setMonitoring] = useState(null)
  const [connected, setConnected] = useState(false)
  const [pollError, setPollError] = useState(null)
  const [serverNow, setServerNow] = useState(() => Date.now())
  // Browser clock minus server clock, so ages do not depend on the viewer.
  const clockOffset = useRef(0)

  useEffect(() => {
    let active = true
    let open = false
    let source = null
    let reconnectTimer = null
    let lastEventAt = Date.now()
    let lastPollAt = 0
    let pollInterval = 3000

    function syncClock(serverTime) {
      if (!serverTime) return
      clockOffset.current = Date.now() - Date.parse(serverTime)
      setServerNow(Date.parse(serverTime))
    }

    function apply(state) {
      syncClock(state.server_time)
      pollInterval = (state.interval_seconds || 3) * 1000
      setMonitoring(state)
      setDevices(current => mergeDevices(current, state))
      setPollError(null)
    }

    async function poll() {
      lastPollAt = Date.now()

      try {
        const response = await fetch('/api/monitoring', {
          credentials: 'same-origin'
        })

        if (!response.ok) {
          if (response.status === 401) {
            window.dispatchEvent(
              new Event('command-center-auth-required')
            )
          }

          throw new Error(`Live status request failed: HTTP ${response.status}`)
        }

        const state = await response.json()
        if (active) apply(state)
      } catch (err) {
        if (active) setPollError(err.message)
      }
    }

    function disconnected() {
      open = false
      setConnected(false)
    }

    function connect() {
      clearTimeout(reconnectTimer)
      reconnectTimer = null
      lastEventAt = Date.now()
      source = new EventSource('/api/events', { withCredentials: true })

      source.onopen = () => {
        open = true
        lastEventAt = Date.now()
        setConnected(true)
      }

      source.addEventListener('monitoring', event => {
        lastEventAt = Date.now()
        apply(JSON.parse(event.data))
      })

      source.addEventListener('heartbeat', event => {
        lastEventAt = Date.now()
        syncClock(JSON.parse(event.data).server_time)
      })

      source.onerror = () => {
        disconnected()

        // The browser retries dropped connections itself, but gives up for
        // good after an HTTP error such as a 502 while the API restarts.
        if (source.readyState === EventSource.CLOSED && !reconnectTimer) {
          reconnectTimer = setTimeout(connect, RECONNECT_MS)
        }
      }
    }

    connect()

    const timer = setInterval(() => {
      const now = Date.now()
      setServerNow(now - clockOffset.current)

      if (!reconnectTimer && now - lastEventAt > WATCHDOG_MS) {
        source.close()
        disconnected()
        connect()
      }

      if (!open && now - lastPollAt >= pollInterval) poll()
    }, 1000)

    return () => {
      active = false
      clearInterval(timer)
      clearTimeout(reconnectTimer)
      source.close()
    }
  }, [setDevices])

  return { monitoring, connected, pollError, serverNow }
}
