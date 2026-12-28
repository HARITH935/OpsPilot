import { Toaster } from 'sonner'

// Short messages that go away by themselves ("That's all we have right now."), under the header, where they cover neither
// the cart bar nor the mode line. Sonner reads them to a screen reader.
export function Messages() {
  return (
    <Toaster
      position="top-center"
      offset={80}
      mobileOffset={{ top: 72, left: 16, right: 16 }}
      style={{ fontFamily: 'var(--font-sans)' }} // Sonner brings its own
      toastOptions={{
        unstyled: true,
        classNames: { toast: 'flex w-full justify-center rounded-control bg-abyss px-4 py-3 text-small font-bold text-white shadow-3', title: 'text-center' },
      }}
    />
  )
}
