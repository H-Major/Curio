import type { Part, Versions } from '@/types/versions';

export const programActions = {
  install: '一键安装',
  'versions/update': '更新版本',
  'versions/rollback': '退回上一版',
  uninstall: '卸载程序',
};
export const existingProgramLabel = '选择已有程序';
export const programSources = {
  managed: 'Curio 自动管理',
  host: '电脑上已安装',
  missing: '未安装',
};

export const parts: Record<Part, string> = {
  cli: 'Codex 程序',
  adapter: 'Codex 连接组件',
  opencode: 'OpenCode',
  dsh: 'DeepSeek Harness 程序',
  'workbuddy-code-cn': 'WorkBuddy Code CN',
  antigravity: 'Antigravity 程序',
};

export function names(versions: Versions) {
  return (Object.keys(versions) as Part[])
    .map((key) => parts[key] + ' ' + versions[key])
    .join('、');
}

export function size(value: number) {
  return value < 1024 ** 2
    ? Math.floor(value / 1024) + ' KB'
    : (Math.floor((value / 1024 ** 2) * 10) / 10).toFixed(1) + ' MB';
}

export const versionMessages: Record<string, string> = {
  VERSION_STALE: '获取的版本信息较旧，已保留当前记录。',
  VERSION_EXTERNAL: '这个程序由你自己安装管理，请通过原来的方式更新后再点「重新检测」。',
  VERSION_BUSY: '正在安装或更新其他程序，请等完成或取消后再试。',
  INSTALL_VERSION_MISMATCH: '安装后的程序版本与预期不符，已停止安装，请重新检查更新。',
  INSTALL_REFRESH: '新版本已装好，但暂时没能刷新状态，请点「重新检测」。',
  INSTALL_FAILED: '安装未完成，请重试或改用本机已安装的程序。',
  VERSION_REVOKED: '这个版本已停用，不能继续使用。',
  VERSION_INCOMPLETE: '程序或所需组件有变化，请重新扫描确认。',
  VERSION_NO_PREVIOUS: '没有可用的上一版程序。',
  VERSION_DATA: '上一版程序无法读取当前数据，不能退回。',
  VERSION_NEWER: '当前版本已经比推荐版本更新，将保留当前版本。',
  VERSION_CHANGED: '程序或可用版本刚有变化，请刷新后再操作。',
  VERSION_STORAGE: '无法读取本机版本记录，请检查应用目录权限。',
  VERSION_EXPIRED: '版本信息已过期或电脑时间不准，请检查系统时间后重试。',
  VERSION_INVALID: '版本信息校验失败，请稍后再试。',
  VERSION_UNSUPPORTED: '暂无适合这台电脑的安装包，请更新 Curio 或改用已有程序。',
  VERSION_NETWORK: '暂时连不上版本服务器，请稍后再试。',
  INSTALL_SPACE: '磁盘空间不足，请清理空间后再试。',
  INSTALL_NETWORK: '下载中断，请检查网络或换一条下载线路重试。',
  INSTALL_MISSING: '下载地址已失效，请重新检查更新或改用已有程序。',
  INSTALL_INCOMPATIBLE: '这个版本不兼容，请检查更新或换其他程序。',
  INSTALL_INTEGRITY: '下载的文件校验不通过，已停止安装，请换条线路重试。',
  INSTALL_PERMISSION: '无法写入应用目录，请检查权限或改用已有程序。',
  INSTALL_UNSUPPORTED: '当前系统暂无适配的安装包，请手动选择已有程序。',
  INSTALL_CHECK_FAILED: '装好后检测没通过，请检查系统是否兼容，或改用其他程序。',
  PROGRAM_CHANGED: '安装期间程序设置已变化，已保留最新设置。',
  PROGRAM_TIMEOUT: '检测程序超时，请稍后再试。',
  PROGRAM_SETTINGS: '保存本机设置失败，请检查应用目录权限。',
  BRANCH_BUSY: '程序正在回答问题或登录中，请等结束后再试。',
  OPENCODE_BUSY: 'OpenCode 正在使用中，请稍后再试。',
  OPENCODE_ISOLATION: '暂时无法确认 OpenCode 运行状态，请在 Harness 设置里重新扫描。',
  SANDBOX_CHECK_FAILED: '暂时无法确认程序状态，已停止切换。请在 Harness 设置中重新检测。',
};
