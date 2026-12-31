import type {
  CatalogOperation,
  DraftRecord,
  SidebarRow,
  Project,
  LegacyTitles,
  ImpactKind,
  Impact,
  TreeExportVersion,
  MessageVersionDetail,
  TreeSummary,
  ApiErrorCode,
} from '@/types/api';
import { ApiError, DEFAULT_ERROR_MESSAGES } from '@/api/errors';
import { generateUuid } from '@/lib/utils';
import { ARCHIVED_CHATS, CHATS, listLimit } from '@/engine/catalog';
import { anchorTextFromMarkdown } from '@/engine/textModel';
import { buildQuestionFilesDto } from './mockAttachments';
import { type MockDbState, buildBranchNodeSummary } from './seedData';

export interface MockCatalog {
  library: string;
  revision: number;
  projects: Project[];
  order: Record<string, string[]>;
  recentOrder?: boolean;
  activity?: Record<string, number>;
  lastActivity?: number;
  legacy: Record<string, LegacyTitles>;
  ops: CatalogOperation[];
}

export function failure(code: ApiErrorCode): never {
  throw new ApiError(
    code === 'NOT_FOUND' ? 404 : ['VALIDATION_ERROR', 'INVALID_ORDER'].includes(code) ? 422 : 409,
    {
      code,
      message: DEFAULT_ERROR_MESSAGES[code],
      retryable: false,
    },
  );
}
export function mockProjectColor(projects: Project[]) {
  const used = new Set(projects.map((p) => p.icon_color));
  // A random starting color with a fixed step also works with seeded mock randomness.
  let rgb = Math.floor(Math.random() * 0x1000000);
  let color: string;
  do {
    rgb = (rgb + 0x9e3779) & 0xffffff;
    color = '#' + rgb.toString(16).padStart(6, '0').toUpperCase();
  } while (used.has(color));
  return color;
}
export function project(title: string, id = generateUuid(), projects: Project[] = []): Project {
  const now = new Date().toISOString();
  return {
    id,
    title,
    icon_color: mockProjectColor(projects),
    state: 'active',
    archived_at: null,
    tree_count: 0,
    branch_count: 0,
    created_at: now,
    updated_at: now,
  };
}
export function directory(s: MockDbState) {
  if (!s.catalog) {
    const p = project('默认项目', 'default');
    const legacy: MockCatalog['legacy'] = {};
    for (const { summary: t } of Object.values(s.trees)) {
      t.project_id = p.id;
      const root = s.branches[t.root_branch_id];
      legacy[t.id] = { tree_title: t.title, root_title: root.title };
      root.title = t.title;
    }
    s.catalog = {
      library: generateUuid(),
      revision: 1,
      projects: [p],
      order: { [p.id]: Object.keys(s.trees) },
      recentOrder: true,
      ops: [],
      legacy,
    };
  }
  for (const p of s.catalog.projects) p.icon_color ??= mockProjectColor(s.catalog.projects);
  return s.catalog;
}

export function promoteProject(c: MockCatalog, pid: string) {
  const active = c.projects.filter((p) => p.state === 'active').map((p) => p.id);
  const index = active.indexOf(pid);
  if (index <= 0) return false;
  const next = [...active];
  next.unshift(...next.splice(index, 1));
  c.projects = ordered(c.projects, active, next, (p) => p.id);
  return true;
}

export function reorderVisibleTrees(c: MockCatalog, pid: string, arrange: (ids: string[]) => void) {
  const order = c.order[pid];
  const hidden = new Set(c.ops.filter((op) => op.kind === 'delete_tree').map((op) => op.target_id));
  const visible = order.filter((id) => !hidden.has(id));
  arrange(visible);
  let next = 0;
  const updated = order.map((id) => (hidden.has(id) ? id : visible[next++]));
  if (updated.every((id, index) => id === order[index])) return false;
  c.order[pid] = updated;
  return true;
}

// 已持久化的旧 Mock 目录与数据库 0012 一样，仅在升级时回溯一次。
export function seedRecentOrder(s: MockDbState) {
  const c = directory(s);
  if (c.recentOrder) return false;
  const activity = new Map(Object.values(s.trees).map(({ summary: t }) => [t.id, t.created_at]));
  function record(id: string, time: string) {
    if (time > (activity.get(id) ?? '')) activity.set(id, time);
  }
  for (const branch of Object.values(s.branches)) {
    for (const turn of branch.turns) record(branch.tree_id, turn.question_created_at);
  }
  for (const draft of Object.values(s.drafts)) {
    if (draft.question.trim() || draft.uploads.length || draft.focus_attachment_ids.length)
      record(s.branches[draft.branch_id].tree_id, draft.updated_at);
  }
  let changed = false;
  for (const pid of Object.keys(c.order)) {
    const moved = reorderVisibleTrees(c, pid, (ids) =>
      ids.sort((a, b) => activity.get(b)!.localeCompare(activity.get(a)!)),
    );
    if (moved) changed = true;
  }
  if (changed) c.revision++;
  c.recentOrder = true;
  return true;
}

export function visibleChild(d: DraftRecord) {
  return (
    d.kind === 'child' &&
    Boolean(
      d.question.trim() ||
      d.uploads.length ||
      d.focus_attachment_ids.length ||
      d.preparing_request_id,
    )
  );
}

export function flatPage(state: MockDbState, trees: TreeSummary[], limit: number, target?: string) {
  const activity = directory(state).activity ?? {};
  const order = new Map<string, number>();
  const items = new Map<string, SidebarRow>();
  for (const tree of trees) {
    for (const id of state.trees[tree.id].branch_ids) {
      const node = state.branches[id];
      order.set(
        id,
        activity[id] ?? Date.parse(node.turns.at(-1)?.question_created_at ?? node.created_at),
      );
      items.set(id, { tree_id: tree.id, branch_id: id, draft_id: null });
    }
  }
  for (const d of Object.values(state.drafts)) {
    const row = items.get(d.branch_id);
    if (!row) continue;
    if (visibleChild(d)) {
      items.set(d.draft_id, { ...row, draft_id: d.draft_id });
      order.set(d.draft_id, activity[d.draft_id] ?? Date.parse(d.updated_at));
    } else if (
      d.kind === 'question' &&
      !activity[d.branch_id] &&
      (d.question.trim() || d.uploads.length || d.focus_attachment_ids.length)
    ) {
      order.set(d.branch_id, Math.max(order.get(d.branch_id)!, Date.parse(d.updated_at)));
    }
  }
  const ids = [...items.keys()].sort((a, b) => order.get(b)! - order.get(a)! || b.localeCompare(a));
  if (target && items.has(target))
    limit = Math.max(limit, listLimit(ids.indexOf(target) + 1, trees[0].project_id));
  const rows = ids.slice(0, limit).map((id) => ({
    ...items.get(id)!, used_at: new Date(order.get(id)!).toISOString(),
  }));
  const branches = rows.flatMap((row) => {
    const b = state.branches[row.branch_id];
    return !row.draft_id && b.parent_branch_id
      ? [buildBranchNodeSummary(b, state.runs, state.anchors, state.drafts)]
      : [];
  });
  return { total: ids.length, rows, branches };
}

export function snapshot(s: MockDbState) {
  const c = directory(s);
  return {
    library_id: c.library,
    catalog_revision: c.revision,
    server_time: new Date().toISOString(),
  };
}
export function getProject(s: MockDbState, id: string, archived = false) {
  const c = directory(s);
  const p = c.projects.find((p) => p.id === id);
  if (!p) failure('NOT_FOUND');
  if (c.ops.some((o) => o.kind === 'delete_project' && o.target_id === id))
    failure('PENDING_DELETE');
  if (!archived && p.state === 'archived') failure('PROJECT_ARCHIVED');
  return p;
}
export function getTree(s: MockDbState, id: string) {
  const tree = s.trees[id];
  if (!tree) failure('NOT_FOUND');
  if (tree.summary.project_id === ARCHIVED_CHATS) failure('PROJECT_ARCHIVED');
  if (tree.summary.project_id !== CHATS) getProject(s, tree.summary.project_id);
  if (directory(s).ops.some((o) => o.kind === 'delete_tree' && o.target_id === id))
    failure('PENDING_DELETE');
  return tree;
}
export function roots(s: MockDbState, pid: string): TreeSummary[] {
  const c = directory(s);
  return (c.order[pid] ?? [])
    .filter((id) => !c.ops.some((o) => o.kind === 'delete_tree' && o.target_id === id))
    .map((id) => {
      const { summary: t, branch_ids } = s.trees[id];
      let unread_descendant_danger = 0;
      let unread_descendant_completed = 0;
      for (const bid of branch_ids) {
        if (bid === t.root_branch_id) continue;
        const kind = s.branches[bid]?.unread_kind;
        if (kind === 'danger') unread_descendant_danger += 1;
        else if (kind === 'completed') unread_descendant_completed += 1;
      }
      return {
        ...t,
        branch_count: branch_ids.length,
        unread_descendant_danger,
        unread_descendant_completed,
        root: buildBranchNodeSummary(s.branches[t.root_branch_id], s.runs, s.anchors, s.drafts),
      };
    });
}
export function count(s: MockDbState, p: Project) {
  const trees = roots(s, p.id);
  let unread_danger_count = 0;
  let unread_completed_count = 0;
  for (const t of trees) {
    unread_danger_count +=
      (t.root.unread === 'danger' ? 1 : 0) + (t.unread_descendant_danger ?? 0);
    unread_completed_count +=
      (t.root.unread === 'completed' ? 1 : 0) + (t.unread_descendant_completed ?? 0);
  }
  return {
    ...p,
    tree_count: trees.length,
    branch_count: trees.reduce((n, t) => n + t.branch_count, 0),
    unread_danger_count,
    unread_completed_count,
  };
}
export function preview(s: MockDbState, action: ImpactKind, id: string): Impact {
  const t = action === 'delete_tree' ? getTree(s, id).summary : null;
  if (t?.project_id === CHATS && !s.branches[t.root_branch_id].turns.length)
    failure('INVALID_PROJECT_STATE');
  const p = t?.project_id === CHATS
    ? { id: CHATS, title: '聊天', state: 'active' }
    : getProject(s, t?.project_id ?? id, action === 'delete_project');
  if ((action === 'delete_project') !== (p.state === 'archived')) failure('INVALID_PROJECT_STATE');
  const trees = t ? [t] : roots(s, p.id);
  const nodes = trees.flatMap((t) => s.trees[t.id].branch_ids);
  const drafts = Object.values(s.drafts).filter((d) => nodes.includes(d.branch_id));
  const runs = Object.values(s.runs).filter((r) => nodes.includes(r.branch_id));
  const impact_digest = JSON.stringify([
    action,
    p.id,
    p.title,
    trees.map((t) => [t.id, t.revision]),
    nodes,
    drafts.map((d) => [d.draft_id, d.draft_revision]),
    runs.map((r) => [r.run_id, r.status]),
  ]);
  return {
    ...snapshot(s),
    action,
    project_id: p.id,
    project_title: p.title,
    tree_id: t?.id ?? null,
    tree_title: t?.title ?? null,
    tree_revision: t?.revision ?? null,
    tree_count: trees.length,
    branch_count: nodes.length,
    draft_count: drafts.length,
    attachment_count:
      drafts.flatMap((d) => d.uploads.filter((u) => u.attachment)).length +
      nodes.flatMap((id) =>
        s.branches[id].turns.flatMap(
          (t) => s.question_files_by_qv[t.question_version_id]?.attachment_ids ?? [],
        ),
      ).length,
    active_run_count: nodes.filter((id) => s.branches[id].active_run_id).length,
    impact_digest,
  };
}
export function ordered<T>(all: T[], visible: string[], ids: string[], idOf: (item: T) => string) {
  if (JSON.stringify([...visible].sort()) !== JSON.stringify([...ids].sort()))
    failure('INVALID_ORDER');
  let i = 0;
  const map = new Map(all.map((item) => [idOf(item), item]));
  return all.map((item) => (visible.includes(idOf(item)) ? map.get(ids[i++])! : item));
}
export function exportTreeData(s: MockDbState, tree: TreeSummary) {
  const branches = s.trees[tree.id].branch_ids.map((id) => {
    const node = s.branches[id],
      versions: TreeExportVersion[] = [];
    let tip: string | null = null;
    function question(
      qid: string,
      mid: string,
      text: string,
      created: string,
      pred: string | null,
    ) {
      versions.push({
        id: qid,
        message_id: mid,
        branch_id: id,
        role: 'user',
        version_index: 1,
        predecessor_version_id: pred,
        raw_text: text,
        normalized_text: anchorTextFromMarkdown(text),
        normalization_version: 1,
        created_at: created,
        status: 'completed',
        model: null,
        effort: null,
        harness_id: null,
        search_enabled: null,
        question_files: buildQuestionFilesDto(s, qid),
      });
    }
    function answer(v: MessageVersionDetail | undefined | null, pred: string) {
      if (v?.status !== 'completed' || versions.some((x) => x.id === v.id)) return;
      const {
        id,
        message_id,
        branch_id,
        role,
        version_index,
        raw_text,
        normalized_text,
        normalization_version,
        created_at,
        status,
        model,
        effort,
        search_enabled,
      } = v;
      versions.push({
        id,
        message_id,
        branch_id,
        role,
        version_index,
        raw_text,
        normalized_text,
        normalization_version,
        created_at,
        status,
        model,
        effort,
        search_enabled,
        ...(v.answer_files?.length ? { answer_files: v.answer_files } : {}),
        harness_id: v.harness_id ?? null,
        predecessor_version_id: pred,
        question_files: null,
      });
    }
    for (const turn of node.turns) {
      question(
        turn.question_version_id,
        turn.question_message_id,
        turn.question_text,
        turn.question_created_at,
        tip,
      );
      for (const aid of turn.answer_version_ids) {
        answer(s.versions[aid], turn.question_version_id);
        let pred = aid;
        for (const sub of s.historical_subsequent[aid] ?? []) {
          const qid =
            sub.question_files?.question_version_id ?? 'qv-hist-' + sub.question_message_id;
          question(qid, sub.question_message_id, sub.question_text, sub.question_created_at, pred);
          answer(sub.answer_version, qid);
          pred = sub.answer_version?.id ?? qid;
        }
      }
      if (
        turn.active_answer_version_id &&
        s.versions[turn.active_answer_version_id]?.status === 'completed'
      )
        tip = turn.active_answer_version_id;
    }
    const anchor = node.source_anchor_id ? s.anchors[node.source_anchor_id] : null;
    return {
      id,
      title: node.title,
      parent_branch_id: node.parent_branch_id,
      source_anchor: anchor && !anchor.kind ? { ...anchor, kind: 'selection' as const } : anchor,
      versions,
      active_tip_id: tip,
      summary: node.summary_turns ? '模拟历史摘要' : '',
      summary_turns: node.summary_turns ?? null,
    };
  });
  return { id: tree.id, title: tree.title, root_branch_id: tree.root_branch_id, branches };
}
