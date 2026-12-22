<script setup lang="ts">
import { computed, onScopeDispose, ref, watch, nextTick } from 'vue';
import { ShieldCheck } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { pendingStage, type AcceptanceQueueState } from '@/composables/useAcceptanceQueue';
import VersionCheck from './VersionCheck.vue';
import { useAuthStore } from '@/stores/auth';
import { harnessLabel } from '@/lib/harnessLabel';
import {
  useAcceptance,
  type Qualification,
  type Combo,
  type Job,
  type Item,
  type Report,
  type Preview,
  type Publication,
  type Environment,
} from '@/composables/useAcceptance';

const props = defineProps<{
  harnessId?: string;
  qualification?: Qualification;
  queue: AcceptanceQueueState;
}>();
const emit = defineEmits<{ changed: [] }>();
const auth = useAuthStore();
const api = useAcceptance();
// The parent keys this panel by the selected tab. Job size never controls navigation.
const batch = !props.harnessId;
const target = props.harnessId ?? 'all';
const record = ref<Job>();
const job = computed(() => record.value ?? props.queue.latest(target));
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
const reports = ref<Record<string, Report>>({});
const selected = ref<string[]>([]);
const preview = ref<Preview>();
const dialog = ref<HTMLDialogElement>();
const publication = ref<Publication>();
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
const messages: Record<string, string> = {
  program_busy: '程序仍在使用，请在任务结束后重新发布',
  disk_full: '空间不足，请清理后重新发布',
  queued: '排队中',
  discovering: '正在查找目标版本',
  verifying: '正在准备验收副本',
  testing: '隔离验收中',
  cleaning: '正在清理临时环境',
  needs_choice: '请选择程序',
  passed: '验收通过',
  unchanged: '已具备执行资格，无需重复验收',
  cancelled: '已取消',
  interrupted: '验收已中断',
  failed: '验收未通过',
  blocked: '暂不能验收',
  cleanup: '需清理上次的临时环境',
  sandbox_off: '请先在安全设置中开启沙箱',
  sandbox: '请在安全设置中准备沙箱组件',
  environment_missing: '上次因环境未就绪，验收未启动',
  unsupported: '此平台或程序布局暂不支持自动验收',
  source_unavailable: '暂时无法获取官方文件',
  file_mismatch: '程序文件或版本发生变化，请重新检测',
  evidence_incomplete: '验收证据不完整，不能发布',
  test_failed: '验收未通过',
  cleanup_failed: '清理失败，请重新清理临时环境',
  session_lost: '操作授权已失效',
  retest_required: '兼容性要求已变化，请重新验收',
  revoked: '此组合已停用',
  resume_required: '资格已恢复，等待管理员确认恢复使用',
  pending: '待处理',
  signing: '正在签发',
  committed: '正在核对清单',
  active: '本实例清单已生效',
  conflict: '程序或策略已变化，请重新预览',
  reconciling: '等待核对结果',
  submitted: '项目已收件',
  retesting: '项目正在复验',
  reviewing: '待项目审核',
  publishing: '正在公开发布',
  published: '已公开发布',
  returned: '项目已退回',
  partial: '部分完成',
  grant: '发布到本实例',
  reinstate: '解除本实例停用',
  disable: '在本实例停用',
  submit: '提交项目审核',
  builtin: '内置',
  range: '兼容区间内默认通过',
  no_current: '尚未选择本机程序，请先选择程序或指定版本验收',
  missing_target: '本机未找到目标版本',
  in_range: '兼容区间内，默认通过，无需重复验收',
  joint_tested: '此组合已通过联合验收',
  version_unavailable: '官方未提供该版本或平台的安装包，请核对版本号',
  native: '管理员确认的本机程序',
  instance: '本实例',
  project: '项目',
  qualified: '已具备执行资格',
  unqualified: '尚无执行资格',
};
const text = (key: string) => messages[key] ?? key;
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
const ready = computed(() => Object.values(reports.value).filter((r) => !r.reason));
const chosen = computed(() => ready.value.filter((r) => selected.value.includes(r.id)));
const deploymentAction = (action: string) => action === 'grant' || action === 'reinstate';
const publishable = computed(() => chosen.value.filter((r) => r.actions.some(deploymentAction)));
const instanceAction = computed(() => {
  const actions = publishable.value.map((r) => r.actions.find(deploymentAction));
  return actions.length && actions.every((x) => x === actions[0]) ? actions[0] : undefined;
});
const running = computed(() => job.value?.state === 'running');
const publishing = computed(
  () =>
    publication.value?.scope === 'instance' &&
    ['pending', 'signing', 'committed'].includes(publication.value.state),
);
const submitting = computed(
  () =>
    publication.value?.scope === 'project' &&
    publication.value.items.some((item) => item.state === 'pending'),
);
let timer: ReturnType<typeof setTimeout> | undefined;
let disposed = false;
let sequence = 0;
function schedule() {
  clearTimeout(timer);
  if (
    !disposed &&
    (publishing.value || submitting.value || env.value?.state === 'preparing') &&
    !document.hidden
  )
    timer = setTimeout(follow, 1600);
}
async function follow() {
  if (busy.value || document.hidden || disposed || auth.masked) {
    schedule();
    return;
  }
  const token = sequence;
  try {
    if (env.value?.state === 'preparing') {
      const current = await api.get<Environment>('/environment');
      if (sequence === token) env.value = current;
    }
    if (publishing.value || submitting.value) {
      const latest = await api.get<Publication>('/publications/' + publication.value!.id);
      if (sequence === token) await showPublication(latest);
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
let reportSequence = 0;
async function showJob(value: Job) {
  const token = ++reportSequence;
  const current = () => !disposed && token === reportSequence && value.id === job.value?.id;
  const results = await Promise.all(
    value.items.flatMap((i) =>
      i.report_id
        ? [
            reports.value[i.report_id] && value.state === 'running'
              ? reports.value[i.report_id]
              : api.get<Report>('/reports/' + i.report_id),
          ]
        : [],
    ),
  );
  if (!current()) return;
  reports.value = Object.fromEntries(results.map((r) => [r.id, r]));
  if (!batch) selected.value = results.length === 1 ? [results[0].id] : [];
  else
    selected.value = selected.value.filter((id) => reports.value[id] && !reports.value[id].reason);
  if (
    value.items.some((i) =>
      ['environment_missing', 'cleanup_failed', 'unsupported'].includes(i.reason ?? ''),
    )
  ) {
    const environment = await api.get<Environment>('/environment');
    if (!current()) return;
    env.value = environment;
    schedule();
  }
  if (results.length) {
    const listing = await api.get<{ project_available: boolean; project_local?: boolean }>(
      '/catalogs',
    );
    if (current()) {
      projectAvailable.value = listing.project_available;
      localReview.value = !!listing.project_local;
    }
  }
}
watch(
  job,
  async (value, previous) => {
    if (value?.id !== previous?.id) {
      env.value = undefined;
      reports.value = {};
      selected.value = [];
      publication.value = undefined;
      projectAvailable.value = undefined;
      localReview.value = false;
    }
    if (!value) return;
    if (
      value.state === 'running' &&
      !value.items.some((i) => i.report_id && !reports.value[i.report_id])
    )
      return;
    try {
      await showJob(value);
    } catch {
      if (!disposed && value === job.value) error.value = '读取验收结果失败，请重新查看。';
    }
  },
  { immediate: true },
);
const canStart = computed(
  () => !busy.value && !publishing.value && !running.value && props.queue.canStart(target),
);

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
function comboTitle(combo: Combo, labels?: Record<string, string>) {
  const names = labels ?? Object.fromEntries(parts.value.map((c) => [c.id, c.label]));
  return (
    combo.components
      ?.filter((c) => names[c.name])
      .map((c) => names[c.name] + ' ' + c.version)
      .join(' + ') || combo.cli_version
  );
}

function start(force = false, version?: string, versions?: Record<string, string>) {
  if (!canStart.value) return;
  record.value = undefined;
  error.value = '';
  void props.queue.start(target, force, version, versions);
}
function choose(item: Item, action: 'confirm' | 'download' | 'recheck' = 'confirm') {
  changeJob('/choose', { item_id: item.id, candidate_id: item.candidate_id, action }, item);
}
function cancel(item?: Item) {
  changeJob('/cancel', { item_id: item?.id }, item);
}
function changeJob(path: string, body: object, item?: Item) {
  const current = job.value!;
  const url = '/jobs/' + current.id;
  const submit = (revision: number) => api.post<Job>(url + path, body, 202, revision);
  void act(async () => {
    let next: Job;
    try {
      next = await submit(current.revision);
    } catch (error) {
      if (!item || (error as { code?: string })?.code !== 'REVISION_CONFLICT') throw error;
      // Other items may have advanced while this choice was visible.
      next = await api.get<Job>(url);
      const pending = next.items.find((i) => i.id === item.id);
      if (
        !disposed &&
        next.revision !== current.revision &&
        pending?.stage === 'needs_choice' &&
        pending.candidate_id === item.candidate_id &&
        pending.candidates.length
      ) {
        next = await submit(next.revision);
      }
    }
    props.queue.remember(next);
  });
}
async function showPublication(value: Publication) {
  publication.value = value;
  if (value.state === 'active') {
    selected.value = [];
    emit('changed');
    if (catalogs.value.length) await history();
    if (job.value) await showJob(job.value);
  }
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
function review(action: string, executionId = props.qualification?.execution_id) {
  void act(async () => {
    resume.value = action === 'resume';
    preview.value = undefined;
    if (!resume.value) {
      const deploy = deploymentAction(action);
      const items =
        action === 'disable'
          ? [{ execution_id: executionId }]
          : (deploy ? publishable : chosen).value.map((report) => ({ report_id: report.id }));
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
    selected.value = [];
    await showPublication(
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
    publication.value = current;
    publications.value = publications.value.map((p) => (p.id === current.id ? current : p));
  });
}
function readJob(id: string) {
  void act(async () => {
    reports.value = {};
    selected.value = [];
    const result = await api.get<Job>('/jobs/' + id);
    if (disposed) return;
    props.queue.remember(result);
    // A batch in a program's history shows only that program's report.
    record.value =
      result.state === 'running'
        ? undefined
        : {
            ...result,
            items: result.items.filter((item) => item.harness_id === props.harnessId),
          };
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
        分别检查组件更新，留空优先使用当前或本机版本。联合验收会在隔离环境中测试整套组合，只在缺少组件时询问是否下载。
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
      逐项检测新版。多组件程序只下载经确认的缺失项，组合通过联合验收后才会生成报告。
    </p>
    <p v-else class="meta">
      检测新版会查询官方版本号。兼容区间内默认通过，重新验收会在隔离环境中测试本机程序副本。仅在本机缺少目标版本时询问是否下载。验收不使用个人账号，也不会自动发布。
    </p>
    <p class="meta">
      验收通过后永久有效。程序或依赖变化时重新判定，兼容性要求重大变化时需重新验收。
    </p>
    <div class="flex flex-wrap gap-2">
      <Button v-if="batch" size="sm" :disabled="!canStart" @click="start()">
        {{ job ? '再次检测并验收全部' : '开始验收全部' }}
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
        :disabled="busy"
        @click="review('disable')"
        >停用此组合</Button
      >
      <Button
        v-if="batch || (!parts.length && qualification?.current_version)"
        size="sm"
        variant="ghost"
        :disabled="!canStart"
        @click="start(true)"
        >{{ batch ? '重新验收全部当前版本' : '重新验收当前版本' }}</Button
      >
      <Button v-if="!batch" size="sm" variant="ghost" :disabled="busy" @click="act(history)"
        >环境与最近发布</Button
      >
      <Button
        v-if="running"
        size="sm"
        variant="destructiveOutline"
        :disabled="busy"
        @click="cancel()"
      >
        {{ batch ? '取消整批验收' : '取消验收' }}
      </Button>
    </div>
    <VersionCheck
      v-if="qualification && !parts.length"
      :qualification="qualification"
      :harness-id="target"
      :disabled="!canStart"
      @changed="emit('changed')"
      @start="(version) => start(false, version)"
    />
    <div aria-live="polite" class="space-y-2">
      <div v-for="item in job?.items" :key="item.id" class="space-y-1">
        <p>
          {{ harnessLabel(item.harness_id) }} · {{ text(item.reason || item.stage) }}
          <span v-if="item.progress.downloaded">
            · 已下载 {{ (item.progress.downloaded / 1048576).toFixed(1) }} MiB</span
          >
          <span v-if="item.progress.completed"
            >{{ item.progress.completed }} / {{ item.progress.total }}</span
          >
        </p>
        <template v-if="item.stage === 'needs_choice' && item.candidates[0]?.download">
          <template v-if="item.candidates[0].components.some((c) => c.label)">
            <p
              v-for="component in item.candidates[0].components"
              :key="component.name"
              class="meta"
            >
              {{ component.download ? '需下载' : '复用本机' }} · {{ component.label }}
              {{ component.version }}
            </p>
            <p class="meta">
              是否仅下载缺少的组件并联合验收？不会覆盖或切换本机程序，也可手动更新后重新检测。
            </p>
          </template>
          <p v-else class="meta">
            要下载 {{ harnessLabel(item.harness_id) }}
            {{ item.candidates[0].cli_version }}
            吗？下载仅用于临时验收，不会覆盖或切换本机程序。也可以手动更新后重新检测。
          </p>
          <div class="flex flex-wrap gap-2">
            <Button size="sm" :disabled="busy" @click="choose(item, 'download')">下载并验收</Button>
            <Button size="sm" variant="ghost" :disabled="busy" @click="choose(item, 'recheck')"
              >我已手动更新，重新检测</Button
            >
            <Button v-if="batch" size="sm" variant="ghost" :disabled="busy" @click="cancel(item)"
              >跳过此项</Button
            >
          </div>
        </template>
        <Button
          v-else-if="item.stage === 'needs_choice' && item.candidates.length"
          size="sm"
          :disabled="busy"
          @click="choose(item)"
          >验收预发布版 {{ item.candidates[0].cli_version }}</Button
        >
        <p v-else-if="item.stage === 'needs_choice'" class="meta">候选已过期，请取消后重新检测。</p>
        <template v-if="item.report_id && reports[item.report_id]">
          <label class="flex items-center gap-2"
            ><input
              v-if="batch"
              v-model="selected"
              type="checkbox"
              :value="item.report_id"
              :disabled="!!reports[item.report_id].reason"
            />
            {{ comboTitle(reports[item.report_id].combo, reports[item.report_id].labels) }} ·
            {{ reports[item.report_id].combo.machine }} /
            {{ reports[item.report_id].combo.arch }}</label
          >
          <details class="meta">
            <summary class="cursor-pointer">
              查看报告 ·
              {{
                reports[item.report_id].reason ? text(reports[item.report_id].reason!) : '永久有效'
              }}
            </summary>
            <p>
              {{
                reports[item.report_id].downloaded?.length
                  ? '联合验收 · 下载了 ' +
                    reports[item.report_id].downloaded
                      ?.map((id) => reports[item.report_id!].labels?.[id] ?? id)
                      .join('、')
                  : reports[item.report_id].origin_match === false
                    ? '本机程序副本'
                    : '官方下载包'
              }}
              · 使用模拟上游，未验证真实账号。
            </p>
            <p
              v-for="part in reports[item.report_id].combo.components"
              :key="part.name"
              class="break-all"
            >
              {{ reports[item.report_id].labels?.[part.name] ?? part.name }} {{ part.version }} ·
              {{ part.sha256 }}
            </p>
            <p v-for="check in reports[item.report_id].checks" :key="check.id">
              {{ check.id }} · 通过 · {{ check.duration_ms }} ms
            </p>
            <Button
              v-if="
                reports[item.report_id].actions.includes('grant') &&
                (!qualification?.sources.length ||
                  reports[item.report_id].execution_id !== qualification.execution_id)
              "
              size="xs"
              variant="ghost"
              :disabled="busy || publishing"
              @click="review('disable', reports[item.report_id].execution_id)"
              >停用此组合</Button
            >
          </details>
        </template>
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
      <div v-if="chosen.length" class="flex flex-wrap items-center gap-2">
        <Button
          v-if="instanceAction"
          size="sm"
          :disabled="busy || publishing"
          @click="review(instanceAction)"
          >{{ text(instanceAction) }}</Button
        >
        <span v-else-if="!publishable.length" class="meta">已在本实例生效</span>
        <span v-else class="meta">请选择发布操作相同的报告。</span>
        <Button
          size="sm"
          variant="ghost"
          :disabled="busy || submitting || !projectAvailable"
          @click="review('submit')"
          >提交项目审核</Button
        >
        <span v-if="localReview" class="meta">仅提交到本机审核服务，不会自动复验或对外发布。</span>
        <span v-else-if="projectAvailable === false" class="meta">项目审核服务未接入</span>
      </div>
      <p v-if="publication">
        {{ text(publication.action) }} · {{ publicationStatus(publication) }}
        {{ publication.revision ? ' · #' + publication.revision : '' }}
        <Button
          v-if="publication.scope === 'project'"
          size="xs"
          variant="ghost"
          :disabled="busy || submitting"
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
          {{ comboTitle(entry.combo) }} · {{ entry.combo.machine }}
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
        v-for="record in recentJobs"
        :key="record.id"
        size="xs"
        variant="ghost"
        :disabled="busy || running"
        @click="readJob(record.id)"
      >
        {{ date(record.created_at) }} ·
        {{ text(record.items.find((i) => i.harness_id === harnessId)?.stage || record.state) }}
      </Button>
      <p v-if="publications.length" class="meta">最近发布 · 点击查询进度</p>
      <Button
        v-for="record in publications"
        :key="record.id"
        size="xs"
        variant="ghost"
        :disabled="busy || publishing"
        @click="readPublication(record.id)"
      >
        {{ text(record.action) }} · {{ publicationStatus(record) }}
        {{ record.revision ? '#' + record.revision : '' }}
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
