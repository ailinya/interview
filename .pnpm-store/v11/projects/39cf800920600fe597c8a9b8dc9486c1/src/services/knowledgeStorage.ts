import { initialKnowledge } from '../features/library/knowledge-base/initialKnowledge'
import type { KnowledgeItem } from '../features/library/knowledge-base/types'

const storageKey = 'zhiyu.workspace.knowledge.v1'

export function readKnowledge(): KnowledgeItem[] {
  try {
    const stored = localStorage.getItem(storageKey)
    return stored ? JSON.parse(stored) : initialKnowledge
  } catch {
    return initialKnowledge
  }
}

export function saveKnowledge(items: KnowledgeItem[]): void {
  try {
    localStorage.setItem(storageKey, JSON.stringify(items))
  } catch {
    // The current workspace remains usable when storage is unavailable.
  }
}
