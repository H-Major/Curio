<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue';
import { ArrowUp, Info, SlidersHorizontal } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import Tooltip from '@/components/ui/Tooltip.vue';
import EffortEditor from '@/components/modals/opencode/EffortEditor.vue';
import { sortEfforts } from '@/lib/effortOrder';
import { harnessLabel } from '@/lib/harnessLabel';
import { sourceNames } from '@/lib/opencode';
import { pushToast } from '@/lib/toast';
import { useSettingsStore } from '@/stores/settings';
import type { ModelCapability } from '@/types/api';
type HarnessPreferences = { model: string | null; effort: string | null; hidden_models: string[] };
import ModelPages from '@/components/workspace/ModelPages.vue';
import ModelGroups from './ModelGroups.vue';

const props = defineProps<{
  harnessId: string;
  editEfforts?: (id: string, efforts: string[] | null) => Promise<boolean>;
  verifyText?: boolean;
  verifyModel?: (
    request: import('@/types/dsh').DshVerify,
  ) => Promise<import('@/api/personal').Verification>;
  models: ModelCapability[];
  paused: boolean;
  reader: boolean;
  busy: boolean;
}>();
const service = computed(() => props.harnessId);
const canVerify = computed(() => !!props.verifyModel);
const editing = ref('');
async function saveEfforts(id: string, options: string[] | null) {
  if (await props.editEfforts?.(id, options)) editing.value = '';
}
const emit = defineEmits<{ connect: []; refresh: [] }>();
const settings = useSettingsStore();
const prefs = computed<HarnessPreferences>(() => {
  const empty = { model: null, effort: null, hidden_models: [] };
  const pref = settings.accountSettings?.harness_preferences[service.value];
  return { ...empty, ...pref?.default, hidden_models: pref?.hidden_models ?? [] };
});
const groupBy = computed(
  () => settings.registered.get(service.value)?.features.group_by ?? 'connection',
);
const checkboxId = useId();
const hidden = computed(() => new Set(prefs.value.hidden_models));
const shown = computed(() => props.models.filter((m) => !hidden.value.has(m.id)).length);
const selected = computed(() => props.models.find((m) => m.id === prefs.value.model));
const selection = computed(() => {
  const m = selected.value;
  if (!m?.available) return prefs.value.model ? '原连接或模型不可用' : '未设置，可在提问时选择';
  const effort = m.efforts.find((option) => option.value === prefs.value.effort);
  return [
    label(m),
    m.supports_effort &&
      (effort?.label ?? (prefs.value.effort ? '请重新选择思考强度' : '模型默认')),
    groupBy.value !== 'flat' && m.connection_label,
    groupBy.value === 'provider' && m.source && sourceNames[m.source],
  ]
    .filter(Boolean)
    .join(' · ');
});
const edit = ref('');
const effort = ref<string | null>(null);
const verify = ref('');
const read = ref(false);
const search = ref(false);
const checking = ref(false);
const status = ref('');
const busy = computed(() => props.busy || checking.value || settings.isSavingSettings);
const searchEnabled = computed(() => settings.globalSettings.search_enabled);

// Discard an obsolete confirmation instead of silently changing a billable test.
watch([() => props.reader, searchEnabled, checking], ([reader, enabled, sending]) => {
  if (props.verifyModel && !sending && ((read.value && !reader) || (search.value && !enabled)))
    verify.value = '';
});

function label(m: ModelCapability) {
  return m.label;
}
function details(m: ModelCapability) {
  const together = m.read_search_available;
  const text = { unknown: '尚未使用', supported: '已支持', unsupported: '不支持' };
  const evidence = m.tool_evidence;
  return [
    m.native_id && m.native_id !== label(m) && m.native_id,
    m.supports_effort ? '支持调节思考强度（' + m.efforts.length + ' 档）' : '固定思考强度',
    evidence
      ? '读附件 ' + text[evidence.read]
      : m.files?.readable_extensions?.length && '支持读附件',
    evidence ? '联网搜索 ' + text[evidence.search] : m.search_available && '支持联网搜索',
    evidence ? '同轮读搜 ' + text[evidence.read_search] : together && '可同时读附件和联网搜索',
    evidence && !m.search_available && evidence.search !== 'unsupported' && '当前连接无搜索通道',
    m.sandbox_execution_available && '可在沙箱执行',
    m.delegation_available && '可分派子任务',
  ]
    .filter(Boolean)
    .join('\n');
}
function use(m: ModelCapability, blocking = false) {
  const list = [];
  const s = settings.globalSettings;
  if (prefs.value.model === m.id) list.push('默认模型');
  if (s.title_config?.harness_id === service.value && s.title_config.model === m.id)
    list.push('自动起标题');
  if (
    !blocking &&
    s.branch_summary?.harness_id === service.value &&
    s.branch_summary.model === m.id
  )
    list.push('长对话自动总结');
  return list.join('、');
}
async function patch(value: HarnessPreferences, visibility = false) {
  if (busy.value) return;
  try {
    const choice = value.model ? { model: value.model, effort: value.effort } : null;
    const change = visibility ? { hidden_models: value.hidden_models } : { default: choice };
    await settings.savePreferences({
      harness_preferences: { [props.harnessId]: change },
      ...(!visibility && choice && settings.needsFirstUseConfirmation
        ? { confirm_selection: { harness_id: props.harnessId, ...choice } }
        : {}),
    });
    edit.value = '';
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '保存模型设置失败', { variant: 'danger' });
  }
}
function toggle(m: ModelCapability) {
  const next = new Set(hidden.value);
  if (next.has(m.id)) next.delete(m.id);
  else if (use(m, true)) {
    pushToast('这个模型正用于「' + use(m, true) + '」，请先换掉或清空后再隐藏。', {
      variant: 'warning',
    });
    return;
  } else next.add(m.id);
  void patch({ ...prefs.value, hidden_models: [...next] }, true);
}
function setDefault(m: ModelCapability) {
  if (!m.available) return;
  if (
    m.supports_effort &&
    effort.value !== null &&
    !m.efforts.some((e) => e.value === effort.value)
  )
    return;
  void patch({
    model: m.id,
    effort: m.supports_effort ? effort.value : null,
    hidden_models: prefs.value.hidden_models.filter((id) => id !== m.id),
  });
}
function choose(m: ModelCapability) {
  verify.value = editing.value = '';
  if (!m.supports_effort) return setDefault(m);
  edit.value = m.id;
  const native = m.default_effort === undefined ? 'default' : m.default_effort;
  const preferred = prefs.value.model === m.id ? prefs.value.effort : native;
  effort.value = m.efforts.find((option) => option.value === preferred)?.value ?? null;
}
function toggleEditor(m: ModelCapability) {
  edit.value = verify.value = '';
  editing.value = editing.value === m.id ? '' : m.id;
}
function confirmCheck(m: ModelCapability) {
  edit.value = '';
  editing.value = '';
  verify.value = m.id;
  status.value = '';
  read.value = props.reader;
  search.value = searchEnabled.value && !(props.verifyText && m.source === 'custom');
}
async function check(m: ModelCapability) {
  if (
    !props.verifyModel ||
    props.paused ||
    busy.value ||
    !m.available ||
    (!props.verifyText && !(read.value || search.value))
  )
    return;
  checking.value = true;
  status.value = '正在发送一条测试消息检查能力，请稍候…';
  try {
    const send = props.verifyModel;
    const result = await send({
      model: m.id,
      read: read.value,
      search: search.value,
      confirmed: true,
    });
    const partial = (read.value && !result.read) || (search.value && !result.search);
    const combined = result.read_search;
    status.value =
      result.read && result.search && combined
        ? '测试通过：支持同时读附件和联网搜索。'
        : result.read
          ? '测试通过：支持读附件。'
          : result.search
            ? '测试通过：支持联网搜索。'
            : 'text' in result && !result.text
              ? '文字问答测试未通过。'
              : '测试通过：文字问答正常。';
    if (read.value && search.value && !combined) status.value += '本次未确认同轮读取和搜索。';
    if (partial) status.value += '部分工具没有返回可核实的结果。';
    emit('refresh');
  } catch (e) {
    status.value = e instanceof Error ? e.message : '测试未通过，请稍后重试。';
  } finally {
    checking.value = false;
  }
}
</script>

<template>
  <section class="space-y-3">
    <div
      v-if="!models.length"
      class="space-y-2 rounded-lg border border-[var(--border-default)] p-3"
    >
      <p v-if="paused">沙箱暂不可用，远程设备暂时无法检测程序或测试模型。</p>
      <p v-else>还没有可用模型，请先在上方准备好程序并启用连接。</p>
      <Button size="sm" variant="subtle" @click="emit('connect')"
        >前往连接 <ArrowUp :size="13"
      /></Button>
    </div>
    <template v-else>
      <div
        class="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg bg-[var(--bg-subtle)] px-3 py-2"
      >
        <h4 class="text-sm font-medium">默认模型</h4>
        <p
          class="min-w-0 flex-1 basis-36 text-sm [overflow-wrap:anywhere]"
          :class="
            prefs.model && !selected?.available
              ? 'text-[var(--status-warning)]'
              : 'text-[var(--text-secondary)]'
          "
        >
          {{ selection }}
        </p>
        <Button
          v-if="prefs.model"
          variant="ghost"
          size="xs"
          :disabled="busy"
          @click="patch({ ...prefs, model: null, effort: null })"
          >清空默认</Button
        >
      </div>
      <div class="space-y-1 text-xs leading-relaxed text-[var(--text-secondary)]">
        <p>新会话优先沿用本项目上次使用的模型和思考强度。项目里首次使用这个 Harness 时，才会用这里的默认值。</p>
        <p>
          {{ settings.harness(service)?.catalog?.next_cursor ? '已加载模型中' : '' }}已显示
          {{ shown }} / {{ models.length }} ·
          勾选的模型会出现在提问和「自动起标题」的选项里，隐藏不影响「长对话自动总结」。
        </p>
        <p v-if="paused">远程调用已暂停，但你仍可以调整模型的显示和默认设置。</p>
        <p v-else-if="canVerify">
          可直接使用可用工具，也可以主动测试。
          <span v-if="!reader">文档读取功能暂不可用，请联系管理员。</span>
          <span v-if="!searchEnabled">你已关闭联网搜索。</span>
        </p>
      </div>
      <ModelPages v-slot="{ visible }" :harness-id="service">
        <ModelGroups
          v-slot="{ model: m }"
          :harness="harnessLabel(service)"
          :models="models.filter((row) => visible(row.id))"
          :hidden="hidden"
          :group-by="groupBy"
          :checking="checking"
        >
          <div
            class="model-row grid grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-x-2 gap-y-1"
          >
            <div class="flex min-w-0 items-center gap-1">
              <label
                :for="checkboxId + m.id"
                class="flex min-w-0 flex-wrap items-center gap-1.5 [overflow-wrap:anywhere]"
                :class="{ 'cursor-pointer': m.available && !busy }"
              >
                <span
                  class="text-sm font-medium"
                  :class="{ 'text-[var(--text-secondary)]': hidden.has(m.id) }"
                  >{{ label(m) }}</span
                >
                <span
                  v-if="use(m)"
                  class="rounded-md bg-[var(--accent-primary-soft)] px-1.5 py-0.5 text-xs text-[var(--accent-primary)]"
                  >{{ use(m) }}</span
                >
                <span v-if="!m.available" class="text-xs text-[var(--status-warning)]"
                  >暂不可用</span
                >
              </label>
              <Tooltip
                v-slot="{ description }"
                :text="details(m)"
                show-on-click
                class="shrink-0"
                content-class="z-[79] max-w-[min(320px,calc(100vw-16px))] leading-relaxed whitespace-pre-line [overflow-wrap:anywhere]"
              >
                <Button
                  variant="ghost"
                  size="iconSm"
                  class="rounded-full"
                  :aria-label="m.label + ' 详细信息'"
                  :aria-description="description"
                >
                  <Info :size="15" aria-hidden="true" />
                </Button>
              </Tooltip>
            </div>
            <div class="model-actions flex flex-wrap gap-1 empty:hidden">
              <Button
                v-if="editEfforts && !m.native"
                size="xs"
                :variant="editing === m.id ? 'subtle' : 'ghost'"
                :disabled="busy || !m.available"
                :aria-label="'配置思考强度 ' + m.label"
                :aria-expanded="editing === m.id"
                @click="toggleEditor(m)"
                ><SlidersHorizontal :size="13" />思考强度</Button
              >
              <Button
                v-if="canVerify && !m.native"
                size="xs"
                :variant="verify === m.id ? 'subtle' : 'ghost'"
                :aria-expanded="verify === m.id"
                :disabled="
                  paused || busy || !m.available || (!verifyText && !(reader || searchEnabled))
                "
                @click="verify === m.id ? (verify = '') : confirmCheck(m)"
                >{{ verifyText ? '测试模型' : '测试能力' }}</Button
              >
              <Button
                v-if="edit !== m.id && (prefs.model !== m.id || m.supports_effort)"
                size="xs"
                variant="ghost"
                :disabled="busy || !m.available"
                @click="choose(m)"
                >{{ prefs.model === m.id ? '改思考强度' : '设为默认' }}</Button
              >
            </div>
            <label class="col-start-3 row-start-1 grid size-8 cursor-pointer place-items-center">
              <input
                :id="checkboxId + m.id"
                type="checkbox"
                class="size-4 cursor-pointer accent-[var(--accent-primary)] disabled:cursor-not-allowed"
                :checked="!hidden.has(m.id)"
                :disabled="busy || !m.available"
                :aria-label="'显示 ' + m.label"
                @change="
                  ($event.target as HTMLInputElement).checked = !hidden.has(m.id);
                  toggle(m);
                "
              />
            </label>
          </div>
          <EffortEditor
            v-if="editing === m.id && editEfforts"
            :harness-id="harnessId"
            :model="m"
            :disabled="busy || !m.available"
            @save="saveEfforts(m.id, $event)"
            @close="editing = ''"
          />
          <div v-if="edit === m.id && m.supports_effort" class="flex flex-wrap items-center gap-2">
            <select
              v-model="effort"
              aria-label="默认思考强度"
              :disabled="busy"
              class="curio-select h-8 max-w-full pl-2.5 text-xs"
            >
              <option :value="null">模型默认</option>
              <option v-for="o in sortEfforts(m.efforts)" :key="o.value" :value="o.value">
                {{ o.label }}
              </option>
            </select>
            <Button
              size="xs"
              :disabled="
                busy ||
                !m.available ||
                (effort !== null && !m.efforts.some((o) => o.value === effort))
              "
              @click="setDefault(m)"
              >确认保存</Button
            >
            <Button size="xs" variant="ghost" :disabled="busy" @click="edit = ''">取消</Button>
          </div>
          <div
            v-if="!paused && verify === m.id"
            class="space-y-2 rounded-md bg-[var(--bg-subtle)] p-2.5"
          >
            <p>
              {{
                verifyText && !read && !search
                  ? '会发一条简短测试消息（请回复 OK），确认这个模型能正常回答。'
                  : '会用一条普通的公开常识问题测试所选能力，不会读取你的任何对话或文件。'
              }}
            </p>
            <div class="flex flex-wrap gap-3">
              <label
                ><input v-model="read" type="checkbox" :disabled="!reader || checking" />
                读附件</label
              >
              <label
                ><input
                  v-model="search"
                  type="checkbox"
                  :disabled="!searchEnabled || checking || (verifyText && m.source === 'custom')"
                />
                联网搜索</label
              >
            </div>
            <p v-if="verifyText && m.source === 'custom'">自定义服务不支持官方联网搜索。</p>
            <p>同轮测试请勾选两项。模型没有调用工具时，已有能力记录会保留。</p>
            <p v-if="status" role="status" class="font-medium text-[var(--text-primary)]">
              {{ status }}
            </p>
            <Button
              size="xs"
              :disabled="busy || (!verifyText && !read && !search)"
              @click="check(m)"
              >开始测试</Button
            >
            <Button size="xs" variant="ghost" :disabled="checking" @click="verify = ''"
              >关闭</Button
            >
          </div>
        </ModelGroups>
      </ModelPages>
    </template>
  </section>
</template>

<style scoped>
@container (width < 500px) {
  .model-row {
    grid-template-columns: minmax(0, 1fr) 0 auto;
  }
  .model-actions {
    grid-column: 1 / -1;
    grid-row: 2;
  }
}
</style>
