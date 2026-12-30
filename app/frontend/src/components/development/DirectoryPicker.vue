<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { ArrowUp, ArrowRight, Folder, FolderPlus, Check } from 'lucide-vue-next';
import Dialog from '@/components/ui/Dialog.vue';
import Button from '@/components/ui/Button.vue';
import { useDevelopment,childDirectory, problem, type DirectoryPage, type Notice} from '@/lib/development';
const {browse, createFolder} = useDevelopment();
import { useLatestRead } from '@/composables/useLatestRead';
import { interruptedRead } from '@/lib/readRecovery';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import ActionNotice from './ActionNotice.vue';

const props = defineProps<{
  initial?: string;
  bound?: boolean;
  busy?: boolean;
  bindingError?: Notice;
}>();
const emit = defineEmits<{ select: [path: string | null]; close: []; clearError: [] }>();
const path = ref(props.initial ?? '');
const selected = ref<DirectoryPage>();
const folder = ref<string>();
const { read, reading, cancel } = useLatestRead();
const creating = ref(false);
const locked = computed(() => props.busy || creating.value);
const error = ref<Notice>();
const valid = computed(() => !!selected.value && selected.value.path === path.value);

function reset() {
  cancel();
  error.value = undefined;
  emit('clearError');
}
function show(page: DirectoryPage) {
  selected.value = page;
  path.value = page.path;
  folder.value = undefined;
}
async function load(value: string, more = false) {
  if (locked.value || (more && !valid.value) || (reading.value && value === path.value)) return;
  const old = selected.value;
  path.value = value;
  reset();
  try {
    const offset = more ? (old?.next_offset ?? 0) : 0;
    const result = await read((signal) => browse(value, offset, signal));
    if (!result) return;
    if (more && old) result.entries = [...old.entries, ...result.entries];
    show(result);
  } catch (e) {
    error.value = problem(e);
  }
}
async function mkdir() {
  const name = folder.value;
  if (!name || !valid.value || reading.value || locked.value) return;
  const parent = path.value;
  reset();
  creating.value = true;
  try {
    show(await createFolder(parent, name));
  } catch (e) {
    // The server may have created it before the response was lost. Only read the result.
    if (interruptedRead(e) && !name.includes('/') && name !== '.' && name !== '..') {
      const child = childDirectory(parent, name);
      const result = await read((signal) => browse(child, 0, signal)).catch(() => undefined);
      if (result) return show(result);
    }
    error.value = problem(e, '尚未确认是否创建成功，请先查看当前目录。');
  } finally {
    creating.value = false;
  }
}
onMounted(() => load(path.value));
</script>

<template>
  <Dialog
    open
    title="选择工作目录"
    :description="'部署机 · ' + (selected?.environment || '文件系统')"
    max-width-class="max-w-xl"
    body-class="max-sm:flex max-sm:flex-col max-sm:pb-0"
    class="max-sm:fixed max-sm:inset-0 max-sm:max-h-dvh max-sm:rounded-none"
    :prevent-close="busy"
    @close="emit('close')"
  >
    <form class="flex items-center gap-1.5" @submit.prevent="load(path)">
      <button
        type="button"
        title="上一级"
        class="inline-flex size-8 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)] disabled:cursor-not-allowed disabled:opacity-45"
        :disabled="locked || !selected"
        @click="selected && load(selected.parent)"
      >
        <ArrowUp :size="17" :stroke-width="1.75" />
      </button>
      <input
        v-model="path"
        aria-label="部署机绝对路径"
        placeholder="输入绝对路径"
        class="curio-input h-9 w-0 flex-1 px-2.5 font-mono text-base sm:text-sm"
        :disabled="locked"
        @input="reset"
      />
      <button
        type="submit"
        title="打开目录"
        aria-label="打开目录"
        :disabled="locked"
        class="grid size-8 cursor-pointer place-items-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)] disabled:cursor-not-allowed disabled:opacity-45"
      >
        <PulseDots v-if="reading" class="text-[var(--accent-primary)]" />
        <ArrowRight v-else :size="17" :stroke-width="1.75" />
      </button>
      <button
        type="button"
        title="新建文件夹"
        :disabled="!valid || locked || reading"
        class="inline-flex size-8 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)] disabled:cursor-not-allowed disabled:opacity-45"
        @click="folder = folder === undefined ? '' : undefined"
      >
        <FolderPlus :size="18" :stroke-width="1.75" />
      </button>
    </form>
    <div v-if="selected?.drives?.length" class="mt-2 flex flex-wrap gap-1">
      <Button
        v-for="drive in selected.drives"
        :key="drive"
        size="sm"
        variant="ghost"
        :disabled="locked"
        @click="load(drive)"
        >{{ drive }}</Button
      >
    </div>
    <form v-if="folder !== undefined" class="mt-3 flex items-center gap-2" @submit.prevent="mkdir">
      <input
        v-model="folder"
        :disabled="locked"
        autofocus
        aria-label="文件夹名称"
        placeholder="文件夹名称"
        class="curio-input h-8 min-w-0 flex-1 px-2.5 text-sm"
        @input="reset"
      />
      <Button size="sm" :disabled="locked || reading || !folder || !valid" type="submit">
        <PulseDots v-if="creating" />新建并进入
      </Button>
    </form>
    <ActionNotice :notice="error || props.bindingError" class="my-2" />
    <div
      :key="selected?.path"
      class="mt-3 overflow-auto text-sm max-sm:min-h-0 max-sm:flex-1 sm:mb-3 sm:h-[42dvh]"
      :aria-busy="reading || creating"
      aria-label="部署机目录"
    >
      <div
        v-if="reading && !selected"
        role="status"
        aria-label="正在读取目录"
        class="space-y-5 px-3 py-4"
      >
        <ContentSkeleton
          v-for="width in ['w-2/5', 'w-3/5', 'w-1/3', 'w-1/2']"
          :key="width"
          shape="line"
          :class="width"
        />
      </div>
      <button
        v-for="item in selected?.entries"
        :key="item.name"
        :disabled="locked"
        class="flex w-full cursor-pointer items-center gap-2 rounded-[var(--radius-sm)] px-2 py-2.5 text-left transition-colors hover:bg-[var(--bg-subtle)]"
        @click="selected && load(childDirectory(selected.path, item.name))"
      >
        <Folder
          :size="17"
          :stroke-width="1.75"
          class="shrink-0 text-[var(--text-secondary)]"
        /><span class="break-all">{{ item.name }}</span>
      </button>
      <button
        v-if="selected?.next_offset"
        class="w-full py-2"
        :disabled="reading || locked || !valid"
        @click="load(path, true)"
      >
        显示更多
      </button>
      <p
        v-if="valid && !reading && !creating && !selected?.entries.length"
        class="p-3 text-center text-[var(--text-muted)]"
      >
        没有可显示的子目录，可以直接选择这里
      </p>
    </div>
    <p class="text-xs leading-5 text-[var(--text-secondary)] max-sm:hidden">
      Harness
      会直接修改部署机文件并运行程序，可访问执行账号有权限的其他目录，也可能将代码发送给所选服务。
    </p>
    <template #footer>
      <Button
        v-if="bound"
        class="mr-auto"
        variant="outline"
        size="sm"
        :disabled="locked"
        @click="emit('select', null)"
        >解除绑定</Button
      >
      <Button variant="outline" size="sm" :disabled="busy" @click="emit('close')">取消</Button>
      <Button size="sm" :disabled="!valid || reading || locked" @click="emit('select', path)"
        ><PulseDots v-if="busy" /><Check v-else :size="15" />选择此目录</Button
      >
    </template>
  </Dialog>
</template>
