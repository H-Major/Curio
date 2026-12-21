/** Only the original empty document may be navigated, once, by the initiating panel. */
export type LoginWindow = (checkedUrl?: string) => void;

export function reserveLoginWindow(): LoginWindow {
  if (__RUN_MODE__ === 'mock') return () => {};
  let popup: Window | null = null;
  try {
    popup = window.open('about:blank', '_blank', 'popup,width=560,height=760');
    if (popup) {
      popup.opener = null;
      const initial = popup.document;
      initial.title = '正在打开登录页 · CurioTree';
      initial.body.textContent = '正在打开官方登录页… 如果没有跳转，请返回 CurioTree 查看授权进度。';
      const win = popup;
      return (url) => {
        try {
          if (win.closed || win.document !== initial || win.location.href !== 'about:blank') return;
          if (!url) return win.close();
          const link = initial.createElement('a');
          link.referrerPolicy = 'no-referrer';
          link.rel = 'noreferrer noopener';
          link.href = url;
          link.click();
        } catch {
          // A closed or independently navigated window is no longer ours.
        }
      };
    }
  } catch {
    popup?.close();
  }
  // A blocked popup still has a user-activated link in the panel.
  return () => {};
}
