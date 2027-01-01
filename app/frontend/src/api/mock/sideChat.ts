import type { SideDraft, SideRequest, SideView } from '@/types/sideChat';
import { generateUuid } from '@/lib/utils';
import { responseError } from '../errors';

// Workspace fixture only. Production snapshots and execution live on the host.
export function mockSideChats(): SideRequest {
  const chats = new Map<string, SideView>();
  return async <T>(method: string, path: string, body?: object) => {
    const [, kind, id, action, file] = path.split('/');
    if (kind === 'branches') {
      const chat: SideView = {
        id: generateUuid(),
        branch_id: id,
        origin: null,
        revision: 0,
        draft: {},
        turns: [],
        files: [],
      };
      chats.set(chat.id, chat);
      return structuredClone(chat) as T;
    }
    const chat = chats.get(id);
    if (!chat) throw responseError(404);
    const data = body as { operation: string; draft: SideDraft; name: string; revision: number };
    if (action === 'uploads') {
      if (method === 'POST') return { id: generateUuid(), name: data.name } as T;
      if (method === 'PUT') chat.files.push({ id: file, name: (body as File).name });
      if (method === 'DELETE') chat.files = chat.files.filter((f) => f.id !== file);
      return {} as T;
    }
    if (method === 'DELETE') chats.delete(id);
    if (method === 'PATCH' || action === 'turns') {
      if (data.revision !== chat.revision) throw responseError(409);
      chat.revision++;
      chat.draft = structuredClone(data.draft);
      if (action === 'turns') {
        const turn = generateUuid();
        chat.origin ??= { number: 1, running: false, version: data.draft.quotes[0]?.version ?? '' };
        chat.turns.push({
          id: turn,
          input: structuredClone(data.draft),
          operation: data.operation,
          answer: '这是一条独立的侧聊回答。',
          status: 'completed',
          steps: [],
          error: null,
        });
        chat.draft.question = '';
        chat.draft.quotes = [];
        chat.files.forEach((f) => (f.turn_id ??= turn));
        return structuredClone({...chat,turns:chat.turns.slice(-1)}) as T;
      }
    }
    return structuredClone(chat) as T;
  };
}
