<script setup lang="ts">
import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue';
import { ArrowUpCircle, RefreshCw, Undo2 } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { localClient, supportsRemoteManagement } from '@/composables/useConnectionSettings';
import { manageVersions } from '@/stores/settings';
import { names, parts, programActions, programSources, size, versionMessages } from '@/lib/versions';
import type { Program, VersionAction, VersionSnapshot } from '@/types/versions';
import type { CodexState } from '@/types/codex';
import type { DshState } from '@/types/dsh';
import type { AntigravityState } from '@/types/antigravity';
import type { OpenCodeState } from '@/types/opencode';

const props = defineProps<{
  harness: Program;
  state: CodexState | OpenCodeState | AntigravityState | DshState;
  installing: boolean;
  disabled: boolean;
  controls?: HTMLElement;
}>();
const emit = defineEmits<{ refresh: []; blocked: [value: boolean] }>();
const info = ref<VersionSnapshot>();
const checking = ref(false);
const submitting = ref(false);
const message = ref('');
const confirm = ref('');
const locked = computed(
  () => props.disabled || props.installing || checking.value || submitting.value,
);
const current = computed(() => Object.values(info.value?.current ?? {}));
const revoked = computed(() => current.value.some((v) => v?.revoked));
const managed = computed(() => current.value.some((v) => v?.managed));
const external = computed(() => {
  const c = info.value?.current;
  if (c?.dsh && !c.dsh.managed)
    return c.dsh.source === 'desktop' ? 'DeepSeek Harness 桌面端' : 'DeepSeek Harness 程序';
  if (c?.antigravity && !c.antigravity.managed) return 'Antigravity 程序';
  if (c?.opencode && !c.opencode.managed) return 'OpenCode';
  if (c?.cli && !c.cli.managed) return 'Codex';
  return c?.adapter && !c.adapter.managed ? 'Codex 连接组件' : '';
});
const missing = computed(() =>
  'versions' in props.state
    ? !props.state.program &&
      !props.state.candidates.some((c) => c.source !== 'desktop') &&
      !revoked.value
    : 'program' in props.state
      ? props.state.installable || props.state.adapter.status !== 'ready'
      : ['OPENCODE_MISSING', 'OPENCODE_VERSION'].includes(props.state.error || ''),
);
const checked = computed(() => {
  const stamp = info.value?.last_success;
  return stamp
    ? new Date(stamp * 1000).toLocaleString('zh-CN', {
        month: 'numeric',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      })
    : '';
});
let active = false;
let pendingOpen = false;
let sequence = 0;

function accept(next: VersionSnapshot) {
  if (confirm.value !== next.update?.action_id) confirm.value = '';
  info.value = next;
  emit('blocked', revoked.value);
}

async function read() {
  if (!active || checking.value || submitting.value) return;
  const ticket = ++sequence;
  try {
    const next = await manageVersions(props.harness, { action: 'status' });
    if (active && ticket === sequence) accept(next);
  } catch {
    if (active && ticket === sequence) message.value = '暂时无法读取本机版本信息。';
  }
}

async function check(trigger: 'open' | 'manual') {
  if (!active || checking.value || submitting.value) return;
  const ticket = ++sequence;
  checking.value = true;
  message.value = '';
  try {
    const next = await manageVersions(props.harness, { action: 'check', data: { trigger } });
    if (active && ticket === sequence) {
      accept(next);
      const recommended =
        'versions' in props.state
          ? next.recommended[props.harness === 'dsh' ? 'dsh' : 'antigravity']
          : 'program' in props.state
            ? next.recommended.cli
            : next.recommended.opencode;
      const initial =
        'versions' in props.state
          ? props.state.versions.recommended[props.harness === 'dsh' ? 'dsh' : 'antigravity']
          : 'program' in props.state
            ? props.state.cli_version
            : props.state.install_version;
      const blockedChange =
        ('local' in props.state || 'versions' in props.state) &&
        revoked.value !== (props.state.error === 'VERSION_REVOKED');
      const changed =
        recommended !== undefined ? recommended !== initial : !!next.unavailable && !!initial;
      if (blockedChange || (missing.value && changed)) emit('refresh');
    }
  } catch {
    if (active && ticket === sequence) message.value = '暂时无法检查更新，请稍后重试。';
  } finally {
    if (ticket === sequence) checking.value = false;
  }
}

async function change(action: 'update' | 'rollback', target: VersionAction) {
  if (!active || locked.value) return;
  if (action === 'update' && !target.reversible && confirm.value !== target.action_id) {
    confirm.value = target.action_id;
    return;
  }
  const ticket = ++sequence;
  submitting.value = true;
  confirm.value = '';
  message.value = '';
  try {
    const next = await manageVersions(props.harness, {
      action,
      data: { action_id: target.action_id },
    });
    if (active && ticket === sequence) {
      accept(next);
      emit('refresh');
    }
  } catch (err) {
    if (active && ticket === sequence) {
      message.value = err instanceof Error ? err.message : '操作未完成，请刷新后重试。';
      submitting.value = false;
      await read();
      emit('refresh');
    }
  } finally {
    if (ticket === sequence) submitting.value = false;
  }
}

function onVisible() {
  if (!active || !pendingOpen || document.visibilityState === 'hidden') return;
  pendingOpen = false;
  void check('open');
}

function enter() {
  if (active || ('local' in props.state && !props.state.local)) return;
  if (!localClient() && !supportsRemoteManagement(props.harness)) return;
  active = true;
  pendingOpen = true;
  document.addEventListener('visibilitychange', onVisible);
  // Show verified local information while the metadata-only request is in flight.
  const ticket = ++sequence;
  void manageVersions(props.harness, { action: 'status' })
    .then((next) => {
      if (active && !info.value && ticket + 1 >= sequence) accept(next);
    })
    .catch(() => {});
  onVisible();
}

function leave() {
  active = false;
  sequence++;
  pendingOpen = false;
  checking.value = false;
  submitting.value = false;
  confirm.value = '';
  document.removeEventListener('visibilitychange', onVisible);
}

// State polling refreshes the local view only, including tasks started in a second window.
watch(
  () => props.state,
  () => {
    if (!props.installing) void read();
  },
);
onMounted(enter);
onActivated(enter);
onDeactivated(leave);
onBeforeUnmount(leave);
</script>

<template>
  <div
    class="min-w-0 space-y-2 border-t border-[var(--border-default)] pt-3 text-xs leading-relaxed"
    data-testid="program-versions"
  >
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="space-y-0.5">
        <h4 class="font-medium text-[var(--text-primary)]">版本更新</h4>
        <p v-if="checked" class="text-[var(--text-muted)]">上次检查成功 {{ checked }}</p>
        <p v-else class="text-[var(--text-muted)]">只检查有没有新版本，不会自动安装</p>
      </div>
      <Button size="xs" variant="outline" :disabled="locked" @click="check('manual')">
        <RefreshCw :size="13" :class="checking ? 'motion-safe:animate-spin' : ''" />
        {{ checking ? '检查中…' : '检查更新' }}
      </Button>
    </div>
    <p v-if="message" role="alert" class="text-[var(--status-warning)]">{{ message }}</p>
    <template v-if="info">
      <p v-if="info.check_error && !message" role="status" class="text-[var(--status-warning)]">
        暂时无法检查更新。{{
          info.check_error === 'VERSION_NETWORK'
            ? (harness === 'antigravity' || harness === 'dsh') && !info.unavailable
              ? '仍可使用本机已验证的版本信息。'
              : '请稍后重试。'
            : versionMessages[info.check_error]
        }}
      </p>
      <p
        v-if="
          info.unavailable &&
          info.unavailable !== info.check_error &&
          !(
            (harness === 'antigravity' || harness === 'dsh') &&
            info.unavailable === 'VERSION_UNSUPPORTED'
          )
        "
        role="alert"
        class="text-[var(--status-warning)]"
      >
        {{ versionMessages[info.unavailable] }}
      </p>
      <template v-for="(part, key) in info.current" :key="key">
        <p v-if="part?.revoked" role="alert" class="text-[var(--status-danger)]">
          {{ parts[key] }} {{ part.version }} 已停用。{{ part.revoked }}
          {{ info.rollback ? '可回退到上一个版本。' : '请更新或指定其他可用程序。' }}
        </p>
      </template>
      <p
        v-if="info.current.opencode?.source === 'desktop' || info.current.dsh?.source === 'desktop'"
        class="text-[var(--text-secondary)]"
      >
        内置程序随 {{ harness === 'dsh' ? 'DeepSeek Harness' : 'OpenCode' }} 桌面端更新。
      </p>
      <p v-else-if="external" class="text-[var(--text-secondary)]">
        {{ external }} {{ programSources.host }}，请按你原来的方式更新。
      </p>
      <p v-if="managed && !external && !revoked" class="text-[var(--text-secondary)]">
        {{ programSources.managed }}
        <template v-if="!info.unavailable && info.update_error">
          · {{ versionMessages[info.update_error] }}</template
        >
        <template v-else-if="!info.update && !missing && names(info.recommended)">
          · 推荐版本 {{ names(info.recommended) }}</template
        >
      </p>
      <p v-if="missing && !info.unavailable && !installing" class="text-[var(--text-secondary)]">
        <template v-if="info.recommended.antigravity || info.recommended.dsh"
          >推荐版本 {{ names(info.recommended) }}。</template
        >
        <template v-if="'desktop_candidate' in state && state.desktop_candidate"
          >如果单独安装命令行版，</template
        >
        <template v-if="info.download_size">需下载约 {{ size(info.download_size) }}。</template>
        <template v-else-if="names(info.recommended)">将直接复用本地已下载的文件。</template>
        {{
          info.fallback_count
            ? '如果主版本不可用，会自动改用备选版本。'
            : ''
        }}
      </p>
      <p
        v-if="!info.mirror && !info.unavailable && (missing || info.update)"
        class="text-[var(--text-muted)]"
      >
        暂无可用的国内镜像，将从官方源下载。
      </p>
      <p v-if="controls" class="text-[var(--text-muted)]">可在下方「高级设置」里管理 Codex 连接组件。</p>
      <Teleport :to="controls || 'body'" :disabled="!controls">
        <div v-if="!installing" class="space-y-2">
          <p v-if="controls && !info.update" class="text-[var(--text-secondary)]">
            Codex 连接组件 {{ programSources.managed }}{{
              info.recommended.adapter ? '，推荐版本 ' + info.recommended.adapter : ''
            }}。
          </p>
          <div
            v-if="info.update"
            class="space-y-2 rounded-[var(--radius-md)] bg-[var(--bg-subtle)] p-2.5"
          >
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="space-y-1">
                <p class="font-medium">推荐版本 {{ names(info.update.versions) }}</p>
                <p class="text-[var(--text-secondary)]">
                  {{
                    info.update.download_size
                      ? '需下载约 ' + size(info.update.download_size)
                      : '使用本机文件'
                  }}
                  · {{ info.update.reversible ? '更新后可回退到当前版本' : '更新后无法回退到当前版本' }}
                </p>
              </div>
              <Button
                v-if="!confirm"
                size="sm"
                :disabled="locked"
                @click="change('update', info.update)"
              >
                <ArrowUpCircle :size="14" />{{ programActions['versions/update'] }}
              </Button>
            </div>
            <div v-if="confirm" class="space-y-2">
              <p role="alert" class="text-[var(--status-warning)]">
                {{
                  revoked
                    ? '当前版本已停用，更新后不能再切回旧版。'
                    : '升级后生成的数据可能无法再切回当前旧版本。'
                }}
              </p>
              <div class="flex flex-wrap justify-end gap-2">
                <Button size="xs" variant="outline" @click="confirm = ''">取消</Button>
                <Button size="xs" :disabled="locked" @click="change('update', info.update)"
                  >确认更新</Button
                >
              </div>
            </div>
            <slot v-if="info.update.download_size" name="line" />
          </div>
          <div v-if="info.rollback" class="flex flex-wrap items-center justify-between gap-2">
            <span class="text-[var(--text-secondary)]"
              >上一个版本 {{ names(info.rollback.versions) }}</span
            >
            <Button
              size="xs"
              variant="outline"
              :disabled="locked || !!confirm"
              @click="change('rollback', info.rollback)"
            >
              <Undo2 :size="13" />{{ programActions['versions/rollback'] }}
            </Button>
          </div>
          <p
            v-else-if="managed && info.rollback_error && !info.unavailable"
            class="text-[var(--text-muted)]"
          >
            {{ versionMessages[info.rollback_error] }}
          </p>
        </div>
      </Teleport>
    </template>
  </div>
</template>
