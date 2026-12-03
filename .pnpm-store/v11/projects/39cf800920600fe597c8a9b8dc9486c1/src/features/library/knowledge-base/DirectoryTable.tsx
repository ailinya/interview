import { Alert, Button, Empty, Input, Table, type TableColumnsType } from 'antd'
import { useEffect, useState } from 'react'
import { Icon } from '../../../components/Icon'
import { Status } from '../../../components/Status'
import { describeApiError } from '../../../services/apiClient'
import { type KnowledgeApi } from './knowledgeApi'
import { directoryItems, getLocation, type DirectoryNode, type FileNode, type WorkspaceNode } from './usePersonalKnowledge'

type FolderNode = Extract<DirectoryNode, { kind: 'folder' }>

type Props = {
  api: KnowledgeApi
  directory: DirectoryNode
  entryId?: string
  branch?: { items: WorkspaceNode[]; loading?: boolean; error?: string }
  revision: number
  retryBranch: () => void
  onSelect: (node: WorkspaceNode) => void
  onNewFolder: () => void
  onRename: (node: FolderNode) => void
  onDelete: (node: FolderNode) => void
  downloadingId: string | null
  onPreview: (node: FileNode) => void
  onDeleteFile: (node: FileNode) => void
  onDownload: (node: FileNode) => void
  onUpload: () => void
}

const formats = { pdf: 'PDF', word: 'Word', powerpoint: 'PPT', markdown: 'Markdown', video: '视频', text: 'TXT' }
const processing = {
  pending: { type: 'waiting', label: '等待处理' },
  running: { type: 'processing', label: '处理中' },
  ready: { type: 'ready', label: '可用' },
  failed: { type: 'failed', label: '处理失败' },
} as const
const displayDate = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'short' })

function sizeLabel(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 ** 2).toFixed(1)} MB`
}

export function DirectoryTable({
  api, directory, entryId, branch, revision, retryBranch, onSelect, onNewFolder, onRename, onDelete,
  downloadingId, onPreview, onDeleteFile, onDownload, onUpload,
}: Props) {
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState<{ query: string; revision: number; items: WorkspaceNode[]; error?: string }>()
  const [searchAttempt, setSearchAttempt] = useState(0)
  const { knowledgeBaseId, folderId } = getLocation(directory)
  const filter = entryId ? '' : query.trim()

  useEffect(() => {
    if (!filter) return
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      void api.directory(knowledgeBaseId, folderId, filter, controller.signal).then(
        (response) => {
          if (!controller.signal.aborted) setSearch({ query: filter, revision, items: directoryItems(response) })
        },
        (error: unknown) => {
          if (!controller.signal.aborted) setSearch({ query: filter, revision, items: [], error: describeApiError(error) })
        },
      )
    }, 250)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [api, filter, folderId, knowledgeBaseId, revision, searchAttempt])

  const activeSearch = filter && search?.query === filter && search.revision === revision ? search : null
  const rows = filter
    ? activeSearch?.items ?? []
    : (branch?.items ?? []).filter((item) => !entryId || entryId === item.id)
  const loading = filter ? !activeSearch : branch?.loading ?? !branch
  const error = filter ? activeSearch?.error : branch?.error

  const columns: TableColumnsType<WorkspaceNode> = [
    {
      title: '名称',
      width: '30%',
      render: (_, item) => {
        const icon = item.kind === 'file' ? item.format === 'video' ? 'video' : 'file' : 'folder'
        return (
          <Button type="text" className="file-name" onClick={() => onSelect(item)}
            icon={<span className={`file-icon is-${icon}`}><Icon name={icon} size={18} /></span>}
          >
            <span className="file-label">
              <strong title={item.name}>{item.name}</strong>
              {item.kind === 'file' && <small>{sizeLabel(item.sizeBytes)}</small>}
            </span>
          </Button>
        )
      },
    },
    {
      title: '类型',
      width: '10%',
      render: (_, item) => item.kind === 'file' ? formats[item.format] : '文件夹',
    },
    {
      title: '来源',
      width: '12%',
      render: (_, item) => item.kind === 'file' ? item.source === 'article_import' ? '整理导入' : '上传' : '—',
    },
    {
      title: '上传时间',
      width: '17%',
      render: (_, item) => item.kind === 'file' ? displayDate.format(new Date(item.createdAt)) : '—',
    },
    {
      title: '处理状态',
      width: '13%',
      render: (_, item) => {
        if (item.kind !== 'file') return '—'
        const status = processing[item.processingStatus]
        return <Status type={status.type}>{status.label}{item.publishedVersionId && item.processingStatus !== 'ready' ? ' · 旧版可检索' : ''}</Status>
      },
    },
    {
      title: '操作',
      width: 144,
      render: (_, item) => item.kind === 'folder' ? (
        <div className="directory-row-actions">
          <Button type="link" size="small" aria-label={`重命名 ${item.name}`} onClick={() => onRename(item)}>重命名</Button>
          <Button type="link" size="small" danger aria-label={`删除 ${item.name}`} onClick={() => onDelete(item)}>删除</Button>
        </div>
      ) : item.kind === 'file' && (
        <div className="directory-row-actions">
          <Button type="link" size="small" aria-label={`预览 ${item.name}`} onClick={() => onPreview(item)}>预览</Button>
          <Button type="link" size="small" danger aria-label={`删除 ${item.name}`} onClick={() => onDeleteFile(item)}>删除</Button>
          <Button type="link" size="small" aria-label={`下载 ${item.name}`} onClick={() => onDownload(item)}
            loading={downloadingId === item.id} disabled={downloadingId !== null && downloadingId !== item.id}>下载</Button>
        </div>
      ),
    },
  ]

  return (
    <div className="table-card personal-table">
      {!entryId && (
        <div className="table-tools">
          <Input
            allowClear
            className="search-box"
            prefix={<Icon name="search" size={17} />}
            value={query}
            onChange={(event) => {
              const next = event.target.value
              if (next.trim() !== query.trim()) setSearch(undefined)
              setQuery(next)
            }}
            maxLength={200}
            placeholder="搜索当前目录"
            aria-label="搜索当前目录"
          />
        </div>
      )}
      {error && (
        <Alert type="error" showIcon title={error}
          action={<Button onClick={() => {
            if (filter) {
              setSearch(undefined)
              setSearchAttempt((value) => value + 1)
            } else {
              retryBranch()
            }
          }}>重试</Button>}
        />
      )}
      <Table
        className="file-table"
        rowKey="id"
        columns={columns}
        dataSource={rows}
        loading={loading}
        pagination={rows.length > 20 ? { pageSize: 20, showSizeChanger: false } : false}
        size="middle"
        scroll={{ x: 640 }}
        locale={{
          emptyText: error || loading ? null : (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={filter ? '未找到匹配的资料' : '当前目录为空'}>
              {filter
                ? <Button onClick={() => { setQuery(''); setSearch(undefined) }}>清除搜索</Button>
                : !entryId && <div className="empty-directory-actions">
                  <Button onClick={onNewFolder}>新建文件夹</Button>
                  <Button onClick={onUpload}>上传文件</Button>
                </div>}
            </Empty>
          ),
        }}
      />
    </div>
  )
}
