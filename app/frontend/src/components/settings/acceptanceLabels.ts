import type { Combo } from '@/composables/useAcceptance';

const messages: Record<string, string> = {
  program_busy: '程序仍在使用，请在任务结束后重新发布',
  disk_full: '空间不足，请清理后重新发布',
  queued: '排队中',
  discovering: '正在查找目标版本',
  verifying: '正在准备验收副本',
  testing: '隔离验收中',
  cleaning: '正在清理临时环境',
  needs_choice: '待确认',
  passed: '验收通过',
  unchanged: '已具备执行资格，无需重复验收',
  cancelled: '已取消',
  interrupted: '验收已中断',
  failed: '验收未通过',
  blocked: '暂不能验收',
  cleanup: '需清理上次的临时环境',
  sandbox_off: '请先在安全设置中开启沙箱',
  sandbox: '请在安全设置中准备沙箱组件',
  environment_missing: '上次因环境未就绪，验收未启动',
  unsupported: '此平台或程序布局暂不支持自动验收',
  source_unavailable: '暂时无法获取官方文件',
  file_mismatch: '程序文件或版本发生变化，请重新检测',
  evidence_incomplete: '验收证据不完整，不能发布',
  test_failed: '验收未通过',
  cleanup_failed: '清理失败，请重新清理临时环境',
  session_lost: '操作授权已失效',
  retest_required: '兼容性要求已变化，请重新验收',
  revoked: '此组合已停用',
  resume_required: '资格已恢复，等待管理员确认恢复使用',
  pending: '待处理',
  signing: '正在签发',
  committed: '正在核对清单',
  active: '本实例清单已生效',
  conflict: '程序或策略已变化，请重新预览',
  reconciling: '等待核对结果',
  submitted: '项目已收件',
  retesting: '项目正在复验',
  reviewing: '待项目审核',
  publishing: '正在公开发布',
  published: '已公开发布',
  returned: '项目已退回',
  partial: '部分完成',
  grant: '发布到本实例',
  reinstate: '解除本实例停用',
  disable: '在本实例停用',
  submit: '提交项目审核',
  builtin: '内置',
  repository: '仓库验收清单',
  range: '兼容区间内默认通过',
  no_current: '尚未选择本机程序，请先选择程序或指定版本验收',
  missing_target: '本机未找到目标版本',
  in_range: '兼容区间内，默认通过，无需重复验收',
  joint_tested: '此组合已通过联合验收',
  version_unavailable: '官方未提供该版本或平台的安装包，请核对版本号',
  native: '管理员确认的本机程序',
  instance: '本实例',
  project: '项目',
  qualified: '已具备执行资格',
  unqualified: '尚无执行资格',
};
export const text = (key: string) => messages[key] ?? key;

export const deploymentAction = (action: string) => action === 'grant' || action === 'reinstate';

export function comboTitle(combo: Combo, labels: Record<string, string> = {}) {
  return (
    combo.components
      .filter((c) => labels[c.name])
      .map((c) => labels[c.name] + ' ' + c.version)
      .join(' + ') || combo.cli_version
  );
}
