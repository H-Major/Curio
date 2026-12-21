<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue';
import { ArrowUp, SlidersHorizontal } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import EffortEditor from '@/components/modals/opencode/EffortEditor.vue';
import { harnessLabel } from '@/lib/harnessLabel';
import { sourceNames } from '@/lib/opencode';
import { pushToast } from '@/lib/toast';
import { verifyDsh, useSettingsStore, verifyAntigravity } from '@/stores/settings';
import type { HarnessPreferences, ModelCapability } from '@/types/api';
import ModelGroups from './ModelGroups.vue';

const props = defineProps<{
  harnessId?: string;
  editEfforts?: (id: string, efforts: string[] | null) => Promise<boolean>;
  verifyText?: boolean;
  verifyModel?: typeof verifyDsh;
  models: ModelCapability[];
  paused: boolean;
  reader: boolean;
  busy: boolean;
}>();
// Only the two original simulator panels omit harnessId.
const service = computed(() => props.harnessId ?? (props.verifyText ? 'dsh' : 'antigravity'));
const canVerify = computed(() => !props.harnessId || !!props.verifyModel);
const editing = ref('');
async function saveEfforts(id: string, options: string[] | null) {
  if (await props.editEfforts?.(id, options)) editing.value = '';
}
const emit = defineEmits<{ connect: []; refresh: [] }>();
const settings = useSettingsStore();
const prefs = computed<HarnessPreferences>(() => {
  const empty = { model: null, effort: null, hidden_models: [] };
  if (!props.harnessId)
    return settings.globalSettings.harness_preferences?.[service.value] ?? empty;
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
    m.supports_effort && (effort?.label ?? '请重新选择思考强度'),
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
  if (props.harnessId) return m.label;
  if (props.verifyText) return m.label.replace(' · ' + m.connection_label, '');
  const suffix = '（' + m.connection_label + ' · ';
  return m.label.split(suffix)[0];
}
function details(m: ModelCapability) {
  const together = (props.harnessId || props.verifyText) && m.read_search_available;
  return [
    m.native_id && m.native_id !== label(m) && m.native_id,
    m.supports_effort ? '支持调节思考强度（' + m.efforts.length + ' 档）' : '固定思考强度',
    together && '可同时读附件和联网搜索',
    !together && m.files?.readable_extensions?.length && '支持读附件',
    !together && m.search_available && '支持联网搜索',
  ]
    .filter(Boolean)
    .join(' · ');
}
function use(m: ModelCapability, blocking = false) {
  const list = [];
  const s = settings.globalSettings;
  if (prefs.value.model === m.id) list.push('默认模型');
  if (s.title_config?.harness_id === service.value && s.title_config.model === m.id)
    list.push('自动起标题');
  if (
    (!blocking || !props.harnessId) &&
    s.branch_summary?.harness_id === service.value &&
    s.branch_summary.model === m.id
  )
    list.push('长对话自动总结');
  return list.join('、');
}
async function patch(value: HarnessPreferences, visibility = false) {
  if (busy.value) return;
  try {
    if (props.harnessId) {
      const choice = value.model ? { model: value.model, effort: value.effort } : null;
      const change = visibility ? { hidden_models: value.hidden_models } : { default: choice };
      await settings.savePreferences({
        harness_preferences: { [props.harnessId]: change },
        ...(!visibility && choice && settings.needsFirstUseConfirmation
          ? { confirm_selection: { harness_id: props.harnessId, ...choice } }
          : {}),
      });
    } else await settings.patchGlobalSettings({ harness_preferences: { [service.value]: value } });
    edit.value = '';
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '保存模型设置失败', { variant: 'danger' });
  }
}
function toggle(m: ModelCapability) {
  const next = new Set(hidden.value);
  if (next.has(m.id)) next.delete(m.id);
  else if (use(m, true)) {
    pushToast('这个模型正用于「' + use(m, true) + '」，请先换掉或清空后再隐藏。', { variant: 'warning' });
    return;
  } else next.add(m.id);
  void patch({ ...prefs.value, hidden_models: [...next] }, true);
}
function setDefault(m: ModelCapability) {
  if (!m.available) return;
  if (m.supports_effort && !m.efforts.some((e) => e.value === effort.value)) return;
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
  const preferred = prefs.value.model === m.id ? prefs.value.effort : 'default';
  effort.value =
    m.efforts.find((option) => option.value === preferred)?.value ??
    (m.efforts.length === 1 ? m.efforts[0].value : null);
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
    !canVerify.value ||
    props.paused ||
    busy.value ||
    !m.available ||
    (!props.verifyText && !(read.value || search.value))
  )
    return;
  checking.value = true;
  status.value = '正在发送一条测试消息检查能力，请稍候…';
  try {
    const send = props.verifyModel ?? (props.verifyText ? verifyDsh : verifyAntigravity);
    const result = await send({
      model: m.id,
      read: read.value,
      search: search.value,
      confirmed: true,
    });
    const partial = (read.value && !result.read) || (search.value && !result.search);
    const combined = 'read_search' in result ? result.read_search : result.read && result.search;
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
    if (read.value && search.value && !combined) status.value += '暂不支持在同一轮里同时读附件和联网搜索。';
    if (partial) status.value += '未通过的能力将保持关闭。';
    if (!props.harnessId) await settings.refreshCapabilities();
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
        <p>
          已显示 {{ shown }} / {{ models.length }} ·
          {{
            harnessId
              ? '勾选的模型会出现在提问和「自动起标题」的选项里，隐藏不影响「长对话自动总结」。'
              : '勾选的模型会出现在提问、自动起标题和长对话总结的选项里。'
          }}
        </p>
        <p v-if="paused">远程调用已暂停，但你仍可以调整模型的显示和默认设置。</p>
        <p v-else-if="canVerify">
          如需使用读附件或联网搜索，请先点对应模型的「测试能力」。
          <span v-if="!reader">{{
            verifyModel ? '文档读取功能暂不可用，请联系管理员。' : '文档读取功能暂不可用，请检查「安全」设置。'
          }}</span>
          <span v-if="!searchEnabled">{{
            verifyModel ? '你已关闭联网搜索。' : '联网搜索已关闭。'
          }}</span>
        </p>
      </div>
      <ModelGroups
        v-slot="{ model: m }"
        :harness="harnessLabel(service)"
        :models="models"
        :hidden="hidden"
        :group-by="groupBy"
        :checking="checking"
      >
        <div
          class="model-row grid grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-x-2 gap-y-1"
        >
          <label
            :for="checkboxId + m.id"
            class="min-w-0 space-y-0.5 [overflow-wrap:anywhere]"
            :class="{ 'cursor-pointer': m.available && !busy }"
          >
            <span class="flex flex-wrap items-center gap-1.5">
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
              <span v-if="!m.available" class="text-xs text-[var(--status-warning)]">暂不可用</span>
            </span>
            <span class="block text-xs text-[var(--text-secondary)]">{{
              details(m)
            }}</span>
          </label>
          <div class="model-actions flex flex-wrap gap-1 empty:hidden">
            <Button
              v-if="editEfforts"
              size="xs"
              :variant="editing === m.id ? 'subtle' : 'ghost'"
              :disabled="busy || !m.available"
              :aria-label="'配置思考强度 ' + m.label"
              :aria-expanded="editing === m.id"
              @click="toggleEditor(m)"
              ><SlidersHorizontal :size="13" />思考强度</Button
            >
            <Button
              v-if="canVerify"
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
            class="max-w-full rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] p-1.5"
          >
            <option :value="null" disabled>选择思考强度</option>
            <option v-for="o in m.efforts" :key="o.value" :value="o.value">
              {{ o.label }}
            </option>
          </select>
          <Button
            size="xs"
            :disabled="busy || !m.available || !m.efforts.some((o) => o.value === effort)"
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
          <p>只开启测试通过的能力。如果想在同一轮提问里同时读附件和联网搜索，请两项一起勾选。</p>
          <p v-if="status" role="status" class="font-medium text-[var(--text-primary)]">
            {{ status }}
          </p>
          <Button size="xs" :disabled="busy || (!verifyText && !read && !search)" @click="check(m)"
            >开始测试</Button
          >
          <Button size="xs" variant="ghost" :disabled="checking" @click="verify = ''">关闭</Button>
        </div>
      </ModelGroups>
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
