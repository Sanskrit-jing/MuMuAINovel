// 全局 AI 助手 - 前端 API 客户端
import axios from 'axios';

export interface CitationItem {
  type: string;
  ref_id?: string | null;
  ref_title: string;
  section?: string | null;
  snippet?: string | null;
  updated_at?: string | null;
  is_draft?: boolean;
}

export interface EditTarget {
  scope: 'project' | 'outline' | 'chapter' | 'character' | 'foreshadow' | 'memory' | 'writing_style' | 'custom';
  action: 'update' | 'insert' | 'delete';
  ref_id?: string | null;
  ref_title: string;
  section?: string | null;
  before?: any;
  after?: any;
  description?: string | null;
}

export interface EditProposal {
  summary: string;
  targets: EditTarget[];
  warnings: string[];
}

export interface AssistantMessage {
  id: string;
  session_id: string;
  role: 'user' | 'assistant' | 'system' | 'proposal';
  content: string;
  citations: CitationItem[];
  proposal: EditProposal | null;
  meta?: Record<string, any> | null;
  created_at: string;
}

export interface AssistantSession {
  id: string;
  user_id: string;
  project_id: string;
  title: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface ChatRequest {
  project_id: string;
  session_id?: string | null;
  user_message: string;
  scope_filter?: string[] | null;
}

export interface ChatResponse {
  session_id: string;
  user_message_id: string;
  assistant_message_id: string;
  answer: string;
  citations: CitationItem[];
  proposal: EditProposal | null;
  used_config: Record<string, any>;
}

export interface ConfigCheckResponse {
  available: boolean;
  provider: string | null;
  model: string | null;
  base_url: string | null;
  error: string | null;
  suggestions: string[];
}

export interface ApplyResultItem {
  scope: string;
  action: string;
  ref_id: string | null;
  ref_title: string;
  success: boolean;
  log_id: string | null;
  error?: string | null;
}

export interface EditLogItem {
  id: string;
  project_id: string;
  session_id: string | null;
  scope: string;
  target_id: string;
  target_title: string | null;
  action: string;
  description: string | null;
  is_rolled_back: boolean;
  rolled_back_at: string | null;
  created_at: string;
}

const api = axios.create({
  baseURL: '/api/ai-assistant',
  timeout: 60000,
  withCredentials: true,
});

export const aiAssistantApi = {
  async checkConfig(): Promise<ConfigCheckResponse> {
    const { data } = await api.get<ConfigCheckResponse>('/config-check');
    return data;
  },

  async listSessions(projectId: string): Promise<{ total: number; items: AssistantSession[] }> {
    const { data } = await api.get('/sessions', { params: { project_id: projectId } });
    return data;
  },

  async createSession(projectId: string, title?: string): Promise<AssistantSession> {
    const { data } = await api.post<AssistantSession>('/sessions', { project_id: projectId, title });
    return data;
  },

  async deleteSession(sessionId: string): Promise<void> {
    await api.delete(`/sessions/${sessionId}`);
  },

  async listMessages(sessionId: string, limit = 200): Promise<{ total: number; items: AssistantMessage[] }> {
    const { data } = await api.get('/messages', { params: { session_id: sessionId, limit } });
    return data;
  },

  async chat(req: ChatRequest): Promise<ChatResponse> {
    const { data } = await api.post<ChatResponse>('/chat', req);
    return data;
  },

  async apply(messageId: string): Promise<{ success: boolean; results: ApplyResultItem[]; message: string }> {
    const { data } = await api.post('/apply', { message_id: messageId, confirm: true });
    return data;
  },

  async rollback(logId: string): Promise<{ success: boolean; message: string; restored_to: string | null }> {
    const { data } = await api.post('/rollback', { log_id: logId });
    return data;
  },

  async listEditLogs(projectId: string, limit = 50): Promise<{ total: number; items: EditLogItem[] }> {
    const { data } = await api.get('/edit-logs', { params: { project_id: projectId, limit } });
    return data;
  },
};
