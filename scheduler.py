"""交易日收盘后定时执行完整流程（含选股）。

用法：
    python scheduler.py            # 常驻，按 config.ini 的 EXECUTION_TIME 每天触发
    python scheduler.py --once     # 立即跑一次（调试用）
    python scheduler.py --dry-run  # 只判断今天该不该跑，不执行

交易日判断：优先 chinese_calendar（法定节假日+调休），超出其数据范围
（2027 年后）退回周一至周五，并打 WARN 提示。年内长假如元旦/春节/国庆
在降级模式下会被误判为交易日，需自行留意升级该库。
"""
import argparse
import configparser
import datetime
import os
import sys
import time
import traceback

import schedule

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.ini')
LOCK_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.run_lock')


def _log(msg):
    print(f'[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}', flush=True)


_warned = set()


def _warn_once(key, msg):
    if key not in _warned:
        _warned.add(key)
        _log(msg)


def is_trading_day(day=None):
    """今天是否交易日。非周末 + 非法定节假日。超出库覆盖范围退回周末判断。"""
    day = day or datetime.date.today()
    if day.weekday() >= 5:
        return False
    try:
        import chinese_calendar as cc
        return cc.is_workday(day)
    except ImportError:
        _warn_once('no_lib', '[WARN] 未安装 chinese_calendar，仅按周末判断，法定节假日会被误判')
        return True
    except NotImplementedError:
        _warn_once(f'no_data_{day.year}',
                   f'[WARN] chinese_calendar 无 {day.year} 年数据，退回周末判断，节假日需留意')
        return True


def _lock_path(day):
    return os.path.join(LOCK_DIR, day.isoformat())


def already_ran(day):
    return os.path.exists(_lock_path(day))


def mark_ran(day):
    os.makedirs(LOCK_DIR, exist_ok=True)
    with open(_lock_path(day), 'w') as f:
        f.write(datetime.datetime.now().isoformat())


def _cfg():
    c = configparser.ConfigParser()
    c.read(CONFIG_PATH, encoding='utf-8-sig')
    return c


def run_once(force=False):
    """执行完整流程。force=True 跳过交易日落锁判断。"""
    today = datetime.date.today()
    only_td = _cfg().getboolean('schedule_configure', 'ONLY_TRADING_DAY', fallback=True)
    if not force and only_td and not is_trading_day(today):
        _log(f'{today} 非交易日，跳过')
        return False
    if not force and already_ran(today):
        _log(f'{today} 已执行过，跳过（删 .run_lock/{today.isoformat()} 可重跑）')
        return False

    _log('开始执行')
    try:
        import stock_check_main as m
        m.Regression_Stock_Main()
    except Exception:
        _log('[ERROR] 执行失败：')
        traceback.print_exc()
        return False
    # 只有成功才落锁，失败下次可重跑
    mark_ran(today)
    _log('执行完成')
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--once', action='store_true', help='立即跑一次')
    ap.add_argument('--dry-run', action='store_true', help='只判断今天该不该跑')
    args = ap.parse_args()

    if args.dry_run:
        _log(f'今天交易日={is_trading_day()}，已执行过={already_ran(datetime.date.today())}')
        return 0

    if args.once:
        return 0 if run_once(force=True) else 1

    c = _cfg()
    exec_time = c.get('schedule_configure', 'EXECUTION_TIME', fallback='19:30')
    only_td = c.getboolean('schedule_configure', 'ONLY_TRADING_DAY', fallback=True)

    # 到点只做“该不该跑”的判断，真正执行交给 run_once
    schedule.every().day.at(exec_time).do(run_once)
    _log(f'已排程每天 {exec_time} 检查'
         f'（{"仅交易日" if only_td else "每天"}执行）')

    # 启动时补跑：今天交易日、已过执行时间、还没跑过，则立即补
    now = datetime.datetime.now()
    hh, mm = (int(x) for x in exec_time.split(':'))
    if (not only_td or is_trading_day()) and now.time() > datetime.time(hh, mm) \
            and not already_ran(now.date()):
        _log('今天已过执行时间且未运行，立即补跑')
        run_once()

    while True:
        try:
            schedule.run_pending()
        except Exception:
            _log('[ERROR] 调度异常：')
            traceback.print_exc()
        time.sleep(30)


if __name__ == '__main__':
    sys.exit(main() or 0)