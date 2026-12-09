import { Alert, Button, Empty, Modal, Spin } from 'antd'
import { useState } from 'react'
import { KnowledgeTree } from '../../../components/KnowledgeTree'
import type { KnowledgeApi } from '../knowledge-base/knowledgeApi'
import { usePersonalKnowledge, type WorkspaceNode } from '../knowledge-base/usePersonalKnowledge'
import type { KnowledgeScope } from './chatApi'

export type ScopeChoice = { scope: KnowledgeScope; name: string; unindexed?: boolean }

export function getScopeChoice(node: WorkspaceNode): ScopeChoice {
  if (node.kind === 'file') {
    return { scope: { type: 'document', documentId: node.id }, name: node.name, unindexed: !node.publishedVersionId }
  }
  const scope: KnowledgeScope = node.kind === 'folder'
    ? { type: 'folder', folderId: node.id }
    : { type: 'knowledge_base', knowledgeBaseId: node.id }
  return { scope, name: node.name }
}

function scopeId(scope: KnowledgeScope) {
  if (scope.type === 'document') return scope.documentId
  if (scope.type === 'folder') return scope.folderId
  return scope.knowledgeBaseId
}

export function scopeLabel(scope: KnowledgeScope) {
  if (scope.type === 'document') return '指定文档'
  if (scope.type === 'folder') return '指定文件夹'
  return '整个知识库'
}

export function ChatScopePicker({ api, current, purpose = 'chat', onChoose, onClose }: {
  api: KnowledgeApi
  current?: ScopeChoice
  purpose?: 'chat' | 'questions'
  onChoose: (value: ScopeChoice) => void
  onClose: () => void
}) {
  const tree = usePersonalKnowledge(api)
  const [selectedId, setSelectedId] = useState(current ? scopeId(current.scope) : '')
  const node = tree.byId.get(selectedId)
  const failure = Object.entries(tree.branches).find(([, branch]) => branch.error)
  return (
    <Modal open width={440} title={purpose === 'questions' ? '选择出题资料' : '选择本轮知识范围'}
      okText="使用此范围" cancelText="取消"
      onCancel={onClose} okButtonProps={{ disabled: !node }}
      onOk={() => { if (node) onChoose(getScopeChoice(node)) }}>
      {tree.libraries.loading && <div role="status"><Spin size="small" /> 加载知识库</div>}
      {tree.libraries.error && <Alert type="error" showIcon title={tree.libraries.error}
        action={<Button size="small" onClick={tree.loadLibraries}>重试</Button>} />}
      {failure && <Alert type="error" showIcon title={failure[1].error}
        action={<Button size="small" onClick={() => {
          const parent = tree.byId.get(failure[0])
          if (parent && parent.kind !== 'file') tree.loadBranch(parent)
        }}>重试</Button>} />}
      {!tree.libraries.loading && !tree.libraries.error && !tree.items.length && <Empty
        image={Empty.PRESENTED_IMAGE_SIMPLE} description="请先在知识库页面新建知识库" />}
      <div className="chat-scope-tree" aria-label={purpose === 'questions' ? '出题资料范围' : '可用于问答的知识范围'}>
        <KnowledgeTree items={tree.items} selectedId={selectedId} expandedIds={tree.expandedIds}
          onSelect={(id) => {
            setSelectedId(id)
            tree.select(id)
          }}
          onExpand={tree.expand} />
      </div>
      {node && <p className="chat-option-hint">{scopeLabel(getScopeChoice(node).scope)} · {node.name}</p>}
      {node?.kind === 'file' && !node.publishedVersionId && <Alert type="info" showIcon
        title="此文档尚未发布索引，当前无法检索内容" />}
    </Modal>
  )
}
