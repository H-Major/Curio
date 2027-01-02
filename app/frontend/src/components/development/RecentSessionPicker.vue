<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { computed, ref } from 'vue';
import { Check, ChevronDown } from 'lucide-vue-next';
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import { useDevicePreferences } from '@/lib/devicePreferences';
import { useLayer } from '@/remote/controller';

const tr = useDisplayText();

const props = defineProps<{ disabled: boolean }>();
const emit = defineEmits<{ select: [count: number] }>();
const layer = useLayer();
const device = useDevicePreferences();
const key = 'curio.sessionImport.recentCount';
const presets = [5, 10, 20, 50];

function parseCount(text: string) {
  const n = Number(text);
  return /^\d+$/.test(text) && Number.isSafeInteger(n) && n > 0 ? n : null;
}

const count = ref(parseCount(device.read(key) ?? '') ?? 10);
const open = ref(false);
const draft = ref('');
const custom = computed(() => parseCount(draft.value.trim()));

function changeOpen(value: boolean) {
  if (value) draft.value = presets.includes(count.value) ? '' : String(count.value);
  open.value = value;
}
function apply(n: number | null) {
  if (props.disabled || !n) return;
  count.value = n;
  device.write(key, String(n));
  emit('select', n);
  open.value = false;
}
</script>

<template>
  <div
    class="recent-picker flex items-center rounded-[var(--radius-sm)] border border-[var(--border-default)]"
  >
    <Button
      variant="ghost"
      size="xs"
      class="max-w-36 rounded-r-none"
      :disabled="disabled"
      @click="apply(count)"
    >
      <span class="truncate">{{ tr('选最近 {n} 条').replace('{n}', String(count)) }}</span>
    </Button>
    <PopoverRoot :open="open" @update:open="changeOpen">
      <PopoverTrigger as-child>
        <button
          type="button"
          aria-label="选择最近会话条数"
          :disabled="disabled"
          class="grid size-7 cursor-pointer place-items-center rounded-r-[var(--radius-sm)] border-l border-[var(--border-default)] hover:bg-[var(--bg-subtle)] disabled:pointer-events-none disabled:opacity-45"
        >
          <ChevronDown :size="14" aria-hidden="true" />
        </button>
      </PopoverTrigger>
      <PopoverPortal :to="layer">
        <PopoverContent
          aria-label="最近会话条数"
          side="bottom"
          align="end"
          :side-offset="5"
          :collision-padding="10"
          class="recent-options z-[82] w-44 overflow-y-auto rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-1 shadow-[var(--shadow-popover)]"
          style="max-height: var(--reka-popover-content-available-height)"
          @keydown.esc.stop.prevent="open = false"
        >
          <Button
            v-for="n in presets"
            :key="n"
            variant="ghost"
            size="sm"
            class="w-full justify-between px-2.5 text-[13px]"
            :aria-pressed="count === n"
            @click="apply(n)"
          >
            最近 {{ n }} 条
            <Check v-if="count === n" :size="14" aria-hidden="true" />
          </Button>
          <form
            class="mt-1 flex items-center gap-1 border-t border-[var(--border-default)] px-1 pt-1.5 pb-0.5"
            @submit.prevent="apply(custom)"
          >
            <label
              class="flex min-w-0 items-center gap-2 pl-1.5 text-[13px] whitespace-nowrap text-[var(--text-secondary)]"
            >
              自定义
              <Input
                v-model="draft"
                aria-label="自定义条数"
                inputmode="numeric"
                autocomplete="off"
                placeholder="条数"
                :aria-invalid="!!draft && !custom"
                class="h-8 min-w-0 px-2 text-center text-[13px] aria-invalid:border-[var(--status-danger)]"
              />
            </label>
            <Button
              type="submit"
              variant="ghost"
              size="icon"
              aria-label="应用自定义条数"
              :disabled="!custom"
            >
              <Check :size="16" aria-hidden="true" />
            </Button>
          </form>
        </PopoverContent>
      </PopoverPortal>
    </PopoverRoot>
  </div>
</template>

<style scoped>
@media (pointer: coarse) {
  .recent-picker button,
  .recent-options button {
    min-width: 42px;
    min-height: 42px;
  }
  .recent-options input {
    font-size: 16px;
  }
}
</style>
