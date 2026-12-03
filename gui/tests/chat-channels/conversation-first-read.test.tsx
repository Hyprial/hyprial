/**
 * Decision record (conversation history first read, 2026-12-01)
 * - These tests pin the first-read promise of
 *   docs/design/conversation-history-first-read-2026-12-01.md: a caller who
 *   can see a conversation's directory head may enter it and read what has
 *   synced, the daemon says whether the page it answered can be confirmed
 *   complete, and a client that is told the page may still change keeps the
 *   original query (same conversation, `cursor: undefined`, `mode: 'tail'`,
 *   same limit) so a re-read returns the same page and not the rows after it.
 * - The wire field is `pageCompleteness?: 'complete' | 'syncing' | 'unknown'`
 *   on `conversations.history`. `message-read-api` passes a legal value
 *   through, leaves it absent when an older response omits it (the client
 *   invents nothing) and rejects an illegal value. The controllers are the
 *   one place that turns an absent field into the recorded state `unknown`,
 *   so a page is never reported as syncing unless the daemon said so.
 * - A syncing page is re-read by the polling `refresh()` with the original
 *   parameters even when a `headCursor` is already held: reading after that
 *   cursor would skip every earlier row the pending segment still owes
 *   (acceptance 2: `m2` first, the earlier `m1` arrives, the page answers
 *   `m1, m2` once each). Once a re-read answers `complete`, polling goes back
 *   to `after` with the head cursor.
 * - Presentation is decided from the recorded state, never inferred: an empty
 *   page is 暂无消息 only when the whole visible history is confirmed empty
 *   (`complete`); a syncing page shows 历史消息正在同步 with or without rows;
 *   `recordAvailable: false` is a failed record read answered from the local
 *   queue, which is shown with a source notice even when there are rows.
 *   `bodyOmitted` keeps its own line
 *   in both the chat page and the read-only directory.
 * - They are jsdom/API evidence with hand-written ports (D11). They do not
 *   prove a real daemon, a pending OrgFS segment, the Contract Mock world or
 *   a browser.
 */

import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { GuiCapabilitiesProvider, createWebGuiCapabilities, type GuiCapabilities } from '../../src/app/capabilities';
import { createGeneratedClient } from '../../src/client/generated';
import { HttpError } from '../../src/client';
import {
  ConnectedChatController,
  GroupChatController,
  type GroupChatReadApi,
  type HistoryPage,
  type MessageReadApi,
  MessageSessionsSection,
  createGroupChatReadApiFromClient,
  createMessageReadApi,
  createMessageReadApiFromClient,
} from '../../src/features/chat-channels';
import { ConnectedChatPage } from '../../src/pages/ConnectedChatPage';
import type { AgentDirectoryRow, AgentsApi } from '../../src/features/agents/impl/api';

const OWNER = 'user:owner';
const TARGET = 'agent:owner:node:worker';
const CONVERSATION = 'conv-default';
const DOCUMENT = 'c.bbbbbbbbbbbbbbbbbbbbbbbbbb';
const GROUP_ID = 'g.4lvgrfdnb4vtmpxk36wa55phb4';
const WORKER_ID = 'a.workeraaaaaaaaaaaaaaaaaaaa';

const SYNCING = '历史消息正在同步';
const EMPTY_PAGE = '暂无消息。';
const EMPTY_READONLY = '此会话暂无消息';
const QUEUE_ONLY = '本次读取仅返回本地队列中的消息。';
const UNKNOWN = '历史消息的完整性尚未确认。';
const BODY_NOT_RECORDED = '这条消息的正文没有记录在会话中。';

type Entry = HistoryPage['entries'][number];
type HistoryCall = [documentId: string, cursor: string | undefined, mode: string | undefined];

function row(id: string, at: number, overrides: Partial<Entry> = {}): Entry {
  return {
    kind: 'message', messageId: id, conversationId: CONVERSATION, from: TARGET, to: OWNER, intent: 'reply',
    createdAtMs: at, message: `text-${id}`, origin: {}, ...overrides,
  };
}

function groupRow(id: string, at: number, overrides: Partial<Entry> = {}): Entry {
  return { ...row(id, at, { conversationId: GROUP_ID, from: OWNER, to: GROUP_ID, intent: 'request' }), ...overrides };
}

function targetRow() {
  return { targetKind: 'agent', targetUri: TARGET, deliverable: true, actor: TARGET, displayName: 'worker', status: 'online' };
}

function head() {
  return { documentId: DOCUMENT, conversationId: CONVERSATION, peer: TARGET, lastMessageAtMs: 2000 };
}

const groupHead = { conversationId: GROUP_ID, title: 'release', memberCount: 2, lastMessageAtMs: 2000 };

const lookup = async () => ({ status: 'unknown' as const, reason: 'not-found' as const });

function httpFailure(code: string, status: number): HttpError {
  return new HttpError(code, code, status, {
    method: 'conversations.history', requestId: 'r-1', status, dispatch: 'dispatched',
    catalogDigest: 'd', attempts: 1, startedAt: 1, durationMs: 1,
  });
}

function targetIds(controller: ConnectedChatController, targetId = TARGET): string[] {
  return (controller.getSnapshot().entries[targetId]?.messages ?? []).map(message => message.id);
}

function groupIds(controller: GroupChatController, groupId = GROUP_ID): string[] {
  return (controller.getSnapshot().entries[groupId]?.messages ?? []).map(message => message.id);
}

async function opened(entries: readonly Entry[], extra: Partial<HistoryPage> = {}) {
  const controller = new ConnectedChatController({
    targets: async () => [targetRow()], query: async () => [],
    conversations: async () => ({ entries: [head()], nextCursor: null }),
    history: async () => ({ entries: [...entries], nextCursor: null, headCursor: 'h-1', ...extra }),
    identity: OWNER,
  });
  await controller.start();
  controller.select(TARGET);
  await waitFor(() => expect(controller.getSnapshot().entries[TARGET]?.historyStatus).toBe('ready'));
  return controller;
}

function readApi(history: MessageReadApi['history']): MessageReadApi {
  return { query: async () => [], lookup, history, conversations: async () => ({ entries: [head()], nextCursor: null }) };
}

function capabilities(overrides: Partial<GuiCapabilities> = {}): GuiCapabilities {
  return {
    ...createWebGuiCapabilities(),
    chatTargets: async () => [targetRow()],
    chatSession: { actor: OWNER, generation: 'first-read' },
    messageRead: {
      query: async () => [],
      lookup,
      conversations: async () => ({ entries: [head()], groups: [groupHead], nextCursor: null, recordAvailable: true }),
      history: async () => ({ entries: [], nextCursor: null }),
    },
    ...overrides,
  };
}

async function openPage(): Promise<HTMLElement> {
  fireEvent.click(await screen.findByRole('button', { name: /worker/ }));
  return screen.findByRole('log');
}

async function openGroup(): Promise<HTMLElement> {
  const region = await screen.findByRole('group', { name: '群聊' });
  fireEvent.click(await within(region).findByRole('button', { name: /release/ }));
  return screen.findByRole('log', { name: '群聊 release 的消息' });
}

const agent: AgentDirectoryRow = {
  actor: 'worker', uri: TARGET, displayName: 'worker', owner: '', host: '', provider: null,
  model: null, harness: null, preferredHarness: null, capabilities: [], runState: { runtime: 'online' },
  cwd: null, homeMtimeMs: null, createdAtMs: null, hasLastSessionId: null, lastActiveAtMs: null,
};

function renderReadonly(api: MessageReadApi) {
  const agents = { list: async () => [agent] } as unknown as AgentsApi;
  return render(<GuiCapabilitiesProvider value={{ ...createWebGuiCapabilities(), agents }}>
    <MessageSessionsSection api={api} />
  </GuiCapabilitiesProvider>);
}

async function openReadonly(): Promise<HTMLElement> {
  fireEvent.click(await screen.findByRole('button', { name: 'worker' }));
  return screen.findByRole('region', { name: '只读消息' });
}

describe('message-read-api passes pageCompleteness through without inventing it', () => {
  function clientWith(result: Record<string, unknown>) {
    return createGeneratedClient({ invoke: async <T,>(): Promise<T> => ({
      ok: true, conversationId: DOCUMENT, legacyConversationId: CONVERSATION, threadId: null, entries: [], nextCursor: null, ...result,
    }) as T });
  }

  it.each(['complete', 'syncing', 'unknown'] as const)('passes the legal value %s through', async value => {
    const api = createMessageReadApiFromClient(clientWith({ pageCompleteness: value }));
    expect(await api.history(DOCUMENT, undefined, 'tail')).toEqual({ entries: [], nextCursor: null, pageCompleteness: value });
  });

  it('leaves the field absent when an older response omits it, instead of manufacturing unknown', async () => {
    const api = createMessageReadApiFromClient(clientWith({}));
    const page = await api.history(DOCUMENT);
    expect(page).toEqual({ entries: [], nextCursor: null });
    expect(page).not.toHaveProperty('pageCompleteness');
  });

  it.each(['partial', 1, null, ['complete']].map(value => [value] as const))('rejects the illegal value %j', async value => {
    const api = createMessageReadApiFromClient(clientWith({ pageCompleteness: value }));
    await expect(api.history(DOCUMENT)).rejects.toThrow('历史消息页完整性格式不正确');
  });

  it('treats an explicitly undefined field exactly like an omitted one, which is not an illegal value', async () => {
    const api = createMessageReadApiFromClient(clientWith({ pageCompleteness: undefined }));
    const page = await api.history(DOCUMENT);
    expect(page).toEqual({ entries: [], nextCursor: null });
    expect(page).not.toHaveProperty('pageCompleteness');
  });

  it('passes the field through the group read API and the request port form', async () => {
    const groupClient = createGeneratedClient({ invoke: async <T,>(): Promise<T> => ({
      ok: true, conversationId: GROUP_ID, legacyConversationId: GROUP_ID, threadId: null, entries: [], nextCursor: null, pageCompleteness: 'syncing',
    }) as T });
    expect(await createGroupChatReadApiFromClient(groupClient).history(GROUP_ID, undefined, 'tail'))
      .toEqual({ entries: [], nextCursor: null, pageCompleteness: 'syncing' });
    const port = createMessageReadApi({ request: async () => ({
      ok: true, conversationId: DOCUMENT, entries: [], nextCursor: null, pageCompleteness: 'complete', recordAvailable: true,
    }) });
    expect(await port.history(DOCUMENT)).toEqual({ entries: [], nextCursor: null, pageCompleteness: 'complete', recordAvailable: true });
  });

  it('keeps recordAvailable independent of pageCompleteness on the wire', async () => {
    const api = createMessageReadApiFromClient(clientWith({ recordAvailable: false, pageCompleteness: 'unknown' }));
    expect(await api.history(DOCUMENT)).toMatchObject({ recordAvailable: false, pageCompleteness: 'unknown' });
  });
});

describe('ConnectedChatController records page completeness and re-reads a syncing page', () => {
  it('records pageCompleteness and recordAvailable from the page it answered with', async () => {
    const controller = await opened([row('m1', 1000)], { pageCompleteness: 'syncing', recordAvailable: true });
    expect(controller.getSnapshot().entries[TARGET]).toMatchObject({
      historyStatus: 'ready', pageCompleteness: 'syncing', recordAvailable: true,
    });
  });

  it('keeps unknown, not syncing, when an older response omits pageCompleteness', async () => {
    const controller = await opened([row('m1', 1000)]);
    expect(controller.getSnapshot().entries[TARGET]).toMatchObject({ historyStatus: 'ready', pageCompleteness: 'unknown' });
    expect(controller.getSnapshot().entries[TARGET]?.recordAvailable).toBeUndefined();
  });

  it('resumes incremental reads after the tail completes and retries a syncing incremental range at its original cursor', async () => {
    const history = vi.fn<MessageReadApi['history']>()
      .mockResolvedValueOnce({ entries: [row('m2', 2000)], nextCursor: null, headCursor: 'h-2', pageCompleteness: 'syncing' })
      .mockResolvedValueOnce({ entries: [row('m1', 1000), row('m2', 2000)], nextCursor: null, headCursor: 'h-2', pageCompleteness: 'complete' })
      .mockResolvedValueOnce({ entries: [row('m4', 4000)], nextCursor: 'h-4', headCursor: 'h-4', pageCompleteness: 'syncing' })
      .mockResolvedValueOnce({ entries: [row('m3', 3000), row('m4', 4000)], nextCursor: null, headCursor: 'h-4', pageCompleteness: 'complete' })
      .mockResolvedValueOnce({ entries: [], nextCursor: null, headCursor: 'h-4', pageCompleteness: 'complete' });
    const controller = new ConnectedChatController({
      targets: async () => [targetRow()], query: async () => [],
      conversations: async () => ({ entries: [head()], nextCursor: null }),
      history, identity: OWNER,
    });
    await controller.start();
    controller.select(TARGET);
    await waitFor(() => expect(targetIds(controller)).toEqual(['m2']));
    await controller.refresh();
    expect(targetIds(controller)).toEqual(['m1', 'm2']);
    await controller.refresh();
    expect(targetIds(controller)).toEqual(['m1', 'm2', 'm4']);
    await controller.refresh();
    await controller.refresh();
    expect(history.mock.calls).toEqual([
      [DOCUMENT, undefined, 'tail'], [DOCUMENT, undefined, 'tail'], [DOCUMENT, 'h-2', 'after'],
      [DOCUMENT, 'h-2', 'after'], [DOCUMENT, 'h-4', 'after'],
    ]);
    expect(targetIds(controller)).toEqual(['m1', 'm2', 'm3', 'm4']);
    expect(controller.getSnapshot().entries[TARGET]?.historyEmpty).toBe(false);
  });

  it('keeps re-reading the same page while syncing even when a re-read fails once', async () => {
    const calls: HistoryCall[] = [];
    const controller = new ConnectedChatController({
      targets: async () => [targetRow()], query: async () => [],
      conversations: async () => ({ entries: [head()], nextCursor: null }),
      history: async (documentId, cursor, mode): Promise<HistoryPage> => {
        calls.push([documentId, cursor, mode]);
        if (calls.length === 2) throw new Error('offline');
        return { entries: [row('m2', 2000)], nextCursor: null, headCursor: 'h-2', pageCompleteness: 'syncing' };
      },
      identity: OWNER,
    });
    await controller.start();
    controller.select(TARGET);
    await waitFor(() => expect(calls).toHaveLength(1));
    await controller.refresh();
    expect(controller.getSnapshot().entries[TARGET]?.historyError).toBe('消息更新失败：offline');
    expect(targetIds(controller)).toEqual(['m2']);
    await controller.refresh();
    expect(calls.map(call => [call[1], call[2]])).toEqual([[undefined, 'tail'], [undefined, 'tail'], [undefined, 'tail']]);
    expect(controller.getSnapshot().entries[TARGET]).toMatchObject({ historyStatus: 'ready', pageCompleteness: 'syncing', historyError: undefined });
  });
});

describe('GroupChatController records page completeness and re-reads a syncing page', () => {
  function groupController(history: GroupChatReadApi['history']) {
    const controller = new GroupChatController({ read: { history }, identity: OWNER });
    controller.setContext([groupHead], [{ agentId: WORKER_ID, displayName: 'worker' }]);
    return controller;
  }

  it('records pageCompleteness and recordAvailable, keeping unknown for an older response', async () => {
    const syncing = groupController(async () => ({ entries: [groupRow('m1', 1000)], nextCursor: null, pageCompleteness: 'syncing', recordAvailable: true }));
    await syncing.select(GROUP_ID);
    expect(syncing.getSnapshot().entries[GROUP_ID]).toMatchObject({ historyStatus: 'ready', pageCompleteness: 'syncing', recordAvailable: true });
    const older = groupController(async () => ({ entries: [groupRow('m1', 1000)], nextCursor: null }));
    await older.select(GROUP_ID);
    expect(older.getSnapshot().entries[GROUP_ID]).toMatchObject({ historyStatus: 'ready', pageCompleteness: 'unknown' });
    expect(older.getSnapshot().entries[GROUP_ID]?.recordAvailable).toBeUndefined();
  });

  it('keeps the member names and reply authors of an earlier row that arrives on a re-read', async () => {
    let released = false;
    const later = groupRow('m2', 2000, { message: 'later answer', replyTo: { messageId: 'm1', from: WORKER_ID, excerpt: 'earlier question' } });
    const earlier = groupRow('m1', 1000, { from: WORKER_ID, message: 'earlier question' });
    const names = { [WORKER_ID]: 'worker-from-page' };
    const controller = groupController(async (_groupId, cursor, mode): Promise<HistoryPage> => {
      if (mode === 'after') {
        expect(cursor).toBe('h-2');
        return { entries: [], nextCursor: null, headCursor: 'h-2', pageCompleteness: released ? 'complete' : 'syncing', memberNames: names };
      }
      return released
        ? { entries: [earlier, later], nextCursor: null, headCursor: 'h-2', pageCompleteness: 'complete', memberNames: names }
        : { entries: [later], nextCursor: null, headCursor: 'h-2', pageCompleteness: 'syncing' };
    });
    await controller.select(GROUP_ID);
    expect(groupIds(controller)).toEqual(['m2']);
    released = true;
    await controller.refresh();
    const messages = controller.getSnapshot().entries[GROUP_ID].messages;
    expect(messages.map(message => [message.id, message.text, message.author, message.authorName])).toEqual([
      ['m1', 'earlier question', 'assistant', 'worker-from-page'], ['m2', 'later answer', 'user', undefined],
    ]);
    expect(messages[1]?.replyTo).toEqual({ messageId: 'm1', authorName: 'worker-from-page', excerpt: 'earlier question' });
  });

  it('returns to reading after the head cursor once the page is confirmed complete', async () => {
    const calls: HistoryCall[] = [];
    const controller = groupController(async (groupId, cursor, mode): Promise<HistoryPage> => {
      calls.push([groupId, cursor, mode]);
      if (calls.length <= 2) return { entries: [groupRow('m2', 2000)], nextCursor: null, headCursor: 'h-2', pageCompleteness: 'syncing' };
      if (calls.length === 3) return { entries: [groupRow('m1', 1000), groupRow('m2', 2000)], nextCursor: null, headCursor: 'h-2', pageCompleteness: 'complete' };
      return { entries: [groupRow('m3', 3000)], nextCursor: null, headCursor: 'h-3', pageCompleteness: 'complete' };
    });
    await controller.select(GROUP_ID);
    await controller.refresh();
    await controller.refresh();
    expect(groupIds(controller)).toEqual(['m1', 'm2']);
    await controller.refresh();
    expect(calls).toEqual([
      [GROUP_ID, undefined, 'tail'], [GROUP_ID, undefined, 'tail'], [GROUP_ID, undefined, 'tail'], [GROUP_ID, 'h-2', 'after'],
    ]);
    expect(groupIds(controller)).toEqual(['m1', 'm2', 'm3']);
  });

  it('records the queue fallback of a page that the record could not answer', async () => {
    const controller = groupController(async () => ({ entries: [groupRow('q1', 1000)], nextCursor: null, recordAvailable: false, pageCompleteness: 'unknown' }));
    await controller.select(GROUP_ID);
    expect(controller.getSnapshot().entries[GROUP_ID]).toMatchObject({
      historyStatus: 'ready', recordAvailable: false, pageCompleteness: 'unknown',
    });
    expect(groupIds(controller)).toEqual(['q1']);
  });
});

it('preserves loaded older pages and retries their original cursors independently of the tail', async () => {
  const calls: HistoryCall[] = [];
  let released = false;
  const controller = new ConnectedChatController({
    targets: async () => [targetRow()], query: async () => [],
    conversations: async () => ({ entries: [head()], nextCursor: null }),
    history: async (documentId, cursor, mode) => {
      calls.push([documentId, cursor, mode]);
      if (mode === 'tail') return {
        entries: released ? [row('m3', 3000), row('m4', 4000)] : [row('m4', 4000)],
        nextCursor: 'tail-older', headCursor: 'h-4', pageCompleteness: released ? 'complete' : 'syncing',
      };
      if (cursor === 'tail-older') return {
        entries: released ? [row('m1', 1000), row('m2', 2000)] : [row('m2', 2000)],
        nextCursor: released ? 'updated-older' : 'initial-older', pageCompleteness: released ? 'complete' : 'syncing',
      };
      return { entries: [row('m0', 500)], nextCursor: null, pageCompleteness: 'complete' };
    },
    identity: OWNER,
  });
  await controller.start();
  controller.select(TARGET);
  await waitFor(() => expect(targetIds(controller)).toEqual(['m4']));
  await controller.loadMore(TARGET);
  released = true;
  await controller.refresh();
  expect(targetIds(controller)).toEqual(['m2', 'm3', 'm4']);
  await controller.refresh();
  expect(targetIds(controller)).toEqual(['m1', 'm2', 'm3', 'm4']);
  await controller.loadMore(TARGET);
  expect(calls).toEqual([
    [DOCUMENT, undefined, 'tail'], [DOCUMENT, 'tail-older', 'older'], [DOCUMENT, undefined, 'tail'],
    [DOCUMENT, 'tail-older', 'older'], [DOCUMENT, 'updated-older', 'older'],
  ]);
  expect(targetIds(controller)).toEqual(['m0', 'm1', 'm2', 'm3', 'm4']);
});

it('keeps a late direct re-read out of the selected group and polls the group independently', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] });
  try {
    let resolveDirect!: (page: HistoryPage) => void;
    const lateDirect = new Promise<HistoryPage>(resolve => { resolveDirect = resolve; });
    const direct = vi.fn<MessageReadApi['history']>()
      .mockResolvedValueOnce({ entries: [row('direct', 1000)], nextCursor: null, pageCompleteness: 'syncing' })
      .mockReturnValue(lateDirect);
    const group = vi.fn<GroupChatReadApi['history']>()
      .mockResolvedValueOnce({ entries: [], nextCursor: null, pageCompleteness: 'syncing' })
      .mockResolvedValue({ entries: [groupRow('group', 2000)], nextCursor: null, pageCompleteness: 'complete' });
    const value = capabilities();
    render(<GuiCapabilitiesProvider value={{ ...value, messageRead: { ...value.messageRead!, history: direct }, groupChatRead: { history: group } }}>
      <ConnectedChatPage />
    </GuiCapabilitiesProvider>);
    await act(() => vi.advanceTimersByTimeAsync(0));
    fireEvent.click(screen.getByRole('button', { name: /worker/ }));
    await act(() => vi.advanceTimersByTimeAsync(2000));
    expect(direct).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByRole('button', { name: /release/ }));
    await act(() => vi.advanceTimersByTimeAsync(2000));
    const log = screen.getByRole('log', { name: '群聊 release 的消息' });
    expect(within(log).getByText('text-group')).toBeInTheDocument();
    expect(group.mock.calls).toEqual([[GROUP_ID, undefined, 'tail'], [GROUP_ID, undefined, 'tail']]);
    await act(async () => resolveDirect({ entries: [row('late-direct', 3000)], nextCursor: null, pageCompleteness: 'syncing' }));
    expect(within(log).queryByText('text-late-direct')).not.toBeInTheDocument();
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
    expect(direct).toHaveBeenCalledTimes(2);
  } finally {
    vi.useRealTimers();
  }
});

describe('ConnectedChatPage presents the first read of a 1:1 conversation', () => {
  it('shows the syncing notice and never an empty history while a visible conversation has no message yet', async () => {
    render(<GuiCapabilitiesProvider value={capabilities({ messageRead: readApi(async () => ({ entries: [], nextCursor: null, pageCompleteness: 'syncing', recordAvailable: true })) })}>
      <ConnectedChatPage /></GuiCapabilitiesProvider>);
    await openPage();
    expect(await screen.findByText(SYNCING)).toBeInTheDocument();
    expect(screen.queryByText(EMPTY_PAGE)).not.toBeInTheDocument();
    expect(screen.queryByText(QUEUE_ONLY)).not.toBeInTheDocument();
  });

  it('shows the confirmed row together with the syncing notice, then the re-read page in time order without the notice', async () => {
    let released = false;
    const calls: HistoryCall[] = [];
    render(<GuiCapabilitiesProvider value={capabilities({ messageRead: readApi(async (documentId, cursor, mode) => {
      calls.push([documentId, cursor, mode]);
      return released
        ? { entries: [row('m2', 2000), row('m1', 1000)], nextCursor: null, headCursor: 'h-2', pageCompleteness: 'complete' }
        : { entries: [row('m2', 2000)], nextCursor: null, headCursor: 'h-2', pageCompleteness: 'syncing' };
    }) })}><ConnectedChatPage /></GuiCapabilitiesProvider>);
    const log = await openPage();
    expect(await within(log).findByText('text-m2')).toBeInTheDocument();
    expect(screen.getByText(SYNCING)).toBeInTheDocument();
    expect(within(log).queryByText('text-m1')).not.toBeInTheDocument();
    expect(screen.queryByText(EMPTY_PAGE)).not.toBeInTheDocument();
    released = true;
    fireEvent.click(screen.getByRole('button', { name: '刷新消息' }));
    expect(await within(log).findByText('text-m1')).toBeInTheDocument();
    expect(within(log).getAllByText('text-m1')).toHaveLength(1);
    expect(within(log).getAllByText('text-m2')).toHaveLength(1);
    expect([...log.querySelectorAll('[data-message-id]')].map(node => node.getAttribute('data-message-id'))).toEqual(['m1', 'm2']);
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
    expect(screen.queryByText(EMPTY_PAGE)).not.toBeInTheDocument();
    expect(calls).toEqual([[DOCUMENT, undefined, 'tail'], [DOCUMENT, undefined, 'tail']]);
  });

  it('shows the empty history only when the whole visible history is confirmed empty', async () => {
    render(<GuiCapabilitiesProvider value={capabilities({ messageRead: readApi(async () => ({ entries: [], nextCursor: null, pageCompleteness: 'complete', recordAvailable: true })) })}>
      <ConnectedChatPage /></GuiCapabilitiesProvider>);
    const log = await openPage();
    expect(await within(log).findByText(EMPTY_PAGE)).toBeInTheDocument();
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
    expect(screen.queryByText(QUEUE_ONLY)).not.toBeInTheDocument();
  });

  it('does not call an unconfirmed empty page an empty history', async () => {
    render(<GuiCapabilitiesProvider value={capabilities({ messageRead: readApi(async () => ({ entries: [], nextCursor: null, pageCompleteness: 'unknown' })) })}>
      <ConnectedChatPage /></GuiCapabilitiesProvider>);
    const log = await openPage();
    await waitFor(() => expect(log).toHaveAttribute('aria-busy', 'false'));
    expect(screen.queryByText(EMPTY_PAGE)).not.toBeInTheDocument();
    expect(screen.queryByText(QUEUE_ONLY)).not.toBeInTheDocument();
    expect(await screen.findByText(UNKNOWN)).toBeInTheDocument();
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
  });

  it('does not report an older response without pageCompleteness as syncing', async () => {
    render(<GuiCapabilitiesProvider value={capabilities({ messageRead: readApi(async () => ({ entries: [row('m1', 1000)], nextCursor: null })) })}>
      <ConnectedChatPage /></GuiCapabilitiesProvider>);
    const log = await openPage();
    expect(await within(log).findByText('text-m1')).toBeInTheDocument();
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
    expect(screen.queryByText(EMPTY_PAGE)).not.toBeInTheDocument();
    expect(screen.queryByText(QUEUE_ONLY)).not.toBeInTheDocument();
    expect(screen.getByText(UNKNOWN)).toBeInTheDocument();
  });

  it('shows the queue rows without the syncing notice when the record could not be read', async () => {
    render(<GuiCapabilitiesProvider value={capabilities({ messageRead: readApi(async () => ({ entries: [row('q1', 1000)], nextCursor: null, recordAvailable: false, pageCompleteness: 'unknown' })) })}>
      <ConnectedChatPage /></GuiCapabilitiesProvider>);
    const log = await openPage();
    expect(await within(log).findByText('text-q1')).toBeInTheDocument();
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
    expect(screen.queryByText(EMPTY_PAGE)).not.toBeInTheDocument();
    expect(screen.getByText(QUEUE_ONLY)).toBeInTheDocument();
  });

  it('says only the local queue is being read when the record failed and the queue holds nothing', async () => {
    render(<GuiCapabilitiesProvider value={capabilities({ messageRead: readApi(async () => ({ entries: [], nextCursor: null, recordAvailable: false, pageCompleteness: 'unknown' })) })}>
      <ConnectedChatPage /></GuiCapabilitiesProvider>);
    const log = await openPage();
    expect(await screen.findByText(QUEUE_ONLY)).toBeInTheDocument();
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
    expect(screen.queryByText(EMPTY_PAGE)).not.toBeInTheDocument();
    expect(log).toHaveAttribute('aria-busy', 'false');
  });

  it('keeps the unrecorded-body line distinct from the syncing and queue notices', async () => {
    render(<GuiCapabilitiesProvider value={capabilities({ messageRead: readApi(async () => ({
      entries: [row('m1', 1000, { message: '', bodyOmitted: 'too-large' })], nextCursor: null, headCursor: 'h-1', pageCompleteness: 'syncing',
    })) })}><ConnectedChatPage /></GuiCapabilitiesProvider>);
    const log = await openPage();
    expect(await within(log).findByText(BODY_NOT_RECORDED)).toBeInTheDocument();
    expect(screen.getByText(SYNCING)).toBeInTheDocument();
    expect(screen.queryByText(EMPTY_PAGE)).not.toBeInTheDocument();
    expect(screen.queryByText(QUEUE_ONLY)).not.toBeInTheDocument();
  });

  it('shows a refused read of an invisible conversation as a load failure and reveals nothing about it', async () => {
    render(<GuiCapabilitiesProvider value={capabilities({ messageRead: readApi(async () => { throw httpFailure('CONVERSATION_NOT_FOUND', 404); }) })}>
      <ConnectedChatPage /></GuiCapabilitiesProvider>);
    const log = await openPage();
    expect(await screen.findByText('历史消息加载失败。')).toBeInTheDocument();
    expect(log).toHaveAttribute('aria-busy', 'false');
    for (const text of [SYNCING, EMPTY_PAGE, QUEUE_ONLY]) expect(screen.queryByText(text)).not.toBeInTheDocument();
    expect(document.querySelector('.chat-workspace__messages')?.textContent).not.toMatch(/text-/);
  });

  it('keeps a syncing page polling the same page on the page timer', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] });
    try {
      const calls: HistoryCall[] = [];
      render(<GuiCapabilitiesProvider value={capabilities({ messageRead: readApi(async (documentId, cursor, mode) => {
        calls.push([documentId, cursor, mode]);
        return { entries: [row('m2', 2000)], nextCursor: null, headCursor: 'h-2', pageCompleteness: 'syncing' };
      }) })}><ConnectedChatPage /></GuiCapabilitiesProvider>);
      await act(() => vi.advanceTimersByTimeAsync(0));
      fireEvent.click(screen.getByRole('button', { name: /worker/ }));
      await act(() => vi.advanceTimersByTimeAsync(0));
      expect(calls).toHaveLength(1);
      await act(() => vi.advanceTimersByTimeAsync(2_000));
      await act(() => vi.advanceTimersByTimeAsync(2_000));
      expect(calls.map(call => [call[1], call[2]])).toEqual([[undefined, 'tail'], [undefined, 'tail'], [undefined, 'tail']]);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('ConnectedChatPage presents the first read of a group conversation', () => {
  function groupPage(history: GroupChatReadApi['history']) {
    return capabilities({ groupChatRead: { history } });
  }

  it('shows the syncing notice and never an empty history while a visible group has no message yet', async () => {
    render(<GuiCapabilitiesProvider value={groupPage(async () => ({ entries: [], nextCursor: null, pageCompleteness: 'syncing', recordAvailable: true }))}>
      <ConnectedChatPage /></GuiCapabilitiesProvider>);
    const log = await openGroup();
    expect(await screen.findByText(SYNCING)).toBeInTheDocument();
    expect(screen.queryByText(EMPTY_PAGE)).not.toBeInTheDocument();
    expect(screen.queryByText(QUEUE_ONLY)).not.toBeInTheDocument();
    expect(log).toHaveAttribute('aria-busy', 'false');
  });

  it('shows the confirmed row with the syncing notice, then the re-read page in time order once each', async () => {
    let released = false;
    const calls: HistoryCall[] = [];
    render(<GuiCapabilitiesProvider value={groupPage(async (groupId, cursor, mode) => {
      calls.push([groupId, cursor, mode]);
      return released
        ? { entries: [groupRow('m2', 2000), groupRow('m1', 1000)], nextCursor: null, headCursor: 'h-2', pageCompleteness: 'complete' }
        : { entries: [groupRow('m2', 2000)], nextCursor: null, headCursor: 'h-2', pageCompleteness: 'syncing' };
    })}><ConnectedChatPage /></GuiCapabilitiesProvider>);
    const log = await openGroup();
    expect(await within(log).findByText('text-m2')).toBeInTheDocument();
    expect(screen.getByText(SYNCING)).toBeInTheDocument();
    expect(within(log).queryByText('text-m1')).not.toBeInTheDocument();
    released = true;
    fireEvent.click(screen.getByRole('button', { name: '刷新消息' }));
    expect(await within(log).findByText('text-m1')).toBeInTheDocument();
    expect(within(log).getAllByText('text-m1')).toHaveLength(1);
    expect(within(log).getAllByText('text-m2')).toHaveLength(1);
    expect([...log.querySelectorAll('[data-message-id]')].map(node => node.getAttribute('data-message-id'))).toEqual(['m1', 'm2']);
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
    expect(calls).toEqual([[GROUP_ID, undefined, 'tail'], [GROUP_ID, undefined, 'tail']]);
  });

  it('shows the empty history only when the whole visible group history is confirmed empty', async () => {
    render(<GuiCapabilitiesProvider value={groupPage(async () => ({ entries: [], nextCursor: null, pageCompleteness: 'complete', recordAvailable: true }))}>
      <ConnectedChatPage /></GuiCapabilitiesProvider>);
    const log = await openGroup();
    expect(await within(log).findByText(EMPTY_PAGE)).toBeInTheDocument();
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
    expect(screen.queryByText(QUEUE_ONLY)).not.toBeInTheDocument();
  });

  it('does not call an unconfirmed empty group page an empty history', async () => {
    render(<GuiCapabilitiesProvider value={groupPage(async () => ({ entries: [], nextCursor: null, pageCompleteness: 'unknown' }))}>
      <ConnectedChatPage /></GuiCapabilitiesProvider>);
    const log = await openGroup();
    await waitFor(() => expect(log).toHaveAttribute('aria-busy', 'false'));
    expect(screen.queryByText(EMPTY_PAGE)).not.toBeInTheDocument();
    expect(screen.queryByText(QUEUE_ONLY)).not.toBeInTheDocument();
    expect(await screen.findByText(UNKNOWN)).toBeInTheDocument();
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
  });

  it('does not report an older group response without pageCompleteness as syncing', async () => {
    render(<GuiCapabilitiesProvider value={groupPage(async () => ({ entries: [groupRow('m1', 1000)], nextCursor: null }))}>
      <ConnectedChatPage /></GuiCapabilitiesProvider>);
    const log = await openGroup();
    expect(await within(log).findByText('text-m1')).toBeInTheDocument();
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
    expect(screen.queryByText(EMPTY_PAGE)).not.toBeInTheDocument();
    expect(screen.queryByText(QUEUE_ONLY)).not.toBeInTheDocument();
  });

  it('shows the queue rows without the syncing notice when the group record could not be read', async () => {
    render(<GuiCapabilitiesProvider value={groupPage(async () => ({ entries: [groupRow('q1', 1000)], nextCursor: null, recordAvailable: false, pageCompleteness: 'unknown' }))}>
      <ConnectedChatPage /></GuiCapabilitiesProvider>);
    const log = await openGroup();
    expect(await within(log).findByText('text-q1')).toBeInTheDocument();
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
    expect(screen.queryByText(EMPTY_PAGE)).not.toBeInTheDocument();
    expect(screen.getByText(QUEUE_ONLY)).toBeInTheDocument();
  });

  it('says only the local queue is being read when the group record failed and the queue holds nothing', async () => {
    render(<GuiCapabilitiesProvider value={groupPage(async () => ({ entries: [], nextCursor: null, recordAvailable: false, pageCompleteness: 'unknown' }))}>
      <ConnectedChatPage /></GuiCapabilitiesProvider>);
    const log = await openGroup();
    expect(await screen.findByText(QUEUE_ONLY)).toBeInTheDocument();
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
    expect(screen.queryByText(EMPTY_PAGE)).not.toBeInTheDocument();
    expect(log).toHaveAttribute('aria-busy', 'false');
  });

  it('keeps the unrecorded-body line and the membership rows distinct from the syncing notice', async () => {
    render(<GuiCapabilitiesProvider value={groupPage(async () => ({
      entries: [
        groupRow('m1', 500, { messageClass: 'system', message: '', system: { event: 'created', memberId: OWNER } }),
        groupRow('m2', 1000, { message: '', bodyOmitted: 'redacted' }),
      ], nextCursor: null, headCursor: 'h-2', pageCompleteness: 'syncing',
    }))}><ConnectedChatPage /></GuiCapabilitiesProvider>);
    const log = await openGroup();
    expect(await within(log).findByText(BODY_NOT_RECORDED)).toBeInTheDocument();
    expect(within(log).getByText('你创建了群聊「release」')).toBeInTheDocument();
    expect(screen.getByText(SYNCING)).toBeInTheDocument();
    expect(screen.queryByText(EMPTY_PAGE)).not.toBeInTheDocument();
    expect(screen.queryByText(QUEUE_ONLY)).not.toBeInTheDocument();
  });

  it('shows a refused read of a group the caller left as a load failure and not as an empty history', async () => {
    render(<GuiCapabilitiesProvider value={groupPage(async () => { throw httpFailure('CONVERSATION_NOT_MEMBER', 403); })}>
      <ConnectedChatPage /></GuiCapabilitiesProvider>);
    const log = await openGroup();
    expect(await screen.findByText('历史消息加载失败。')).toBeInTheDocument();
    expect(screen.getByText('你已不在这个群里。')).toBeInTheDocument();
    expect(log).toHaveAttribute('aria-busy', 'false');
    for (const text of [SYNCING, EMPTY_PAGE, QUEUE_ONLY]) expect(screen.queryByText(text)).not.toBeInTheDocument();
  });

  it('keeps a syncing group page polling the same page on the page timer', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] });
    try {
      const calls: HistoryCall[] = [];
      render(<GuiCapabilitiesProvider value={groupPage(async (groupId, cursor, mode) => {
        calls.push([groupId, cursor, mode]);
        return { entries: [groupRow('m2', 2000)], nextCursor: null, headCursor: 'h-2', pageCompleteness: 'syncing' };
      })}><ConnectedChatPage /></GuiCapabilitiesProvider>);
      await act(() => vi.advanceTimersByTimeAsync(0));
      const region = screen.getByRole('group', { name: '群聊' });
      fireEvent.click(within(region).getByRole('button', { name: /release/ }));
      await act(() => vi.advanceTimersByTimeAsync(0));
      expect(calls).toHaveLength(1);
      await act(() => vi.advanceTimersByTimeAsync(2_000));
      await act(() => vi.advanceTimersByTimeAsync(2_000));
      expect(calls.map(call => [call[1], call[2]])).toEqual([[undefined, 'tail'], [undefined, 'tail'], [undefined, 'tail']]);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('MessageSessionsSection presents the first read without a composer', () => {
  function readonlyApi(history: MessageReadApi['history']): MessageReadApi {
    return {
      query: async () => [], lookup, history,
      conversations: async () => ({ entries: [head()], nextCursor: null }),
    };
  }

  it('shows the syncing notice and never an empty conversation while a visible conversation has no message yet', async () => {
    renderReadonly(readonlyApi(async () => ({ entries: [], nextCursor: null, pageCompleteness: 'syncing', recordAvailable: true })));
    await openReadonly();
    expect(await screen.findByText(SYNCING)).toBeInTheDocument();
    expect(screen.queryByText(EMPTY_READONLY)).not.toBeInTheDocument();
    expect(screen.queryByText(QUEUE_ONLY)).not.toBeInTheDocument();
    expect(screen.queryByText('正在读取历史消息')).not.toBeInTheDocument();
  });

  it('polls only the selected conversation and discards a late response from the other conversation', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] });
    try {
      const other = { ...agent, actor: 'other', uri: TARGET.replace('worker', 'other'), displayName: 'other' };
      const otherHead = { ...head(), documentId: 'c.other', peer: other.uri };
      let resolveFirst!: (page: HistoryPage) => void;
      const lateFirst = new Promise<HistoryPage>(resolve => { resolveFirst = resolve; });
      const history = vi.fn<MessageReadApi['history']>()
        .mockResolvedValueOnce({ entries: [row('first', 1000)], nextCursor: null, pageCompleteness: 'syncing' })
        .mockReturnValueOnce(lateFirst)
        .mockResolvedValueOnce({ entries: [row('m2', 3000)], nextCursor: null, pageCompleteness: 'syncing' })
        .mockResolvedValue({ entries: [row('m2', 3000), row('m1', 2000), row('m2', 3000)], nextCursor: null, pageCompleteness: 'complete' });
      const agents = { list: async () => [agent, other] } as unknown as AgentsApi;
      const api = { ...readonlyApi(history), conversations: async () => ({ entries: [head(), otherHead], nextCursor: null }) };
      const { unmount } = render(<GuiCapabilitiesProvider value={{ ...createWebGuiCapabilities(), agents }}>
        <MessageSessionsSection api={api} />
      </GuiCapabilitiesProvider>);
      await act(() => vi.advanceTimersByTimeAsync(0));
      fireEvent.click(screen.getByRole('button', { name: 'worker' }));
      await act(() => vi.advanceTimersByTimeAsync(0));
      await act(() => vi.advanceTimersByTimeAsync(2000));
      expect(history.mock.calls).toEqual([[DOCUMENT], [DOCUMENT]]);
      fireEvent.click(screen.getByRole('button', { name: 'other' }));
      await act(() => vi.advanceTimersByTimeAsync(0));
      expect(screen.getByText(SYNCING)).toBeInTheDocument();
      await act(() => vi.advanceTimersByTimeAsync(2000));
      await act(async () => resolveFirst({ entries: [row('late-first', 4000)], nextCursor: null, pageCompleteness: 'syncing' }));
      const log = screen.getByRole('region', { name: '只读消息' });
      expect(within(log).getAllByRole('listitem').map(item => item.textContent?.split('：').at(-1))).toEqual(['text-m1', 'text-m2']);
      expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
      expect(history.mock.calls).toEqual([[DOCUMENT], [DOCUMENT], [otherHead.documentId], [otherHead.documentId]]);
      await act(() => vi.advanceTimersByTimeAsync(2000));
      unmount();
      expect(history).toHaveBeenCalledTimes(4);
    } finally {
      vi.useRealTimers();
    }
  });

  it('shows the empty conversation only when the whole visible history is confirmed empty', async () => {
    renderReadonly(readonlyApi(async () => ({ entries: [], nextCursor: null, pageCompleteness: 'complete', recordAvailable: true })));
    await openReadonly();
    expect(await screen.findByText(EMPTY_READONLY)).toBeInTheDocument();
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
    expect(screen.queryByText(QUEUE_ONLY)).not.toBeInTheDocument();
  });

  it('does not call an unconfirmed empty page an empty conversation', async () => {
    renderReadonly(readonlyApi(async () => ({ entries: [], nextCursor: null, pageCompleteness: 'unknown' })));
    await openReadonly();
    await waitFor(() => expect(screen.queryByText('正在读取历史消息')).not.toBeInTheDocument());
    expect(screen.queryByText(EMPTY_READONLY)).not.toBeInTheDocument();
    expect(screen.queryByText(QUEUE_ONLY)).not.toBeInTheDocument();
    expect(await screen.findByText(UNKNOWN)).toBeInTheDocument();
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
  });

  it('does not report an older response without pageCompleteness as syncing', async () => {
    renderReadonly(readonlyApi(async () => ({ entries: [row('m1', 1000)], nextCursor: null })));
    await openReadonly();
    expect(await screen.findByText(/text-m1/)).toBeInTheDocument();
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
    expect(screen.queryByText(EMPTY_READONLY)).not.toBeInTheDocument();
    expect(screen.queryByText(QUEUE_ONLY)).not.toBeInTheDocument();
  });

  it('shows the queue rows without the syncing notice when the record could not be read', async () => {
    renderReadonly(readonlyApi(async () => ({ entries: [row('q1', 1000)], nextCursor: null, recordAvailable: false, pageCompleteness: 'unknown' })));
    await openReadonly();
    expect(await screen.findByText(/text-q1/)).toBeInTheDocument();
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
    expect(screen.queryByText(EMPTY_READONLY)).not.toBeInTheDocument();
    expect(screen.getByText(QUEUE_ONLY)).toBeInTheDocument();
  });

  it('says only the local queue is being read when the record failed and the queue holds nothing', async () => {
    renderReadonly(readonlyApi(async () => ({ entries: [], nextCursor: null, recordAvailable: false, pageCompleteness: 'unknown' })));
    await openReadonly();
    expect(await screen.findByText(QUEUE_ONLY)).toBeInTheDocument();
    expect(screen.queryByText(SYNCING)).not.toBeInTheDocument();
    expect(screen.queryByText(EMPTY_READONLY)).not.toBeInTheDocument();
  });

  it('keeps the unrecorded-body line distinct from the syncing and queue notices', async () => {
    renderReadonly(readonlyApi(async () => ({
      entries: [row('m1', 1000, { message: '', bodyOmitted: 'too-large' })], nextCursor: null, pageCompleteness: 'syncing',
    })));
    await openReadonly();
    expect(await screen.findByText(BODY_NOT_RECORDED)).toBeInTheDocument();
    expect(screen.getByText(SYNCING)).toBeInTheDocument();
    expect(screen.queryByText(EMPTY_READONLY)).not.toBeInTheDocument();
    expect(screen.queryByText(QUEUE_ONLY)).not.toBeInTheDocument();
  });

  it('shows a refused read of an invisible conversation as a read failure and reveals nothing about it', async () => {
    renderReadonly(readonlyApi(async () => { throw httpFailure('CONVERSATION_NOT_FOUND', 404); }));
    await openReadonly();
    expect(await screen.findByText('消息暂时无法读取。请稍后再试。')).toBeInTheDocument();
    for (const text of [SYNCING, EMPTY_READONLY, QUEUE_ONLY]) expect(screen.queryByText(text)).not.toBeInTheDocument();
    expect(document.querySelector('.chat-thread')?.textContent).not.toMatch(/text-/);
  });
});
