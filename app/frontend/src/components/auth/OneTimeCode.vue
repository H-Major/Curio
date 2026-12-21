<script setup lang="ts">
defineProps<{ id: string; label: string; error: string; placeholder?: string }>();
const value = defineModel<string>({ required: true });
</script>
<template>
  <div class="auth-field">
    <label :for="id">{{ label }}</label>
    <input
      :id="id"
      v-model="value"
      :placeholder="placeholder"
      autocomplete="one-time-code"
      autocapitalize="none"
      spellcheck="false"
      class="auth-input"
      required
      :aria-invalid="!!error"
      :aria-describedby="error ? 'code-error' : undefined"
    />
    <p v-if="error" id="code-error" role="alert" class="auth-error">{{ error }}</p>
  </div>
</template>
