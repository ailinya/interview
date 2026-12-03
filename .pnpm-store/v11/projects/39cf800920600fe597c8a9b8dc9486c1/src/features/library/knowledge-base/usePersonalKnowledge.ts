import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { describeApiError } from '../../../services/apiClient'
import type { Directory, Document, Folder, KnowledgeApi, KnowledgeBase } from './knowledgeApi'

type LibraryNode = KnowledgeBase & { kind: 'library'; parentId: null }
type FolderNode = Folder & { kind: 'folder'; parentId: string }
export type FileNode = Omit<Document, 'kind'> & { kind: 'file'; format: Document['kind']; parentId: string }
export type DirectoryNode = LibraryNode | FolderNode
export type WorkspaceNode = DirectoryNode | FileNode

type Collection<T> = { items: T[]; loading?: boolean; error?: string }

function toLibrary(library: KnowledgeBase): LibraryNode {
  return { ...library, kind: 'library', parentId: null }
}

function toFolder(folder: Folder): FolderNode {
  return { ...folder, kind: 'folder', parentId: folder.parentFolderId ?? folder.knowledgeBaseId }
}

export function getLocation(node: DirectoryNode) {
  return node.kind === 'library'
    ? { knowledgeBaseId: node.id, folderId: null }
    : { knowledgeBaseId: node.knowledgeBaseId, folderId: node.id }
}

export function directoryItems(directory: Directory): WorkspaceNode[] {
  return [
    ...directory.folders.map(toFolder),
    ...directory.documents.map((document): FileNode => ({
      ...document,
      kind: 'file',
      format: document.kind,
      parentId: document.folderId ?? document.knowledgeBaseId,
    })),
  ]
}

function replaceItem<T extends WorkspaceNode>(items: T[], item: T) {
  return items.some(({ id }) => id === item.id)
    ? items.map((current) => current.id === item.id ? item : current)
    : [...items, item]
}

export function usePersonalKnowledge(api: KnowledgeApi) {
  const [libraries, setLibraries] = useState<Collection<LibraryNode>>({ items: [], loading: true })
  const [branches, setBranches] = useState<Record<string, Collection<WorkspaceNode>>>({})
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [expandedIds, setExpandedIds] = useState<string[]>([])
  const libraryRequest = useRef<AbortController | null>(null)
  const branchRequests = useRef(new Map<string, AbortController>())

  const loadLibraries = useCallback(() => {
    libraryRequest.current?.abort()
    const controller = new AbortController()
    libraryRequest.current = controller
    setLibraries((current) => ({ items: current.items, loading: true }))
    void api.libraries(controller.signal).then(
      (result) => {
        if (!controller.signal.aborted) setLibraries({ items: result.map(toLibrary) })
      },
      (error: unknown) => {
        if (!controller.signal.aborted) {
          setLibraries((current) => ({ items: current.items, error: describeApiError(error) }))
        }
      },
    )
  }, [api])

  const loadBranch = useCallback((node: DirectoryNode) => {
    branchRequests.current.get(node.id)?.abort()
    const controller = new AbortController()
    branchRequests.current.set(node.id, controller)
    const location = getLocation(node)
    setBranches((current) => ({ ...current, [node.id]: { items: current[node.id]?.items ?? [], loading: true } }))
    void api.directory(location.knowledgeBaseId, location.folderId, '', controller.signal).then(
      (result) => {
        if (controller.signal.aborted) return
        branchRequests.current.delete(node.id)
        setBranches((current) => ({ ...current, [node.id]: { items: directoryItems(result) } }))
      },
      (error: unknown) => {
        if (controller.signal.aborted) return
        branchRequests.current.delete(node.id)
        setBranches((current) => ({
          ...current,
          [node.id]: { items: current[node.id]?.items ?? [], error: describeApiError(error) },
        }))
      },
    )
  }, [api])

  useEffect(() => {
    const requests = branchRequests.current
    loadLibraries()
    return () => {
      libraryRequest.current?.abort()
      for (const request of requests.values()) request.abort()
      requests.clear()
    }
  }, [loadLibraries])

  const items = useMemo(() => [
    ...libraries.items,
    ...Object.values(branches).flatMap((branch) => branch.items),
  ], [libraries.items, branches])
  const byId = useMemo(() => new Map(items.map((item) => [item.id, item])), [items])
  const selected = byId.get(selectedId ?? '') ?? libraries.items.at(0)
  const parent = selected?.kind === 'file' ? byId.get(selected.parentId) : selected
  const directory = parent?.kind === 'file' ? undefined : parent

  useEffect(() => {
    if (directory && !branches[directory.id] && !branchRequests.current.has(directory.id)) {
      loadBranch(directory)
    }
  }, [branches, directory, loadBranch])

  function expand(ids: string[]) {
    for (const id of ids) {
      const node = byId.get(id)
      if (node && node.kind !== 'file' && !branches[id] && !branchRequests.current.has(id)) loadBranch(node)
    }
    setExpandedIds(ids)
  }

  function updateLibrary(library: KnowledgeBase) {
    setLibraries((current) => ({ items: replaceItem(current.items, toLibrary(library)) }))
    setSelectedId(library.id)
    loadLibraries()
  }

  function updateFolder(folder: Folder, parentNode: DirectoryNode, select: boolean) {
    setBranches((current) => ({
      ...current,
      [parentNode.id]: { items: replaceItem(current[parentNode.id]?.items ?? [], toFolder(folder)) },
    }))
    if (select) {
      setSelectedId(folder.id)
      setExpandedIds((current) => current.includes(parentNode.id) ? current : [...current, parentNode.id])
    }
    loadBranch(parentNode)
  }

  function remove(node: DirectoryNode, parentNode?: DirectoryNode) {
    branchRequests.current.get(node.id)?.abort()
    branchRequests.current.delete(node.id)
    setBranches((current) => {
      const updated = { ...current }
      delete updated[node.id]
      if (parentNode) {
        updated[parentNode.id] = { items: current[parentNode.id]?.items.filter((item) => item.id !== node.id) ?? [] }
      }
      return updated
    })
    setExpandedIds((current) => current.filter((id) => id !== node.id))
    setSelectedId((current) => current === node.id ? parentNode?.id ?? null : current)
    if (parentNode) {
      loadBranch(parentNode)
    } else {
      setLibraries((current) => ({ items: current.items.filter((item) => item.id !== node.id) }))
      loadLibraries()
    }
  }

  function removeFile(file: FileNode, parentNode: DirectoryNode) {
    branchRequests.current.get(parentNode.id)?.abort()
    branchRequests.current.delete(parentNode.id)
    setBranches((current) => ({
      ...current,
      [parentNode.id]: { items: current[parentNode.id]?.items.filter((item) => item.id !== file.id) ?? [] },
    }))
    setSelectedId((current) => current === file.id ? parentNode.id : current)
  }

  return {
    items, byId, selected, directory, libraries, branches, expandedIds,
    select: setSelectedId, expand, loadLibraries, loadBranch, updateLibrary, updateFolder, remove, removeFile,
  }
}
