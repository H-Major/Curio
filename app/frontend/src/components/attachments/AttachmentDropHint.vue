<script setup lang="ts">
import { FileImage, FileText } from 'lucide-vue-next';
defineProps<{ label: string }>();
</script>

<template>
  <div
    class="drop-hint pointer-events-none absolute inset-0 rounded-[inherit] border border-dashed border-[var(--accent-primary)]"
  >
    <div class="hint-content">
      <div class="bundle relative flex" aria-hidden="true">
        <span class="sheet -rotate-12 text-blue-300"><FileText /></span>
        <span class="sheet rotate-12 text-violet-300"><FileImage /></span>
        <slot />
      </div>
      <span
        class="rounded-full border border-[var(--accent-primary)]/30 bg-[var(--bg-surface)] px-3 py-1 text-xs font-medium text-[var(--accent-primary)]"
        >{{ label }}</span
      >
    </div>
  </div>
</template>

<style scoped>
.drop-hint {
  container-type: size;
  background:
    radial-gradient(ellipse at bottom, var(--accent-primary-soft), transparent 85%),
    var(--bg-sidebar);
}
.hint-content {
  display: flex;
  height: 100%;
  align-items: center;
  justify-content: center;
  gap: 0.875rem;
}
.sheet {
  display: grid;
  place-items: center;
  width: 1.5rem;
  height: 1.875rem;
  border: 1px solid currentColor;
  border-radius: 5px;
  background: var(--color-zinc-900);
  box-shadow: var(--shadow-bubble);
}
.sheet + .sheet {
  margin-left: -0.375rem;
}
.sheet svg {
  width: 55%;
}
@container (height >= 8rem) {
  .hint-content {
    flex-direction: column;
  }
  .sheet {
    width: clamp(2rem, 26cqh, 3.25rem);
    height: clamp(2.5rem, 32cqh, 4rem);
    border-radius: 10px;
  }
  .sheet + .sheet {
    margin-left: -0.75rem;
  }
}
@media (prefers-reduced-motion: no-preference) {
  .bundle {
    animation: settle 0.24s var(--ease-standard);
  }
}
@keyframes settle {
  from {
    opacity: 0;
    transform: translateY(-5px);
  }
}
</style>
