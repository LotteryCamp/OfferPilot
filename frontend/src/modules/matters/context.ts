import type { InjectionKey, ShallowRef } from 'vue'
import type { useAnalysis } from '../analysis/useAnalysis'
import type { Matter } from './types'

export const currentMatterKey: InjectionKey<{
  matter: ShallowRef<Matter | undefined>
  reload: () => Promise<void>
  analysis: ReturnType<typeof useAnalysis>
}> = Symbol('current-matter')
