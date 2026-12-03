import type { ApiRequest } from '../../../services/apiClient'

type Page<T> = { items: T[]; nextCursor: string | null }

export type KnowledgeBase = {
  id: string
  name: string
  description: string
  createdAt: string
  updatedAt: string
}

export type Folder = {
  id: string
  knowledgeBaseId: string
  parentFolderId: string | null
  name: string
  createdAt: string
  updatedAt: string
}

export type Document = {
  id: string
  knowledgeBaseId: string
  folderId: string | null
  name: string
  originalFilename: string
  kind: 'pdf' | 'word' | 'powerpoint' | 'markdown' | 'video' | 'text'
  mediaType: string
  sizeBytes: number
  source: 'upload' | 'article_import'
  processingStatus: 'pending' | 'running' | 'ready' | 'failed'
  publishedVersionId: string | null
  latestJobId: string | null
  createdAt: string
  updatedAt: string
}

export type Directory = { folders: Folder[]; documents: Document[] }
export type KnowledgeApi = ReturnType<typeof createKnowledgeApi>

export function createKnowledgeApi(request: ApiRequest) {
  const bases = '/knowledge-bases'
  const basePath = (id: string) => `${bases}/${encodeURIComponent(id)}`
  const folderPath = (baseId: string, id: string) => `${basePath(baseId)}/folders/${encodeURIComponent(id)}`

  async function allPages<T>(path: string, params: URLSearchParams, signal: AbortSignal): Promise<T[]> {
    const rows: T[] = []
    const seen = new Set<string>()
    const query = new URLSearchParams(params)
    query.set('limit', '100')

    for (;;) {
      const page = await request<Page<T>>(`${path}?${query}`, { signal })
      rows.push(...page.items)
      if (page.nextCursor === null) return rows
      if (seen.has(page.nextCursor)) throw new Error('分页游标重复')
      seen.add(page.nextCursor)
      query.set('cursor', page.nextCursor)
    }
  }

  return {
    libraries: (signal: AbortSignal) => allPages<KnowledgeBase>(bases, new URLSearchParams(), signal),
    async directory(baseId: string, parentId: string | null, query: string, signal: AbortSignal): Promise<Directory> {
      const params = new URLSearchParams()
      if (parentId !== null) params.set('folderId', parentId)
      if (query.trim()) params.set('q', query.trim())
      const path = basePath(baseId)
      const [folders, documents] = await Promise.all([
        allPages<Folder>(`${path}/folders`, params, signal),
        allPages<Document>(`${path}/documents`, params, signal),
      ])
      return { folders, documents }
    },
    createLibrary: (name: string, description: string) =>
      request<KnowledgeBase>(bases, { method: 'POST', body: { name, description } }),
    updateLibrary: (id: string, name: string, description: string) =>
      request<KnowledgeBase>(basePath(id), { method: 'PATCH', body: { name, description } }),
    deleteLibrary: (id: string) => request<void>(basePath(id), { method: 'DELETE' }),
    createFolder: (baseId: string, parentId: string | null, name: string) =>
      request<Folder>(`${basePath(baseId)}/folders`, { method: 'POST', body: { name, parentFolderId: parentId } }),
    renameFolder: (baseId: string, id: string, name: string) =>
      request<Folder>(folderPath(baseId, id), { method: 'PATCH', body: { name } }),
    deleteFolder: (baseId: string, id: string) =>
      request<void>(folderPath(baseId, id), { method: 'DELETE' }),
  }
}
