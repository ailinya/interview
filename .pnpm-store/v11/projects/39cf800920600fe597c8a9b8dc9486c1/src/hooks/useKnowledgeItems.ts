import { useEffect, useState } from 'react'
import { readKnowledge, saveKnowledge } from '../services/knowledgeStorage'

export function useKnowledgeItems() {
  const [items, setItems] = useState(readKnowledge)

  useEffect(() => {
    saveKnowledge(items)
  }, [items])

  return [items, setItems] as const
}
