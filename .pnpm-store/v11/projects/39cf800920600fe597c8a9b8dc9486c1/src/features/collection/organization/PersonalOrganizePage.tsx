import { Button } from 'antd'
import { useState } from 'react'
import type { DocumentApi } from '../../library/knowledge-base/documentApi'
import type { KnowledgeApi } from '../../library/knowledge-base/knowledgeApi'
import type { DocumentTasks } from '../../library/knowledge-base/useDocumentTasks'
import type { ArticleSummary, CollectionApi } from '../collectionApi'
import type { MaterialSelection } from '../MaterialBrowser'
import { ArticleEditor } from './ArticleEditor'
import { ArticleImportDialog } from './ArticleImportDialog'
import { ArticleManager } from './ArticleManager'
import { OrganizationForm } from './OrganizationForm'
import '../personal-collection.css'

export type OrganizationView = { tab: 'generate' | 'articles'; articleId: string | null }

export default function PersonalOrganizePage({ api, knowledge, documents, tasks, userId, selected, materialTaskId,
  view, onView, onSelect, onCollect, onLibrary }: {
  api: CollectionApi; knowledge: KnowledgeApi; documents: DocumentApi; tasks: DocumentTasks; userId: string
  selected: MaterialSelection; materialTaskId: string | null; view: OrganizationView
  onView: (next: OrganizationView) => void; onSelect: (ids: MaterialSelection, taskId: string | null) => void
  onCollect: () => void; onLibrary: () => void
}) {
  const [importing, setImporting] = useState<ArticleSummary | null>(null)
  const navigate = (tab: OrganizationView['tab']) => onView({ tab, articleId: null })
  const open = (id: string) => onView({ tab: 'articles', articleId: id })

  return <main className="p2-page" data-testid="personal-organize">
    {view.articleId ? <ArticleEditor key={view.articleId} api={api} userId={userId} id={view.articleId}
      onBack={() => navigate('articles')} onImport={setImporting} /> : <>
      <header className="p2-page-head"><div><h1>整理</h1><p>选择素材生成 Markdown，编辑保存后可导入知识库。</p></div></header>
      <div className="p2-actions p2-section-navigation">
        <Button type={view.tab === 'generate' ? 'primary' : 'default'} aria-pressed={view.tab === 'generate'}
          onClick={() => navigate('generate')}>开始整理</Button>
        <Button type={view.tab === 'articles' ? 'primary' : 'default'} aria-pressed={view.tab === 'articles'}
          onClick={() => navigate('articles')}
          data-testid="organization-articles">文章管理</Button>
      </div>
      {view.tab === 'generate' ? <OrganizationForm api={api} userId={userId} selected={selected} onSelect={onSelect}
        materialTaskId={materialTaskId} onCollect={onCollect} onOpen={open} /> :
        <ArticleManager api={api} onCreate={() => navigate('generate')} onOpen={open} onImport={setImporting} />}
    </>}
    {importing && <ArticleImportDialog key={importing.id} api={api} knowledge={knowledge} documents={documents}
      tasks={tasks} article={importing} onClose={() => setImporting(null)} onLibrary={onLibrary} />}
  </main>
}
