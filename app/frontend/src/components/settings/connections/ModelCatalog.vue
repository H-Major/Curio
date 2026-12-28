<script setup lang="ts">
import { computed, ref, shallowReactive, useId, watch } from 'vue';
import { ArrowUp, Info, SlidersHorizontal } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import Tooltip from '@/components/ui/Tooltip.vue';
import EffortEditor from '@/components/modals/opencode/EffortEditor.vue';
import ModelEffortPicker from '@/components/workspace/ModelEffortPicker.vue';
import { ApiError } from '@/api/errors';
import { modelName } from '@/composables/useModelChoices';
import { harnessLabel } from '@/lib/harnessLabel';
import { pushToast } from '@/lib/toast';
import { useAuthStore } from '@/stores/auth';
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
const auth = useAuthStore();
const session = auth.view?.state === 'authenticated' ? auth.view.session.id : null;
const sameSession = () => auth.view?.state === 'authenticated' && auth.view.session.id === session;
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
const visibilityEdits = shallowReactive(new Map<string, boolean>());
const savingVisibility = ref(false);
function applyVisibility(hidden: Set<string>, edits: ReadonlyMap<string, boolean>) {
  for (const [id, visible] of edits) {
    if (visible) hidden.delete(id);
    else hidden.add(id);
  }
  return hidden;
}
const hidden = computed(() => applyVisibility(new Set(prefs.value.hidden_models), visibilityEdits));
const shown = computed(() => props.models.filter((m) => !hidden.value.has(m.id)).length);
const selected = computed(() => props.models.find((m) => m.id === prefs.value.model));
const verify = ref('');
const read = ref(false);
const search = ref(false);
const checking = ref(false);
const status = ref('');
const visibilityLocked = computed(
  () => props.busy || checking.value || (settings.isSavingSettings && !savingVisibility.value),
);
const controlsLocked = computed(() => visibilityLocked.value || savingVisibility.value);
const searchEnabled = computed(() => settings.globalSettings.search_enabled);

// Discard an obsolete confirmation instead of silently changing a billable test.
watch([() => props.reader, searchEnabled, checking], ([reader, enabled, sending]) => {
  if (props.verifyModel && !sending && ((read.value && !reader) || (search.value && !enabled)))
    verify.value = '';
});

function details(m: ModelCapability) {
  const together = m.read_search_available;
  const text = { unknown: '尚未使用', supported: '已支持', unsupported: '不支持' };
  const evidence = m.tool_evidence;
  return [
    m.native_id && m.native_id !== modelName(m) && m.native_id,
    m.supports_effort ? '支持调节思考强度（' + m.efforts.length + ' 档）' : '固定思考强度',
    evidence
      ? '读附件 ' + text[evidence.read]
      : m.files?.readable_extensions?.length && '支持读附件',
    evidence ? '联网搜索 ' + text[evidence.search] : m.search_available && '支持联网搜索',
    evidence ? '同时读附件和联网搜索 ' + text[evidence.read_search] : together && '可同时读附件和联网搜索',
    evidence && !m.search_available && evidence.search !== 'unsupported' && '当前连接不支持联网搜索',
    m.execution_available && '可执行工具',
    m.delegation_available && '可分派子任务',
  ]
    .filter(Boolean)
    .join('\n');
}
const protectedUses = computed(() => {
  const uses = new Map<string, string>();
  if (prefs.value.model) uses.set(prefs.value.model, '默认模型');
  const config = settings.globalSettings.configuration_model;
  if (config?.harness_id === service.value) {
    uses.set(config.model, uses.has(config.model) ? '默认模型、辅助配置模型' : '辅助配置模型');
  }
  return uses;
});
function use(m: ModelCapability) {
  const list = [protectedUses.value.get(m.id)];
  const s = settings.globalSettings;
  if (s.title_config?.harness_id === service.value && s.title_config.model === m.id)
    list.push('自动起标题');
  if (s.branch_summary?.harness_id === service.value && s.branch_summary.model === m.id)
    list.push('长对话自动总结');
  return list.filter(Boolean).join('、');
}
async function patch(value: HarnessPreferences) {
  if (controlsLocked.value) return;
  try {
    const choice = value.model ? { model: value.model, effort: value.effort } : null;
    await settings.savePreferences({
      harness_preferences: { [props.harnessId]: { default: choice } },
    });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '保存模型设置失败', { variant: 'danger' });
  }
}
async function saveVisibility() {
  if (savingVisibility.value) return;
  savingVisibility.value = true;
  const id = service.value;
  try {
    while (visibilityEdits.size && sameSession()) {
      if (auth.masked) throw new Error('连接中断，未能保存剩余的模型勾选。');
      const edits = new Map(visibilityEdits);
      const saved = new Set(settings.accountSettings?.harness_preferences[id]?.hidden_models);
      if ([...edits].some(([model, visible]) => saved.has(model) === visible)) {
        // Each write uses the latest confirmed settings and only this batch's changes.
        await settings.savePreferences({
          harness_preferences: {
            [id]: { hidden_models: [...applyVisibility(saved, edits)] },
          },
        });
      }
      for (const [model, visible] of edits) {
        if (visibilityEdits.get(model) === visible) visibilityEdits.delete(model);
      }
    }
  } catch (err) {
    if (sameSession()) {
      if (err instanceof ApiError && err.ambiguous) await settings.refreshSettings().catch(() => {});
      if (sameSession())
        pushToast(err instanceof Error ? err.message : '保存模型设置失败', { variant: 'danger' });
    }
  } finally {
    visibilityEdits.clear();
    savingVisibility.value = false;
  }
}
function setVisible(models: ModelCapability[], visible: boolean) {
  if (visibilityLocked.value) return;
  const current = hidden.value;
  for (const model of models) {
    if (!model.available || (!visible && protectedUses.value.has(model.id))) continue;
    if (current.has(model.id) === visible) visibilityEdits.set(model.id, visible);
  }
  if (visibilityEdits.size) void saveVisibility();
}
function toggle(m: ModelCapability, input: HTMLInputElement) {
  const visible = input.checked;
  const reason = protectedUses.value.get(m.id);
  if (!visible && reason) {
    pushToast('这个模型正用于「' + reason + '」，请先换掉或清空后再隐藏。', {
      variant: 'warning',
    });
  } else setVisible([m], visible);
  input.checked = !hidden.value.has(m.id);
}
function chooseDefault(id: string) {
  const model = props.models.find((m) => m.id === id);
  if (!model?.available || id === prefs.value.model) return;
  const preferred = model.default_effort === undefined ? 'default' : model.default_effort;
  const effort = model.supports_effort
    ? model.efforts.find((option) => option.value === preferred)?.value ?? null
    : null;
  void patch({ ...prefs.value, model: id, effort });
}
function chooseEffort(effort: string | null) {
  const model = selected.value;
  if (!model?.available || effort === prefs.value.effort) return;
  if (effort !== null && (!model.supports_effort || !model.efforts.some((o) => o.value === effort)))
    return;
  void patch({ ...prefs.value, effort });
}
function toggleEditor(m: ModelCapability) {
  verify.value = '';
  editing.value = editing.value === m.id ? '' : m.id;
}
function confirmCheck(m: ModelCapability) {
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
    controlsLocked.value ||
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
    if (read.value && search.value && !combined) status.value += '本次未确认能否同时读附件和联网搜索。';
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
      v-if="models.length || prefs.model"
      class="space-y-2 rounded-lg bg-[var(--bg-subtle)] px-3 py-2"
    >
      <div class="flex min-h-7 items-center justify-between gap-2">
        <h4 class="text-sm font-medium">默认模型</h4>
        <Button
          v-if="prefs.model"
          variant="ghost"
          size="xs"
          :disabled="controlsLocked"
          @click="patch({ ...prefs, model: null, effort: null })"
          >清空默认</Button
        >
      </div>
      <div
        class="grid min-w-0 items-center gap-2"
        :class="{
          '@min-[30rem]:grid-cols-[minmax(0,1fr)_10rem]': selected?.supports_effort || prefs.effort,
        }"
      >
        <ModelEffortPicker
          embedded
          :harness-id="service"
          :default-models="models"
          :model="prefs.model"
          :effort="prefs.effort"
          :disabled="controlsLocked"
          @update:model="chooseDefault"
          @update:effort="chooseEffort"
        />
      </div>
    </div>
    <div
      v-if="!models.length"
      class="space-y-2 rounded-lg border border-[var(--border-default)] p-3"
    >
      <p v-if="paused">程序暂不可用，远程设备暂时无法检测程序或测试模型。</p>
      <p v-else>还没有可用模型，请先在上方准备好程序并启用连接。</p>
      <Button size="sm" variant="subtle" @click="emit('connect')"
        >前往连接 <ArrowUp :size="13"
      /></Button>
    </div>
    <template v-else>
      <div class="space-y-1 text-xs leading-relaxed text-[var(--text-secondary)]">
        <p>新会话优先沿用本项目上次使用的模型和思考强度。项目里首次使用这个 Harness 时，才会用这里的默认值。</p>
        <p>
          {{ settings.harness(service)?.catalog?.next_cursor ? '已加载模型中' : '' }}已显示
          {{ shown }} / {{ models.length }} ·
          勾选的模型会出现在发送框里。取消勾选不影响自动起标题和长对话自动总结。
        </p>
        <p v-if="paused">远程调用已暂停，但你仍可以调整模型的显示和默认设置。</p>
        <p v-else-if="canVerify">
          可直接使用可用工具，也可以主动测试。
          <span v-if="!reader">文档读取功能暂不可用，请检查运行 Curio 的电脑环境。</span>
          <span v-if="!searchEnabled">你已关闭联网搜索。</span>
        </p>
      </div>
      <ModelPages v-slot="{ visible, loadRemaining, pending, loadingAll }" :harness-id="service">
        <ModelGroups
          v-slot="{ model: m }"
          :harness="harnessLabel(service)"
          :models="models.filter((row) => visible(row.id))"
          :hidden="hidden"
          :protected-uses="protectedUses"
          :group-by="groupBy"
          :checking="checking"
          :disabled="visibilityLocked || pending"
          :load-remaining="loadRemaining"
          @visibility="setVisible"
        >
          <div
            class="model-row grid grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-x-2 gap-y-1"
          >
            <div class="flex min-w-0 items-center gap-1">
              <label
                :for="checkboxId + m.id"
                class="flex min-w-0 flex-wrap items-center gap-1.5 [overflow-wrap:anywhere]"
                :class="{ 'cursor-pointer': m.available && !visibilityLocked && !loadingAll }"
              >
                <span
                  class="text-sm font-medium"
                  :class="{ 'text-[var(--text-secondary)]': hidden.has(m.id) }"
                  >{{ modelName(m) }}</span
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
                  :aria-label="modelName(m) + ' 详细信息'"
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
                :disabled="controlsLocked || !m.available"
                :aria-label="'配置思考强度 ' + modelName(m)"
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
                  paused || controlsLocked || !m.available || (!verifyText && !(reader || searchEnabled))
                "
                @click="verify === m.id ? (verify = '') : confirmCheck(m)"
                >{{ verifyText ? '测试模型' : '测试能力' }}</Button
              >
            </div>
            <label class="col-start-3 row-start-1 grid size-8 cursor-pointer place-items-center">
              <input
                :id="checkboxId + m.id"
                type="checkbox"
                class="size-4 cursor-pointer accent-[var(--accent-primary)] disabled:cursor-not-allowed"
                :checked="!hidden.has(m.id)"
                :disabled="visibilityLocked || loadingAll || !m.available"
                :aria-label="'显示 ' + modelName(m)"
                @change="toggle(m, $event.target as HTMLInputElement)"
              />
            </label>
          </div>
          <EffortEditor
            v-if="editing === m.id && editEfforts"
            :harness-id="harnessId"
            :model="m"
            :disabled="controlsLocked || !m.available"
            @save="saveEfforts(m.id, $event)"
            @close="editing = ''"
          />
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
              :disabled="controlsLocked || (!verifyText && !read && !search)"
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
