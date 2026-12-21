<script setup lang="ts">
import { nextTick, onMounted, ref } from 'vue';
import Alert from '@/components/ui/Alert.vue';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import ConfirmDialog from './ConfirmDialog.vue';
import { isPublicDomain, maxPublicDomains } from '@/lib/publicDomains';
import { pushToast } from '@/lib/toast';
import { managePublicDomains, useSettingsStore } from '@/stores/settings';

const settings = useSettingsStore();
const domains = ref<string[]>();
const draft = ref('');
const editing = ref('');
const removing = ref('');
const busy = ref(false);
const error = ref('');
const form = ref<HTMLFormElement>();

function edit(name = '') {
  editing.value = draft.value = name;
  error.value = '';
  void nextTick(() => form.value?.querySelector('input')?.focus());
}

async function load() {
  busy.value = true;
  error.value = '';
  try {
    domains.value = (await managePublicDomains()).domains;
    editing.value = draft.value = '';
  } catch {
    error.value = '读取公网域名失败，请检查本机服务后重试。';
  } finally {
    busy.value = false;
  }
}
onMounted(load);

async function save(next: string[]) {
  if (!domains.value || busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    domains.value = (await managePublicDomains({ previous: domains.value, domains: next })).domains;
    if (!removing.value) {
      editing.value = '';
      draft.value = '';
    }
    pushToast('公网域名已保存', { variant: 'success' });
  } catch (err) {
    error.value = err instanceof Error ? err.message : '保存失败，请重试。';
  } finally {
    removing.value = '';
    busy.value = false;
  }
}

function submit() {
  const current = domains.value;
  if (!current || busy.value) return;
  const raw = draft.value.trim().replace(/^https:\/\/([^/]+)\/?$/i, '$1');
  const name = raw.toLowerCase();
  if (!/^\p{ASCII}+$/u.test(raw) || !isPublicDomain(name)) {
    error.value = '请填写完整域名（如 chat.example.com），不要包含 * 号、端口号或路径。';
  } else if (name !== editing.value && current.includes(name)) {
    error.value = '此域名已添加。';
  } else if (!editing.value && current.length >= maxPublicDomains) {
    error.value = `最多可添加 ${maxPublicDomains} 个域名。`;
  } else {
    void save(
      editing.value
        ? current.map((item) => (item === editing.value ? name : item))
        : [...current, name],
    );
  }
}
</script>

<template>
  <section class="space-y-5 pt-4">
    <div class="space-y-2 text-sm leading-relaxed text-[var(--text-secondary)]">
      <p>
        只添加归你所有、且已加了外层访问保护（如 Cloudflare Access）的域名。配置穿透隧道时请指向前端端口，保留原始域名并允许 WebSocket。
      </p>
      <p>保存后立即生效，只允许通过下面列出的域名访问。公网和局域网共用同一套对话数据。</p>
    </div>
    <Alert v-if="!settings.globalSettings.lan_access_enabled" variant="warning">
      远程访问目前是关闭的。你可以先保存域名，再去「局域网访问」里打开总开关。
    </Alert>
    <form v-if="domains" ref="form" class="space-y-2" @submit.prevent="submit">
      <label for="public-domain" class="block text-sm font-medium">{{
        editing ? '修改域名' : '添加域名'
      }}</label>
      <div class="flex flex-wrap items-center gap-2">
        <Input
          id="public-domain"
          v-model="draft"
          class="min-w-0 flex-1 basis-48"
          placeholder="chat.example.com"
          autocomplete="off"
          autocapitalize="none"
          :spellcheck="false"
          :disabled="busy"
          @input="error = ''"
        />
        <Button v-if="editing" variant="outline" :disabled="busy" @click="edit()">取消</Button>
        <Button type="submit" :disabled="busy || !draft.trim() || draft.trim() === editing">{{
          editing ? '保存修改' : '添加'
        }}</Button>
      </div>
    </form>
    <Alert v-if="error" variant="danger" class="items-center justify-between">
      {{ error }}
      <Button size="sm" variant="outline" :disabled="busy" @click="load">重新读取</Button>
    </Alert>
    <p v-if="!domains && busy" role="status">正在读取…</p>
    <p v-else-if="domains?.length === 0" class="text-sm text-[var(--text-muted)]">
      尚未添加公网域名
    </p>
    <ul v-else class="divide-y divide-[var(--border-default)]">
      <li v-for="name in domains" :key="name" class="flex flex-wrap items-center gap-2 py-3">
        <span class="min-w-0 flex-1 basis-44 break-all text-sm">{{ name }}</span>
        <div class="flex gap-1">
          <Button
            size="sm"
            variant="ghost"
            :aria-label="`修改 ${name}`"
            :disabled="busy || !!editing"
            @click="edit(name)"
            >修改</Button
          >
          <Button
            size="sm"
            variant="ghost"
            class="text-[var(--status-danger)]"
            :aria-label="`删除 ${name}`"
            :disabled="busy || !!editing"
            @click="removing = name"
            >删除</Button
          >
        </div>
      </li>
    </ul>
    <ConfirmDialog
      v-if="domains && removing"
      :open="true"
      title="删除公网域名？"
      :description="`删除后无法再通过 ${removing} 访问，当前通过该域名打开的页面也会断开。`"
      confirm-label="删除"
      :loading="busy"
      @update:open="removing = ''"
      @confirm="save(domains.filter((name) => name !== removing))"
    />
  </section>
</template>
