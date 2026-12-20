export interface SessionContext {
  entry: 'local' | 'public';
  user_access_enabled: boolean;
  csrf_token: string;
  setup_required?: boolean;
}

export interface Authenticated extends SessionContext {
  state: 'authenticated';
  user: { id: string; email: string; role: 'admin' | 'user' };
  session: {
    id: string;
    remember: boolean;
    access_expires_at: string;
    idle_expires_at: string;
    absolute_expires_at: string;
    reauth_until: string;
  };
  permissions: string[];
}

export type SessionView =
  | (SessionContext & { state: 'anonymous' })
  | (SessionContext & { state: 'refresh_required'; session: { id: string } })
  | Authenticated;
