export type MarkdownCommand = 'paragraph' | 'h1' | 'h2' | 'h3' | 'h4' | 'h5' | 'h6' |
  'bold' | 'italic' | 'strike' | 'quote' | 'ordered' | 'unordered' | 'link'

export function editMarkdown(
  text: string, start: number, end: number, command: MarkdownCommand, url?: string,
) {
  const markers = { bold: '**', italic: '*', strike: '~~' }
  const wrap = (prefix: string, suffix: string, placeholder: string) => {
    const selection = text.slice(start, end) || placeholder
    return { value: text.slice(0, start) + prefix + selection + suffix + text.slice(end),
      start: start + prefix.length, end: start + prefix.length + selection.length }
  }
  if (command === 'bold' || command === 'italic' || command === 'strike') {
    const marker = markers[command]
    if (start >= marker.length && text.slice(start - marker.length, start) === marker &&
        text.slice(end, end + marker.length) === marker) {
      return { value: text.slice(0, start - marker.length) + text.slice(start, end) + text.slice(end + marker.length),
        start: start - marker.length, end: end - marker.length }
    }
    return wrap(marker, marker, '文字')
  }
  if (command === 'link') return wrap('[', '](<' + (url ?? '') + '>)', '链接文字')

  const first = start === 0 ? 0 : text.lastIndexOf('\n', start - 1) + 1
  const finalNewline = text.indexOf('\n', end > start && text[end - 1] === '\n' ? end - 1 : end)
  const last = finalNewline < 0 ? text.length : finalNewline
  const lines = text.slice(first, last).split('\n')
  const formatted = lines.map((line, index) => {
    if (!line && lines.length > 1) return line
    const plain = line.replace(/^(?:#{1,6}[ \t]+|>[ \t]*|[-+*][ \t]+|\d+\.[ \t]+)/, '')
    if (command === 'quote') return '> ' + plain
    if (command === 'ordered') return (index + 1) + '. ' + plain
    if (command === 'unordered') return '- ' + plain
    if (command === 'paragraph') return plain
    return '#'.repeat(Number(command[1])) + ' ' + plain
  }).join('\n')
  return { value: text.slice(0, first) + formatted + text.slice(last), start: first, end: first + formatted.length }
}

export function formatMarkdown(text: string) {
  const lines = text.replace(/\r\n?/g, '\n').split('\n')
  const result: string[] = []
  let fence: string | undefined
  for (const line of lines) {
    const delimiter = /^ {0,3}(\x60{3,}|~{3,})(.*)$/.exec(line)
    if (fence) {
      result.push(line)
      if (delimiter && delimiter[1][0] === fence[0] && delimiter[1].length >= fence.length && !delimiter[2].trim()) {
        fence = undefined
      }
      continue
    }
    if (delimiter) {
      fence = delimiter[1]
      result.push(line)
      continue
    }
    if (!line.trim()) {
      if (result.length && result.at(-1) !== '') result.push('')
      continue
    }
    result.push(line.replace(/^( {0,3}#{1,6})[ \t]+(?=\S)/, '$1 '))
  }
  if (fence) return result.join('\n')
  if (result.at(-1) === '') result.pop()
  return result.length ? result.join('\n') + '\n' : ''
}

export function countMarkdownWords(text: string) {
  return text.match(/\p{Script=Han}|(?:(?!\p{Script=Han})[\p{L}\p{N}])+/gu)?.length ?? 0
}
