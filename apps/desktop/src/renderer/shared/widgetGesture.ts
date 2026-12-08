export function widgetGesture(run: (phase: 'start' | 'stop') => Promise<unknown>, changed?: (active: boolean) => void) {
  let origin: { id: number; x: number; y: number } | undefined
  let dragged = false
  function end(event?: PointerEvent) {
    if (!origin || (event && event.pointerId !== origin.id)) return
    origin = undefined
    changed?.(false)
    void run('stop').catch(() => {})
  }
  return {
    end,
    wasDragged: () => dragged,
    handlers: {
      onpointerdown(event: PointerEvent) {
        if (event.button !== 0 || !event.isPrimary || origin) return
        const handle = event.currentTarget as HTMLElement
        handle.setPointerCapture(event.pointerId)
        origin = { id: event.pointerId, x: event.screenX, y: event.screenY }
        dragged = false
        void run('start').catch(() => end())
      },
      onpointermove(event: PointerEvent) {
        if (!origin || origin.id !== event.pointerId || dragged) return
        if (Math.hypot(event.screenX - origin.x, event.screenY - origin.y) < 4) return
        dragged = true
        changed?.(true)
      },
      onpointerup: end, onpointercancel: end, onlostpointercapture: end,
    },
  }
}
