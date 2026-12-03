import { Alert, App as AntApp, Breadcrumb, Button, Empty, Modal, Spin } from 'antd'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Icon } from '../../../components/Icon'
import { KnowledgeTree } from '../../../components/KnowledgeTree'
import { describeApiError, isAborted, type ApiRequest } from '../../../services/apiClient'
import { DocumentDialog, downloadOriginal } from './DocumentDialog'
import { DirectoryDialog, type DirectoryAction, type DirectoryFields } from './DirectoryDialog'
import { DirectoryTable } from './DirectoryTable'
import { createKnowledgeApi } from './knowledgeApi'
import type { DocumentApi } from './documentApi'
import type { DocumentTasks } from './useDocumentTasks'
import { getLocation, usePersonalKnowledge, type DirectoryNode, type FileNode, type WorkspaceNode } from './usePersonalKnowledge'
import { getScopeChoice, type ScopeChoice } from '../knowledge-chat/ChatScopePicker'

type DocumentAction = { type: 'delete'; file: FileNode } | { type: 'reindex'; file: FileNode; key: string }

export function PersonalKnowledgePage({ request, documents, tasks, onQa }: {
  request: ApiRequest
  documents: DocumentApi
  tasks: DocumentTasks
  onQa: (choice: ScopeChoice) => void
}) {
  const { message } = AntApp.useApp()
  const api = useMemo(() => createKnowledgeApi(request), [request])
  const tree = usePersonalKnowledge(api)
  const [action, setAction] = useState<DirectoryAction | null>(null)
  const [revision, setRevision] = useState(0)
  const [documentDialog, setDocumentDialog] = useState<{ file: FileNode; mode: 'detail' | 'preview' }>()
  const [documentAction, setDocumentAction] = useState<DocumentAction>()
  const [committing, setCommitting] = useState(false)
  const [documentError, setDocumentError] = useState('')
  const [downloadingId, setDownloadingId] = useState<string | null>(null)
  const [dragging, setDragging] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const downloadRequest = useRef<AbortController | null>(null)
  const lastDocumentsRevision = useRef(tasks.revision)
  const directory = tree.directory
  const selected = tree.selected

  useEffect(() => {
    if (lastDocumentsRevision.current === tasks.revision) return
    lastDocumentsRevision.current = tasks.revision
    for (const node of tree.byId.values()) {
      if (node.kind !== 'file' && tree.branches[node.id]) tree.loadBranch(node)
    }
  }, [tasks.revision, tree.branches, tree.byId, tree.loadBranch])

  useEffect(() => () => downloadRequest.current?.abort(), [])

  function sendFiles(files: File[], target: DirectoryNode) {
    if (!files.length) return
    tasks.uploadFiles(files, getLocation(target))
    void message.info(`正在上传 ${files.length} 个文件，可在「上传任务」查看进度`)
  }

  function openFilePicker() {
    input.current?.click()
  }

  async function changeDocument() {
    if (!documentAction || committing) return
    setCommitting(true)
    setDocumentError('')
    try {
      const { type, file } = documentAction
      if (type === 'delete') {
        await documents.remove(file.id)
        const parent = tree.byId.get(file.parentId)
        if (parent && parent.kind !== 'file') tree.removeFile(file, parent)
        tasks.forgetDocument(file.id)
      } else {
        await documents.reindex(file.id, documentAction.key)
        tasks.documentsChanged()
      }
      setDocumentAction(undefined)
      void message.success(type === 'delete' ? '已删除文档' : '已受理重建索引')
    } catch (failure) {
      if (!isAborted(failure)) setDocumentError(describeApiError(failure))
    } finally {
      setCommitting(false)
    }
  }

  function confirmDeleteDocument(file: FileNode) {
    setDocumentError('')
    setDocumentAction({ type: 'delete', file })
  }

  async function downloadFile(file: FileNode) {
    if (downloadRequest.current) return
    const controller = new AbortController()
    downloadRequest.current = controller
    setDownloadingId(file.id)
    try {
      await downloadOriginal(documents, file.id, file.originalFilename, controller.signal)
    } catch (failure) {
      if (!controller.signal.aborted && !isAborted(failure)) void message.error(describeApiError(failure))
    } finally {
      downloadRequest.current = null
      if (!controller.signal.aborted) setDownloadingId(null)
    }
  }

  function selectFromTable(node: WorkspaceNode) {
    tree.select(node.id)
    const ids = node.kind === 'file' ? [node.parentId] : [node.parentId, node.id]
    tree.expand([...new Set([...tree.expandedIds, ...ids.filter((id) => id !== null)])])
  }

  function actionOn(type: 'edit' | 'delete', node: Exclude<WorkspaceNode, { kind: 'file' }>) {
    const parent = node.parentId === null ? undefined : tree.byId.get(node.parentId)
    setAction({ type, node, parent: parent?.kind === 'file' ? undefined : parent })
  }

  async function save({ name, description = '' }: DirectoryFields) {
    if (!action) return
    const title = name.trim()
    switch (action.type) {
      case 'create-library':
        tree.updateLibrary(await api.createLibrary(title, description.trim()))
        break
      case 'create-folder': {
        const location = getLocation(action.parent)
        tree.updateFolder(await api.createFolder(location.knowledgeBaseId, location.folderId, title), action.parent, true)
        break
      }
      case 'edit':
        if (action.node.kind === 'library') {
          tree.updateLibrary(await api.updateLibrary(action.node.id, title, description.trim()))
        } else if (action.parent) {
          const folder = await api.renameFolder(action.node.knowledgeBaseId, action.node.id, title)
          tree.updateFolder(folder, action.parent, false)
        }
        break
      case 'delete':
        if (action.node.kind === 'library') await api.deleteLibrary(action.node.id)
        else await api.deleteFolder(action.node.knowledgeBaseId, action.node.id)
        tree.remove(action.node, action.parent)
        break
    }
    setAction(null)
    setRevision((current) => current + 1)
    void message.success(action.type === 'delete' ? '已删除' : '已保存')
  }

  const ancestors: WorkspaceNode[] = []
  for (let node = selected; node; node = node.parentId === null ? undefined : tree.byId.get(node.parentId)) {
    ancestors.unshift(node)
  }

  const unavailableBranch = Object.entries(tree.branches).find(([id, branch]) => id !== directory?.id && branch.error)

  return (
    <div className="knowledge-layout personal-knowledge">
      <aside className="tree-panel" aria-label="知识库侧栏">
        <div className="tree-head">
          <h2>知识库</h2>
          <Button aria-label="新建知识库" icon={<Icon name="plus" size={17} />}
            onClick={() => setAction({ type: 'create-library' })}
          />
        </div>
        <div className="tree-list">
          {tree.libraries.loading && <div className="tree-status" role="status"><Spin size="small" /> 加载知识库</div>}
          {unavailableBranch && <Alert type="error" showIcon title={unavailableBranch[1].error}
            action={<Button size="small" onClick={() => {
              const node = tree.byId.get(unavailableBranch[0])
              if (node && node.kind !== 'file') tree.loadBranch(node)
            }}>重试</Button>}
          />}
          <KnowledgeTree items={tree.items} selectedId={selected?.id ?? ''} expandedIds={tree.expandedIds}
            onSelect={tree.select} onExpand={tree.expand}
          />
        </div>
      </aside>
      <main className="content-panel">
        {tree.libraries.error && (
          <Alert className="directory-alert" type="error" showIcon title={tree.libraries.error}
            action={<Button onClick={tree.loadLibraries}>重试</Button>}
          />
        )}
        {directory && selected ? (
          <>
            <div className="content-head">
              <div>
                <Breadcrumb className="breadcrumb" items={[
                  { title: '知识库' },
                  ...ancestors.map((node) => ({
                    key: node.id,
                    title: node.id === selected.id
                      ? node.name
                      : <button type="button" className="breadcrumb-button" onClick={() => tree.select(node.id)}>{node.name}</button>,
                  })),
                ]} />
                <div className="title-line"><h1 title={selected.name}>{selected.name}</h1></div>
                {selected.kind === 'library' && selected.description && <p>{selected.description}</p>}
              </div>
              <div className="head-actions">
                <Button onClick={() => onQa(getScopeChoice(selected))}>在此范围提问</Button>
                {selected.kind === 'file' && <>
                  <Button type="primary" onClick={() => setDocumentDialog({ file: selected, mode: 'detail' })}>文档详情</Button>
                  <Button onClick={() => {
                    setDocumentError('')
                    setDocumentAction({ type: 'reindex', file: selected, key: crypto.randomUUID() })
                  }}>重建索引</Button>
                  <Button danger onClick={() => confirmDeleteDocument(selected)}>删除文档</Button>
                </>}
                {selected.kind !== 'file' && (
                  <>
                    <Button onClick={() => actionOn('edit', selected)}>{selected.kind === 'library' ? '编辑知识库' : '重命名文件夹'}</Button>
                    <Button danger onClick={() => actionOn('delete', selected)}>{selected.kind === 'library' ? '删除知识库' : '删除文件夹'}</Button>
                    <Button icon={<Icon name="folder" size={17} />}
                      onClick={() => setAction({ type: 'create-folder', parent: directory })}
                    >新建文件夹</Button>
                    <Button type="primary" icon={<Icon name="upload" size={17} />}
                      onClick={openFilePicker}>上传文件</Button>
                  </>
                )}
              </div>
            </div>
            {selected.kind !== 'file' && <>
              <input
                type="file"
                multiple
                accept=".pdf,.doc,.docx,.ppt,.pptx,.md,.markdown,.txt,.mp4,.mov,.webm"
                hidden
                ref={input}
                aria-label="选择待上传文件"
                onChange={(event) => {
                  const files = Array.from(event.currentTarget.files ?? [])
                  event.currentTarget.value = ''
                  sendFiles(files, directory)
                }}
              />
              <div
                className={`personal-file-drop ${dragging ? 'is-dragging' : ''}`}
                onDragOver={(event) => {
                  if (!event.dataTransfer.types.includes('Files')) return
                  event.preventDefault()
                  event.dataTransfer.dropEffect = 'copy'
                  setDragging(true)
                }}
                onDragLeave={(event) => {
                  if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDragging(false)
                }}
                onDrop={(event) => {
                  event.preventDefault()
                  setDragging(false)
                  sendFiles(Array.from(event.dataTransfer.files), directory)
                }}
              >
                <Icon name="upload" size={18} /> 将文件拖到这里上传
                {tasks.transfers.some((transfer) => transfer.status === 'failed') &&
                  <span role="status">有文件上传失败，可在顶部上传任务重传</span>}
              </div>
            </>}
            <DirectoryTable
              key={selected.id}
              api={api}
              directory={directory}
              entryId={selected.kind === 'file' ? selected.id : undefined}
              branch={tree.branches[directory.id]}
              revision={revision + tasks.revision}
              retryBranch={() => tree.loadBranch(directory)}
              onSelect={selectFromTable}
              onNewFolder={() => setAction({ type: 'create-folder', parent: directory })}
              onRename={(node) => actionOn('edit', node)}
              onDelete={(node) => actionOn('delete', node)}
              downloadingId={downloadingId}
              onPreview={(file) => setDocumentDialog({ file, mode: 'preview' })}
              onDeleteFile={confirmDeleteDocument}
              onDownload={(file) => void downloadFile(file)}
              onUpload={openFilePicker}
            />
          </>
        ) : (
          <>
            <div className="title-line"><h1>个人知识库</h1></div>
            {!tree.libraries.loading && !tree.libraries.error && (
              <div className="table-card personal-table">
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="还没有知识库">
                  <Button type="primary" onClick={() => setAction({ type: 'create-library' })}>新建知识库</Button>
                </Empty>
              </div>
            )}
          </>
        )}
      </main>
      {action && <DirectoryDialog action={action} onSubmit={save} onCancel={() => setAction(null)} />}
      {documentDialog && <DocumentDialog key={documentDialog.file.id} api={documents} title={documentDialog.file.name}
        target={{ id: documentDialog.file.id }} initialMode={documentDialog.mode}
        onClose={() => setDocumentDialog(undefined)} />}
      {documentAction && <Modal open
        title={documentAction.type === 'delete' ? '删除文档' : '重建索引'}
        okText={documentAction.type === 'delete' ? '确认删除' : '确认重建'}
        cancelText="取消"
        closable={!committing}
        mask={{ closable: !committing }}
        keyboard={!committing}
        onCancel={() => { if (!committing) setDocumentAction(undefined) }}
        onOk={() => void changeDocument()}
        okButtonProps={{ danger: documentAction.type === 'delete', loading: committing }}>
        {documentError && <Alert type="error" showIcon title={documentError} />}
        <p>{documentAction.type === 'delete'
          ? `删除「${documentAction.file.name}」后，它将无法打开或检索。此操作无法撤销。`
          : `为「${documentAction.file.name}」重建索引？处理期间仍可检索已发布的版本。`}</p>
      </Modal>}
    </div>
  )
}
