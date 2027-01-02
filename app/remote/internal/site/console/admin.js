import {
  sections,
  escapeHTML as esc,
  render,
  registrationPanel,
  toolbar,
  action,
  field,
} from "./panels.js";

const $ = (s) => document.querySelector(s);
const app = $("#app"),
  dialog = $("dialog");
const brand =
  '<img width="36" height="36" src="/favicon.svg" alt=""><strong>Curio</strong>';
const site = esc(location.host);
let token = "",
  section = "overview",
  snapshot,
  serial = 0,
  lastTouch = 0,
  busy = false;
let filter = {},
  page = 0,
  history = [],
  previous,
  openRevision,
  unconfirmed = false;
let theme = "dark";
try {
  theme = localStorage.getItem("curio-admin-theme") || theme;
} catch {
  /* Private browsing can disable storage. */
}
document.documentElement.dataset.theme = theme;
function clear() {
  serial++;
  token = "";
  reading = false;
  snapshot = undefined;
  previous = undefined;
  history = [];
  filter = {};
  page = 0;
  dialog.close();
  dialog.replaceChildren();
  app.replaceChildren();
}
async function request(op, input = {}) {
  const current = token;
  const response = await fetch("/admin/api/" + op, {
    method: "POST",
    cache: "no-store",
    credentials: "omit",
    headers: { "Content-Type": "application/json", "X-Curio-Admin": current },
    body: JSON.stringify(input),
  });
  if (current !== token) throw new Error("登录状态已变更");
  if (response.ok) {
    const data = await response.json();
    if (current !== token) throw new Error("登录状态已变更");
    return data;
  }
  if (response.status === 401) {
    start("登录已过期，请重新登录");
    throw new Error("登录已过期");
  }
  if (response.status === 422 && input.Command?.Op === "invite issue") {
    const body = await response.json();
    if (body.code === "INVITE_TAKEN")
      throw new Error("这个邀请码已创建过，作废后也不能复用。请换一个。");
  }
  const messages = {
    403:
      op === "register"
        ? "初始化密钥无效或已过期"
        : op === "password"
          ? "当前密码有误"
          : "用户名或密码有误",
    409: "状态已变化，请关闭后重新查看。若在服务器编辑了配置，请先 reload。",
    422: "请检查输入、有效期和配置条件",
    429: "操作过于频繁，请在 6 秒后重试",
  };
  const error = new Error(
    messages[response.status] || "暂时无法确认结果，请核对操作日志",
  );
  error.status = response.status;
  throw error;
}
function errorText(e) {
  return e instanceof TypeError ? "连接中断，请核对操作结果" : e.message;
}
function reveal(form) {
  form.querySelector("[data-show]")?.addEventListener("change", (e) => {
    for (const input of form.querySelectorAll("[data-secret]"))
      input.type = e.target.checked ? "text" : "password";
  });
}
const show =
  '<label class="check"><input type="checkbox" data-show>显示密码</label>';
const newPassword = () =>
  field(
    "新密码",
    "NewPassword",
    "",
    "password",
    'required autocomplete="new-password"',
  ) +
  field(
    "确认密码",
    "confirm",
    "",
    "password",
    'required autocomplete="new-password"',
  ) +
  "<small>至少 12 个字符，最多 72 字节</small>";
function checkPasswords(f) {
  if (f.NewPassword !== f.confirm) throw new Error("两次密码输入不一致");
  if (
    [...f.NewPassword].length < 12 ||
    new TextEncoder().encode(f.NewPassword).length > 72
  )
    throw new Error("密码至少 12 个字符，最多 72 字节");
  delete f.confirm;
}
async function start(message = "") {
  clear();
  const id = serial;
  app.innerHTML =
    '<section class="access"><div class="brand">' +
    brand +
    "</div><h1>中转站管理</h1><p>" +
    site +
    '</p><div id="entry">正在连接…</div></section>';
  try {
    const { register } = await request("state");
    if (id !== serial) return;
    const label = register ? "创建管理员" : "登录";
    $("#entry").innerHTML =
      "<form>" +
      (register
        ? field(
            "初始化密钥",
            "Key",
            "",
            "password",
            'required autocomplete="off"',
          )
        : "") +
      field(
        "管理员用户名",
        "Name",
        "",
        "text",
        'required autocomplete="username" maxlength="64"',
      ) +
      (register
        ? newPassword()
        : field(
            "密码",
            "Password",
            "",
            "password",
            'required autocomplete="current-password"',
          )) +
      show +
      '<output role="alert">' +
      esc(message) +
      '</output><button class="primary">' +
      label +
      "</button></form><details><summary>" +
      (register ? "如何获取密钥？" : "忘记密码？") +
      "</summary>请服务器运维者在站点配置目录运行 <code>curio-relay admin " +
      (register
        ? "claim</code> 领取首次启动密钥。遗失或过期用 <code>curio-relay admin reissue</code> 补发。"
        : "reset</code> 重设密码。") +
      "</details>";
    const form = $("form");
    reveal(form);
    form.onsubmit = async (e) => {
      e.preventDefault();
      const f = Object.fromEntries(new FormData(form));
      const button = form.querySelector("button");
      if (button.disabled) return;
      button.disabled = true;
      button.textContent = "正在提交…";
      try {
        if (register) {
          checkPasswords(f);
          f.Password = f.NewPassword;
          delete f.NewPassword;
        }
        const result = await request(register ? "register" : "login", f);
        if (id !== serial) return;
        token = result.token;
        lastTouch = Date.now();
        shell();
      } catch (err) {
        if (
          register &&
          (err.status === 409 || err instanceof TypeError || err.status >= 500)
        ) {
          start("请核对注册状态后继续");
          return;
        }
        form.querySelector("output").textContent = errorText(err);
      } finally {
        button.disabled = false;
        button.textContent = label;
      }
    };
  } catch (e) {
    if (id === serial) {
      $("#entry").textContent = "站点暂时不可用，正在重新连接…";
      setTimeout(() => {
        if (id === serial) start(message);
      }, 5000);
    }
  }
}

function shell() {
  app.innerHTML =
    '<div class="shell"><aside><div class="brand">' +
    brand +
    "</div><small>" +
    site +
    "</small><nav>" +
    Object.entries(sections)
      .map(
        ([key, label]) =>
          '<button data-nav="' + key + '">' + label + "</button>",
      )
      .join("") +
    '</nav><footer><select aria-label="主题"><option value="dark">深色</option><option value="light">浅色</option><option value="system">跟随系统</option></select><button data-do="password" id="owner">修改密码</button><button data-do="logout">退出登录</button></footer></aside>' +
    '<section id="workspace"><header><button id="menu" aria-label="切换菜单">☰</button><h1></h1><small id="updated"></small></header><output id="feedback" role="status"></output><div id="registration"></div><div id="toolbar"></div><div id="content"></div></section></div>';
  const select = $("footer select");
  select.value = document.documentElement.dataset.theme;
  select.onchange = () => {
    document.documentElement.dataset.theme = select.value;
    try {
      localStorage.setItem("curio-admin-theme", select.value);
    } catch {
      /* Theme still applies for this visit. */
    }
  };
  $("#menu").onclick = () => $("aside").classList.toggle("expanded");
  navigate(section);
}
function navigate(next, values = {}) {
  section = next;
  filter = values;
  page = 0;
  snapshot = undefined;
  previous = undefined;
  history = [];
  $("aside").classList.remove("expanded");
  for (const b of document.querySelectorAll("[data-nav]"))
    b.setAttribute("aria-current", String(b.dataset.nav === section));
  $("h1").textContent = sections[section];
  $("#feedback").textContent = "";
  $("#updated").textContent = "";
  $("#content").textContent = "正在加载…";
  $("#registration").replaceChildren();
  $("#toolbar").innerHTML = toolbar(section);
  for (const el of document.querySelectorAll("#toolbar [name]"))
    el.value = filter[el.name] || (el.name === "q" ? filter.Invite : "") || "";
  $("#workspace").scrollTop = 0;
  refresh();
}
function draw() {
  if (!snapshot) return;
  const focus = document.activeElement;
  const key = focus?.dataset.do,
    target = focus?.dataset.id;
  const html = render(section, snapshot, filter, page, history);
  if (section === "invites")
    $("#registration").innerHTML = registrationPanel(snapshot);
  $("#content").innerHTML = html;
  if (key && !focus.isConnected)
    Array.from(
      document.querySelectorAll("#registration button, #content button"),
    )
      .find((b) => b.dataset.do === key && b.dataset.id === target)
      ?.focus({ preventScroll: true });
}
let reading = false;
async function refresh() {
  reading = true;
  const id = ++serial;
  try {
    const data = await request("snapshot", {
      Section: section,
      Page: page,
      ...(paged() ? filter : {}),
    });
    if (id !== serial || !token) return;
    if (section === "overview") {
      if (previous) {
        const dt = Date.parse(data.time) - Date.parse(previous.time);
        if (dt > 0)
          history = [
            ...history.slice(-29),
            ((data.bytes - previous.bytes) * 1000) / dt,
          ];
      }
      previous = data;
    }
    snapshot = data;
    $("#owner").textContent = data.name + " · 修改密码";
    $("#updated").textContent =
      "更新于 " + new Date(data.time).toLocaleTimeString();
    draw();
  } catch (e) {
    if (id === serial && token) {
      if (!snapshot) $("#content").textContent = errorText(e);
      else
        $("#updated").textContent =
          "上次更新 " + new Date(snapshot.time).toLocaleTimeString();
    }
  } finally {
    if (id === serial) reading = false;
  }
}
const paged = () => ["audit", "users", "invites"].includes(section);
let delay;
app.oninput = (e) => {
  if (!e.target.closest("#toolbar") || !e.target.name) return;
  const el = e.target;
  filter[el.name] =
    el.type === "date"
      ? el.value
        ? Date.parse(el.value) / 1000 + (el.name === "Until" ? 86400 : 0)
        : 0
      : el.value;
  page = 0;
  if (el.name === "q") delete filter.Invite;
  if (paged()) {
    clearTimeout(delay);
    delay = setTimeout(() => {
      if (token && paged()) refresh();
    }, 250);
  } else draw();
};
function modal(title, html, submit, onSubmit) {
  unconfirmed = false;
  if (!dialog.open) openRevision = snapshot?.revision;
  dialog.innerHTML =
    '<form><h2 id="dialog-title">' +
    esc(title) +
    "</h2>" +
    html +
    '<output role="alert"></output><div class="actions"><button type="button" data-close>' +
    (submit ? "取消" : "完成") +
    "</button>" +
    (submit ? '<button class="primary">' + esc(submit) + "</button>" : "") +
    "</div></form>";
  const form = dialog.querySelector("form");
  form.querySelector("[data-close]").onclick = () => {
    if (!busy) dialog.close();
  };
  reveal(form);
  form.onsubmit = async (e) => {
    e.preventDefault();
    if (busy || !onSubmit || unconfirmed) return;
    const btn = form.querySelector(".primary");
    const label = btn.textContent;
    busy = true;
    btn.disabled = true;
    btn.textContent = "正在处理…";
    try {
      await onSubmit(Object.fromEntries(new FormData(form)));
      if (form.isConnected) dialog.close();
    } catch (err) {
      form.querySelector("output").textContent = errorText(err);
      if (
        err.status === 409 ||
        err instanceof TypeError ||
        err.status >= 500 ||
        err instanceof SyntaxError
      ) {
        unconfirmed = true;
        form.querySelector("output").textContent +=
          "。请先关闭并核对结果，避免重复提交。";
        if (token) refresh();
      }
    } finally {
      busy = false;
      btn.disabled = unconfirmed;
      btn.textContent = label;
    }
  };
  if (!dialog.open) dialog.showModal();
  form.querySelector("input,select,button")?.focus();
  return form;
}
dialog.oncancel = (e) => {
  if (busy) e.preventDefault();
};
dialog.onclose = () => {
  if (!dialog.open) dialog.replaceChildren();
};
async function apply(command) {
  const result = await request("apply", {
    Revision: openRevision,
    Command: command,
  });
  const batch = command.Op === "invite revoke" && command.Batch;
  $("#feedback").textContent = batch ? "批次已全部作废，失败 0 个" : "已保存";
  if (command.Op === "invite issue") {
    modal(
      "已生成 " + result.length + " 个邀请码",
      '<p>原码仅显示一次，请在关闭前复制。</p><textarea readonly rows="5">' +
        result.map((x) => esc(x.code)).join("\n") +
        '</textarea><button type="button" id="copy">复制全部</button>',
    );
    $("#copy").onclick = async (e) => {
      const area = dialog.querySelector("textarea");
      try {
        await navigator.clipboard.writeText(area.value);
        e.target.textContent = "已复制";
      } catch {
        area.select();
        e.target.textContent = "请手动复制";
      }
    };
  }
  refresh();
}
app.onclick = async (e) => {
  const b = e.target.closest("button");
  if (!b || !token || busy) return;
  if (b.dataset.nav) return navigate(b.dataset.nav);
  const { do: op, id } = b.dataset;
  if (!op) return;
  if (op === "logout") {
    try {
      await request("logout");
    } catch {
      // Always discard the local token, even when the server is unreachable.
    } finally {
      start();
    }
    return;
  }
  if (op === "password") {
    modal(
      "修改管理员密码",
      field(
        "当前密码",
        "Password",
        "",
        "password",
        'required autocomplete="current-password"',
      ) +
        newPassword() +
        show +
        "<p>修改后所有管理会话将退出。</p>",
      "修改并退出",
      async (f) => {
        checkPasswords(f);
        await request("password", f);
        start("密码已更新，请重新登录");
      },
    );
    return;
  }
  if (!snapshot) return;
  if (op === "page") {
    page = Number(id);
    if (paged()) refresh();
    else draw();
    $("#workspace").scrollTop = 0;
    return;
  }
  action(op, id, snapshot, { modal, apply, navigate });
};
for (const name of ["pointerdown", "keydown", "wheel", "input"])
  document.addEventListener(
    name,
    (e) => {
      if (token && e.isTrusted && Date.now() - lastTouch > 60000) {
        lastTouch = Date.now();
        request("touch").catch(() => {});
      }
    },
    { passive: true },
  );
setInterval(() => {
  if (token && !document.hidden && !busy && !reading) refresh();
}, 6000);
document.addEventListener("visibilitychange", () => {
  if (token && !document.hidden) refresh();
});
window.addEventListener("pagehide", clear);
window.addEventListener("pageshow", (e) => {
  if (e.persisted) start();
});
start();
