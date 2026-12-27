/** Only the original empty document may be navigated, once, by the initiating panel. */
export type LoginWindow = (checkedUrl?: string) => void;

export function reserveLoginWindow(): LoginWindow {
  if (__RUN_MODE__ === 'mock') return () => {};
  // WebView2 and WKWebView delegate new windows to the external browser.
  // Only navigate after useSubscription has checked the provider URL.
  if (document.documentElement.hasAttribute('data-curio-desktop')) {
    return (url) => {
      if (!url) return;
      const link = document.createElement('a');
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.referrerPolicy = 'no-referrer';
      link.href = url;
      link.click();
    };
  }
  let popup: Window | null = null;
  try {
    popup = window.open('about:blank', '_blank', 'popup,width=560,height=760');
    if (popup) {
      popup.opener = null;
      const initial = popup.document;
      initial.title = '正在打开登录页 · Curio';
      initial.body.textContent = '正在打开官方登录页… 如果没有跳转，请返回 Curio 查看授权进度。';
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
