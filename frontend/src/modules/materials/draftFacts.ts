import type { Fact } from '../facts/contracts'

export function factsUnchanged(shown: Fact[], latest: Fact[], selectedIds: string[]): boolean {
  const byId = new Map(latest.map((fact) => [fact.fact_id, fact]))
  for (const id of selectedIds) {
    const shownFact = shown.find((fact) => fact.fact_id === id)
    const latestFact = byId.get(id)
    if (!shownFact || !latestFact) return false
    if (
      shownFact.version_no !== latestFact.version_no ||
      shownFact.value_hash !== latestFact.value_hash
    )
      return false
  }
  return true
}
