<script setup lang="ts">
import { ref } from 'vue';
import { Check, Copy, Terminal } from 'lucide-vue-next';
import { copyToClipboard } from '@/lib/utils';

import linux from './linux.svg';
import windows from './windows11.svg';
import apple from './apple.svg';

const platforms = [
  {
    name: 'Linux / WSL2',
    icon: linux,
    shell: 'Bash',
    commands: './scripts/linux/setup.sh\n./scripts/linux/dev.sh',
  },
  {
    name: 'Windows',
    icon: windows,
    shell: 'PowerShell',
    commands: '.\\scripts\\windows\\setup.ps1\n.\\scripts\\windows\\dev.ps1',
  },
  {
    name: 'macOS',
    icon: apple,
    shell: 'Bash',
    commands: './scripts/macos/setup.sh\n./scripts/macos/dev.sh',
  },
];
const platform = ref(platforms[0]);
const feedback = ref('');
async function copy() {
  const selected = platform.value;
  const copied = await copyToClipboard(selected.commands).catch(() => false);
  if (selected === platform.value) feedback.value = copied ? '已复制' : '请手动复制';
}
</script>

<template>
  <div class="mt-7">
    <div
      role="group"
      aria-label="选择部署平台"
      class="flex justify-between sm:justify-start sm:gap-8"
    >
      <button
        v-for="item in platforms"
        :key="item.name"
        :aria-pressed="platform.name === item.name"
        class="flex flex-col items-center justify-center gap-2 py-3 sm:flex-row min-h-11 cursor-pointer border-b-2 border-transparent text-sm text-zinc-400 hover:text-white aria-pressed:border-blue-300 aria-pressed:text-white sm:text-base"
        @click="
          platform = item;
          feedback = '';
        "
      >
        <img :src="item.icon" alt="" class="size-5 invert" width="20" height="20" /> {{ item.name }}
      </button>
    </div>
    <div class="mt-4 rounded-xl border border-white/10 bg-white/5 px-4 pb-4">
      <div class="flex items-center justify-between text-sm text-zinc-400">
        <span class="flex items-center gap-2"><Terminal :size="16" />{{ platform.shell }}</span>
        <button
          class="flex min-h-11 cursor-pointer items-center gap-2 hover:text-white"
          aria-live="polite"
          @click="copy"
        >
          <Check v-if="feedback === '已复制'" :size="15" /><Copy v-else :size="15" />{{
            feedback || '复制命令'
          }}
        </button>
      </div>
      <pre class="overflow-x-auto text-sm leading-6"><code>{{ platform.commands }}</code></pre>
    </div>
  </div>
</template>
