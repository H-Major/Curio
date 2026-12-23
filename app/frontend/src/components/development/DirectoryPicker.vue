<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { ArrowUp, ArrowRight, Folder, FolderPlus, Check } from 'lucide-vue-next';
import Dialog from '@/components/ui/Dialog.vue';
import Button from '@/components/ui/Button.vue';
import { browse, problem, type DirectoryPage } from '@/api/development';

const props = defineProps<{
  initial?: string;
  bound?: boolean;
  busy?: boolean;
  bindingError?: string;
}>();
const emit = defineEmits<{ select: [path: string | null]; close: [] }>();
const path = ref(props.initial ?? '');
const selected = ref<DirectoryPage>();
const folder = ref<string>();
const loading = ref(false);
const error = ref('');
const valid = computed(() => !!selected.value && selected.value.path === path.value);
let version = 0;
async function load(value: string, more = false, name?: string) {
  const run = ++version;
  const old = selected.value;
  if (!more) path.value = value;
  error.value = '';
  loading.value = true;
  try {
    const result = await browse(value, more ? (old?.next_offset ?? 0) : 0, name);
    if (run !== version) return;
    if (more && old) result.entries = [...old.entries, ...result.entries];
    selected.value = result;
    path.value = result.path;
    folder.value = undefined;
  } catch (e) {
    if (run === version) error.value = problem(e);
  } finally {
    if (run === version) loading.value = false;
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
    class="max-sm:fixed max-sm:inset-0 max-sm:max-h-dvh max-sm:rounded-none"
    :prevent-close="busy"
    @close="emit('close')"
  >
    <form class="flex items-center gap-1.5" @submit.prevent="load(path)">
      <button
        type="button"
        title="上一级"
        class="p-1.5"
        :disabled="!selected"
        @click="selected && load(selected.parent)"
      >
        <ArrowUp :size="17" />
      </button>
      <input
        v-model="path"
        aria-label="部署机绝对路径"
        placeholder="输入绝对路径"
        class="w-0 flex-1 rounded-md border border-[var(--border-default)] bg-[var(--bg-canvas)] px-2 py-2 font-mono text-base sm:text-sm"
        @input="
          version++;
          loading = false;
        "
      />
      <button type="submit" title="打开目录" class="p-1.5"><ArrowRight :size="17" /></button>
      <button
        type="button"
        title="新建文件夹"
        :disabled="!valid"
        class="p-1.5"
        @click="folder = folder === undefined ? '' : undefined"
      >
        <FolderPlus :size="18" />
      </button>
    </form>
    <form
      v-if="folder !== undefined"
      class="mt-3 flex gap-2"
      @submit.prevent="folder && valid && load(path, false, folder)"
    >
      <input
        v-model="folder"
        autofocus
        aria-label="文件夹名称"
        placeholder="文件夹名称"
        class="min-w-0 flex-1 bg-transparent"
      />
      <Button size="sm" :disabled="loading || !folder || !valid" type="submit">新建并进入</Button>
    </form>
    <p
      v-if="error || props.bindingError"
      role="alert"
      class="my-2 text-sm text-[var(--status-danger)]"
    >
      {{ error || props.bindingError }}
    </p>
    <div
      :key="selected?.path"
      class="my-3 h-[42dvh] overflow-auto text-sm max-sm:h-[48dvh]"
      :aria-busy="loading"
    >
      <button
        v-for="item in selected?.entries"
        :key="item.name"
        class="flex w-full items-center gap-2 rounded-md px-2 py-2.5 text-left hover:bg-[var(--bg-subtle)]"
        @click="selected && load((selected.path === '/' ? '' : selected.path) + '/' + item.name)"
      >
        <Folder :size="17" class="shrink-0 text-[var(--text-secondary)]" /><span
          class="break-all"
          >{{ item.name }}</span
        >
      </button>
      <button
        v-if="selected?.next_offset"
        class="w-full py-2"
        :disabled="loading"
        @click="load(path, true)"
      >
        显示更多
      </button>
      <p
        v-if="valid && !loading && !selected?.entries.length"
        class="p-3 text-center text-[var(--text-muted)]"
      >
        没有子目录，可以直接选择这里
      </p>
    </div>
    <p class="text-xs leading-5 text-[var(--text-secondary)]">
      Harness 会直接修改部署机文件并运行程序，可访问执行账号有权限的其他目录，也可能将代码发送给所选服务。
    </p>
    <template #footer>
      <Button
        v-if="bound"
        class="mr-auto"
        variant="outline"
        size="sm"
        :disabled="busy"
        @click="emit('select', null)"
        >解除绑定</Button
      >
      <Button variant="outline" size="sm" :disabled="busy" @click="emit('close')">取消</Button>
      <Button size="sm" :disabled="!valid || loading || busy" @click="emit('select', path)"
        ><Check :size="15" />选择此目录</Button
      >
    </template>
  </Dialog>
</template>
