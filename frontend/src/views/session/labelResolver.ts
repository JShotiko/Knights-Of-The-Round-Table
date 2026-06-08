// Resolve anonymized round labels ("Member A", "B's claim", etc.) in citation
// or dissent text to real model names. The runner emits citations referencing
// other members by their THIS-ROUND label, which is correct for the LLM
// debate but unreadable in the UI without a lookup.

// memberIdByLabel: inverted from round.label_map ({member_id: label} →
// {label: member_id}). Pass this in along with memberIdToModel.
export function inverseLabelMap(labelMap: Record<string, string>): Record<string, string> {
  const out: Record<string, string> = {}
  for (const [memberId, label] of Object.entries(labelMap)) {
    out[label] = memberId
  }
  return out
}

// Escape regex metacharacters in a model name so it can be searched literally.
function escapeRegex(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/** Pull out which OTHER members' arguments a contribution responds to.
 * Searches every text (typically dissent_reason + citations + free_text)
 * for model names that appear after label resolution. Excludes the speaker
 * itself if `selfModel` is given. Returns model names in insertion order. */
export function extractCitedModels(
  texts: string[],
  memberIdToModel: Record<string, string>,
  selfModel?: string,
): string[] {
  const candidates = new Set(Object.values(memberIdToModel))
  if (selfModel) candidates.delete(selfModel)
  const ordered = [...candidates].sort((a, b) => b.length - a.length) // longest first to avoid partial overlap
  const seen = new Set<string>()
  const result: string[] = []
  for (const text of texts) {
    if (!text) continue
    for (const model of ordered) {
      if (seen.has(model)) continue
      // Word boundary on both sides — model names like "qwen3:8b" contain
      // ":" which isn't a word char, so \b alone won't anchor. Use a manual
      // boundary that allows start-of-string / non-alphanumeric.
      const re = new RegExp(`(^|[^A-Za-z0-9_-])${escapeRegex(model)}(?=[^A-Za-z0-9_-]|$)`)
      if (re.test(text)) {
        seen.add(model)
        result.push(model)
      }
    }
  }
  return result
}

// Match "Member X" or "X's claim/argument/point" where X is a single
// uppercase letter. Replace with the real model name. Conservative: only
// matches at word boundaries to avoid corrupting body text that happens to
// contain the same letter.
export function resolveLabels(
  text: string,
  labelMap: Record<string, string>,
  memberIdToModel: Record<string, string>,
): string {
  if (!text) return text
  const inv = inverseLabelMap(labelMap)
  // Build a regex over the labels actually in this round (uppercase letters).
  const labels = Object.keys(inv).filter(l => /^[A-Z]$/.test(l))
  if (labels.length === 0) return text
  const pattern = new RegExp(
    String.raw`\bMember (${labels.join('|')})\b|\b(${labels.join('|')})['’]s\b`,
    'g',
  )
  return text.replace(pattern, (_match, viaMember, viaPossessive) => {
    const label = viaMember || viaPossessive
    const memberId = inv[label]
    const model = memberIdToModel[memberId]
    if (!model) return _match
    return viaMember ? model : `${model}'s`
  })
}
