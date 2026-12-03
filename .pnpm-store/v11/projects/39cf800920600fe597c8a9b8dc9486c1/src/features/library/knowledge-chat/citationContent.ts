type NumberedCitation = { number?: number | null }

export function splitCitationContent<T extends NumberedCitation>(content: string, citations: T[]): (string | T)[] {
  const byNumber = new Map(citations.map((citation) => [citation.number, citation]))
  const parts: (string | T)[] = []
  let pendingText = ''
  for (const [index, part] of content.split(/(\[[1-9]\d*\])/g).entries()) {
    const citation = index % 2 === 1 ? byNumber.get(Number(part.slice(1, -1))) : undefined
    if (!citation) {
      pendingText += part
      continue
    }
    if (pendingText) parts.push(pendingText)
    parts.push(citation)
    pendingText = ''
  }
  if (pendingText) parts.push(pendingText)
  return parts
}
