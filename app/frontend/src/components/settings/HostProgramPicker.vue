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
const prefix = useId();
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
      <h4 class="font-medium">服务电脑上的程序 · {{ host.platform }}</h4>
      <Button size="sm" variant="outline" :disabled="disabled" @click="emit('discover')">
        检测本机程序
      </Button>
    </div>
    <p v-if="searched && !candidates.length" role="status" class="meta">
      未检测到可选程序，请手动填写路径。
    </p>
    <p v-else class="meta">检测后选择程序，或填写可信程序的绝对路径。自行更新后请重新检测。</p>
    <p v-if="host.runtime_available != null || dual" class="meta">
      {{
        host.runtime_available
          ? '已准备好远程安装所需的 Node 运行时。'
          : '检测时会尝试准备远程安装所需的 Node 运行时。'
      }}
    </p>
    <p v-for="path in host.suggestions" :key="path" class="meta break-all">
      迁移前的路径，仅供核对 · {{ path }}
    </p>
    <div v-for="{ item, label } in candidates" :key="item.candidate_id" class="record">
      <span class="break-all">{{ label }} {{ item.version }} · {{ item.path }}</span>
      <Button size="sm" variant="outline" :disabled="disabled" @click="emit('choose', item)"
        >选择</Button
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
        placeholder="程序的绝对路径"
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
