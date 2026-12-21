// Run only on the old local CurioTree page before the offline migration.
// No network requests or source storage mutations.
(() => {
  "use strict";
  if (
    window !== window.top ||
    location.protocol !== "http:" ||
    !["localhost", "127.0.0.1", "[::1]"].includes(location.hostname)
  ) {
    throw new Error("只能在旧版本机 HTTP 站点导出偏好。");
  }
  const values = {};
  const key = "curiotree.ui.prefs.v1";
  const options = {
    theme: ["dark", "light", "system"],
    accentColor: [
      "neutral",
      "terracotta",
      "forest",
      "ocean",
      "indigo",
      "rose",
      "amber",
      "custom",
    ],
    markdownTheme: ["codex", "paper", "ocean", "kanagawa"],
    sendShortcut: ["enter", "ctrl_enter"],
    workspaceViewMode: ["single", "dual"],
    materialsDrawerOpen: [true, false],
  };
  try {
    const raw = localStorage.getItem(key);
    const settings = raw && raw.length <= 4096 && JSON.parse(raw);
    const safe = {};
    for (const [name, choices] of Object.entries(options)) {
      if (choices.includes(settings[name])) safe[name] = settings[name];
    }
    const { fontSize, chatWidth, customAccentColor } = settings;
    if (Number.isInteger(fontSize) && fontSize >= 12 && fontSize <= 22)
      safe.fontSize = fontSize;
    if (Number.isInteger(chatWidth) && chatWidth >= 560 && chatWidth <= 1200)
      safe.chatWidth = chatWidth;
    if (
      typeof customAccentColor === "string" &&
      /^#[0-9a-f]{6}$/i.test(customAccentColor)
    )
      safe.customAccentColor = customAccentColor;
    if (Object.keys(safe).length) values[key] = JSON.stringify(safe);
  } catch {
    /* Invalid old preferences must not block other valid layout values. */
  }
  const collapsed = localStorage.getItem("curiotree.sidebar.collapsed");
  if (collapsed === "true" || collapsed === "false")
    values["curiotree.sidebar.collapsed"] = collapsed;
  for (const [name, min, max] of [
    ["curiotree.sidebar.width", 240, 420],
    ["curiotree.dual.splitRatio", 30, 70],
  ]) {
    const number = Number(localStorage.getItem(name));
    if (number >= min && number <= max) values[name] = String(number);
  }
  if (!Object.keys(values).length) throw new Error("未找到可导出的设备偏好。");
  const json = JSON.stringify({ format: "curiotree-ui-v1", values });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(
    new Blob([json], { type: "application/json" }),
  );
  link.download = "curiotree-ui.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
})();
