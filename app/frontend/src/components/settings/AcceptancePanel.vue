<script setup lang="ts">
import { computed, onScopeDispose, ref, shallowReactive, watch, nextTick } from 'vue';
import { ShieldCheck } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { pendingStage, type AcceptanceQueueState } from '@/composables/useAcceptanceQueue';
import AcceptanceItem from './AcceptanceItem.vue';
import { comboTitle, deploymentAction, text } from './acceptanceLabels';
import VersionCheck from './VersionCheck.vue';
import { useAuthStore } from '@/stores/auth';
import { harnessLabel } from '@/lib/harnessLabel';
import {
  useAcceptance,
  type Qualification,
  type Combo,
  type Job,
  type Report,
  type Preview,
  type Publication,
  type Environment,
} from '@/composables/useAcceptance';

const props = defineProps<{
  harnessId?: string;
  harnesses?: string[];
  qualification?: Qualification;
  queue: AcceptanceQueueState;
}>();
const emit = defineEmits<{ changed: []; open: [target: string] }>();
const auth = useAuthStore();
const api = useAcceptance();
// The parent keys this panel by the selected tab. Job size never controls navigation.
const batch = !props.harnessId;
const target = props.harnessId ?? 'all';
const record = ref<Job>();
const entries = computed(() => {
  const history = record.value;
  if (history && !props.queue.inQueue(target))
    return history.items
      .filter((i) => i.harness_id === target)
      .map((item) => ({ jobId: history.id, item }));
  return props.queue.entries.filter(({ item }) => batch || item.harness_id === target);
});
const idle = computed(
  () =>
    props.harnesses?.filter((id) => !entries.value.some(({ item }) => item.harness_id === id)) ??
    [],
);
const running = computed(() => props.queue.inQueue(target));
const partial = computed(() => props.harnesses?.some((id) => !props.queue.canStart(id)));
const activeBatches = computed(() =>
  props.queue.active.filter(
    (job) => props.queue.batches.has(job.id) && job.items.some(props.queue.cancellable),
  ),
);
const recentJobs = ref<Job[]>([]);
const publications = ref<Publication[]>([]);
const catalogs = ref<
  {
    scope: string;
    revision: number;
    entries: {
      execution_id: string;
      combo: Combo;
    }[];
  }[]
>([]);
const env = ref<Environment>();
const reports = shallowReactive(new Map<string, Report | null>());
const selected = ref<string[]>([]);
const preview = ref<Preview>();
const dialog = ref<HTMLDialogElement>();

const busy = ref(false);
const error = ref('');
const projectAvailable = ref<boolean>();
const localReview = ref(false);
function publicationStatus(item: Publication) {
  if (item.deploy && item.state === 'active') return '已发布并切换到报告版本';
  if (item.deploy && item.reason === 'waiting_idle') return '等待当前任务完成后自动切换';
  if (item.deploy && item.state === 'pending') return '正在准备并安装所需组件';
  if (item.deploy && item.reason && ['failed', 'conflict'].includes(item.state))
    return '未切换程序 · ' + text(item.reason);
  if (item.scope === 'project' && item.local) {
    if (item.state === 'submitted') return '本机已收件，等待维护者处理';
    if (item.state === 'publishing') return '正在写入本机审核清单';
    if (item.state === 'published') return '本机审核完成，未对外发布';
  }
  return text(item.state);
}
const resume = ref(false);
const environmentStatus = computed(() => {
  const current = env.value;
  if (!current) return '';
  if (current.state === 'ready') return '验收环境已就绪';
  if (current.state === 'preparing') return '正在准备验收环境';
  if (current.state === 'unsupported') return text('unsupported');
  const reasons = current.missing.filter((key) => !['runner', 'signer'].includes(key)).map(text);
  if (!reasons.length) reasons.push('验收环境暂不可用，请重新检测');
  return reasons.join('。');
});
const recheck = computed(() =>
  env.value?.missing.every((key) => key === 'runner' || key === 'signer'),
);
const date = (n: number) => new Date(n * 1000).toLocaleString();
const chosen = computed(() =>
  selected.value.flatMap((id) => {
    const report = reports.get(id);
    return report && !report.reason ? [report] : [];
  }),
);
const publishable = computed(() => chosen.value.filter((r) => r.actions.some(deploymentAction)));
const instanceAction = computed(() => {
  const actions = publishable.value.map((r) => r.actions.find(deploymentAction));
  return actions.length && actions.every((x) => x === actions[0]) ? actions[0] : undefined;
});
// Instance signatures share a single ledger. This only blocks competing
// instance writes, never acceptance or cancellation of another item.
const publishing = computed(() => props.queue.publishing.some((p) => p.scope === 'instance'));
const signingElsewhere = computed(() =>
  props.queue.publishing.find(
    (p) => p.scope === 'instance' && !p.items.some((i) => i.harness_id === target),
  ),
);
function submitting(id: string) {
  return props.queue.publishing.some(
    (p) => p.scope === 'project' && p.items.some((item) => item.harness_id === id),
  );
}
const tracked = computed(() =>
  [...props.queue.publications.values()].filter(
    (p) => batch || p.items.some((i) => i.harness_id === target),
  ),
);
let timer: ReturnType<typeof setTimeout> | undefined;
let disposed = false;
let sequence = 0;
const syncing = computed(() =>
  [...reports.values()].filter((report) => report?.repository_status === 'syncing'),
);
function schedule() {
  clearTimeout(timer);
  if (!disposed && (env.value?.state === 'preparing' || syncing.value.length) && !document.hidden)
    timer = setTimeout(follow, 1600);
}
async function follow() {
  if (busy.value || document.hidden || disposed || auth.masked) {
    schedule();
    return;
  }
  const token = sequence;
  try {
    for (const report of syncing.value) {
      if (report && !loading.has(report.id)) void loadReport(report.id, true);
    }
    if (env.value?.state === 'preparing') {
      const current = await api.get<Environment>('/environment');
      if (sequence === token) env.value = current;
    }
  } catch {
    /* Keep the last readable status during a dropped connection. */
  } finally {
    schedule();
  }
}
document.addEventListener('visibilitychange', schedule);
onScopeDispose(() => {
  disposed = true;
  sequence++;
  clearTimeout(timer);
  document.removeEventListener('visibilitychange', schedule);
});
async function act(fn: () => Promise<void>) {
  if (busy.value || disposed) return;
  busy.value = true;
  sequence++;
  error.value = '';
  try {
    await fn();
  } catch (e) {
    error.value =
      e instanceof Error && e.message.startsWith('请先')
        ? e.message
        : '操作未完成。请核对程序、验收环境和最新清单后重试。';
  } finally {
    busy.value = false;
    schedule();
  }
}
// Fetch a newly available report independently of sibling progress or failures.
const reportIds = computed(() =>
  entries.value.flatMap(({ item }) => (item.report_id ? [item.report_id] : [])),
);
const loading = new Map<string, symbol>();
async function loadReport(id: string, background = false) {
  const token = Symbol();
  loading.set(id, token);
  const report = await api.get<Report>('/reports/' + id).catch(() => null);
  if (disposed || loading.get(id) !== token) return;
  loading.delete(id);
  if (!reportIds.value.includes(id)) return;
  if (background && !report) return;
  reports.set(id, report);
  schedule();
  if (!report || report.reason) selected.value = selected.value.filter((v) => v !== id);
}
watch(
  reportIds,
  (ids) => {
    for (const id of reports.keys()) if (!ids.includes(id)) reports.delete(id);
    selected.value = selected.value.filter((id) => ids.includes(id));
    for (const id of ids) if (!reports.has(id) && !loading.has(id)) void loadReport(id);
  },
  { immediate: true },
);

watch(
  () => !!reportIds.value.length,
  async (hasReports, _, onCleanup) => {
    if (!hasReports) return;
    let stale = false;
    onCleanup(() => {
      stale = true;
    });
    try {
      const listing = await api.get<{ project_available: boolean; project_local?: boolean }>(
        '/catalogs',
      );
      if (stale) return;
      projectAvailable.value = listing.project_available;
      localReview.value = !!listing.project_local;
    } catch {
      if (!stale) error.value = '读取项目审核服务状态失败。';
    }
  },
  { immediate: true },
);

watch(
  () =>
    entries.value.some(({ item }) =>
      ['environment_missing', 'cleanup_failed', 'unsupported'].includes(item.reason ?? ''),
    ),
  async (needed, _, onCleanup) => {
    if (!needed) {
      env.value = undefined;
      return;
    }
    let stale = false;
    onCleanup(() => {
      stale = true;
    });
    try {
      const environment = await api.get<Environment>('/environment');
      if (!stale) {
        env.value = environment;
        schedule();
      }
    } catch {
      if (!stale) error.value = '读取验收环境失败，请重新查看。';
    }
  },
  { immediate: true },
);

watch(tracked, (next, previous) => {
  for (const publication of next) {
    if (
      publication.state !== 'active' ||
      previous.some((p) => p.id === publication.id && p.state === 'active')
    )
      continue;
    const changed = new Set(publication.items.map((item) => item.harness_id));
    for (const { item } of entries.value)
      if (item.report_id && changed.has(item.harness_id)) void loadReport(item.report_id);
    emit('changed');
    if (catalogs.value.length) void act(history);
  }
});
const canStart = computed(() => props.queue.canStart(target));

const parts = computed(() => props.qualification?.components ?? []);
const targets = ref<Record<string, string>>({});
function joint() {
  const versions = Object.fromEntries(
    parts.value.flatMap((part) => {
      const version = targets.value[part.id]?.trim() || part.current_version;
      return version ? [[part.id, version]] : [];
    }),
  );
  start(false, undefined, versions);
}
const partLabels = computed(() => Object.fromEntries(parts.value.map((c) => [c.id, c.label])));

function start(force = false, version?: string, versions?: Record<string, string>) {
  if (!canStart.value) return;
  record.value = undefined;
  error.value = '';
  void props.queue.start(target, force, version, versions);
}
function prepare(action: 'prepare' | 'cleanup' | 'cancel' = 'prepare') {
  void act(async () => {
    if (action === 'prepare' && recheck.value) {
      env.value = await api.get<Environment>('/environment');
      return;
    }
    env.value = await api.post<Environment>('/environment/actions', {
      action,
      operation_id: action === 'cancel' ? env.value?.operation_id : undefined,
    });
  });
}
function review(action: string, executionId = props.qualification?.execution_id, single?: Report) {
  void act(async () => {
    resume.value = action === 'resume';
    preview.value = undefined;
    if (!resume.value) {
      const deploy = deploymentAction(action);
      const items =
        action === 'disable'
          ? [{ execution_id: executionId }]
          : (single ? [single] : (deploy ? publishable : chosen).value).map((report) => ({
              report_id: report.id,
            }));
      preview.value = await api.post<Preview>(
        '/previews',
        {
          action,
          items,
          ...(deploy ? { deploy } : {}),
          ...(action === 'disable' ? { reason: 'incompatible' } : {}),
        },
        201,
      );
    }
    await nextTick();
    if (!disposed) dialog.value?.showModal();
  });
}
function confirm() {
  dialog.value?.close();
  void act(async () => {
    if (resume.value && props.qualification) {
      const policy = await auth.client.admin.policy();
      await api.post(
        '/resumptions',
        { harness_id: props.harnessId, execution_id: props.qualification.execution_id },
        200,
        policy.revision,
      );
      emit('changed');
      return;
    }
    const p = preview.value!;
    const affected = new Set(p.changes.map((change) => change.combo.harness_id));
    selected.value = chosen.value.filter((r) => !affected.has(r.combo.harness_id)).map((r) => r.id);
    props.queue.track(
      await api.post<Publication>(
        '/publications',
        { preview_id: p.id, preview_digest: p.digest },
        202,
        p.base_revision,
      ),
    );
  });
}
async function history() {
  const query = '?harness_id=' + props.harnessId + '&limit=10';
  const [jobs, results, list, environment] = await Promise.all([
    api.get<{ items: Job[] }>('/jobs' + query),
    api.get<{ items: Publication[] }>('/publications' + query),
    api.get<{ sources: typeof catalogs.value }>('/catalogs?harness_id=' + props.harnessId),
    api.get<Environment>('/environment'),
  ]);
  recentJobs.value = jobs.items;
  publications.value = results.items;
  catalogs.value = list.sources;
  env.value = environment;
}
function readPublication(id: string) {
  void act(async () => {
    const current = await api.get<Publication>('/publications/' + id);
    props.queue.track(current);
    publications.value = publications.value.map((p) => (p.id === current.id ? current : p));
  });
}
function readJob(id: string) {
  void act(async () => {
    const result = await api.get<Job>('/jobs/' + id);
    if (disposed) return;
    if (result.state === 'running') props.queue.remember(result);
    const item = result.items.find((i) => i.harness_id === target);
    record.value = item && !pendingStage(item.stage) ? result : undefined;
  });
}
</script>
<template>
  <section class="space-y-2 rounded-xl border border-[var(--border-default)] p-3">
    <div class="flex flex-wrap items-center gap-2">
      <ShieldCheck :size="16" /><strong class="font-medium">{{
        batch ? '全部 Harness' : harnessLabel(target) + ' · 版本验收'
      }}</strong>
      <span v-if="qualification && !pendingStage(qualification.reason)" class="meta"
        >{{ text(qualification.reason) }} {{ qualification.sources.map(text).join('、') }}</span
      >
    </div>
    <template v-if="qualification && parts.length">
      <p class="meta">
        分别检查组件更新，留空优先使用当前或本机版本。联合验收会在本机临时目录中测试整套组合，只在缺少组件时询问是否下载。
      </p>
      <VersionCheck
        v-for="part in parts"
        :key="part.id"
        v-model="targets[part.id]"
        :part="part"
        :qualification="qualification"
        :harness-id="target"
        :disabled="busy"
        @start="joint"
      />
    </template>
    <p v-else-if="batch" class="meta">
      按队列顺序逐项验收。等待确认时其他程序可以继续。每项通过后即可单独发布，也可勾选多份报告一起操作。
    </p>
    <p v-else class="meta">
      检测新版会查询官方版本号。兼容区间内默认通过，重新验收会在本机临时目录中测试本机程序副本。仅在本机缺少目标版本时询问是否下载。验收不使用个人账号，也不会自动切换程序。
    </p>
    <p v-if="queue.repositorySync" class="meta">
      此开发实例会将新通过的版本、组件及文件指纹自动推送到 Git 主分支。程序和报告留在本机。
    </p>
    <p class="meta">
      验收通过后永久有效。程序或依赖变化时重新判定，兼容性要求重大变化时需重新验收。
    </p>
    <div class="flex flex-wrap gap-2">
      <Button v-if="batch" size="sm" :disabled="!canStart" @click="start()">
        {{
          partial ? '验收空闲程序的新版' : entries.length ? '再次检测并验收全部' : '开始验收全部'
        }}
      </Button>
      <Button v-else-if="parts.length" size="sm" :disabled="!canStart" @click="joint"
        >联合验收</Button
      >
      <Button v-else size="sm" :disabled="!canStart" @click="start()">检测并验收新版</Button>
      <Button
        v-if="qualification?.resume_required"
        size="sm"
        :disabled="busy"
        @click="review('resume')"
        >恢复使用</Button
      >
      <Button
        v-if="qualification?.sources.length"
        size="sm"
        variant="ghost"
        :disabled="busy || publishing"
        @click="review('disable')"
        >停用此组合</Button
      >
      <Button
        v-if="batch || qualification?.current_version"
        size="sm"
        variant="ghost"
        :disabled="!canStart"
        @click="start(true)"
        >{{
          batch ? (partial ? '重验空闲程序的当前版本' : '重新验收全部当前版本') : '重新验收当前版本'
        }}</Button
      >
      <Button v-if="!batch" size="sm" variant="ghost" :disabled="busy" @click="act(history)"
        >环境与最近发布</Button
      >
      <template v-if="batch">
        <div v-for="job in activeBatches" :key="job.id" class="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant="destructiveOutline"
            :disabled="job.items.some((item) => queue.changing.has(item.id))"
            @click="queue.cancelBatch(job)"
            >取消整批验收</Button
          >
          <span class="meta">
            仅取消
            {{
              job.items
                .filter(queue.cancellable)
                .map((i) => harnessLabel(i.harness_id))
                .join('、')
            }}
          </span>
        </div>
      </template>
    </div>
    <VersionCheck
      v-if="qualification && !parts.length"
      :qualification="qualification"
      :harness-id="target"
      :disabled="!canStart"
      @changed="emit('changed')"
      @start="(version) => start(false, version)"
    />
    <div class="space-y-2">
      <p v-if="!batch && signingElsewhere" class="meta">
        {{ signingElsewhere.items.map((i) => harnessLabel(i.harness_id)).join('、') }}
        正在更新实例清单，完成后可发布此程序。
      </p>
      <AcceptanceItem
        v-for="entry in entries"
        :key="entry.item.id"
        v-model:selected="selected"
        :entry="entry"
        :queue="queue"
        :batch="batch"
        :report="entry.item.report_id ? reports.get(entry.item.report_id) : undefined"
        :busy="busy"
        :publishing="publishing"
        :submitting="submitting(entry.item.harness_id)"
        :current-execution="qualification?.sources.length ? qualification.execution_id : undefined"
        :project-available="projectAvailable"
        @open="emit('open', $event)"
        @reload="loadReport"
        @review="(action, report) => review(action, report.execution_id, report)"
      />
      <div
        v-for="id in idle"
        :key="id"
        class="flex flex-wrap items-center gap-2 border-t border-[var(--border-default)] pt-2"
      >
        <strong class="font-medium">{{ harnessLabel(id) }}</strong>
        <Button size="sm" variant="outline" :disabled="!queue.canStart(id)" @click="queue.start(id)"
          >检测并验收新版</Button
        >
        <Button
          size="sm"
          variant="ghost"
          :disabled="!queue.canStart(id)"
          @click="queue.start(id, true)"
          >重新验收当前版本</Button
        >
        <Button size="xs" variant="ghost" @click="emit('open', id)">版本设置</Button>
      </div>
      <div v-if="env" class="meta">
        {{ environmentStatus }}
        <Button
          v-if="env.state === 'preparing'"
          size="sm"
          variant="ghost"
          @click="prepare('cancel')"
          >取消环境准备</Button
        >
        <Button
          v-if="env.state === 'cleanup_required'"
          size="sm"
          variant="ghost"
          @click="prepare('cleanup')"
          >清理临时环境</Button
        >
        <Button
          v-if="env.state === 'missing'"
          size="sm"
          variant="ghost"
          :disabled="busy"
          @click="prepare()"
          >{{ recheck ? '重新检测环境' : '准备验收环境' }}</Button
        >
      </div>
      <div
        v-if="batch && chosen.length"
        class="flex flex-wrap items-center gap-2 rounded-lg bg-[var(--bg-subtle)] p-2"
      >
        <span>已选 {{ chosen.length }} 项</span>
        <Button
          v-if="instanceAction"
          size="sm"
          :disabled="busy || publishing"
          @click="review(instanceAction)"
          >{{
            instanceAction === 'grant' ? '发布所选项到本实例' : '解除所选项的本实例停用'
          }}</Button
        >
        <span v-else-if="!publishable.length" class="meta">已在本实例生效</span>
        <span v-else class="meta">请选择发布操作相同的报告。</span>
        <Button
          size="sm"
          variant="ghost"
          :disabled="
            busy || chosen.some((r) => submitting(r.combo.harness_id)) || !projectAvailable
          "
          @click="review('submit')"
          >将所选项提交项目审核</Button
        >
      </div>
      <p v-if="reportIds.length && localReview" class="meta">
        仅提交到本机审核服务，不会自动复验或对外发布。
      </p>
      <p v-else-if="reportIds.length && projectAvailable === false" class="meta">
        项目审核服务未接入
      </p>
      <p v-for="publication in tracked" :key="publication.id" role="status">
        {{ publication.items.map((item) => harnessLabel(item.harness_id)).join('、') }} ·
        {{ text(publication.action) }} · {{ publicationStatus(publication) }}
        {{ publication.revision ? ' · #' + publication.revision : '' }}
        <Button
          v-if="publication.scope === 'project'"
          size="xs"
          variant="ghost"
          :disabled="busy || queue.publishing.some((p) => p.id === publication.id)"
          @click="readPublication(publication.id)"
          >刷新审核进度</Button
        >
      </p>
      <p v-if="error" role="alert" class="text-[var(--status-danger)]">{{ error }}</p>
    </div>
    <details v-if="catalogs.length" class="space-y-2">
      <summary class="cursor-pointer">可用清单与最近记录</summary>
      <div v-for="source in catalogs" :key="source.scope">
        <p class="font-medium">
          {{ text(source.scope) }} {{ source.revision ? ' · #' + source.revision : '' }}
        </p>
        <p v-if="!source.entries.length" class="meta">此程序暂无条目</p>
        <div v-for="entry in source.entries" :key="entry.execution_id" class="break-all">
          {{ comboTitle(entry.combo, partLabels) }} · {{ entry.combo.machine }}
          <span v-if="entry.combo.layout === 'electron'"> · 桌面端内置</span>
          <span v-else-if="entry.combo.layout === 'npm_tree'"> · npm</span>
          <span v-else-if="entry.combo.layout === 'wheel'"> · wheel</span>
          <span class="meta">{{ entry.execution_id.slice(0, 12) }}</span>
          <Button
            v-if="entry.execution_id !== qualification?.execution_id"
            size="xs"
            variant="ghost"
            :disabled="busy || publishing"
            @click="review('disable', entry.execution_id)"
            >停用此组合</Button
          >
        </div>
      </div>
      <p v-if="recentJobs.length" class="meta">最近验收</p>
      <Button
        v-for="pastJob in recentJobs"
        :key="pastJob.id"
        size="xs"
        variant="ghost"
        :disabled="busy || running"
        @click="readJob(pastJob.id)"
      >
        {{ date(pastJob.created_at) }} ·
        {{ text(pastJob.items.find((i) => i.harness_id === harnessId)?.stage || pastJob.state) }}
      </Button>
      <p v-if="publications.length" class="meta">最近发布 · 点击查询进度</p>
      <Button
        v-for="pastPublication in publications"
        :key="pastPublication.id"
        size="xs"
        variant="ghost"
        :disabled="busy || publishing"
        @click="readPublication(pastPublication.id)"
      >
        {{ text(pastPublication.action) }} · {{ publicationStatus(pastPublication) }}
        {{ pastPublication.revision ? '#' + pastPublication.revision : '' }}
      </Button>
    </details>
    <dialog
      ref="dialog"
      class="m-auto max-h-[85dvh] w-[min(92vw,30rem)] space-y-3 overflow-auto rounded-[var(--radius-xl)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-5 text-[var(--text-primary)] shadow-[var(--shadow-modal)] backdrop:bg-[var(--overlay-backdrop)]"
    >
      <h3 class="font-semibold">{{ resume ? '恢复已启用程序' : text(preview?.action || '') }}</h3>
      <p v-if="resume">恢复当前程序的执行资格，个人连接及开关保持不变。</p>
      <template v-else-if="preview">
        <template v-if="preview.action === 'submit'">
          <p v-if="preview.recipient === 'local://curio-review'">
            仅将下列版本信息提交到本机，等待维护者处理。不会自动下载、复验或公开发布。
          </p>
          <p v-else class="break-all">将以下信息发送至 {{ preview.recipient }}</p>
          <pre class="whitespace-pre-wrap break-all text-xs">{{
            JSON.stringify(preview.outbound, null, 2)
          }}</pre>
        </template>
        <template v-else>
          <p>
            {{
              preview.action === 'disable'
                ? '确认此组合存在不兼容问题后再停用。停用会中断本实例所有账号的相关任务。恢复前需重新验收并解除停用。'
                : '确认后，Curio 会切换到下列版本。优先使用本机文件，缺少时自动下载并安装。保留原有启用状态，不改动系统中自行安装的程序。'
            }}
          </p>
          <p>
            使用中的程序数 · {{ preview.impact.busy_harnesses }}，执行及排队任务 ·
            {{ preview.impact.tasks }}
          </p>
          <p v-if="preview.deploy && preview.impact.busy_harnesses" class="meta">
            当前任务结束后会自动切换。
          </p>
          <div v-for="c in preview.changes" :key="c.combo.harness_id">
            <strong
              >{{ harnessLabel(c.combo.harness_id) }} · {{ c.combo.machine }}
              {{ c.combo.arch }}</strong
            >
            <p class="meta">原资格 · {{ c.sources.map(text).join('、') || '无' }}</p>
            <p v-for="part in c.combo.components" :key="part.name" class="break-all text-xs">
              <span v-if="preview.deploy">
                {{ c.replace?.includes(part.name) ? '切换到' : '复用' }} ·
              </span>
              {{ c.labels?.[part.name] ?? part.name }} {{ part.version }} · {{ part.sha256 }}
            </p>
          </div>
        </template>
      </template>
      <div class="flex justify-end gap-2">
        <Button variant="ghost" autofocus @click="dialog?.close()">取消</Button
        ><Button :disabled="busy" @click="confirm">{{
          resume ? '确认恢复' : '确认' + text(preview?.action || '')
        }}</Button>
      </div>
    </dialog>
  </section>
</template>

<style scoped>
.meta,
:deep(.meta) {
  font-size: 12px;
  line-height: 1.65;
  color: var(--text-secondary);
}
</style>
