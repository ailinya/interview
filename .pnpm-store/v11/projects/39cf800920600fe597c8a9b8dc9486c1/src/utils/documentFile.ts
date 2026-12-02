export const supportedFiles =
  '.pdf,.doc,.docx,.ppt,.pptx,.xls,.xlsx,.md,.txt,.mp4,.webm,.mov,.mkv,.avi,.m4v'

const supportedExtensions = new Set(supportedFiles.split(','))
const videoExtensions = new Set(['mp4', 'webm', 'mov', 'mkv', 'avi', 'm4v'])

export function isSupportedFile(file: File): boolean {
  const extension = file.name.slice(file.name.lastIndexOf('.')).toLowerCase()
  return supportedExtensions.has(extension)
}

export function getDocumentFileInfo(file: File) {
  const extension = file.name.split('.').pop()?.toLowerCase() ?? ''
  const format = videoExtensions.has(extension)
    ? '视频'
    : extension === 'md'
      ? 'Markdown'
      : extension.toUpperCase()
  const size =
    file.size < 1024 ** 2
      ? `${Math.max(1, Math.round(file.size / 1024))} KB`
      : `${(file.size / 1024 ** 2).toFixed(1)} MB`

  return { format, size }
}
