import { defineStore } from 'pinia';
import { onScopeDispose, ref, watch } from 'vue';
import { problem, useDevelopment } from '@/lib/development';
import { useDevicePreferences } from '@/lib/devicePreferences';
import { pushToast } from '@/lib/toast';
import type { ProjectBinding, ProjectImport } from '@/types/api';
import { useProjectStore } from './project';

interface Transfer {
  target?: ProjectBinding;
  ids: string[];
  title: string;
}

// An accepted import can outlive the settings page, but never its workspace.
export const useProjectImportStore = defineStore('projectImport', () => {
  const projects = useProjectStore();
  const device = useDevicePreferences();
  const { importSessions } = useDevelopment();
  const progress = ref('');
  const remaining = new Map<string, Set<string>>();
  let controller: AbortController | undefined;
  function reset() {
    controller?.abort();
    remaining.clear();
  }
  watch(
    () => projects.libraryId,
    (_, previous) => {
      if (previous) reset();
    },
    { flush: 'sync' },
  );
  onScopeDispose(reset);

  function resume(binding: string) {
    const ids = remaining.get(binding);
    remaining.delete(binding);
    return ids;
  }

  async function transfer(queue: Transfer[], signal: AbortSignal) {
    const total = queue.reduce((n, item) => n + item.ids.length, 0);
    let processed = 0;
    let imported = 0;
    let warning = '';
    for (const { target, ids, title } of queue) {
      if (signal.aborted || !device.live()) return;
      if (!target) {
        warning ||= `「${title}」的目录绑定未确认。`;
        continue;
      }
      const left = new Set(ids);
      progress.value = `正在导入会话 ${processed} / ${total}`;
      try {
        for await (const batch of importSessions(target, ids, signal)) {
          if (signal.aborted || !device.live()) return;
          for (const key of [...batch.imported, ...batch.skipped]) left.delete(key);
          imported += batch.imported.length;
          processed += batch.imported.length + batch.skipped.length + batch.failed.length;
          progress.value = `正在导入会话 ${processed} / ${total}`;
        }
      } catch (cause) {
        if (signal.aborted || !device.live()) return;
        warning ||= `「${title}」${problem(cause, '会话导入结果待核对。').message}`;
      }
      if (left.size) {
        remaining.set(target.development_id, left);
        warning ||= `「${title}」有会话缺少完整问答或已移除。`;
      }
    }
    if (queue.length) projects.invalidate();
    if (warning) {
      pushToast('项目已创建，部分会话需要核对', {
        description: warning + '请从项目菜单打开「导入会话」核对。',
        variant: 'warning',
        durationMs: 8000,
      });
    }
    return { imported, warning };
  }

  async function submit(
    plan: ProjectImport[],
    selections: Map<string, string[]>,
    created: (ids: Set<string>) => void,
    firstUse = false,
  ) {
    if (progress.value || !plan.length) return;
    controller = new AbortController();
    const { signal } = controller;
    const queue: Transfer[] = [];
    const limit = 64;
    let count = 0;
    try {
      // Session writes also advance the catalog revision. Finish project batches first.
      for (let offset = 0; offset < plan.length; offset += limit) {
        if (signal.aborted) return;
        progress.value = plan.length > limit ? `正在导入 ${offset} / ${plan.length}` : '正在导入…';
        const imports = plan.slice(offset, offset + limit);
        const receipt = await projects.command({ kind: 'import_projects', imports });
        if (signal.aborted) return;
        for (const item of imports) {
          const ids = selections.get(item.import_id);
          if (!ids?.length) continue;
          const target = receipt.imported_projects?.[item.import_id];
          queue.push({ target, ids, title: item.title });
        }
        count += imports.length;
        created(new Set(imports.map((item) => item.import_id)));
      }
    } finally {
      // Even if a later project batch failed, complete confirmed projects once.
      try {
        const result = await transfer(queue, signal);
        if (result && !result.warning && count && !firstUse && !signal.aborted) {
          const sessions = queue.length ? `、${result.imported} 个会话` : '';
          pushToast(`已导入 ${count} 个项目${sessions}`);
        }
      } finally {
        progress.value = '';
      }
    }
    return !signal.aborted;
  }
  return { progress, submit, resume };
});
