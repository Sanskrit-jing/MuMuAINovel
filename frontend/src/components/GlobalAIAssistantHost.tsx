/**
 * 全局 AI 助手宿主组件
 * 监听路由变化，从 /project/:projectId 解析当前 projectId，
 * 然后渲染 GlobalAIAssistant。位置固定在路由树内部以保证有 Router 上下文。
 */
import { useLocation } from 'react-router-dom';
import GlobalAIAssistant from './GlobalAIAssistant';

const GlobalAIAssistantHost: React.FC = () => {
  const location = useLocation();
  const match = location.pathname.match(/^\/project\/([0-9a-fA-F-]{8,})/);
  const projectId = match ? match[1] : null;
  return <GlobalAIAssistant projectId={projectId} />;
};

export default GlobalAIAssistantHost;
