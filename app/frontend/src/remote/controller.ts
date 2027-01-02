import { inject, type InjectionKey, type Ref } from 'vue';
import type { Machine, NodeState, Gateway, Usage } from './protocol';

export type ConnectionLight =
  '已连接' | '连接中' | '正在恢复' | '等待中转名额' | '连接失败' | '版本不兼容' | '离线' | '未连接';

export interface Controls {
  directory?: import('./deviceDirectory').DeviceDirectory;
  machineId?: string;
  projectColor?: (library: string, project: string) => string | undefined;
  connected?: () => { library: string; machine: string }[];
  jump?: (library: string, tree: string, branch: string) => boolean;
  watchConnection?: (update: (value: ConnectionLight) => void) => () => void;
  close?: () => void;
  pickerOpen?: (button: HTMLElement | undefined) => boolean;
  picker: (event: Pick<MouseEvent, 'currentTarget'>, closeDrawer?: () => void) => void;
  offline?: () => boolean;
  name: () => string;
  localActive?: () => boolean;
  onDeviceTabSelect?: (closeSettings: () => void) => () => void;
  // Only the installed workspace receives requests from the shared machine picker.
  settingsRequest?: Readonly<Ref<{ page: 'public' } | undefined>>;
  manage?: () => void;
  node?: {
    upgrade?: ReturnType<typeof import('./upgrade').useRelayUpgrade>;
    checkSignal?: (visible: () => boolean) => void;
    warning?: Ref<string>;
    state: Ref<NodeState | undefined>;
    usage: Ref<Usage | undefined>;
    machines: Ref<Machine[]>;
    open: (machine: Machine) => void;
    request: <T>(
      path: string,
      method?: string,
      body?: unknown,
      headers?: Record<string, string>,
    ) => Promise<T>;
    refresh: () => Promise<void>;
    replace: (s: NodeState) => void;
    gateway: () => Gateway | undefined;
  };
}
export const controlsKey: InjectionKey<Controls> = Symbol.for('curio.remote.controls.v1');
export const layerKey: InjectionKey<HTMLElement> = Symbol.for('curio.remote.layer.v1');
export function useControls() {
  return inject(controlsKey, undefined);
}
export function useLayer() {
  return inject(layerKey, undefined) ?? 'body';
}
