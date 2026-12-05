const API = import.meta.env.VITE_API_URL || '/api'

export async function planTrip(payload) {
  let res
  try {
    res = await fetch(`${API}/plan/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  } catch {
    throw new Error('Cannot reach the RouteWise server. Is the backend running?')
  }
  let data
  try {
    data = await res.json()
  } catch {
    throw new Error(`Server error (HTTP ${res.status}). Check the backend terminal for the details.`)
  }
  if (!res.ok) throw new Error(data.error || 'Something went wrong.')
  return data
}