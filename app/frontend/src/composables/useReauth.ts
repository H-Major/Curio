import { inject, provide, type InjectionKey } from 'vue';

export type Reauthenticate = (action: string, target?: string, force?: boolean) => Promise<boolean>;
const reauthKey: InjectionKey<Reauthenticate> = Symbol('reauthenticate');

export function provideReauth(verify: Reauthenticate) {
  provide(reauthKey, verify);
}

export function useReauth(): Reauthenticate {
  return inject(reauthKey, async () => false);
}
