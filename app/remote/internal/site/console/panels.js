export const sections = {
  overview: "概览",
  users: "用户",
  invites: "注册与邀请",
  plans: "套餐与配额",
  live: "在线设备与连接",
  settings: "服务器配置",
  audit: "操作日志",
};
const labels = {
  active: "正常",
  relay_paused: "中转已暂停",
  banned: "已封禁",
  ready: "可兑换",
  expired: "已过期",
  used: "已用完",
  revoked: "已作废",
  ok: "成功",
  failed: "失败",
  pending: "待核对",
  invite_code: "邀请码",
  static_token: "站点令牌",
  none: "开放注册",
};
const kinds = {
  node: "在线电脑",
  web: "网页",
  active: "加密中转",
  p2p: "公网 P2P 直连",
  lan: "局域网直连",
  waiting: "候位",
};
const actions = {
  "registration open": "开启免邀请码注册",
  "registration update": "更换免邀请码注册套餐",
  "token enable": "启用站点令牌",
  "token disable": "停用站点令牌",
  "default plan": "保存默认套餐",
  "registration close": "关闭免邀请码注册",
  "invite issue": "生成邀请码",
  "invite revoke": "作废邀请码",
  "account plan": "调整个人配额",
  "account assign": "指定共享套餐",
  "account ban": "封禁",
  "account unban": "解封",
  "account restore": "恢复中转",
  "plan set": "保存套餐",
  configure: "保存配置",
  disconnect: "断开连接",
  register: "创建管理员",
  login: "登录",
  logout: "退出",
  password: "修改密码",
  "admin claim": "领取密钥",
  "admin reissue": "补发密钥",
  "admin reset": "重设密码",
  reload: "重载配置",
};
export const escapeHTML = (v) =>
  String(v ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
const e = escapeHTML;
const button = (op, label, id = "", style = "") =>
  `<button data-do="${op}" data-id="${e(id)}" class="${style}">${e(label)}</button>`;
export const field = (label, name, value = "", type = "text", attr = "") =>
  `<label>${e(label)}<input type="${type}" ${type === "password" ? "data-secret" : ""} name="${name}" value="${e(value)}" ${attr}></label>`;
function select(label, name, options, current = "") {
  return `<label>${e(label)}<select name="${name}">${Object.entries(options)
    .map(
      ([k, v]) =>
        `<option value="${e(k)}" ${k === current ? "selected" : ""}>${e(v)}</option>`,
    )
    .join("")}</select></label>`;
}
const num = (label, name, value, max = Number.MAX_SAFE_INTEGER) =>
  field(label, name, value, "number", `required min="1" max="${max}"`);
const date = (t) => (t ? new Date(t * 1000).toLocaleString() : "长期有效");
const GB = 1_000_000_000;
const MBPS = 125_000; // 1 Mbps = 1,000,000 bits/s = 125,000 bytes/s.
function quantity(bytes, unit) {
  // Keep the fractional part separate so large quotas retain individual bytes.
  const remainder = bytes % unit;
  const fraction = (remainder / unit)
    .toFixed(9)
    .slice(1)
    .replace(/\.?0+$/, "");
  return (bytes - remainder) / unit + fraction;
}
const traffic = (n) => quantity(n, GB) + " GB";
const speed = (n) => quantity(Math.round(n), MBPS) + " Mbps";
const quotaField = (label, name, bytes, unit, min = 1) =>
  field(
    label,
    name,
    quantity(bytes, unit),
    "number",
    `required inputmode="decimal" min="${quantity(min, unit)}" step="${quantity(1, unit)}"`,
  );
function toBytes(value, unit, label, min = 1) {
  if (!/^\d*\.?\d+$/.test(value))
    throw new Error(`请用普通十进制数字填写${label}`);
  const [whole, fraction = ""] = value.split(".");
  const bytes =
    Number(whole) * unit + Math.round(Number("0." + fraction) * unit);
  if (!Number.isSafeInteger(bytes) || bytes < min)
    throw new Error(`${label}超出可用范围`);
  const decimals = fraction.replace(/0+$/, "");
  if (
    quantity(bytes, unit) !==
    Number(whole) + (decimals ? "." + decimals : "")
  )
    throw new Error(
      `${label}必须能换算为整数${unit === GB ? "字节" : "字节/秒"}`,
    );
  return bytes;
}
const pill = (s) => `<span class="pill ${e(s)}">${e(labels[s] || s)}</span>`;
const detail = (k, v) =>
  `<div class="pair"><small>${e(k)}</small><span>${e(v)}</span></div>`;
const publicPlans = (d) => d.plans.filter((p) => p.id.length < 36);
const planOptions = (d) =>
  Object.fromEntries(publicPlans(d).map((p) => [p.id, p.id]));
const bandwidth = (rate) => (rate ? speed(rate) : "不限速");
const planSummary = (p) =>
  `${p.slots} 条 · 日常 ${bandwidth(p.normalRate)} · 每日 ${p.daily ? traffic(p.daily) : "不限"} · 每月 ${traffic(p.monthly)} · 超额 ${speed(p.rate)}`;
function currentLimit(p) {
  const daily = p.daily > 0 && p.today >= p.daily;
  const monthly = p.used >= p.monthly;
  if (!daily && !monthly) return bandwidth(p.normalRate);
  const reason = monthly ? (daily ? "日、月" : "月") : "日";
  return (
    reason + "额度已用完 · " + speed(Math.min(p.normalRate || p.rate, p.rate))
  );
}
function showQuota(form, d) {
  const plan = d.plans.find((p) => p.id === form.elements.Plan.value);
  form.querySelector("[data-quota]").textContent = planSummary(plan);
}
const planFields = (p) =>
  num("并发连接数", "Slots", p.slots) +
  quotaField("日常带宽（Mbps）", "NormalRate", p.normalRate, MBPS, 0) +
  quotaField("每日流量（GB）", "Daily", p.daily, GB, 0) +
  quotaField("每月流量（GB）", "Monthly", p.monthly, GB) +
  quotaField("超额后带宽（Mbps）", "Rate", p.rate, MBPS) +
  "<small>日常带宽和每日流量填 0 表示不限。上下行合计，按 UTC 重置。日或月额度用完后共用超额带宽，且不超过日常上限。</small>";
const planData = (f) => ({
  Slots: +f.Slots,
  NormalRate: toBytes(f.NormalRate, MBPS, "日常带宽", 0),
  Daily: toBytes(f.Daily, GB, "每日流量", 0),
  Monthly: toBytes(f.Monthly, GB, "每月流量"),
  Rate: toBytes(f.Rate, MBPS, "超额后带宽"),
});
const impact = (p) =>
  `<p>涉及 ${p.accounts} 个账号、${p.invites} 个可兑换邀请码。已用流量和现有连接保留。</p>`;
const planName = (p) => (p.length === 36 ? "独立档" : p);
const count = (d, kind, account) =>
  d.live.filter((r) => r.Kind === kind && (!account || r.Account === account))
    .length;
function paths(d, account) {
  const routes = ["lan", "p2p", "active", "waiting"]
    .map((kind) => [kind, count(d, kind, account)])
    .filter(([, n]) => n)
    .map(([kind, n]) => kinds[kind] + " × " + n);
  if (routes.length) return routes.join(" · ");
  return d.live.some((r) => r.Account === account) ? "在线，暂无已确认连接" : "未连接站点";
}
const inviteStatus = (i, d) =>
  i.revoked_at
    ? "revoked"
    : i.expires_at && i.expires_at * 1000 <= Date.parse(d.time)
      ? "expired"
      : i.used >= i.max_uses
        ? "used"
        : "ready";

export function toolbar(section) {
  const query = (label) => field(label, "q", "", "search");
  if (section === "users")
    return (
      query("用户名、账号 ID、套餐、邀请码 ID 或批次") +
      select("状态", "status", {
        "": "全部",
        active: "正常",
        relay_paused: "中转已暂停",
        banned: "已封禁",
      })
    );
  if (section === "invites")
    return (
      query("邀请码 ID 或批次") +
      select("状态", "status", {
        "": "全部",
        ready: "可兑换",
        used: "已用完",
        expired: "已过期",
        revoked: "已作废",
      })
    );
  if (section === "live")
    return (
      query("用户名或账号 ID") + select("类型", "status", { "": "全部", ...kinds })
    );
  if (section === "plans")
    return query("套餐名称") + button("plan", "新建套餐", "", "primary");
  if (section === "audit")
    return (
      field("开始日期 UTC", "From", "", "date") +
      field("结束日期 UTC", "Until", "", "date") +
      select("来源", "Source", { "": "全部", Web: "Web", CLI: "CLI" }) +
      select("操作", "Action", { "": "全部", ...actions }) +
      field("对象 ID", "Target", "", "search") +
      select("结果", "Result", {
        "": "全部",
        ok: "成功",
        failed: "失败",
        pending: "待核对",
      })
    );
  return "";
}
function registrationStatus(d) {
  if (d.mode === "static_token") return "需站点令牌";
  if (d.mode === "none") return "不限人数";
  if (d.registrationLeft)
    return `剩余 ${d.registrationLeft} / ${d.registrationTotal} 人`;
  return d.registrationTotal ? "名额已用完" : "已关闭";
}

export function registrationPanel(d) {
  const token = d.mode === "static_token";
  const open = !!d.registrationPlan;
  const controls = open
    ? button("registration update", "编辑") +
      button("registration close", "关闭")
    : button("registration open", "开启");
  return (
    '<article class="listing">' +
    row(
      "邀请码注册",
      "按邀请码绑定的套餐注册",
      token ? "已暂停" : '<span class="pill active">已开启</span>',
      token ? "" : button("issue", "生成邀请码", "", "primary"),
    ) +
    row(
      "免邀请码注册",
      open
        ? "套餐 · " + d.registrationPlan
        : token
          ? "已暂停"
          : "目前仅凭邀请码注册",
      registrationStatus(d),
      token ? "" : controls,
    ) +
    row(
      "高级设置",
      "站点令牌",
      token ? "已启用，注册和重新登录需要令牌" : "未启用",
      button("token", "设置"),
    ) +
    "</article><h2>邀请码</h2>"
  );
}

function overview(d, history) {
  const month = d.time.slice(0, 7);
  const last = new Date(
    Date.UTC(+month.slice(0, 4), +month.slice(5), 0),
  ).getUTCDate();
  const rate = history.length ? speed(history.at(-1)) : "暂无数据";
  const metrics = [
    ["在线账号", new Set(d.live.map((i) => i.Account)).size, ""],
    ["在线电脑", count(d, "node"), "node"],
    ["局域网直连", count(d, "lan"), "lan"],
    ["公网 P2P 直连", count(d, "p2p"), "p2p"],
    ["活跃中转", count(d, "active"), "active"],
    ["候位", count(d, "waiting"), "waiting"],
  ];
  const max = Math.max(1, ...history);
  return `<div class="metrics">${metrics.map(([name, n, id]) => `<button data-do="metric" data-id="${id}"><small>${name}</small><strong>${n}</strong></button>`).join("")}</div>
 <article><div class="row"><div><small>实时带宽</small><h2>${rate}</h2></div><div><small>本月累计中转流量</small><h2>${traffic(d.monthly)}</h2></div></div>
 <div class="bars" aria-label="最近 30 次采样">${history.map((x) => `<meter min="0" max="${max}" value="${x}" title="${speed(x)}"></meter>`).join("")}</div>
 <small>${month}-01 至 ${month}-${last} UTC · 仅统计中转业务载荷</small></article>
 <article class="listing">${row("注册与邀请", d.registrationPlan ? "免码套餐 · " + d.registrationPlan : "", d.mode === "static_token" ? "需站点令牌" : "免邀请码注册 · " + registrationStatus(d), button("invites", "管理"))}</article>
 <h2>常用操作</h2><div class="actions">${d.mode !== "static_token" ? button("issue", "生成邀请码", "", "primary") : ""}${button("accounts", "查看用户")}${button("connections", "查看连接")}</div>`;
}
const row = (name, sub, body, controls = "") =>
  `<div class="row"><div><b>${e(name)}</b><small>${e(sub)}</small></div><div>${body}</div><div class="actions">${controls}</div></div>`;
export function render(section, d, f, page, history) {
  const match = (status, ...values) =>
    (!f.status || f.status === status) &&
    (!f.q ||
      values.some((v) =>
        String(v ?? "")
          .toLowerCase()
          .includes(f.q.toLowerCase()),
      ));
  let items, view;
  switch (section) {
    case "overview":
      return overview(d, history);
    case "settings": {
      return (
        "<article>" +
        detail("站点地址", location.origin) +
        detail("运行版本", d.version) +
        detail(
          "证书",
          {
            acme: "ACME 自动管理",
            proxy: "由 HTTPS 反向代理管理",
            files: "已加载本机证书",
            self_signed: "已加载自签证书",
          }[d.tls],
        ) +
        (d.certUntil ? detail("证书到期", date(d.certUntil)) : "") +
        (d.fingerprint ? detail("证书指纹", d.fingerprint) : "") +
        '<div class="actions">' +
        button("invites", "管理注册方式") +
        button("plans", "管理套餐") +
        "</div>" +
        "</article>"
      );
    }
    case "users":
      items = d.users;
      view = (a) =>
        row(
          a.username,
          planName(a.plan_id) + " · 本月已用 " + traffic(a.used),
          pill(a.status) + "<small>" + e(paths(d, a.id)) + "</small>",
          button("user", "详情", a.id),
        );
      break;
    case "live":
      items = d.live.filter((a) => match(a.Kind, a.Account, a.Username));
      view = (a) =>
        row(
          a.Username + " · " + kinds[a.Kind],
          a.Account,
          e(a.Source && a.Target
            ? a.Source.slice(0, 8) + " → " + a.Target.slice(0, 8)
            : a.ID.slice(0, 8)) +
            "<small>" + e(new Date(a.Since).toLocaleString()) + "</small>",
          ["active", "waiting"].includes(a.Kind)
            ? button("disconnect", "断开", a.ID, "danger")
            : "",
        );
      break;
    case "invites":
      items = d.invites;
      view = (i) =>
        row(
          i.batch || "未分批",
          "套餐 · " + i.plan_id + " · " + i.id,
          pill(inviteStatus(i, d)) + " " + i.used + "/" + i.max_uses,
          button("invite", "详情", i.id),
        );
      break;
    case "plans":
      items = publicPlans(d).filter((p) => match("", p.id));
      view = (p) =>
        row(
          p.id,
          p.accounts +
            " 个账号 · " +
            p.invites +
            " 个可兑换邀请码" +
            (d.registrationPlan === p.id ? " · 当前用于免邀请码注册" : ""),
          planSummary(p),
          button("plan", "编辑", p.id),
        );
      break;
    case "audit":
      items = d.events;
      view = (a) =>
        row(
          actions[a.action] || a.action,
          a.source + " · " + date(a.at),
          e(a.target) + "<small>" + e(a.summary) + "</small>",
          pill(a.result),
        );
      break;
  }
  const start = ["users", "invites", "audit"].includes(section) ? 0 : page * 20;
  return (
    (section === "live"
      ? "<small>直连由两端在线确认，不占中转名额。设备编号仅在本次在线期间有效。</small>"
      : "") +
    '<article class="listing">' +
    (items
      .slice(start, start + 20)
      .map(view)
      .join("") || "<p>暂无符合条件的记录</p>") +
    '</article><div class="actions">' +
    (page ? button("page", "上一页", page - 1) : "") +
    "<small>第 " +
    (page + 1) +
    " 页</small>" +
    (items.length > start + 20 ? button("page", "下一页", page + 1) : "") +
    "</div>"
  );
}

function secondary(label, fn) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.textContent = label;
  btn.onclick = fn;
  document.querySelector("dialog .actions").prepend(btn);
}
export function action(op, id, d, { modal, apply, navigate }) {
  if (op === "metric" || op === "connections")
    return navigate("live", { status: id });
  if (op === "accounts") return navigate("users");
  if (op === "invites" || op === "plans") return navigate(op);
  if (op === "token") {
    const enabled = d.mode === "static_token";
    const blocked = enabled
      ? ""
      : d.registrationPlan
        ? "请先关闭免邀请码注册。"
        : !d.hasToken
          ? "请先在服务器配置有效的 token_file。"
          : "";
    const command = enabled ? "token disable" : "token enable";
    modal(
      "站点令牌",
      "<p>" +
        (enabled
          ? "停用后恢复仅凭邀请码注册，重新登录无需令牌。"
          : "启用后暂停邀请码和免邀请码注册。注册及重新登录均需令牌，新账号使用默认套餐。") +
        "已有登录继续有效。</p><small>" +
        blocked +
        "</small>",
      blocked ? "" : actions[command],
      blocked ? undefined : () => apply({ Op: command }),
    );
    return;
  }
  if (op === "registration open" || op === "registration update") {
    const opening = op === "registration open";
    const form = modal(
      actions[op],
      (opening
        ? select("注册名额", "Limit", {
            limited: "限制人数",
            unlimited: "不限人数",
          }) + num("本轮开放名额（人）", "Count", "")
        : detail("本轮名额", registrationStatus(d))) +
        select(
          "注册套餐",
          "Plan",
          planOptions(d),
          d.registrationPlan || "default",
        ) +
        "<small data-quota></small>" +
        (opening
          ? "<p>未填邀请码时使用此套餐。填写有效邀请码的用户不占免码名额。</p>"
          : "<p>只影响后续免码注册，已注册账号和剩余名额不变。如需调整人数，请关闭后重新开启。</p>"),
      opening ? "开启" : "保存",
      (f) =>
        apply({
          Op: op,
          Plan: f.Plan,
          ...(opening
            ? f.Limit === "unlimited"
              ? { Unlimited: true }
              : { Count: +f.Count }
            : {}),
        }),
    );
    const sync = () => {
      const fields = form.elements;
      showQuota(form, d);
      if (!opening) return;
      const unlimited = fields.Limit.value === "unlimited";
      fields.Count.disabled = unlimited;
      fields.Count.closest("label").hidden = unlimited;
      form.querySelector(".primary").textContent = unlimited
        ? "不限人数开放"
        : fields.Count.value
          ? "开放 " + fields.Count.value + " 个名额"
          : "开启";
    };
    form.oninput = sync;
    sync();
    return;
  }
  if (op === "registration close") {
    modal(
      actions[op],
      "<p>关闭后立即恢复仅凭邀请码注册。" +
        (d.registrationLeft
          ? "将放弃剩余 " + d.registrationLeft + " 个名额。"
          : "") +
        "</p>",
      "关闭免邀请码注册",
      () => apply({ Op: op }),
    );
    return;
  }
  if (op === "issue") {
    const form = modal(
      "生成邀请码",
      select("生成方式", "Mode", { random: "随机生成", custom: "自定义" }) +
        num("生成数量", "Count", 1, 1000) +
        field(
          "自定义邀请码（1～128 个字符，区分大小写）",
          "CustomCode",
          "",
          "text",
          'required autocomplete="off" autocapitalize="off" spellcheck="false"',
        ) +
        num("每码可用次数", "MaxUses", 1) +
        num("有效天数", "days", 7, 36500) +
        select("套餐", "Plan", planOptions(d), "default") +
        "<small data-quota></small>" +
        field("批次", "Batch", "", "text", 'maxlength="128"') +
        field("备注", "Note", "", "text", 'maxlength="256"'),
      "生成",
      ({ Mode, Count, CustomCode, MaxUses, days, ...rest }) => {
        const custom = Mode === "custom";
        const code = CustomCode?.trim();
        if (custom && (!code || [...code].length > 128 || /\p{Cc}/u.test(code)))
          throw new Error("请输入 1～128 个字符，不能包含控制字符。");
        return apply({
          ...rest,
          Op: "invite issue",
          Count: custom ? 1 : +Count,
          ...(custom ? { CustomCode: code } : {}),
          MaxUses: +MaxUses,
          TTL: +days * 86400000000000,
        });
      },
    );
    const sync = () => {
      const { Mode, Count, CustomCode } = form.elements;
      const custom = Mode.value === "custom";
      Count.disabled = Count.closest("label").hidden = custom;
      CustomCode.disabled = CustomCode.closest("label").hidden = !custom;
      showQuota(form, d);
    };
    form.oninput = sync;
    sync();
    return;
  }
  if (op === "invite") {
    const i = d.invites.find((x) => x.id === id);
    modal(
      "邀请码详情",
      detail("ID", id) +
        detail("套餐", i.plan_id) +
        detail("批次", i.batch || "无") +
        detail("备注", i.note || "无") +
        detail("已兑换", i.used + " / " + i.max_uses) +
        detail("有效期", date(i.expires_at)),
    );
    secondary("关联账号", () => {
      document.querySelector("dialog").close();
      navigate("users", { Invite: id });
    });
    function revoke(batch) {
      const size = batch ? i.batch_size : 1;
      const affected = batch ? i.batch_affected : i.affected;
      modal(
        batch ? "作废整个批次" : "作废邀请码",
        detail(batch ? "批次" : "ID", batch ? i.batch : id) +
          `<p>将停止 ${size} 个码的后续兑换。已注册的账号默认可继续使用。</p>` +
          (affected
            ? `<label class="check"><input type="checkbox" name="pause">同时暂停 ${affected} 个账号的中转并清退网页会话，保留有效直连</label>`
            : ""),
        "确认作废",
        (f) =>
          apply({
            Op: "invite revoke",
            ...(batch ? { Batch: i.batch } : { ID: id }),
            Suspend: !!f.pause,
          }),
      );
    }
    if (!i.revoked_at || i.affected) secondary("作废", () => revoke(false));
    if (i.batch) secondary("作废批次", () => revoke(true));
    return;
  }
  if (op === "user") {
    const a = d.users.find((x) => x.id === id),
      p = { ...a, id: a.plan_id },
      identity = detail("用户名", a.username) + detail("账号 ID", id);
    modal(
      "账号详情",
      identity +
        detail("状态", labels[a.status]) +
        detail("当前连接", paths(d, id)) +
        detail("注册", date(a.created_at)) +
        detail("邀请码", a.invite_id || "无") +
        detail("批次", a.batch || "无") +
        detail("套餐", planName(p.id)) +
        detail(
          "今日用量（UTC）",
          traffic(a.today) + " / " + (p.daily ? traffic(p.daily) : "不限"),
        ) +
        detail(
          "本月用量（UTC）",
          traffic(a.used) + " / " + traffic(p.monthly),
        ) +
        detail(
          "并发",
          count(d, "active", id) +
            " / " +
            p.slots +
            " · 候位 " +
            count(d, "waiting", id),
        ) +
        detail("当前限速", currentLimit(p)),
    );
    secondary("调整配额", () =>
      modal("独立配额", identity + planFields(p), "保存", (f) =>
        apply({ Op: "account plan", ID: id, ...planData(f) }),
      ),
    );
    secondary("指定套餐", () =>
      modal(
        "使用共享套餐",
        identity +
          select("套餐", "Plan", planOptions(d), p.id) +
          "<p>此账号将跟随共享套餐变化，已用量保留。</p>",
        "应用",
        (f) => apply({ Op: "account assign", ID: id, Plan: f.Plan }),
      ),
    );
    function change(cmd, text) {
      const op = "account " + cmd;
      modal(
        actions[op],
        identity + "<p>" + text + "</p>",
        "确认" + actions[op],
        () => apply({ Op: op, ID: id }),
      );
    }
    if (a.status === "banned")
      secondary("解封", () => change("unban", "允许重新登录，不恢复原会话。"));
    else {
      secondary("封禁", () =>
        change(
          "ban",
          "撤销该账号的全部站点登录并断开站点连接。离线直连在收到撤销或证明到期后停止。",
        ),
      );
      if (a.status === "relay_paused")
        secondary("恢复中转", () =>
          change("restore", "允许该账号重新使用中转。"),
        );
    }
    return;
  }
  if (op === "disconnect") {
    const item = d.live.find((x) => x.ID === id);
    modal(
      "断开连接",
      detail("账号", item.Account) +
        detail("连接", id) +
        "<p>仅断开这条连接。客户端可以重新连接。</p>",
      "断开",
      () => apply({ Op: "disconnect", ID: id }),
    );
    return;
  }
  if (op === "plan") {
    const p = d.plans.find((x) => x.id === id);
    modal(
      id ? "编辑套餐" : "新建套餐",
      (p
        ? detail("名称", id) + detail("当前配额", planSummary(p))
        : field(
            "名称（小写字母开头）",
            "ID",
            "",
            "text",
            'required pattern="[a-z][a-z0-9_\\-]{0,31}"',
          )) +
        planFields(p || d.plans[0]) +
        (p ? impact(p) : "") +
        (id && id === d.registrationPlan
          ? "<small>当前用于免邀请码注册</small>"
          : ""),
      "保存",
      (f) => {
        if (!id && d.plans.some((p) => p.id === f.ID))
          throw new Error("套餐名称已存在，请从列表编辑");
        if (id === "default")
          return apply({ Op: "default plan", ...planData(f) });
        return apply({ Op: "plan set", ID: id || f.ID, ...planData(f) });
      },
    );
    return;
  }
}
