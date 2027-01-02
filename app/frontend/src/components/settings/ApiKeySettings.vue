<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import { Check, LoaderCircle, Ellipsis, RefreshCw, CircleAlert } from 'lucide-vue-next';
import { harnessLabel } from '@/lib/harnessLabel';
import KeyProviderPicker from './KeyProviderPicker.vue';
import ApiKeyInput from './ApiKeyInput.vue';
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
  providers,
  custom,
  protocol,
  address,
  destination,
  manual,
  modelId,
  modelError,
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
const host = computed(() => !custom.value && choice.value?.url && new URL(choice.value.url).hostname);
const form = ref<HTMLFormElement>();
const fixed = computed(() => actions.busy || !!retry.value.length);
const title = computed(
  () =>
    ({
      new: '配置 API Key',
      scope: '修改应用范围',
      replace: '更换 API Key',
      delete: '删除 API Key',
    })[mode.value],
);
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
          <KeyProviderPicker
            :providers="providers"
            :choice="choice"
            :readonly="!!original"
            :disabled="fixed"
            @choose="choose"
          />
        </div>
        <template v-if="custom">
          <div class="min-w-0 space-y-1.5">
            <label for="key-protocol" class="text-xs text-[var(--text-secondary)]">接口格式</label>
            <select
              id="key-protocol"
              v-model="protocol"
              class="curio-select h-10 w-full pl-3"
              :disabled="fixed"
            >
              <option value="openai_chat">OpenAI 兼容（Chat Completions）</option>
              <option value="anthropic_messages">Anthropic Messages</option>
            </select>
          </div>
          <div class="min-w-0 space-y-1.5">
            <label for="key-service-url" class="text-xs text-[var(--text-secondary)]"
              >服务地址（Base URL）</label
            >
            <Input
              id="key-service-url"
              v-model="address"
              type="url"
              class="h-10"
              required
              maxlength="2048"
              autocomplete="off"
              autocapitalize="off"
              :spellcheck="false"
              :placeholder="
                protocol === 'openai_chat'
                  ? 'https://api.example.org/v1'
                  : 'https://api.example.org'
              "
              :disabled="fixed"
            />
          </div>
        </template>
        <div class="min-w-0 space-y-1.5">
          <label for="managed-key" class="text-xs text-[var(--text-secondary)]">{{
            mode === 'replace' ? '新 API Key' : 'API Key'
          }}</label>
          <ApiKeyInput
            id="managed-key"
            :key="provider + mode"
            v-model="key"
            :readonly="mode !== 'new' && mode !== 'replace'"
            :suffix="original?.suffix"
            :disabled="fixed"
          />
        </div>
      </div>
      <p v-if="key && !/^[!-~]{1,8192}$/.test(key)" class="text-xs text-[var(--status-danger)]">
        请检查 Key 是否含空格、非英文符号或超过长度限制。
      </p>
      <div v-if="custom" class="space-y-2">
        <p v-if="address && !destination" class="text-xs text-[var(--status-danger)]">
          请填写公网 HTTPS 服务地址，不含密钥、查询参数或片段。
        </p>
        <p v-else-if="destination" class="meta break-all">对话请求地址 {{ destination }}</p>
        <p v-if="modelError" role="alert" class="text-xs text-[var(--status-danger)]">
          {{ modelError }}
        </p>
        <div class="flex flex-wrap items-center gap-2 text-xs">
          <label v-if="manual" for="key-model-id" class="text-[var(--text-secondary)]"
            >模型 ID</label
          >
          <span v-else class="text-[var(--text-secondary)]">配置时自动获取模型列表</span>
          <button
            type="button"
            class="cursor-pointer underline underline-offset-2"
            :disabled="fixed"
            @click="manual = !manual"
          >
            {{ manual ? '改为自动获取' : '手动填写模型 ID' }}
          </button>
        </div>
        <Input
          v-if="manual"
          id="key-model-id"
          v-model="modelId"
          class="h-10"
          placeholder="填写服务商提供的模型 ID"
          autocomplete="off"
          autocapitalize="off"
          :spellcheck="false"
          :disabled="fixed"
          required
        />
      </div>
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
        <div v-if="host" class="meta break-all">服务主机 {{ host }}</div>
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
            class="block text-xs text-[var(--text-primary)] hover:underline"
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
      <table v-else class="key-list w-full table-fixed text-left" aria-label="已配置的 API Key">
        <thead class="text-xs text-[var(--text-secondary)]">
          <tr>
            <th scope="col" class="w-1/3">供应商</th>
            <th scope="col" class="w-[clamp(5.5rem,25%,11rem)]">API Key</th>
            <th scope="col">已启用的 Harness</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="g in groups"
            :key="g.all[0].row.group"
            class="border-t border-[var(--border-default)]"
          >
            <td class="py-2 pr-2">
              <div class="flex items-center gap-2">
                <ProviderIcon :provider="g.provider" :base-url="g.all[0].row.base_url" />
                <span class="[overflow-wrap:anywhere]">{{
                  g.provider === 'custom' ? g.all[0].row.alias : name(g.provider)
                }}</span>
              </div>
            </td>
            <td class="font-mono whitespace-nowrap text-[var(--text-secondary)]">
              •••• {{ g.suffix }}
            </td>
            <td class="py-2">
              <div class="flex items-center justify-between">
                <div v-if="g.enabledHarnesses.size" class="flex min-w-0 flex-wrap">
                  <Button
                    v-for="h in g.enabledHarnesses"
                    :key="h"
                    variant="ghost"
                    size="icon"
                    :aria-label="harnessLabel(h)"
                    :title="harnessLabel(h)"
                    :disabled="fixed"
                    @click="showDetails(h)"
                  >
                    <HarnessIcon :harness="h" :size="18" />
                  </Button>
                </div>
                <span v-else class="px-2 text-[var(--text-secondary)]" title="未启用">
                  <span aria-hidden="true">—</span>
                  <span class="sr-only">未启用</span>
                </span>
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
            </td>
          </tr>
        </tbody>
      </table>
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
.key-list th {
  font-weight: 500;
  padding-bottom: 8px;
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
  background: var(--control-selected);
  border-color: var(--text-primary);
  color: var(--text-primary);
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
