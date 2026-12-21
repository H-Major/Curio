<script setup lang="ts">
import { computed, useId } from 'vue';
import type { HostProgram } from '@/composables/usePrograms';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';

type PathField = 'path' | 'adapter_path';
const props = defineProps<{
  host: HostProgram;
  fields: { field: PathField; key: string; label: string }[];
  dual: boolean;
  disabled: boolean;
  searched: boolean;
}>();
const paths = defineModel<Record<PathField, string>>({ required: true });
const emit = defineEmits<{
  discover: [];
  choose: [candidate: HostProgram['candidates'][number]];
  pin: [field: PathField, clear?: boolean];
  detachBoth: [];
}>();
const platformNames: Record<string, string> = {
  linux: 'Linux',
  wsl2: 'Linux (WSL2)',
  darwin: 'macOS',
  macos: 'macOS',
  win32: 'Windows',
  windows: 'Windows',
};
const prefix = useId();
const platformLabel = computed(() => platformNames[props.host.platform] ?? props.host.platform);
const candidates = computed(() =>
  props.host.candidates.flatMap((item) => {
    const field = props.fields.find((f) => f.key === item.component);
    return field ? [{ item, label: field.label }] : [];
  }),
);
</script>

<template>
  <div class="space-y-3 rounded-lg bg-[var(--bg-subtle)] p-3">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h4 class="font-medium">本机已安装的程序 · {{ platformLabel }}</h4>
      <Button size="sm" variant="outline" :disabled="disabled" @click="emit('discover')">
        检测本机程序
      </Button>
    </div>
    <p v-if="searched && !candidates.length" role="status" class="meta">
      没有自动找到可用程序，你可以手动填写程序路径。
    </p>
    <p v-else class="meta">点「检测本机程序」自动查找，或手动填写程序文件的完整路径。自行更新后请重新检测。</p>
    <p v-if="host.runtime_available != null || dual" class="meta">
      {{
        host.runtime_available
          ? 'Node 运行环境已就绪，支持远程一键安装。'
          : '点击检测时，会顺便准备远程安装需要的 Node 运行环境。'
      }}
    </p>
    <p v-for="path in host.suggestions" :key="path" class="meta break-all">
      之前使用过的路径（仅供参考）：{{ path }}
    </p>
    <div v-for="{ item, label } in candidates" :key="item.candidate_id" class="record">
      <span class="break-all">{{ label }} {{ item.version }} · {{ item.path }}</span>
      <Button size="sm" variant="outline" :disabled="disabled" @click="emit('choose', item)"
        >使用</Button
      >
    </div>
    <form
      v-for="{ field, label } in fields"
      :key="field"
      class="flex flex-wrap items-center gap-2"
      @submit.prevent="emit('pin', field)"
    >
      <label :for="prefix + field" class="min-w-20">{{ label }} 路径</label>
      <Input
        :id="prefix + field"
        v-model="paths[field]"
        class="min-w-0 flex-1 basis-56"
        placeholder="填写程序文件的完整路径"
        autocomplete="off"
        autocapitalize="none"
        :spellcheck="false"
        :disabled="disabled"
      />
      <div class="controls">
        <Button type="submit" size="sm" :disabled="disabled || !paths[field].trim()"
          >确认路径</Button
        >
        <Button
          v-if="host[field]"
          size="sm"
          variant="destructiveOutline"
          :disabled="disabled"
          @click="emit('pin', field, true)"
          >解除关联</Button
        >
      </div>
    </form>
    <Button
      v-if="dual && host.path && host.adapter_path"
      size="sm"
      variant="destructiveOutline"
      :disabled="disabled"
      @click="emit('detachBoth')"
      >同时解除两项关联</Button
    >
  </div>
</template>
