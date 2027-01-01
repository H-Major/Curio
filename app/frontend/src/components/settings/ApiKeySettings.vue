<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import {
  Check,
  ChevronDown,
  Eye,
  EyeOff,
  LoaderCircle,
  Ellipsis,
  RefreshCw,
  CircleAlert,
} from 'lucide-vue-next';
import { harnessLabel } from '@/lib/harnessLabel';
import Input from '@/components/ui/Input.vue';
import Button from '@/components/ui/Button.vue';
import DropdownMenu from '@/components/ui/DropdownMenu.vue';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import ProviderIcon from './KeyProviderIcon.vue';
import AccountHarnessPanel from './AccountHarnessPanel.vue';
import { useSettingsStore } from '@/stores/settings';
import AccountActions from './AccountActions.vue';
import { useApiKeys } from './useApiKeys';

defineEmits<{ 'open-harness': [id: string] }>();
const {
  page,
  detail,
  refresh,
  scoped,
  standalone,
  pinned,
  actions,
  provider,
  key,
  mode,
  selected,
  original,
  progress,
  retry,
  choice,
  groups,
  name,
  reason,
  revise,
  choose,
  edit,
  toggle,
  blocked,
  submit,
  remove,
  source,
} = useApiKeys();
const settings = useSettingsStore();
const available = computed(() =>
  [...settings.registered.keys()].filter((h) => page.value?.harnesses[h]),
);
const details = ref<HTMLElement>();
function showDetails(h: string) {
  detail.value = h;
  void nextTick(() => details.value?.scrollIntoView?.({ block: 'nearest' }));
}
const host = computed(() => choice.value && new URL(choice.value.url).hostname);
const visible = ref(false);
const search = ref('');
const filter = ref<HTMLInputElement>();
const form = ref<HTMLFormElement>();
const fixed = computed(() => actions.busy || !!retry.value.length);
const choices = computed(
  () =>
    page.value?.providers.filter((p) =>
      (p.name + ' ' + p.id).toLowerCase().includes(search.value.trim().toLowerCase()),
    ) ?? [],
);
const title = computed(
  () =>
    ({
      new: '配置 API Key',
      scope: '修改应用范围',
      replace: '更换 API Key',
      delete: '删除 API Key',
    })[mode.value],
);
function opening() {
  search.value = '';
  void nextTick(() => filter.value?.focus());
}
watch([provider, mode], () => {
  visible.value = false;
});
watch(
  original,
  (g) => {
    if (g && mode.value !== 'delete') form.value?.scrollIntoView?.({ block: 'nearest' });
  },
  { flush: 'post' },
);
</script>

<template>
  <AccountActions :actions="actions" compact>
    <form ref="form" class="key-form space-y-4" @submit.prevent="submit">
      <h3 class="font-semibold">{{ title }}</h3>
      <div class="fields">
        <div class="min-w-0 space-y-1.5">
          <span class="text-xs text-[var(--text-secondary)]">供应商</span>
          <DropdownMenu
            wrapper-class="w-full"
            class="w-full min-w-0"
            :disabled="fixed || !!original"
            @opening="opening"
          >
            <template #trigger="{ open }">
              <button
                type="button"
                aria-label="选择供应商"
                aria-haspopup="menu"
                :aria-expanded="open"
                :disabled="fixed || !!original"
                class="curio-input flex h-10 w-full items-center gap-2 px-2 text-left"
              >
                <ProviderIcon v-if="choice" :provider="choice.id" :name="choice.name" />
                <span class="min-w-0 flex-1 truncate">{{ choice?.name ?? '请选择供应商' }}</span>
                <ChevronDown v-if="!original" :size="15" />
              </button>
            </template>
            <template #default="{ close }">
              <input
                ref="filter"
                v-model="search"
                aria-label="搜索供应商"
                placeholder="搜索供应商"
                class="curio-input mb-1 h-9 w-full px-2"
                @keydown.enter.prevent="choices[0] && (choose(choices[0].id), close())"
                @keydown.esc.stop="close"
              />
              <div class="max-h-[min(54dvh,420px)] overflow-y-auto">
                <button
                  v-for="p in choices"
                  :key="p.id"
                  type="button"
                  role="menuitem"
                  class="menu-row"
                  @click="
                    choose(p.id);
                    close();
                  "
                >
                  <ProviderIcon :provider="p.id" :name="p.name" />{{ p.name
                  }}<Check v-if="p.id === provider" :size="14" />
                </button>
                <p v-if="!choices.length" class="meta p-2">没有匹配的供应商</p>
              </div>
            </template>
          </DropdownMenu>
        </div>
        <div class="min-w-0 space-y-1.5">
          <label for="managed-key" class="text-xs text-[var(--text-secondary)]">{{
            mode === 'replace' ? '新 API Key' : 'API Key'
          }}</label>
          <div class="relative">
            <Input
              v-if="mode === 'new' || mode === 'replace'"
              id="managed-key"
              v-model="key"
              class="h-10 pr-11"
              :type="visible ? 'text' : 'password'"
              placeholder="请输入 API Key"
              autocomplete="off"
              autocapitalize="off"
              :spellcheck="false"
              :disabled="fixed"
            />
            <Input
              v-else
              id="managed-key"
              class="h-10"
              :model-value="'•••• ' + original?.suffix"
              readonly
            />
            <button
              v-if="mode === 'new' || mode === 'replace'"
              type="button"
              class="absolute inset-y-0 right-0 grid w-10 place-items-center text-[var(--text-secondary)]"
              :aria-label="visible ? '隐藏 API Key' : '显示 API Key'"
              @click="visible = !visible"
            >
              <component :is="visible ? EyeOff : Eye" :size="16" />
            </button>
          </div>
        </div>
      </div>
      <p v-if="key && !/^[!-~]{1,8192}$/.test(key)" class="text-xs text-[var(--status-danger)]">
        请检查 Key 是否含空格、非英文符号或超过长度限制。
      </p>
      <fieldset v-if="choice" class="min-w-0 space-y-2">
        <legend class="text-xs text-[var(--text-secondary)]">应用到</legend>
        <div class="flex flex-wrap gap-2">
          <template v-for="h in choice.targets" :key="h">
            <button
              v-if="!['replace', 'delete'].includes(mode) || original?.entries[h]"
              type="button"
              class="target"
              :aria-pressed="selected.includes(h)"
              :disabled="
                fixed ||
                pinned(h) ||
                mode === 'replace' ||
                mode === 'delete' ||
                (!!reason(h) && !original?.entries[h])
              "
              @click="toggle(h)"
            >
              <HarnessIcon :harness="h" :size="16" />{{
                h === 'dsh' ? 'DeepSeek' : harnessLabel(h)
              }}
              <LoaderCircle v-if="progress[h] === 'pending'" :size="14" class="animate-spin" />
              <CircleAlert
                v-else-if="progress[h] && progress[h] !== 'ok'"
                :size="14"
                class="text-[var(--status-danger)]"
              />
              <Check
                v-else
                :size="14"
                :class="{ invisible: !selected.includes(h) && progress[h] !== 'ok' }"
              />
            </button>
          </template>
        </div>
        <div class="meta break-all">服务主机 {{ host }}</div>
        <p v-if="provider.startsWith('opencode')" class="meta">
          OpenCode 使用工作区 Key，模型按 Go 或 Zen 标明来源。DeepSeek 使用所选套餐。
        </p>
        <p v-if="provider.includes('coding-plan')" class="meta">
          请使用对应地区的 Coding Plan 专用 Key。
        </p>
        <template v-for="h in choice.targets" :key="h">
          <button
            v-if="reason(h) || (progress[h] && !['pending', 'ok'].includes(progress[h]))"
            type="button"
            class="block text-xs text-[var(--accent-primary)] hover:underline"
            :disabled="actions.busy"
            @click="
              original?.entries[h]?.enabled === false || (progress[h] && !reason(h))
                ? showDetails(h)
                : $emit('open-harness', h)
            "
          >
            {{ harnessLabel(h) }} · {{ reason(h) || '查看设置' }} ↗
          </button>
          <p
            v-if="progress[h] && !['pending', 'ok'].includes(progress[h])"
            role="alert"
            class="text-xs text-[var(--status-danger)]"
          >
            {{ harnessLabel(h) }} · {{ progress[h] }}
          </p>
          <p v-else-if="progress[h] === 'ok'" role="status" class="meta">
            {{ harnessLabel(h) }} · 已完成
          </p>
        </template>
        <p v-if="mode === 'scope' && !source" class="meta">
          请先启用一条已有连接，再添加其他 Harness。
        </p>
      </fieldset>
      <div class="flex items-center justify-end gap-2">
        <Button
          v-if="original || retry.length"
          variant="ghost"
          :disabled="actions.busy"
          @click="revise"
          >{{ retry.length ? (mode === 'new' ? '返回编辑' : '结束') : '取消' }}</Button
        >
        <Button type="submit" :disabled="blocked"
          ><LoaderCircle v-if="actions.busy" class="animate-spin" :size="15" />{{
            actions.busy ? '处理中…' : retry.length ? '重试失败项' : original ? '保存' : '配置'
          }}</Button
        >
      </div>
    </form>
    <section class="pt-3">
      <div class="mb-3 flex items-center justify-between gap-2">
        <h3 class="font-semibold">已配置的 API Key</h3>
        <Button variant="ghost" size="sm" :disabled="fixed" @click="refresh"
          ><RefreshCw :size="14" />刷新来源</Button
        >
      </div>
      <p v-if="!groups.length" class="meta">暂无已配置的 API Key</p>
      <div
        v-for="g in groups"
        :key="Object.values(g.entries)[0].group"
        class="flex items-center gap-3 border-t border-[var(--border-default)] py-3"
      >
        <ProviderIcon :provider="g.provider" :name="name(g.provider)" />
        <div class="min-w-0 flex-1">
          <div class="flex flex-wrap gap-x-2">
            {{ g.provider === 'custom' ? g.all[0].row.alias : name(g.provider) }}
            <span class="font-mono text-[var(--text-secondary)]">•••• {{ g.suffix }}</span>
          </div>
          <div class="meta flex flex-wrap gap-x-3">
            <button
              v-for="{ h, row } in g.all"
              :key="h + row.id"
              type="button"
              class="inline-flex items-center gap-1 hover:underline"
              :disabled="fixed"
              @click="showDetails(h)"
            >
              <HarnessIcon :harness="h" :size="13" />{{ harnessLabel(h)
              }}{{ row.origin ? ' · 自动同步本机' : '' }}{{ row.enabled ? '' : '（已停用）' }}
            </button>
          </div>
        </div>
        <DropdownMenu align="right" side="top" :disabled="fixed">
          <template #trigger
            ><Button
              variant="ghost"
              size="icon"
              :aria-label="'管理 ' + name(g.provider)"
              :disabled="fixed"
              ><Ellipsis :size="18" /></Button
          ></template>
          <template #default="{ close }">
            <button
              v-for="(_, h) in g.entries"
              :key="h"
              type="button"
              class="menu-row"
              @click="
                close();
                showDetails(h);
              "
            >
              {{ harnessLabel(h) }} 连接详情
            </button>
            <button
              v-if="scoped(g)"
              type="button"
              class="menu-row"
              @click="
                close();
                edit(g, 'scope');
              "
            >
              修改应用范围
            </button>
            <button
              v-if="standalone(g)"
              type="button"
              class="menu-row"
              @click="
                close();
                edit(g, 'replace');
              "
            >
              更换 API Key
            </button>
            <button
              v-if="standalone(g)"
              type="button"
              class="menu-row text-[var(--status-danger)]"
              @click="
                close();
                remove(g);
              "
            >
              删除 API Key
            </button>
          </template>
        </DropdownMenu>
      </div>
    </section>
    <section ref="details" class="space-y-3 border-t border-[var(--border-default)] pt-4">
      <h3 class="font-semibold">连接详情与自定义服务</h3>
      <div class="flex flex-wrap gap-2">
        <Button
          v-for="h in available"
          :key="h"
          size="sm"
          :variant="detail === h ? 'subtle' : 'outline'"
          :aria-expanded="detail === h"
          :disabled="fixed"
          @click="detail = detail === h ? '' : h"
          ><HarnessIcon :harness="h" :size="15" />{{ harnessLabel(h) }}</Button
        >
      </div>
      <AccountHarnessPanel
        v-if="detail && available.includes(detail)"
        :key="detail"
        :harness-id="detail"
        keys-only
        @changed="actions.sync()"
      />
    </section>
  </AccountActions>
</template>

<style scoped>
.key-form {
  container-type: inline-size;
}
.fields {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 3fr);
  gap: 12px;
}
.menu-row,
.target {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  border-radius: var(--radius-md);
  padding: 8px 10px;
}
.menu-row {
  width: 100%;
  text-align: left;
}
.menu-row:hover,
.target:hover:not(:disabled) {
  background: var(--bg-subtle);
}
.target {
  border: 1px solid var(--border-default);
  font-size: 13px;
}
.target[aria-pressed='true'] {
  background: var(--accent-primary-soft);
  border-color: var(--accent-primary);
  color: var(--accent-primary);
}
.target:disabled {
  cursor: default;
}
.target:disabled[aria-pressed='false'] {
  opacity: 0.55;
}
@container (width < 480px) {
  .fields {
    grid-template-columns: 1fr;
  }
  .target {
    font-size: 12px;
    gap: 4px;
    padding-inline: 6px;
  }
}
</style>
