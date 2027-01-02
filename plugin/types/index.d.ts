export type Effort = 'low' | 'medium' | 'high' | 'xhigh' | 'max' | 'ultra' | 'persistent'
export type Thinking = Effort | 'off' | 'on'
export type Mode = 'full' | 'subagent'

export type Preferences = {
  enabled: boolean
  mode: Mode
  model: string
  fullEffort?: Thinking
}

export type Favorite = { model: string; effort?: Thinking }

export type SavedPreferences = Omit<Preferences, 'model'> & { model: string | null }

export type RouterModel = {
  name: string
  displayName?: string
  isCloud: boolean
  vision?: boolean
  contextLength: number
  requestCap?: number
  free?: boolean
  afterOllama?: boolean
  maximumContext?: number
  parameterContext?: number
  efforts: Thinking[]
  defaultEffort?: Thinking
}

export type ModelWindow = { model?: string; endpoint?: string; maximum?: number; detected?: number; defaultContext?: number; effective?: number; override?: number }

export type OpenMenu = { key: string; query?: string } | null

export type WorkerRoute = { agentId: string; turnId: string; model: string; endpoint: string }

export type ViewState = {
  owner?: string
  preferences: SavedPreferences
  models: RouterModel[]
  favorites?: Favorite[]
  connectionIssue?: string
  isConnected?: boolean
  routingWarning?: { turnId: string; model: string; worker: boolean }
  routerThread?: boolean
  workers?: WorkerRoute[]
  endpoint: string
  openMenu?: OpenMenu
  pickerQuery?: string
  modelWindow?: ModelWindow
  notice: string
}

declare module 'claude-code' {
  interface PluginState {
  'router': {
      view: Shaped<ViewState>
      windowOwner: Shaped<{ previous?: string; written?: string }>
      privacy: Shaped<{ classifier: boolean }>
    }
  }
}
