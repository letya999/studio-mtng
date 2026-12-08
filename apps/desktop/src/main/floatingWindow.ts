import { screen, type BrowserWindow, type Point, type Rectangle } from 'electron'
import type { FloatingGesture } from '../shared/contracts'

export const compactWidgetSize = { width: 86, height: 76 }

export function placeWidget(point: Point, width: number, height: number): Rectangle {
  const { workArea } = screen.getDisplayNearestPoint(point)
  const w = Math.min(width, workArea.width)
  const h = Math.min(height, workArea.height)
  return {
    width: w, height: h,
    x: Math.max(workArea.x, Math.min(point.x, workArea.x + workArea.width - w)),
    y: Math.max(workArea.y, Math.min(point.y, workArea.y + workArea.height - h)),
  }
}

export function trackWidgetPointer(widget: BrowserWindow, gesture: FloatingGesture, original = widget.getBounds()) {
  const origin = screen.getCursorScreenPoint()
  let previous = origin
  let moving = false
  function apply() {
    if (widget.isDestroyed()) return
    const point = screen.getCursorScreenPoint()
    if (point.x === previous.x && point.y === previous.y) return
    const dx = point.x - origin.x
    const dy = point.y - origin.y
    if (!moving && Math.hypot(dx, dy) < 4) return
    moving = true
    const { x, y, width, height } = original
    // Preserve the original bounds during movement because Windows rounds fractional DPI coordinates.
    widget.setBounds(gesture === 'move'
      ? { x: x + dx, y: y + dy, width, height }
      : resizedWidget(original, dx, dy))
    previous = point
  }
  const timer = setInterval(apply, 16).unref()
  return (finish: boolean) => {
    clearInterval(timer)
    if (finish) apply()
  }
}

export function resizedWidget(bounds: Rectangle, dx: number, dy: number): Rectangle {
  const { workArea } = screen.getDisplayMatching(bounds)
  return {
    ...bounds,
    width: Math.min(Math.max(580, bounds.width + dx), Math.max(86, workArea.x + workArea.width - bounds.x)),
    height: Math.min(Math.max(320, bounds.height + dy), Math.max(76, workArea.y + workArea.height - bounds.y)),
  }
}
