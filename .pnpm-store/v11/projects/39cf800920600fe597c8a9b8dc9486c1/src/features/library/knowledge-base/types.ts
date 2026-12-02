type KnowledgeDirectory = {
  id: string
  parentId: string | null
  name: string
  kind: 'library' | 'folder'
  updated?: string
}

export type KnowledgeFile = {
  id: string
  parentId: string
  name: string
  kind: 'file'
  format: string
  source?: string
  updated?: string
  status: 'ready' | 'processing' | 'local'
  size?: string
}

export type KnowledgeItem = KnowledgeDirectory | KnowledgeFile
