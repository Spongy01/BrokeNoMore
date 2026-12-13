export interface Transaction {
  id: number
  user_id: string
  amount: string
  transaction_type: 'credit' | 'debit'
  category: string
  description: string
  date: string
  source: string | null
  created_at: string
}

export interface LoginResponse {
  access_token: string
  token_type: string
}

export interface RegisterResponse {
  id: string
  email: string
  created_at: string
}

export interface UploadResponse {
  imported: number
  skipped: number
  skipped_transactions: string[]
}

export interface PendingTransaction {
  amount: string
  transaction_type: 'credit' | 'debit'
  category: string
  description: string
  date: string
  source: string | null
}

export interface ToolCall {
  name: string
  arguments: Record<string, unknown>
  result_preview: string
  failed: boolean
  sql: string | null
}

export interface QueryResponse {
  response: string
  thread_id: string
  pending_transactions: PendingTransaction[] | null
  tool_calls: ToolCall[]
}

export interface ThreadMessage {
  role: 'user' | 'assistant'
  content: string
  tool_calls: ToolCall[]
}

export interface ThreadHistory {
  messages: ThreadMessage[]
  pending_transactions: PendingTransaction[] | null
}

export interface NewTransaction {
  amount: number
  transaction_type: 'credit' | 'debit'
  category: string
  description: string
  date: string
  source?: string
}
