export { AgentChatSection, type ChatTargetInfo, type ChatWorkspaceViewProps as AgentChatSectionProps } from './impl/AgentChatSection';
export { AgentTargetField } from './impl/AgentTargetField';
export { AgentHistoryField, BODY_NOT_RECORDED } from './impl/AgentHistoryField';
export { ChatComposer, type ChatComposerProps } from './impl/ChatComposer';
export {
  ChatController,
  type ChatEntry,
  type ChatIntent,
  type ChatSnapshot,
} from './impl/api/chat-controller';
export {
  agentTargetDisplayName,
  agentUriDisplayName,
  type AgentTargetLabelSource,
  type AgentUriLabelSource,
} from './impl/api/target-display-name';
