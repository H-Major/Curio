<script setup lang="ts">
import { computed } from 'vue';
import { Folder, Monitor } from 'lucide-vue-next';
import ModelIcon from '@/components/ui/ModelIcon.vue';
import { folderColor } from '@/lib/accentTheme';
import type { ModelInput } from '@/lib/modelIcon';
import type { SessionLabel } from '@/types/api';

const props = defineProps<{
  session: Omit<SessionLabel, 'model'> & { model?: ModelInput };
  expanded: boolean;
  dragPreview?: boolean;
}>();
const detailed = computed(() => props.expanded && !!props.session.project);
</script>

<template>
  <span
    class="session-tag inline-flex max-w-full min-w-0 flex-col gap-1 text-xs"
    :class="{ detailed, 'drag-preview': dragPreview }"
    :style="folderColor(session.icon_color ?? undefined)"
  >
    <span class="flex min-w-0 items-center gap-1.5">
      <slot />
      <span class="identity inline-flex min-w-0 items-center gap-1.5 text-[var(--text-primary)]">
        <ModelIcon :model="session.model" :size="15" />
        <bdi class="min-w-0 font-medium" :class="dragPreview ? 'truncate' : '[overflow-wrap:anywhere]'">
          {{ session.name }}
        </bdi>
        <span v-if="!detailed && session.remote_device" class="device">
          <Monitor :size="13" class="shrink-0" aria-hidden="true" />
          <bdi>{{ session.remote_device }}</bdi>
        </span>
      </span>
    </span>
    <span v-if="detailed" class="flex flex-wrap items-center gap-x-1.5 gap-y-1 sm:gap-x-3">
      <span class="inline-flex min-w-0 items-center gap-1 [overflow-wrap:anywhere]">
        <Folder :size="13" class="shrink-0 text-[var(--project-color)]" aria-hidden="true" />
        <span>
          <bdi>{{ session.project }}</bdi>
          <template v-if="session.directory_name && session.directory_name !== session.project">
            · <bdi>{{ session.directory_name }}</bdi>
          </template>
        </span>
      </span>
      <span v-if="session.remote_device" class="device">
        <Monitor :size="13" class="shrink-0" aria-hidden="true" />
        <bdi>{{ session.remote_device }}</bdi>
      </span>
    </span>
  </span>
</template>

<style scoped>
.session-tag {
  --project-color: var(--folder-light, var(--text-muted));
  --tint: 10%;
  color: var(--text-secondary);
}
.session-tag.drag-preview {
  width: max-content;
  max-width: min(20rem, 80vw);
}
.dark .session-tag {
  --project-color: var(--folder-dark, var(--text-muted));
  --tint: 16%;
}
.session-tag:not(.detailed) .identity,
.detailed {
  padding: 5px 10px;
  border-radius: 14px;
  background: color-mix(in srgb, var(--project-color) var(--tint), var(--bg-surface));
}
.session-tag.detailed {
  padding-block: 7px;
  border-radius: 12px;
}
.device {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  color: var(--text-secondary);
  overflow-wrap: anywhere;
}
</style>
