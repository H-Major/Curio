import type { Part, Versions } from '@/types/versions';

export const programActions = {
  install: '一键安装',
  'versions/update': '更新版本',
  'versions/rollback': '回退版本',
  uninstall: '卸载程序',
};
export const existingProgramLabel = '使用已有程序';
export const programSources = {
  managed: '由 CurioTree 管理',
  host: '由用户自行管理',
  missing: '未安装',
};

export const parts: Record<Part, string> = {
  cli: 'Codex CLI',
  adapter: 'ACP 连接组件',
  opencode: 'OpenCode',
  dsh: 'dsh CLI',
  antigravity: 'Antigravity CLI',
};

export function names(versions: Versions) {
  return (Object.keys(versions) as Part[])
    .map((key) => parts[key] + ' ' + versions[key])
    .join('、');
}

export function size(value: number) {
  return value < 1024 ** 2
    ? Math.floor(value / 1024) + ' KiB'
    : (Math.floor((value / 1024 ** 2) * 10) / 10).toFixed(1) + ' MiB';
}

export const versionMessages: Record<string, string> = {
  VERSION_STALE: '收到的版本信息早于本机记录或有冲突，已保留本机记录。',
  VERSION_EXTERNAL: '请在服务电脑上通过原渠道更新已有程序，再重新检测。',
  VERSION_BUSY: '已有其他安装任务，请等待完成或取消后重试。',
  INSTALL_VERSION_MISMATCH: '程序报告的版本与安装包不符，已停止安装。请重新检查更新。',
  INSTALL_REFRESH: '新版本已生效，暂时无法刷新连接状态。请点击「重新检测」。',
  INSTALL_FAILED: '操作未完成，请重试或指定已安装的程序。',
  VERSION_REVOKED: '该版本已停用，不能再使用。',
  VERSION_INCOMPLETE: '程序或配套组件已变化，请重新检测。',
  VERSION_NO_PREVIOUS: '服务电脑上没有可回退的版本。',
  VERSION_DATA: '旧版无法读取当前数据，不能回退。',
  VERSION_NEWER: '当前版本比推荐版新，将保留当前版本。',
  VERSION_CHANGED: '程序或推荐版已变化，请重新核对。',
  VERSION_STORAGE: '无法读取本机版本记录，请检查应用目录和权限。',
  VERSION_EXPIRED: '版本信息已过期或电脑时间不准确，请检查时间并重试。',
  VERSION_INVALID: '版本信息未通过验证，请稍后重试。',
  VERSION_UNSUPPORTED: '暂无适合这台电脑的版本，请更新 CurioTree 或指定已有程序。',
  VERSION_NETWORK: '暂时无法连接版本服务，请稍后重试。',
  INSTALL_SPACE: '磁盘空间不足，请释放空间后重试。',
  INSTALL_NETWORK: '无法完成下载，请检查网络或切换线路后重试。',
  INSTALL_MISSING: '下载源已不再提供安装包，请检查更新或指定已有程序。',
  INSTALL_INCOMPATIBLE: '版本不兼容，请检查更新或指定其他程序。',
  INSTALL_INTEGRITY: '文件完整性校验失败，未执行该文件。请切换线路或重试。',
  INSTALL_PERMISSION: '无法写入应用目录，请检查权限或指定已安装的程序。',
  INSTALL_UNSUPPORTED: '当前系统或架构暂无兼容的安装包，请手动指定程序。',
  INSTALL_CHECK_FAILED: '新程序未通过复检，请检查系统兼容性或指定其他程序。',
  PROGRAM_CHANGED: '安装期间程序选择已变化，已保留最新选择。',
  PROGRAM_TIMEOUT: '程序检测超时，请稍后重试。',
  PROGRAM_SETTINGS: '本机设置保存失败，请检查应用目录的权限。',
  BRANCH_BUSY: '程序正在运行，请等待当前任务或登录结束后重试。',
  OPENCODE_BUSY: 'OpenCode 正在使用，请稍后重试。',
  OPENCODE_ISOLATION: '无法确认隔离环境，请在安全设置中重新检测。',
  SANDBOX_CHECK_FAILED: '无法确认沙箱状态，已停止切换。请在安全设置中重新检测。',
};
