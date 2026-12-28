import { useId, useRef } from 'react'
import { Button } from './button'

// A question before something that can't be undone. The browser's own <dialog>: it keeps the focus inside, makes the page
// behind it unreachable and closes with Esc. shadcn's brings a library along for the same.
export function AskFirst({ button, question, yes, onYes }: { button: string; question: string; yes: string; onYes: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const id = useId()
  const open = (): void => {
    if (dialog.current === null) return
    dialog.current.returnValue = '' // the answer from last time
    dialog.current.showModal()
  }
  const closed = (): void => {
    if (dialog.current?.returnValue === 'yes') onYes()
  }
  return (
    <>
      <Button variant="secondary" size="small" onClick={open}>
        {button}
      </Button>
      <dialog ref={dialog} aria-labelledby={id} onClose={closed} className="m-auto w-[min(440px,calc(100vw-32px))] rounded-card border border-line bg-white p-6 text-abyss shadow-3 backdrop:bg-abyss/50">
        <form method="dialog">
          <p id={id} className="text-heading leading-[1.35] font-bold">
            {question}
          </p>
          <div className="mt-6 flex flex-wrap justify-end gap-3">
            <Button type="submit" value="no" variant="secondary">
              Cancel
            </Button>
            <Button type="submit" value="yes">
              {yes}
            </Button>
          </div>
        </form>
      </dialog>
    </>
  )
}
