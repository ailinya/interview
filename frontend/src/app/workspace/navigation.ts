export type ModuleKey = 'library' | 'collect' | 'interview'
export type PageKey =
  | 'knowledge'
  | 'qa'
  | 'collector'
  | 'organize'
  | 'positions'
  | 'candidates'
  | 'questions'
  | 'reports'

export const modules: {
  key: ModuleKey
  label: string
  pages: { key: PageKey; label: string; icon: string }[]
}[] = [
  {
    key: 'library',
    label: '资料库',
    pages: [
      { key: 'knowledge', label: '知识库', icon: 'grid' },
      { key: 'qa', label: '智能问答', icon: 'message' },
    ],
  },
  {
    key: 'collect',
    label: '资料采集',
    pages: [
      { key: 'collector', label: '采集', icon: 'globe' },
      { key: 'organize', label: '整理', icon: 'bookmark' },
    ],
  },
  {
    key: 'interview',
    label: '模拟面试',
    pages: [
      { key: 'positions', label: '岗位管理', icon: 'folder' },
      { key: 'candidates', label: '候选人', icon: 'user' },
      { key: 'questions', label: 'AI 出题', icon: 'spark' },
      { key: 'reports', label: '报告', icon: 'doc' },
    ],
  },
]

export function restoreWorkspacePage(value: unknown): PageKey {
  if (value === 'records') return 'reports'
  return modules.flatMap(({ pages }) => pages).find(({ key }) => key === value)?.key ?? 'knowledge'
}
