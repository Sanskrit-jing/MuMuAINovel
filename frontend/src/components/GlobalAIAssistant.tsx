/**
 * 全局 AI 助手（悬浮式）
 *
 * - 适配全部路由，唤起按钮固定右下角，常驻显示
 * - 适配项目原有暗黑/浅色主题
 * - 调用真实 AI 接口（与主页系统设置一致）
 * - 支持多轮对话 + 项目内容检索溯源
 * - 修改提案需用户一键确认才执行；支持回滚
 * - 唤起快捷键：Ctrl + Alt + A（与项目其他快捷键共存）
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Badge,
  Button,
  Card,
  ConfigProvider,
  Drawer,
  Input,
  List,
  Popconfirm,
  Space,
  Spin,
  Tabs,
  Tag,
  Tooltip,
  Typography,
  message as antdMessage,
  theme as antdTheme,
} from 'antd';
import {
  CheckCircleOutlined,
  CloseOutlined,
  CommentOutlined,
  DeleteOutlined,
  HistoryOutlined,
  PlusOutlined,
  RobotOutlined,
  RollbackOutlined,
  SendOutlined,
  SettingOutlined,
} from '@ant-design/icons';
import { useNavigate, useLocation } from 'react-router-dom';
import {
  aiAssistantApi,
  type AssistantMessage,
  type AssistantSession,
  type ChatResponse,
  type EditLogItem,
} from '../services/aiAssistantApi';
import { useThemeMode } from '../theme/useThemeMode';

const { Text, Paragraph } = Typography;
const { TextArea } = Input;

const SCOPE_LABELS: Record<string, string> = {
  project: '项目',
  outline: '大纲',
  chapter: '章节',
  character: '人物',
  foreshadow: '伏笔',
  memory: '记忆',
  writing_style: '文风',
  custom: '自定义',
};

interface BubbleProps {
  message: AssistantMessage;
  onApply: (messageId: string) => void;
  isApplying: boolean;
  themeMode: 'light' | 'dark';
}

const MessageBubble: React.FC<BubbleProps> = ({ message, onApply, isApplying, themeMode }) => {
  const isUser = message.role === 'user';
  const isAssistant = message.role === 'assistant';
  const baseBg = isUser
    ? (themeMode === 'dark' ? '#1677ff' : '#1677ff')
    : (themeMode === 'dark' ? '#262626' : '#f5f5f5');
  const color = isUser ? '#fff' : 'inherit';
  const align = isUser ? 'flex-end' : 'flex-start';
  const maxWidth = '85%';

  return (
    <div style={{ display: 'flex', justifyContent: align, marginBottom: 12 }}>
      <div style={{ maxWidth, display: 'flex', flexDirection: 'column', gap: 6 }}>
        <div
          style={{
            background: baseBg,
            color,
            padding: '10px 14px',
            borderRadius: 10,
            whiteSpace: 'pre-wrap',
            wordBreak: 'break-word',
            fontSize: 14,
            lineHeight: 1.65,
          }}
        >
          {message.content}
        </div>

        {!isUser && message.citations && message.citations.length > 0 && (
          <div style={{ padding: '0 4px' }}>
            <Text type="secondary" style={{ fontSize: 12 }}>
              引用：
            </Text>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 4 }}>
              {message.citations.slice(0, 8).map((c, i) => (
                <Tooltip
                  key={`${c.type}-${c.ref_id || i}`}
                  title={
                    <div style={{ maxWidth: 320 }}>
                      <div style={{ fontWeight: 600 }}>{c.ref_title}</div>
                      {c.section && <div style={{ fontSize: 12, opacity: 0.8 }}>{c.section}</div>}
                      {c.snippet && <div style={{ marginTop: 6, fontSize: 12 }}>{c.snippet}</div>}
                      {c.updated_at && (
                        <div style={{ marginTop: 6, fontSize: 11, opacity: 0.6 }}>
                          编辑时间: {c.updated_at}
                        </div>
                      )}
                      {c.is_draft && (
                        <div style={{ marginTop: 4, color: '#faad14', fontSize: 11 }}>草稿（未发布）</div>
                      )}
                    </div>
                  }
                >
                  <Tag
                    color={c.is_draft ? 'gold' : 'blue'}
                    style={{ cursor: 'help', fontSize: 11 }}
                  >
                    [{SCOPE_LABELS[c.type] || c.type}] {c.ref_title}
                  </Tag>
                </Tooltip>
              ))}
            </div>
          </div>
        )}

        {isAssistant && message.proposal && message.proposal.targets.length > 0 && (
          <Card
            size="small"
            title={
              <Space>
                <CheckCircleOutlined style={{ color: '#52c41a' }} />
                <span>修改提案（{message.proposal.targets.length} 项）</span>
              </Space>
            }
            extra={
              <Popconfirm
                title="确认应用该修改方案？"
                description="应用后将写入修改日志，可在日志页一键回滚。"
                okText="确认执行"
                cancelText="取消"
                onConfirm={() => onApply(message.id)}
              >
                <Button
                  type="primary"
                  size="small"
                  loading={isApplying}
                  icon={<CheckCircleOutlined />}
                >
                  一键执行修改
                </Button>
              </Popconfirm>
            }
            style={{ marginTop: 4 }}
          >
            <Paragraph style={{ marginBottom: 8, fontSize: 13 }}>
              {message.proposal.summary}
            </Paragraph>
            <List
              size="small"
              dataSource={message.proposal.targets}
              renderItem={(t) => (
                <List.Item style={{ display: 'block', padding: '8px 0' }}>
                  <Space size="small" wrap>
                    <Tag color="geekblue">{SCOPE_LABELS[t.scope] || t.scope}</Tag>
                    <Tag color={t.action === 'update' ? 'blue' : t.action === 'insert' ? 'green' : 'red'}>
                      {t.action === 'update' ? '更新' : t.action === 'insert' ? '新建' : '删除'}
                    </Tag>
                    <Text strong style={{ fontSize: 13 }}>
                      {t.ref_title}
                    </Text>
                    {t.section && <Text type="secondary" style={{ fontSize: 12 }}>· {t.section}</Text>}
                  </Space>
                  {t.description && (
                    <div style={{ fontSize: 12, color: '#888', marginTop: 4 }}>{t.description}</div>
                  )}
                </List.Item>
              )}
            />
            {message.proposal.warnings && message.proposal.warnings.length > 0 && (
              <Alert
                type="warning"
                showIcon
                style={{ marginTop: 8 }}
                message="风险提示"
                description={
                  <ul style={{ paddingLeft: 18, margin: 0 }}>
                    {message.proposal.warnings.map((w, i) => (
                      <li key={i}>{w}</li>
                    ))}
                  </ul>
                }
              />
            )}
          </Card>
        )}

        {isAssistant && message.meta && (
          <Text type="secondary" style={{ fontSize: 11, textAlign: 'right' }}>
            {message.meta.model} · 耗时 {message.meta.elapsed_ms} ms
          </Text>
        )}
      </div>
    </div>
  );
};

interface GlobalAIAssistantProps {
  /** 当前项目ID（从 ProjectDetail 注入）。不在项目页时为 null。 */
  projectId: string | null;
}

const GlobalAIAssistant: React.FC<GlobalAIAssistantProps> = ({ projectId }) => {
  const navigate = useNavigate();
  const location = useLocation();
  const { resolvedMode } = useThemeMode();
  const isDark = resolvedMode === 'dark';

  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<'chat' | 'history'>('chat');

  const [configOk, setConfigOk] = useState<boolean | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);
  const [configSuggestions, setConfigSuggestions] = useState<string[]>([]);
  const [configInfo, setConfigInfo] = useState<{ provider?: string | null; model?: string | null; base_url?: string | null }>({});

  const [session, setSession] = useState<AssistantSession | null>(null);
  const [messages, setMessages] = useState<AssistantMessage[]>([]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [applyingMsgId, setApplyingMsgId] = useState<string | null>(null);
  const [editLogs, setEditLogs] = useState<EditLogItem[]>([]);

  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  // 快捷键 Ctrl + Alt + A
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.ctrlKey && e.altKey && (e.key === 'a' || e.key === 'A')) {
        e.preventDefault();
        setOpen((v) => !v);
      } else if (e.key === 'Escape' && open) {
        setOpen(false);
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [open]);

  // 进入面板时：检查配置 + 加载会话与历史
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    (async () => {
      try {
        const cfg = await aiAssistantApi.checkConfig();
        if (cancelled) return;
        setConfigOk(cfg.available);
        setConfigError(cfg.error);
        setConfigSuggestions(cfg.suggestions || []);
        setConfigInfo({ provider: cfg.provider, model: cfg.model, base_url: cfg.base_url });
      } catch (e) {
        if (cancelled) return;
        setConfigOk(false);
        setConfigError('无法连接 AI 助手服务');
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open]);

  // 切换项目时：清空本地消息
  useEffect(() => {
    setSession(null);
    setMessages([]);
    setEditLogs([]);
  }, [projectId]);

  // 加载/创建会话
  useEffect(() => {
    if (!open || !projectId || !configOk) return;
    let cancelled = false;
    (async () => {
      try {
        const list = await aiAssistantApi.listSessions(projectId);
        if (cancelled) return;
        if (list.items.length > 0) {
          setSession(list.items[0]);
          const msgList = await aiAssistantApi.listMessages(list.items[0].id);
          if (!cancelled) {
            setMessages(msgList.items);
            scrollToBottom();
          }
        } else {
          const newSession = await aiAssistantApi.createSession(projectId, '当前项目对话');
          if (!cancelled) {
            setSession(newSession);
            setMessages([]);
          }
        }
        // 拉取修改日志
        const logs = await aiAssistantApi.listEditLogs(projectId);
        if (!cancelled) setEditLogs(logs.items);
      } catch (e) {
        antdMessage.error('加载会话失败');
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open, projectId, configOk]);

  const scrollToBottom = useCallback(() => {
    setTimeout(() => {
      messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }, 50);
  }, []);

  const handleSend = async () => {
    if (!input.trim() || !projectId) return;
    if (!configOk) {
      antdMessage.warning('请先在系统设置中配置 AI 接口');
      return;
    }
    const userText = input.trim();
    setInput('');
    setSending(true);
    // 乐观更新
    const tempUserMsg: AssistantMessage = {
      id: `temp-user-${Date.now()}`,
      session_id: session?.id || '',
      role: 'user',
      content: userText,
      citations: [],
      proposal: null,
      created_at: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, tempUserMsg]);
    scrollToBottom();
    try {
      const res: ChatResponse = await aiAssistantApi.chat({
        project_id: projectId,
        session_id: session?.id,
        user_message: userText,
      });
      if (res.session_id && res.session_id !== session?.id) {
        setSession((prev) => prev && prev.id === res.session_id
          ? prev
          : { id: res.session_id, user_id: '', project_id: projectId, title: '', is_active: true, created_at: '', updated_at: '' });
      }
      // 拉取最新消息以保留完整元数据
      const msgList = await aiAssistantApi.listMessages(res.session_id);
      setMessages(msgList.items);
      scrollToBottom();
    } catch (e: any) {
      antdMessage.error(e?.response?.data?.detail || e?.message || '调用失败');
      setMessages((prev) => prev.filter((m) => m.id !== tempUserMsg.id));
    } finally {
      setSending(false);
    }
  };

  const handleApply = async (messageId: string) => {
    if (!projectId) return;
    setApplyingMsgId(messageId);
    try {
      const res = await aiAssistantApi.apply(messageId);
      antdMessage.success(res.message);
      // 刷新修改日志
      const logs = await aiAssistantApi.listEditLogs(projectId);
      setEditLogs(logs.items);
    } catch (e: any) {
      antdMessage.error(e?.response?.data?.detail || e?.message || '执行失败');
    } finally {
      setApplyingMsgId(null);
    }
  };

  const handleRollback = async (logId: string) => {
    try {
      const res = await aiAssistantApi.rollback(logId);
      antdMessage.success(res.message);
      if (projectId) {
        const logs = await aiAssistantApi.listEditLogs(projectId);
        setEditLogs(logs.items);
      }
    } catch (e: any) {
      antdMessage.error(e?.response?.data?.detail || e?.message || '回滚失败');
    }
  };

  const handleNewSession = async () => {
    if (!projectId) return;
    try {
      const newSession = await aiAssistantApi.createSession(projectId, `会话 ${new Date().toLocaleString()}`);
      setSession(newSession);
      setMessages([]);
    } catch (e: any) {
      antdMessage.error('创建会话失败');
    }
  };

  const handleClearHistory = async () => {
    if (!session) return;
    try {
      await aiAssistantApi.deleteSession(session.id);
      antdMessage.success('已清空当前会话');
      setSession(null);
      setMessages([]);
      // 重新加载
      if (projectId) {
        const list = await aiAssistantApi.listSessions(projectId);
        if (list.items.length > 0) {
          setSession(list.items[0]);
          const msgList = await aiAssistantApi.listMessages(list.items[0].id);
          setMessages(msgList.items);
        } else {
          handleNewSession();
        }
      }
    } catch (e: any) {
      antdMessage.error('清空失败');
    }
  };

  const tabItems = useMemo(() => {
    return [
      {
        key: 'chat',
        label: (
          <span>
            <CommentOutlined /> 对话
          </span>
        ),
        children: (
          <div style={{ display: 'flex', flexDirection: 'column', height: 'calc(100vh - 220px)' }}>
            <div
              style={{
                flex: 1,
                overflowY: 'auto',
                padding: '12px 8px',
                background: isDark ? '#1f1f1f' : '#fafafa',
                borderRadius: 8,
              }}
            >
              {messages.length === 0 && (
                <div style={{ textAlign: 'center', color: '#999', padding: '40px 16px' }}>
                  <RobotOutlined style={{ fontSize: 36, marginBottom: 12 }} />
                  <div>开始与 AI 助手对话吧！</div>
                  <div style={{ fontSize: 12, marginTop: 8 }}>
                    助手已挂载本项目全量数据，可解答剧情/人物/世界观等问题
                  </div>
                </div>
              )}
              {messages.map((m) => (
                <MessageBubble
                  key={m.id}
                  message={m}
                  onApply={handleApply}
                  isApplying={applyingMsgId === m.id}
                  themeMode={isDark ? 'dark' : 'light'}
                />
              ))}
              {sending && (
                <div style={{ display: 'flex', justifyContent: 'flex-start', marginBottom: 12 }}>
                  <Spin size="small" /> <span style={{ marginLeft: 8, color: '#999' }}>思考中…</span>
                </div>
              )}
              <div ref={messagesEndRef} />
            </div>

            <div style={{ marginTop: 12 }}>
              <TextArea
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="提问、检索或让 AI 提议修改方案…"
                autoSize={{ minRows: 2, maxRows: 6 }}
                disabled={!projectId || !configOk || sending}
                onPressEnter={(e) => {
                  if (!e.shiftKey) {
                    e.preventDefault();
                    handleSend();
                  }
                }}
              />
              <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 8 }}>
                <Space>
                  <Button
                    size="small"
                    icon={<PlusOutlined />}
                    onClick={handleNewSession}
                    disabled={!projectId}
                  >
                    新会话
                  </Button>
                  <Button
                    size="small"
                    icon={<DeleteOutlined />}
                    onClick={handleClearHistory}
                    disabled={!session}
                  >
                    清空
                  </Button>
                </Space>
                <Button
                  type="primary"
                  size="small"
                  icon={<SendOutlined />}
                  loading={sending}
                  disabled={!input.trim() || !projectId || !configOk}
                  onClick={handleSend}
                >
                  发送
                </Button>
              </div>
            </div>
          </div>
        ),
      },
      {
        key: 'history',
        label: (
          <span>
            <HistoryOutlined /> 修改日志
            {editLogs.length > 0 && <Badge count={editLogs.length} style={{ marginLeft: 4 }} />}
          </span>
        ),
        children: (
          <div style={{ height: 'calc(100vh - 220px)', overflowY: 'auto' }}>
            {editLogs.length === 0 && (
              <div style={{ textAlign: 'center', color: '#999', padding: '40px 16px' }}>
                暂无修改记录
              </div>
            )}
            <List
              dataSource={editLogs}
              renderItem={(log) => (
                <List.Item
                  key={log.id}
                  actions={
                    log.is_rolled_back
                      ? [<Tag color="default" key="rolled">已回滚</Tag>]
                      : [
                          <Popconfirm
                            key="rollback"
                            title="确认回滚到修改前？"
                            onConfirm={() => handleRollback(log.id)}
                            okText="确认"
                            cancelText="取消"
                          >
                            <Button size="small" icon={<RollbackOutlined />}>
                              回滚
                            </Button>
                          </Popconfirm>,
                        ]
                  }
                >
                  <List.Item.Meta
                    title={
                      <Space>
                        <Tag color="geekblue">{SCOPE_LABELS[log.scope] || log.scope}</Tag>
                        <Tag color={log.action === 'update' ? 'blue' : log.action === 'insert' ? 'green' : 'red'}>
                          {log.action === 'update' ? '更新' : log.action === 'insert' ? '新建' : '删除'}
                        </Tag>
                        <Text strong>{log.target_title || log.target_id}</Text>
                      </Space>
                    }
                    description={
                      <div>
                        {log.description && <div style={{ fontSize: 12 }}>{log.description}</div>}
                        <Text type="secondary" style={{ fontSize: 11 }}>
                          {new Date(log.created_at).toLocaleString()}
                        </Text>
                      </div>
                    }
                  />
                </List.Item>
              )}
            />
          </div>
        ),
      },
    ];
  }, [messages, sending, applyingMsgId, editLogs, input, projectId, configOk, session, isDark]);

  return (
    <>
      {/* 悬浮按钮（不遮挡原有操作） */}
      {!open && (
        <Tooltip title="全局 AI 助手 (Ctrl + Alt + A)" placement="left">
          <Button
            type="primary"
            shape="circle"
            size="large"
            icon={<RobotOutlined />}
            onClick={() => setOpen(true)}
            style={{
              position: 'fixed',
              right: 24,
              bottom: 80,
              width: 56,
              height: 56,
              boxShadow: '0 4px 16px rgba(0,0,0,0.18)',
              zIndex: 1000,
            }}
          />
        </Tooltip>
      )}

      <Drawer
        open={open}
        onClose={() => setOpen(false)}
        placement="right"
        width={460}
        destroyOnClose={false}
        closable={false}
        styles={{
          body: { padding: 0 },
          header: { display: 'none' },
        }}
        maskClosable
      >
        <ConfigProvider theme={{ algorithm: isDark ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm }}>
          <div style={{ display: 'flex', flexDirection: 'column', height: '100vh' }}>
            <div
              style={{
                padding: '12px 16px',
                borderBottom: isDark ? '1px solid #303030' : '1px solid #f0f0f0',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                background: isDark ? '#141414' : '#fff',
              }}
            >
              <Space>
                <RobotOutlined style={{ color: '#1677ff', fontSize: 18 }} />
                <Text strong>全局 AI 助手</Text>
                {projectId ? (
                  <Tag color="blue" style={{ marginLeft: 4 }}>当前项目</Tag>
                ) : (
                  <Tag color="default" style={{ marginLeft: 4 }}>未关联项目</Tag>
                )}
              </Space>
              <Space>
                <Button
                  size="small"
                  type="text"
                  icon={<SettingOutlined />}
                  onClick={() => {
                    setOpen(false);
                    if (location.pathname !== '/system-settings') {
                      navigate('/system-settings');
                    }
                  }}
                />
                <Button
                  size="small"
                  type="text"
                  icon={<CloseOutlined />}
                  onClick={() => setOpen(false)}
                />
              </Space>
            </div>

            <div style={{ padding: 12 }}>
              {configOk === false && (
                <Alert
                  type="error"
                  showIcon
                  message="AI 配置不可用"
                  description={
                    <div>
                      <div>{configError}</div>
                      {configSuggestions.length > 0 && (
                        <ul style={{ marginTop: 4, marginBottom: 0, paddingLeft: 18 }}>
                          {configSuggestions.map((s, i) => (
                            <li key={i}>{s}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  }
                  action={
                    <Button
                      size="small"
                      type="primary"
                      onClick={() => {
                        setOpen(false);
                        navigate('/system-settings');
                      }}
                    >
                      前往设置
                    </Button>
                  }
                />
              )}
              {configOk === true && (
                <Alert
                  type="success"
                  showIcon
                  message={
                    <span>
                      已连接 {configInfo.provider || ''} · {configInfo.model || ''}
                    </span>
                  }
                  style={{ padding: '4px 10px' }}
                />
              )}
              {!projectId && (
                <Alert
                  type="info"
                  showIcon
                  style={{ marginTop: 8 }}
                  message="请进入某个小说项目内使用助手，助手仅能访问当前项目数据。"
                />
              )}
            </div>

            <Tabs
              activeKey={tab}
              onChange={(k) => setTab(k as 'chat' | 'history')}
              items={tabItems}
              style={{ flex: 1, padding: '0 12px 12px' }}
            />
          </div>
        </ConfigProvider>
      </Drawer>
    </>
  );
};

export default GlobalAIAssistant;
