import { createPinia } from 'pinia';
import { useAuthStore } from '@/stores/auth';

export function workspacePinia() {
  const pinia = createPinia();
  const auth = useAuthStore(pinia);
  auth.view = {
    state: 'authenticated',
    entry: 'local',
    user_access_enabled: false,
    csrf_token: crypto.randomUUID(),
    user: {
      id: 'fff01111-0000-4000-8000-000000000001',
      role: 'admin',
      email: 'demo@example.invalid',
    },
    permissions: [
      'workspace',
      'users.manage',
      'policy.manage',
      'host.manage',
      'harness.manage',
      'audit.read',
    ],
    session: {
      id: crypto.randomUUID(),
      remember: true,
      access_expires_at: '',
      idle_expires_at: '',
      absolute_expires_at: '',
      reauth_until: '',
    },
  };
  auth.masked = false;
  return pinia;
}
