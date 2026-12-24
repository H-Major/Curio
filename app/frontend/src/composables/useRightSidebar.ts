import { computed, inject, provide, ref, watch, type InjectionKey, type Ref } from 'vue';
import { useBranchStore, useProjectStore, useSettingsStore } from '@/stores';
import { useAuthStore } from '@/stores/auth';

export type RightTab = 'materials' | 'files' | 'terminal' | 'git';

const key: InjectionKey<ReturnType<typeof createSidebar>> = Symbol('rightSidebar');

function createSidebar(mobile: Readonly<Ref<boolean>>, closeLeft?: () => void) {
  const settings = useSettingsStore();
  const projects = useProjectStore();
  const branches = useBranchStore();
  const auth = useAuthStore();
  const active = ref<RightTab>('materials');
  const drawer = ref(false);
  const project = computed(() => {
    if (auth.view?.state !== 'authenticated' || auth.view.user.role !== 'admin') return;
    const id = branches.activeSession?.project ?? projects.currentId;
    const item = projects.projects.find((p) => p.id === id);
    return item?.development && item.state === 'active' ? item : undefined;
  });
  const showToggle = computed(
    () => !mobile.value || (!!project.value && !branches.activeSession && !!branches.currentBranchId),
  );
  const open = computed(() =>
    mobile.value ? drawer.value : settings.localPrefs.materialsDrawerOpen,
  );
  function change(visible: boolean) {
    if (mobile.value) {
      if (visible) closeLeft?.();
      drawer.value = visible;
    } else {
      settings.setMaterialsDrawerOpen(visible);
    }
  }
  function show(tab: RightTab) {
    active.value = tab;
    if (!open.value) change(true);
  }
  watch(mobile, () => {
    drawer.value = false;
  });
  watch(
    () => project.value?.development?.id,
    (binding) => {
      active.value = binding ? 'git' : 'materials';
    },
    { immediate: true },
  );
  return { active, open, project, showToggle, show, change };
}

export function provideRightSidebar(mobile: Readonly<Ref<boolean>>, closeLeft?: () => void) {
  const sidebar = inject(key, null) ?? createSidebar(mobile, closeLeft);
  provide(key, sidebar);
  return sidebar;
}

export const useRightSidebar = () => inject(key, null);
