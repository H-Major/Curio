import type { InjectionKey, Ref } from 'vue';

export type ConnectionTarget = { harness: string };
export const openConnectionKey: InjectionKey<(target: ConnectionTarget) => void> =
  Symbol('open-connection');

export type HarnessSectionName = 'connection' | 'providers' | 'models';
export const harnessSectionKey: InjectionKey<Ref<HarnessSectionName | undefined>> =
  Symbol('harness-section');
