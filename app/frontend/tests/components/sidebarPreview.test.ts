import { mobileViewport } from '../mobileViewport';
import { touch } from '../touch';
import { useDevicePreferences } from '@/lib/devicePreferences';
import { enableAutoUnmount, mount } from '@vue/test-utils';
import { setActivePinia } from 'pinia';
import { workspacePinia } from '../workspaceAccount';
import { h, nextTick, ref, Teleport } from 'vue';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import AppShell from '@/components/layout/AppShell.vue';
import FirstQuestionLayout from '@/components/workspace/FirstQuestionLayout.vue';
import WorkspaceHeader from '@/components/workspace/WorkspaceHeader.vue';

enableAutoUnmount(afterEach);
const preference = 'curio.sidebar.collapsed';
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
  document.documentElement.dataset.curioSidebarWidth = '348';
});

afterEach(() => {
  delete document.documentElement.dataset.curioSidebarWidth;
  vi.useRealTimers();
  vi.unstubAllGlobals();
  localStorage.clear();
  document.body.innerHTML = '';
});

async function pointer(element: Element, name: string, pointerType = 'mouse', buttons = 0, clientX = 32) {
  const event = new MouseEvent(name, { buttons, clientX, bubbles: name !== 'pointerleave' });
  Object.defineProperty(event, 'pointerType', { value: pointerType });
  element.dispatchEvent(event);
  await nextTick();
}

function render() {
  const route = ref('one');
  const menu = ref(false);
  const view = mount(AppShell, {
    attachTo: document.body,
    props: {
      'onUpdate:mobileDrawerOpen': (open: boolean) => {
        void view.setProps({ mobileDrawerOpen: open });
      },
    },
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
        h(FirstQuestionLayout, { key: route.value + '-draft' }, () => h('textarea')),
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

const drawer = () => document.querySelector<HTMLElement>('[role="dialog"][aria-modal="true"]');

it('MOB-01 不可取消的横移可从新聊天留白右滑打开、从侧栏会话按钮左滑收起', async () => {
  mobileViewport(390);
  const { view } = render();
  const blank = view.get('[data-testid="first-question-layout"]').element;
  const input = view.get('textarea').element;
  function swipe(target: Element, x: number, y: number) {
    touch(target, 'touchstart', 90);
    touch(target, 'touchmove', x, y, 80, false);
    touch(target, 'touchend', x, y, 100, false);
  }
  swipe(input, 250, 105);
  swipe(blank, 100, 260);
  swipe(view.get('main').element, 250, 105);
  expect(view.emitted('update:mobileDrawerOpen')).toBeUndefined();
  swipe(blank, 250, 105);
  await nextTick();
  const layer = drawer()!;
  expect(document.activeElement).toBe(layer);
  const row = layer.querySelector('#navigate')!;
  swipe(row, 92, 260);
  await nextTick();
  expect(drawer()).toBe(layer);
  touch(row, 'touchstart', 260);
  touch(row, 'touchmove', 95, 100, 80, false);
  expect(touch(row, 'touchend', 95, 100, 100).defaultPrevented).toBe(true);
  await nextTick();
  expect(document.activeElement).toBe(view.get('main').element);
});

it('MOB-09 分屏调宽时中断旧拖动，按新宽度判定慢拖距离', async () => {
  mobileViewport(390);
  const { view } = render();
  const main = view.get('main').element;
  touch(main, 'touchstart', 100);
  touch(main, 'touchmove', 245, 100, 400);
  touch(main, 'touchend', 245, 100, 600);
  await nextTick();
  const layer = drawer()!;
  const width = () => parseFloat(layer.querySelector('aside')!.style.width);
  const phone = width();

  touch(layer, 'touchstart', 355);
  touch(layer, 'touchmove', 155, 100, 400);
  vi.stubGlobal('innerWidth', 820);
  window.dispatchEvent(new Event('resize'));
  touch(layer, 'touchend', 155, 100, 600);
  await nextTick();
  expect(drawer()).toBe(layer);
  expect(width()).toBeGreaterThan(phone);

  // 与手机打开时相同的慢拖距离，在更宽的抽屉里不足以完成关闭。
  touch(layer, 'touchstart', 700);
  touch(layer, 'touchmove', 555, 100, 400);
  touch(layer, 'touchend', 555, 100, 600);
  await nextTick();
  expect(drawer()).toBe(layer);
  expect(document.documentElement.dataset.curioSidebarWidth).toBe('348');
});

it('宽屏从正文右半边甩出临时抽屉，关闭不改固定偏好，固定后忽略侧滑', async () => {
  const { view, hover } = render();
  const main = view.get('main').element;
  touch(main, 'touchstart', 790);
  touch(main, 'touchmove', 840, 103, 40);
  touch(main, 'touchend', 840, 103, 60);
  await nextTick();
  expect(drawer()?.contains(document.activeElement)).toBe(true);
  await hover();
  expect(view.find(panel).exists()).toBe(false);
  await view.get('main').trigger('keydown', { key: 'Escape' });
  await wait(0);
  expect(drawer()).toBeNull();
  expect(document.activeElement).toBe(view.get(trigger).element);
  expect(useDevicePreferences().read(preference)).toBe('true');
  await view.get(trigger).trigger('click');
  touch(main, 'touchstart', 790);
  touch(main, 'touchmove', 985);
  touch(main, 'touchend', 985);
  await nextTick();
  expect(drawer()).toBeNull();
  expect(phase('fixed')).toBeTruthy();
});

it('窄屏拖回或取消不提交，切换布局清理抽屉，迟到的松手不重开', async () => {
  mobileViewport(390);
  const { view } = render();
  const main = view.get('main').element;
  const input = view.get<HTMLTextAreaElement>('textarea').element;
  input.focus();
  touch(main, 'touchstart', 160);
  touch(main, 'touchmove', 320, 100, 60);
  await nextTick();
  expect(document.querySelector('[aria-label="关闭侧栏"]')).toBeTruthy();
  // 虽然净位移仍超过距离阈值，但松手前已经快速反向甩回。
  touch(main, 'touchmove', 270, 100, 82);
  touch(main, 'touchend', 270, 100, 90);
  await wait(0);
  expect(view.emitted('update:mobileDrawerOpen')).toBeUndefined();
  expect(document.activeElement).toBe(input);
  const text = main.appendChild(document.createElement('p'));
  touch(text, 'touchstart', 150);
  touch(text, 'touchmove', 302);
  await nextTick();
  // 流式回答替换段落后，结束事件仍以旧段落为目标。
  text.remove();
  touch(text, 'touchend', 302);
  await nextTick();
  const layer = drawer()!;
  touch(layer, 'touchstart', 330);
  touch(layer, 'touchmove', 190);
  touch(layer, 'touchcancel', 190);
  await nextTick();
  expect(drawer()).toBe(layer);
  touch(layer, 'touchstart', 330);
  touch(layer, 'touchmove', 195);
  vi.stubGlobal('innerWidth', 960);
  window.dispatchEvent(new Event('resize'));
  await wait(0);
  touch(layer, 'touchend', 195);
  expect(drawer()).toBeNull();
  expect(view.emitted('update:mobileDrawerOpen')).toEqual([[true], [false]]);
});

it('系统边缘、输入法、横滚内容与上层弹窗优先，侧滑不接管触摸', async () => {
  const { view } = render();
  const main = view.get('main').element;
  const input = view.get('textarea');
  const wide = main.appendChild(document.createElement('pre'));
  wide.style.overflowX = 'auto';
  Object.defineProperty(wide, 'scrollWidth', { value: 800 });
  function swipe(target: Element, x = 320) {
    touch(target, 'touchstart', x);
    expect(touch(target, 'touchmove', x + 180).defaultPrevented).toBe(false);
    touch(target, 'touchend', x + 180);
  }
  swipe(main, 5);
  swipe(view.get(trigger).element);
  swipe(wide);
  swipe(input.element);
  await input.trigger('compositionstart');
  swipe(main);
  await input.trigger('compositionend');
  const overlay = document.body.appendChild(document.createElement('div'));
  overlay.setAttribute('role', 'dialog');
  swipe(main);
  overlay.setAttribute('role', 'menu');
  await pointer(main, 'pointerdown', 'touch');
  overlay.remove();
  swipe(main);
  expect(view.emitted('update:mobileDrawerOpen')).toBeUndefined();
});

it('SB-01 左缘真实移入才预览，拖选、触摸或 Esc 后停留不触发', async () => {
  const { view, leave } = render();
  const main = view.get('main').element;
  const move = (x: number, buttons = 0) => pointer(main, 'pointermove', 'mouse', buttons, x);
  await pointer(main, 'pointermove', 'touch', 0, 0);
  await move(0, 1);
  await move(1);
  await move(8);
  expect(view.find(panel).exists()).toBe(false);
  await move(0);
  expect(phase('open')).toBeTruthy();
  await view.get('main').trigger('keydown', { key: 'Escape' });
  await wait(160);
  await move(1);
  expect(view.find(panel).exists()).toBe(false);
  await move(20);
  await move(0);
  expect(phase('open')).toBeTruthy();
  await leave();
  await wait(260);
  expect(view.find(panel).exists()).toBe(false);
  expect(useDevicePreferences().read(preference)).toBe('true');
});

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
  expect(document.documentElement.dataset.curioSidebarWidth).toBe('348');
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
  const brand = view.get('[data-testid="brand-name"]');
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
  mobileViewport(959);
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

it('电脑窄窗保留桌面导航，临时展开、收起和拉宽都不覆盖固定偏好', async () => {
  useDevicePreferences().write(preference, 'false');
  const { view } = render();
  const resize = async (width: number) => {
    vi.stubGlobal('innerWidth', width);
    window.dispatchEvent(new Event('resize'));
    await wait(200);
  };
  await resize(390);
  expect(view.find(panel).exists()).toBe(false);
  expect(view.find('[data-testid="view-mode-toggle"]').exists()).toBe(false);
  await view.get(trigger).trigger('click');
  expect(view.get(panel).attributes('data-phase')).toBe('fixed');
  expect(drawer()).toBeNull();
  await view.get(collapse).trigger('click');
  await wait(200);
  expect(view.find(panel).exists()).toBe(false);
  await resize(960);
  expect(view.get(panel).attributes('data-phase')).toBe('fixed');
  expect(useDevicePreferences().read(preference)).toBe('false');
});
