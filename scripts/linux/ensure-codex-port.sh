#!/usr/bin/env bash
# Check and automatically try to release Codex OAuth callback port 1455 (especially in WSL2).
set -euo pipefail
script_dir=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$script_dir/../.." && pwd)
export PATH="$root/.local/node/bin:$PATH"

stage="dev"
force=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        --stage)
            [[ $# -ge 2 ]] || exit 1
            stage=$2
            shift 2 ;;
        --force)
            force=1
            shift ;;
        *)
            shift ;;
    esac
done

is_wsl() {
    [[ -n "${WSL_DISTRO_NAME:-}${WSL_INTEROP:-}" ]] || grep -qi microsoft /proc/version 2>/dev/null
}

can_bind_1455() {
    command -v node >/dev/null 2>&1 || return 0
    node -e "const net=require('net');const s=net.createServer();s.once('error',()=>process.exit(1));s.listen({port:1455,host:'127.0.0.1'},()=>s.close(()=>process.exit(0)));" >/dev/null 2>&1
}

if can_bind_1455; then
    if [[ "$stage" == "setup" ]]; then
        echo '  -> 1455 端口当前空闲，可使用直连网页登录 Codex。'
    fi
    exit 0
fi

if [[ "${CURIOTREE_NO_PORT_FIX:-0}" == 1 ]]; then
    exit 0
fi

if ! is_wsl || ! command -v powershell.exe >/dev/null 2>&1; then
    echo '提示：Codex 登录回调端口 1455 当前被占用；若需新登录 Codex 将自动回退设备代码授权。'
    exit 0
fi

echo '检测到 Codex 登录回调端口 1455 当前被占用，正在检查 Windows 端口保留状态...'
win_info=$(powershell.exe -NoProfile -Command '
    $boot = ""
    try { $boot = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToString("o") } catch {}
    Write-Output "BOOT=$boot"
    netsh int ipv4 show dynamicport tcp
    netsh interface ipv4 show excludedportrange protocol=tcp
' 2>/dev/null | tr -d '\r' || true)

parsed=$(printf '%s\n' "$win_info" | node -e "
    const text = require('fs').readFileSync(0, 'utf8');
    let boot = '';
    let startPort = '';
    let excluded1455 = false;
    let rangeText = '';
    for (const line of text.split(/\r?\n/)) {
        if (line.startsWith('BOOT=')) boot = line.slice(5).trim();
        const sm = line.match(/^\s*(?:启动端口|Start Port)\s*:\s*(\d+)/i);
        if (sm) startPort = sm[1];
        const rm = line.match(/^\s*(\d+)\s+(\d+)/);
        if (rm && Number(rm[1]) <= 1455 && Number(rm[2]) >= 1455) {
            excluded1455 = true;
            rangeText = rm[1] + '-' + rm[2];
        }
    }
    console.log(boot);
    console.log(startPort);
    console.log(excluded1455 ? '1' : '0');
    console.log(rangeText);
" 2>/dev/null || true)

win_boot=""
win_start=""
excluded_1455=0
range_text=""
if [[ -n "$parsed" ]]; then
    {
        IFS= read -r win_boot || true
        IFS= read -r win_start || true
        IFS= read -r excluded_1455 || true
        IFS= read -r range_text || true
    } <<EOF
$parsed
EOF
fi

if [[ "$excluded_1455" != 1 && ( -z "$win_start" || "$win_start" -ge 49152 ) ]]; then
    echo '提示：1455 端口未被 Windows 排除段占用，但当前仍有进程在使用 1455；若需新登录 Codex 将自动回退设备代码授权。'
    exit 0
fi

run_dir="$root/.local/run"
boot_marker="$run_dir/win1455.boot"
already_tried=0
if [[ "$force" != 1 && -n "$win_boot" && -f "$boot_marker" ]] && [[ "$(cat "$boot_marker" 2>/dev/null || true)" == "$win_boot" ]]; then
    if [[ -n "$win_start" && "$win_start" -ge 49152 ]]; then
        already_tried=1
    fi
fi

if [[ "$already_tried" == 1 ]]; then
    echo "提示：Windows 动态端口已调整为 ${win_start} 起，但当前开机会话仍锁定 ${range_text:-1455}；请重启一次 Windows 即可彻底释放（本次启动将继续，需要时自动回退设备代码授权）。"
    exit 0
fi

echo "正在请求 Windows 管理员权限以释放 1455 端口（当前起始端口: ${win_start:-未知}，排除区间: ${range_text:-未知}）..."
echo '请在弹出的 Windows 管理员授权窗口（UAC）中点击「是」（过程中 WSL 网络可能会短暂闪断）。'

if powershell.exe -NoProfile -Command "Start-Process powershell -Verb RunAs -Wait -ArgumentList '-NoProfile','-Command','netsh int ipv4 set dynamicport tcp start=49152 num=16384; netsh int ipv6 set dynamicport tcp start=49152 num=16384; net stop winnat; net start winnat'" >/dev/null 2>&1; then
    if [[ -n "$win_boot" ]]; then
        mkdir -p "$run_dir"
        printf '%s\n' "$win_boot" >"$boot_marker"
    fi
    if can_bind_1455; then
        echo '  -> 1455 端口已成功释放，后续可直接通过网页一跳登录 Codex。'
    else
        echo '  -> 已将 Windows 动态端口起点设为 49152，但当前会话仍锁定 1455；请重启一次 Windows 后生效（当前仍将继续启动）。'
    fi
else
    echo '  -> 未完成 Windows 管理员授权（可能取消了 UAC 弹窗），将继续启动并在需要时回退设备代码授权。'
fi
