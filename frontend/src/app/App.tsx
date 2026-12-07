import { App as AntApp, Spin } from 'antd'
import { Suspense, lazy, useEffect, useMemo, useState } from 'react'
import { modules, type ModuleKey, type PageKey } from './workspace/navigation'
import { WorkspaceLayout } from './workspace/WorkspaceLayout'
import { KnowledgePage } from '../features/library/knowledge-base/KnowledgePage'
import { PersonalKnowledgePage } from '../features/library/knowledge-base/PersonalKnowledgePage'
import { AuthPage, SessionStatus } from '../features/auth/AuthPage'
import { useSession } from '../features/auth/useSession'
import type { User } from '../features/auth/authApi'
import type { ApiRequest } from '../services/apiClient'
import { createDocumentApi } from '../features/library/knowledge-base/documentApi'
import { DocumentTaskPopover } from '../features/library/knowledge-base/DocumentTaskPopover'
import { useDocumentTasks } from '../features/library/knowledge-base/useDocumentTasks'
import type { ScopeChoice } from '../features/library/knowledge-chat/ChatScopePicker'
import { createKnowledgeApi } from '../features/library/knowledge-base/knowledgeApi'
import { createCollectionApi } from '../features/collection/collectionApi'
import type { OrganizationView } from '../features/collection/organization/PersonalOrganizePage'

const CollectorPage = lazy(() => import('../features/collection/collector/CollectorPage'))
const InterviewSession = lazy(() => import('../features/interview/session/InterviewSession'))
const OrganizePage = lazy(() => import('../features/collection/organization/OrganizePage'))
const PersonalCollectorPage = lazy(() => import('../features/collection/collector/PersonalCollectorPage'))
const PersonalOrganizePage = lazy(() => import('../features/collection/organization/PersonalOrganizePage'))
const QaPage = lazy(() => import('../features/library/knowledge-chat/QaPage'))
const PersonalQaPage = lazy(() => import('../features/library/knowledge-chat/PersonalQaPage'))
const QuestionsPage = lazy(() => import('../features/interview/question-generation/QuestionsPage'))
const RecordsPage = lazy(() => import('../features/interview/records/RecordsPage'))

function DemoWorkspace({ onExit }: { onExit: () => void }) {
  const [module, setModule] = useState<ModuleKey>('library')
  const [page, setPage] = useState<PageKey>('knowledge')
  const [interviewOpen, setInterviewOpen] = useState(false)

  function navigate(nextPage: PageKey) {
    setInterviewOpen(false)
    setPage(nextPage)
  }

  function switchModule(nextModule: ModuleKey) {
    const next = modules.find((item) => item.key === nextModule) ?? modules[0]
    setModule(next.key)
    navigate(next.pages[0].key)
  }

  return (
    <WorkspaceLayout
      module={module}
      page={page}
      onModuleChange={switchModule}
      onPageChange={navigate}
      onExitDemo={onExit}
    >
      <Suspense fallback={<Spin className="page-loading" aria-label="页面加载中" />}>
        {interviewOpen ? (
          <InterviewSession onExit={() => setInterviewOpen(false)} />
        ) : (
          <>
            {page === 'knowledge' && (
              <KnowledgePage onQa={() => navigate('qa')} />
            )}
            {page === 'qa' && <QaPage />}
            {page === 'collector' && <CollectorPage />}
            {page === 'organize' && <OrganizePage />}
            {page === 'questions' && (
              <QuestionsPage onStart={() => setInterviewOpen(true)} />
            )}
            {page === 'records' && (
              <RecordsPage onStart={() => setInterviewOpen(true)} />
            )}
          </>
        )}
      </Suspense>
    </WorkspaceLayout>
  )
}

type AccountPage = 'knowledge' | 'qa' | 'collector' | 'organize'
type WorkspaceState = {
  page: AccountPage
  sessionId: string | null
  materials: string[]
  organization: OrganizationView
}
const defaultOrganization: OrganizationView = { tab: 'generate', articleId: null }

function readWorkspace(storageKey: string): WorkspaceState {
  const initial: WorkspaceState = { page: 'knowledge', sessionId: null, materials: [], organization: defaultOrganization }
  try {
    const stored = JSON.parse(sessionStorage.getItem(storageKey) ?? 'null')
    if (stored?.page === 'qa' || stored?.page === 'knowledge' || stored?.page === 'collector' || stored?.page === 'organize') {
      initial.page = stored.page
    }
    if (typeof stored?.sessionId === 'string') initial.sessionId = stored.sessionId
    if (Array.isArray(stored?.materials)) {
      initial.materials = [...new Set(stored.materials.filter((id: unknown): id is string => typeof id === 'string') as string[])].slice(0, 100)
    }
    if (stored?.organization?.tab === 'articles') initial.organization = {
      tab: 'articles',
      articleId: typeof stored.organization.articleId === 'string' ? stored.organization.articleId : null,
    }
  } catch { /* A workspace stays usable if browser storage is unavailable. */ }
  return initial
}

function AccountWorkspace({ user, request, logout, signingOut }: {
  user: User; request: ApiRequest; logout: () => Promise<void>; signingOut: boolean
}) {
  const storageKey = `zhiyu.workspace.${user.id}`
  const [workspace, setWorkspace] = useState(() => readWorkspace(storageKey))
  const [initialScope, setInitialScope] = useState<ScopeChoice>()
  const documents = useMemo(() => createDocumentApi(request), [request])
  const knowledge = useMemo(() => createKnowledgeApi(request), [request])
  const collection = useMemo(() => createCollectionApi(request), [request])
  const tasks = useDocumentTasks(documents)
  const module = workspace.page === 'collector' || workspace.page === 'organize' ? 'collect' : 'library'

  useEffect(() => {
    try {
      sessionStorage.setItem(storageKey, JSON.stringify(workspace))
    } catch { /* Only restoring the current view requires storage. */ }
  }, [storageKey, workspace])

  function show(page: AccountPage) {
    setWorkspace((current) => ({ ...current, page }))
  }

  function chooseMaterials(materials: string[]) {
    setWorkspace((current) => ({ ...current, materials }))
  }

  return (
    <WorkspaceLayout module={module} page={workspace.page}
      account={{ user, onLogout: logout, signingOut }}
      onModuleChange={(next) => {
        if (next === 'collect' && module !== 'collect') show('collector')
        if (next === 'library' && module !== 'library') show('knowledge')
      }}
      onPageChange={(page) => {
        if (page === 'knowledge' || page === 'qa' || page === 'collector' || page === 'organize') show(page)
      }}
      documentTasks={<DocumentTaskPopover tasks={tasks} />}>
      <Suspense fallback={<Spin className="page-loading" aria-label="页面加载中" />}>
        {workspace.page === 'qa' &&
          <PersonalQaPage request={request} documents={documents} sessionId={workspace.sessionId}
            initialScope={initialScope}
            onSelect={(sessionId) => {
              setInitialScope(undefined)
              setWorkspace((current) => ({ ...current, sessionId }))
            }} />
        }
        {workspace.page === 'knowledge' &&
          <PersonalKnowledgePage request={request} documents={documents} tasks={tasks}
            onQa={(scope) => {
              setInitialScope(scope)
              setWorkspace((current) => ({ ...current, page: 'qa', sessionId: null }))
            }} />
        }
        {workspace.page === 'collector' && <PersonalCollectorPage api={collection} userId={user.id}
          selected={workspace.materials} onSelect={chooseMaterials}
          onOrganize={() => setWorkspace((current) => ({ ...current, page: 'organize', organization: defaultOrganization }))} />}
        {workspace.page === 'organize' && <PersonalOrganizePage api={collection} knowledge={knowledge}
          documents={documents} tasks={tasks} userId={user.id} selected={workspace.materials}
          view={workspace.organization} onView={(organization) => setWorkspace((current) => ({ ...current, organization }))}
          onSelect={chooseMaterials} onCollect={() => show('collector')} onLibrary={() => show('knowledge')} />}
      </Suspense>
    </WorkspaceLayout>
  )
}

export function App() {
  const { message } = AntApp.useApp()
  const [demo, setDemo] = useState(false)
  const { session, status, restoreError, notice, signingOut, login, logout, retry } = useSession(
    (error) => void message.error(error),
  )

  if (status !== 'ready') {
    return <SessionStatus error={status === 'failed' ? restoreError : undefined} retry={retry} />
  }

  if (session) {
    return (
      <AccountWorkspace key={session.user.id} user={session.user} request={session.requests.request}
        logout={logout} signingOut={signingOut} />
    )
  }

  return demo ? <DemoWorkspace onExit={() => setDemo(false)} /> :
    <AuthPage onLogin={login} onDemo={() => setDemo(true)} notice={notice} />
}
