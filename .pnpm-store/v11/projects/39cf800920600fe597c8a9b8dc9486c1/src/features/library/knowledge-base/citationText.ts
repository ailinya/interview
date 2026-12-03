type TextRange = { start: number; end: number }
type SourceOffsets = { startOffset?: number; endOffset?: number }

export function findCitationText(content: string, excerpt: string, offsets?: SourceOffsets): TextRange | undefined {
  const needle = excerpt.replace(/\s+/gu, '')
  if (!needle) return undefined

  const startOffset = offsets?.startOffset
  const endOffset = offsets?.endOffset
  if (typeof startOffset === 'number' && typeof endOffset === 'number'
    && Number.isInteger(startOffset) && Number.isInteger(endOffset)
    && startOffset >= 0 && endOffset > startOffset && endOffset <= content.length
    && content.slice(startOffset, endOffset).replace(/\s+/gu, '') === needle) {
    return { start: startOffset, end: endOffset }
  }

  const position: number[] = []
  let normalized = ''
  for (let index = 0; index < content.length; index++) {
    if (/\s/u.test(content[index])) continue
    normalized += content[index]
    position.push(index)
  }
  const match = normalized.indexOf(needle)
  if (match < 0 || normalized.indexOf(needle, match + 1) >= 0) return undefined
  return { start: position[match], end: position[match + needle.length - 1] + 1 }
}
