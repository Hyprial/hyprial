import type { HistoryMode, HistoryPage } from './message-read-api';

type HistoryQuery = readonly [cursor?: string, mode?: HistoryMode];
type Completeness = NonNullable<HistoryPage['pageCompleteness']>;

export interface HistoryProgress {
  readonly headCursor?: string | null;
  readonly nextCursor?: string | null;
  readonly olderCursor?: string;
  readonly pendingHistory?: ReadonlyMap<HistoryQuery, Completeness>;
  readonly pageCompleteness?: Completeness;
  readonly recordAvailable?: boolean;
  readonly historyEmpty?: boolean;
}

export const TAIL_HISTORY_QUERY = [undefined, 'tail'] as const;
export const EMPTY_HISTORY_PROGRESS: HistoryProgress = {
  headCursor: null, nextCursor: null, olderCursor: undefined, pendingHistory: undefined,
  pageCompleteness: undefined, recordAvailable: undefined, historyEmpty: undefined,
};

export function nextHistoryQuery(current: HistoryProgress, fallback: HistoryQuery): HistoryQuery {
  return current.pendingHistory?.keys().next().value ?? fallback;
}

export function applyHistoryPage(
  current: HistoryProgress,
  query: HistoryQuery,
  page: HistoryPage,
  loadingOlder = false,
): HistoryProgress {
  const [cursor, mode] = query;
  const initialRange = cursor === undefined && mode !== 'after';
  const after = mode === 'after';
  const olderCursor = loadingOlder ? cursor : current.olderCursor;
  const nextOlder = page.nextOlderCursor ?? page.nextCursor;
  const updateOlder = initialRange ? olderCursor === undefined : !after && cursor === olderCursor;
  const completeness = page.recordAvailable === false ? 'unknown' : page.pageCompleteness ?? 'unknown';
  const pending = new Map(current.pendingHistory);
  const previous = [...pending.keys()].find(([start, kind]) => start === cursor && kind === mode);
  if (previous) pending.delete(previous);
  if (completeness === 'syncing' || (previous && completeness === 'unknown')) pending.set(query, completeness);

  return {
    pendingHistory: pending,
    olderCursor,
    pageCompleteness: [...pending.values()].includes('syncing') ? 'syncing' : pending.size ? 'unknown' : completeness,
    recordAvailable: page.recordAvailable,
    historyEmpty: initialRange
      ? completeness === 'complete' && page.entries.length === 0 && !nextOlder && !page.headCursor
      : current.historyEmpty && page.entries.length === 0,
    ...(initialRange ? { headCursor: page.headCursor ?? null } : {}),
    ...(after ? { headCursor: page.nextCursor ?? page.headCursor ?? cursor } : {}),
    ...(updateOlder ? { nextCursor: nextOlder === cursor ? null : nextOlder } : {}),
  };
}

export function historyNotice(history: HistoryProgress): string | undefined {
  if (history.recordAvailable === false) return '本次读取仅返回本地队列中的消息。';
  if (history.pageCompleteness === 'syncing') return '历史消息正在同步';
  if (history.pageCompleteness === 'unknown') return '历史消息的完整性尚未确认。';
  return undefined;
}

export function pollHistory(read: () => void): () => void {
  let timer: ReturnType<typeof setInterval> | undefined;
  const schedule = () => {
    clearInterval(timer);
    if (document.visibilityState !== 'hidden') timer = setInterval(read, 2000);
  };
  schedule();
  document.addEventListener('visibilitychange', schedule);
  return () => {
    clearInterval(timer);
    document.removeEventListener('visibilitychange', schedule);
  };
}
