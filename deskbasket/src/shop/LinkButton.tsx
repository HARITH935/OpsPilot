import { Button } from '../components/ui/button'
import { hrefOf, type Route } from '../lib/router'

// Goes to another page: looks like a button, is a link
export function LinkButton({ to, children, secondary = false }: { to: Route; children: string; secondary?: boolean }) {
  return (
    <Button asChild variant={secondary ? 'secondary' : 'primary'}>
      <a href={hrefOf(to)}>{children}</a>
    </Button>
  )
}
