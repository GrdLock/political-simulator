import { AnimatePresence, motion } from 'framer-motion'
import { useToasts } from '../stores/toasts'
import { cn } from '../lib/cn'

export function Toaster() {
  const items = useToasts((s) => s.items)
  const dismiss = useToasts((s) => s.dismiss)
  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-[90] flex flex-col gap-2" aria-live="polite">
      <AnimatePresence>
        {items.map((t) => (
          <motion.button
            key={t.id} layout initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} onClick={() => dismiss(t.id)}
            className={cn('pointer-events-auto max-w-sm rounded-lg border bg-solid px-3 py-2 text-left text-sm shadow-lg', t.tone === 'bad' ? 'border-bad/50 text-ink' : t.tone === 'good' ? 'border-good/40' : 'border-line-strong')}
          >
            {t.text}
          </motion.button>
        ))}
      </AnimatePresence>
    </div>
  )
}
