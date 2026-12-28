import { TEXT } from '../mode'
import { Badge } from './ui/badge'

// On every page, always in view: this is not a shop that sells anything
export function ModeLine() {
  return (
    <footer className="border-t border-line bg-mist-tint">
      <p className="mx-auto max-w-[1168px] px-4 py-1 text-note text-muted sm:px-6 sm:py-2 sm:text-small">
        <Badge className="mr-2">{TEXT.label}</Badge>
        {TEXT.line}
      </p>
    </footer>
  )
}
