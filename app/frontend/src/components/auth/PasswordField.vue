<script setup lang="ts">
import { ref } from 'vue';
import { Eye, EyeOff } from 'lucide-vue-next';

defineProps<{
  id: string;
  placeholder?: string;
  label: string;
  autocomplete: 'current-password' | 'new-password';
  hint?: string;
  error?: string;
  disabled?: boolean;
}>();
defineEmits<{ blur: [event: FocusEvent] }>();
const value = defineModel<string>({ required: true });
const visible = ref(false);
</script>

<template>
  <div class="auth-field">
    <label :for="id">{{ label }}</label>
    <div class="relative">
      <input
        :id="id"
        v-model="value"
        :placeholder="placeholder"
        :name="id"
        :type="visible ? 'text' : 'password'"
        :autocomplete="autocomplete"
        :disabled="disabled"
        autocapitalize="none"
        spellcheck="false"
        class="auth-input !pr-12"
        required
        :aria-invalid="!!error"
        :aria-describedby="error ? id + '-error' : hint ? id + '-hint' : undefined"
        @blur="$emit('blur', $event)"
      />
      <button
        type="button"
        class="absolute inset-y-0 right-0 grid w-11 place-content-center rounded-lg text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
        :aria-label="(visible ? '隐藏' : '显示') + label"
        :aria-pressed="visible"
        :aria-controls="id"
        :disabled="disabled"
        @click="visible = !visible"
      >
        <EyeOff v-if="visible" :size="18" aria-hidden="true" />
        <Eye v-else :size="18" aria-hidden="true" />
      </button>
    </div>
    <p v-if="hint" :id="id + '-hint'" class="auth-note">{{ hint }}</p>
    <p v-if="error" :id="id + '-error'" class="auth-error" role="alert">{{ error }}</p>
  </div>
</template>
