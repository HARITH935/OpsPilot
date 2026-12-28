import { clsx, type ClassValue } from 'clsx'
import { extendTailwindMerge } from 'tailwind-merge'

// Joins class names; when two set the same thing, the later one wins, so a page can adjust a part (p-4, then p-2: p-2).
// It has to be told our own token names (styles.css): it would take text-body for a colour and drop it beside text-abyss.
const merge = extendTailwindMerge({
  extend: {
    theme: {
      text: ['hero', 'title-wide', 'title', 'heading', 'price', 'body', 'small', 'note'],
      radius: ['card', 'control'],
      shadow: ['1', '2', '3'],
    },
  },
})

export const cn = (...classes: ClassValue[]): string => merge(clsx(classes))
