import { Tree, type TreeDataNode } from 'antd'
import { Icon } from './Icon'

type TreeProps = {
  items: {
    id: string
    parentId: string | null
    name: string
    kind: 'library' | 'folder' | 'file'
    format?: string
  }[]
  selectedId: string
  expandedIds: string[]
  onSelect: (id: string) => void
  onExpand: (ids: string[]) => void
}

export function KnowledgeTree({ items, selectedId, expandedIds, onSelect, onExpand }: TreeProps) {
  function buildNodes(parentId: string | null): TreeDataNode[] {
    return items.filter((item) => item.parentId === parentId).map((item) => {
      const isFile = item.kind === 'file'
      const icon = isFile
        ? item.format === '视频' || item.format === 'video' ? 'video' : 'file'
        : item.kind === 'library' ? 'logo' : 'folder'

      return {
        key: item.id,
        title: item.name,
        icon: <span className={`tree-${item.kind}`}><Icon name={icon} size={16} /></span>,
        isLeaf: isFile,
        children: isFile ? undefined : buildNodes(item.id),
      }
    })
  }

  return (
    <Tree
      aria-label="知识库目录"
      blockNode
      showIcon
      treeData={buildNodes(null)}
      selectedKeys={[selectedId]}
      expandedKeys={expandedIds}
      onSelect={(keys) => {
        if (keys.length) onSelect(String(keys[0]))
      }}
      onExpand={(keys) => onExpand(keys.map(String))}
    />
  )
}
