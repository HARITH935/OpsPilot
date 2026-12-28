// Is this the first page of a visit? A visit lasts as long as its tab. Asked once, when a page starts
export function isNewVisit(): boolean {
  try {
    if (sessionStorage.getItem('deskbasket-visited') !== null) return false
    sessionStorage.setItem('deskbasket-visited', 'yes')
  } catch {
    // Storage is blocked: every page is the first one
  }
  return true
}
