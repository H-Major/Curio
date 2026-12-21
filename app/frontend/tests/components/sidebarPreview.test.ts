import { useDevicePreferences } from '@/lib/devicePreferences';
import { enableAutoUnmount, mount } from '@vue/test-utils';
import { setActivePinia } from 'pinia';
import { workspacePinia } from '../workspaceAccount';
import { h, nextTick, ref, Teleport } from 'vue';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import AppShell from '@/components/layout/AppShell.vue';
import WorkspaceHeader from '@/components/workspace/WorkspaceHeader.vue';

enableAutoUnmount(afterEach);
const preference = 'curiotree.sidebar.collapsed';
const panel = '[data-testid="desktop-sidebar"]';
const trigger = '[data-sidebar-trigger]';
const pin = '[aria-label="固定侧栏"]';
const collapse = '[aria-label="收起侧栏"]';
const phase = (state: string) => document.querySelector(`[data-phase="${state}"]`);
const wait = (ms: number) => vi.advanceTimersByTimeAsync(ms);

beforeEach(() => {
  setActivePinia(workspacePinia());
  vi.useFakeTimers();
  vi.stubGlobal('innerWidth', 1280);
  useDevicePreferences().write(preference, 'true');
  useDevicePreferences().write('curiotree.sidebar.width', '348');
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  localStorage.clear();
  document.body.innerHTML = '';
});

async function pointer(element: Element, name: string, pointerType = 'mouse', buttons = 0) {
  const event = new MouseEvent(name, { buttons, bubbles: name !== 'pointerleave' });
  Object.defineProperty(event, 'pointerType', { value: pointerType });
  element.dispatchEvent(event);
  await nextTick();
}

function render() {
  const route = ref('one');
  const menu = ref(false);
  const view = mount(AppShell, {
    attachTo: document.body,
    global: { plugins: [workspacePinia()] },
    slots: {
      main: ({ isMobile, isSidebarCollapsed, openSidebar }) => [
        h(WorkspaceHeader, {
          key: route.value,
          isMobile,
          isSidebarCollapsed,
          onOpenSidebar: openSidebar,
          ancestorPath: [],
          childrenMap: {},
        }),
        h('textarea', { key: route.value + '-draft' }),
      ],
      sidebar: () => [
        h(
          'button',
          {
            id: 'navigate',
            onClick: () => {
              route.value = 'two';
            },
          },
          '进入会话',
        ),
        menu.value &&
          h(
            Teleport,
            { to: 'body' },
            h('button', { 'data-sidebar-region': '', role: 'menu' }, '重命名'),
          ),
      ],
    },
  });
  return {
    view,
    menu,
    hover: () => pointer(view.get(trigger).element, 'pointermove'),
    leave: () => pointer(view.get('main').element, 'pointerover'),
  };
}

it('鼠标悬停临时展开，触摸、按住鼠标和仅聚焦均不触发', async () => {
  const { view, hover, leave } = render();
  const button = view.get<HTMLButtonElement>(trigger);
  button.element.focus();
  await pointer(button.element, 'pointermove', 'touch');
  await pointer(button.element, 'pointermove', 'mouse', 1);
  expect(view.find(panel).exists()).toBe(false);
  const input = view.get<HTMLTextAreaElement>('textarea').element;
  input.focus();
  await hover();
  expect(document.activeElement).toBe(input);
  expect(button.attributes('aria-expanded')).toBe('true');
  expect(button.attributes('aria-label')).toBe('展开侧栏');
  expect(button.attributes('tabindex')).toBe('-1');
  expect(view.findAll(pin)).toHaveLength(1);
  const pinButton = view.get(panel).get(pin).element;
  expect(view.find(collapse).exists()).toBe(false);
  expect(view.get(panel).attributes('style')).toContain('348px');
  expect(view.find('[data-testid="sidebar-resizer"]').exists()).toBe(false);
  await leave();
  await wait(99);
  expect(phase('open')).toBeTruthy();
  await wait(1);
  expect(phase('leaving')).toBeTruthy();
  expect(view.get(panel).get(pin).element).toBe(pinButton);
  expect(view.find(collapse).exists()).toBe(false);
  await wait(150);
  expect(view.find(panel).exists()).toBe(false);
  expect(view.find(pin).exists()).toBe(false);
  expect(button.attributes('tabindex')).toBeUndefined();
  expect(button.attributes('aria-expanded')).toBe('false');
  expect(useDevicePreferences().read(preference)).toBe('true');
  expect(useDevicePreferences().read('curiotree.sidebar.width')).toBe('348');
});

it('返回面板取消收起，滑回途中可折返，点击栏内图钉后仅保留收起按钮', async () => {
  const { view, hover, leave } = render();
  await hover();
  const side = view.get(panel).element;
  for (const delay of [75, 135]) {
    await leave();
    await wait(delay);
    await pointer(side, 'pointerover');
    await wait(350);
    expect(phase('open')).toBe(side);
  }
  await leave();
  await wait(120);
  await view.get(panel).get(pin).trigger('click');
  await wait(500);
  expect(phase('fixed')).toBe(side);
  expect(view.find(pin).exists()).toBe(false);
  expect(useDevicePreferences().read(preference)).toBe('false');
  expect(view.find('[data-testid="sidebar-resizer"]').exists()).toBe(true);
  await view.get(panel).get(collapse).trigger('click');
  expect(view.find(panel).exists()).toBe(false);
  expect(useDevicePreferences().read(preference)).toBe('true');
});

it('滑入途中只有点击原入口位置才固定，点击品牌行其他位置无效', async () => {
  const { view, hover } = render();
  vi.spyOn(view.get(trigger).element, 'getBoundingClientRect').mockReturnValue(
    new DOMRect(16, 8, 32, 32),
  );
  await hover();
  const brand = view.get('[data-testid="brand-icon"]');
  await brand.trigger('click', { detail: 1, clientX: 88, clientY: 24 });
  expect(phase('open')).toBeTruthy();
  await brand.trigger('click', { detail: 1, clientX: 32, clientY: 24 });
  expect(phase('fixed')).toBeTruthy();
  expect(view.find(pin).exists()).toBe(false);
});

it('切换页面和首问自动聚焦不打断浏览，栏外菜单和拖动结束后才收起', async () => {
  const { view, menu, hover, leave } = render();
  await hover();
  const row = view.get('#navigate');
  const firstTrigger = view.get(trigger).element;
  await pointer(row.element, 'pointerover');
  await row.trigger('click');
  view.get<HTMLTextAreaElement>('textarea').element.focus();
  await wait(450);
  expect(view.get(trigger).element).not.toBe(firstTrigger);
  expect(view.get('#navigate').element).toBe(row.element);
  menu.value = true;
  await nextTick();
  await leave();
  await pointer(document.querySelector('[role="menu"]')!, 'pointerover');
  await wait(400);
  expect(phase('open')).toBeTruthy();
  menu.value = false;
  await pointer(row.element, 'pointerdown');
  await leave();
  await wait(450);
  expect(phase('open')).toBeTruthy();
  await pointer(document.body, 'pointerup');
  await wait(260);
  expect(view.find(panel).exists()).toBe(false);
});

it('键盘操作保留侧栏，Esc 关闭后焦点返回入口，减少动态效果时不等待动画', async () => {
  vi.stubGlobal('matchMedia', () => ({ matches: true }));
  const { view, hover, leave } = render();
  await hover();
  const button = view.get<HTMLButtonElement>('#navigate');
  button.element.focus();
  await button.trigger('keydown', { key: 'Tab' });
  await leave();
  await wait(450);
  expect(phase('open')).toBeTruthy();
  await button.trigger('keydown', { key: 'Escape', isComposing: true });
  expect(phase('open')).toBeTruthy();
  await button.trigger('keydown', { key: 'Escape' });
  expect(document.activeElement).toBe(view.get(trigger).element);
  expect(view.find(panel).exists()).toBe(false);
  await hover();
  await leave();
  await wait(100);
  expect(view.find(panel).exists()).toBe(false);
});

it('弹窗、失焦和跨过 960 px 断点都清除临时状态，窄屏保留点击打开抽屉', async () => {
  const { view, hover } = render();
  await hover();
  const dialog = document.createElement('div');
  dialog.setAttribute('aria-modal', 'true');
  document.body.appendChild(dialog);
  await nextTick();
  await nextTick();
  expect(view.find(panel).exists()).toBe(false);
  dialog.remove();
  await hover();
  window.dispatchEvent(new Event('blur'));
  await nextTick();
  expect(view.find(panel).exists()).toBe(false);
  await hover();
  vi.stubGlobal('innerWidth', 959);
  window.dispatchEvent(new Event('resize'));
  await nextTick();
  await hover();
  expect(view.find(panel).exists()).toBe(false);
  await view.get(trigger).trigger('click');
  expect(view.emitted('update:mobileDrawerOpen')).toEqual([[true]]);
  vi.stubGlobal('innerWidth', 960);
  window.dispatchEvent(new Event('resize'));
  await nextTick();
  expect(view.find(panel).exists()).toBe(false);
  await hover();
  expect(phase('open')).toBeTruthy();
});
