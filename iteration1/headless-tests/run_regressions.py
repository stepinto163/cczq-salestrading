"""串行运行最近修复的真实接口回归；子进程限时，缺环境不冒充通过。"""
import argparse
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

from run import configuration

ROOT = Path(__file__).resolve().parent
GROUPS = ('search', 'unrefer', 'parser-log', 'market', 'qt-crm')


@contextmanager
def exclusive_run():
    path = ROOT / 'artifacts' / 'runner.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as lock:
        lock.seek(0)
        if not lock.read(1):
            lock.write(b'0')
            lock.flush()
        lock.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def classify(returncode, report, unrefer=False):
    if returncode != 0:
        return 'FAIL'
    success = report.get('beforeRestartPassed') if unrefer else report.get('passed')
    if not success or report.get('cleanupErrors'):
        return 'FAIL'
    return 'BLOCKED' if report.get('coverageGaps') else 'PASS'


def execute(command, log, timeout):
    with log.open('w', encoding='utf-8') as output:
        process = subprocess.Popen([sys.executable, '-u', *map(str, command)], cwd=ROOT,
            env={**os.environ, 'PYTHONIOENCODING': 'utf-8'}, stdout=output, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
            start_new_session=os.name != 'nt')
        try:
            return process.wait(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True)
            else:
                import signal
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            return 3


def main():
    parser = argparse.ArgumentParser(description='近期修复的无界面真实接口回归，不运行压测或自动重启')
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--groups', nargs='+', choices=GROUPS, default=list(GROUPS))
    parser.add_argument('--search-securities', nargs=2, default=['2280382.IB', '250220.IB'])
    parser.add_argument('--market-security', default='250220.IB')
    parser.add_argument('--log-dir', type=Path)
    parser.add_argument('--intake-auth-file', type=Path, help='既有QtIntakeSvrAuth.properties路径，不在报告中记录内容')
    parser.add_argument('--date', default=datetime.now().strftime('%Y%m%d'))
    args = parser.parse_args()
    config_path = args.config.resolve()
    config = configuration(config_path)
    if not config.get('allowWrites'):
        parser.error('回归会通过接口创建并清理测试报价，配置需明确allowWrites=true')
    if len(args.groups) != len(set(args.groups)):
        parser.error('每组只能运行一次')
    run_id = 'REG-' + datetime.now().strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:6]
    directory = ROOT / 'reports' / run_id
    directory.mkdir(parents=True)
    results = []
    gaps = ['本轮不重启服务；Unrefer重启恢复须另跑after-restart阶段。',
            '本轮无桌面验收、外部QT FIX、日终跨日、压力或高可用测试。']
    if 'market' in args.groups:
        gaps.append('行情仅验证指定债券；其他含权/非含权计算口径不能由本样本代替。')
    try:
        with exclusive_run():
            for group in args.groups:
                report_path = directory / (group + '.json')
                state = directory / (group + '-state.json')
                script = {'search': 'three_box_search_regression.py', 'unrefer': 'unrefer_regression.py',
                          'parser-log': 'parser_log_regression.py', 'market': 'market_price_regression.py',
                          'qt-crm': 'qt_counterparty_regression.py'}[group]
                command = [script, '--config', config_path, '--report', report_path, '--state', state]
                if group == 'search':
                    command += ['--securities', *args.search_securities]
                elif group == 'unrefer':
                    command += ['--phase', 'before-restart']
                elif group == 'market':
                    command += ['--security', args.market_security]
                elif group == 'qt-crm':
                    if args.intake_auth_file is None:
                        results.append({'group': group, 'status': 'BLOCKED', 'reason': '缺少既有QT接入授权文件路径'})
                        continue
                    command += ['--intake-auth-file', args.intake_auth_file.resolve()]
                elif args.log_dir is None:
                    results.append({'group': group, 'status': 'BLOCKED', 'reason': '缺少真实服务日志目录'})
                    continue
                else:
                    command += ['--log-dir', args.log_dir.resolve(), '--date', args.date]
                print('RUN ' + group, flush=True)
                code = execute(command, directory / (group + '.console.log'), config['limits']['runTimeoutSeconds'])
                report = json.loads(report_path.read_text(encoding='utf-8')) if report_path.exists() else {}
                result = {'group': group, 'status': classify(code, report, group == 'unrefer'),
                          'returncode': code, 'checks': len(report.get('checks', report.get('cases', []))),
                          'report': report_path.name, 'coverageGaps': report.get('coverageGaps', [])}
                # before-restart有意保留数据；默认组合运行必须随后执行独立清理。
                if group == 'unrefer' and state.exists():
                    cleanup_report = directory / 'unrefer-cleanup.json'
                    cleanup_code = execute([script, '--config', config_path, '--state', state,
                        '--report', cleanup_report, '--phase', 'cleanup'], directory / 'unrefer-cleanup.console.log', 120)
                    cleanup = json.loads(cleanup_report.read_text(encoding='utf-8')) if cleanup_report.exists() else {}
                    result['cleanupVerified'] = cleanup_code == 0 and cleanup.get('created') == cleanup.get('cleanupDeleted')
                    if not result['cleanupVerified']:
                        result['status'] = 'FAIL'
                results.append(result)
                print(result['status'] + ' ' + group, flush=True)
                # 被强杀时其他脚本的finally不保证完成，保留台账并停止创建更多报价。
                if code == 3 or report.get('cleanupErrors') or result.get('cleanupVerified') is False:
                    gaps.append(group + '清理需人工核对；停止后续组，不能作为验收通过。')
                    break
    finally:
        completed = {result['group'] for result in results}
        for group in args.groups:
            if group not in completed:
                results.append({'group': group, 'status': 'BLOCKED', 'reason': '本轮未执行'})
        summary = {'results': results, 'coverageGaps': gaps, 'uiTested': False,
                   'allPassed': False, 'selectedGroupsPassed': bool(results) and all(r['status'] == 'PASS' for r in results)}
        (directory / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
        lines = ['# 近期修复回归结果', '', '| 测试组 | 结果 | 检查数 |', '|---|---|---|']
        lines += [f"| {r['group']} | {r['status']} | {r.get('checks', 0)} |" for r in results]
        lines += ['', '## 未验范围', ''] + ['- ' + gap for gap in gaps]
        lines += ['- ' + str(r.get('reason') or r.get('coverageGaps')) for r in results if r['status'] == 'BLOCKED']
        (directory / 'summary.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
        print('Report: ' + str(directory / 'summary.md'), flush=True)
    return 1 if any(r['status'] == 'FAIL' for r in results) else 2


if __name__ == '__main__':
    raise SystemExit(main())
