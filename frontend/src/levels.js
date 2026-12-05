export const LABELS = ['Low', 'Moderate', 'High', 'Severe', 'No Travel']
export const COLORS = ['#2ecc71', '#f1c40f', '#e67e22', '#e74c3c', '#7a1f1f']

// Blend between two neighbouring level colours so the heatmap fades smoothly.
export function blend(x) {
  const i = Math.min(3, Math.max(0, Math.floor(x)))
  const t = Math.min(1, Math.max(0, x - i))
  const a = COLORS[i], b = COLORS[Math.min(4, i + 1)]
  const ch = (s, k) => parseInt(s.slice(k, k + 2), 16)
  const mix = [1, 3, 5].map((k) => Math.round(ch(a, k) + (ch(b, k) - ch(a, k)) * t))
  return `rgb(${mix.join(',')})`
}
