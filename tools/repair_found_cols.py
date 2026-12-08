"""把 found_data_*.csv 里的 21 列旧行修复成与表头对齐的 31 列。

背景：write_to_csv 早先按 `for row in data for item in row[1:]` 直接拍平，
而搜狐沪市页面的"总股本/流通股本/每股资本公积金/每股未分配利润/净资产收益率"
是单列表格（深市是 4 列），沪市每行因此比表头少 10 个槽位，整行左移：
流通股本 ← 累计到未分配利润、ROE ← 空。加 ROE 因子前必须修。

按已知的旧布局反向展开（尾部 5 个单值字段各补 3 槽），只用本地数据、不需要网络。
已在正确格式（31 列）的行原样保留，可反复运行。
"""
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 旧布局：name + 20 个槽位，其中尾部 5 个字段各只有 1 个值（索引 15..19）
OLD_WIDTH = 21
TAIL_SINGLE = 5
SLOTS = 3


def repair_row(r):
    """单值尾巴展开成 3 槽，返回新行；宽度不符返回 None。"""
    if len(r) != OLD_WIDTH:
        return None
    head, tail = r[:OLD_WIDTH - TAIL_SINGLE], r[OLD_WIDTH - TAIL_SINGLE:]
    out = list(head)
    for v in tail:
        out.extend([v, '', ''])
    return out


def repair(path):
    if not os.path.exists(path):
        print(f'{path}: 不存在，跳过')
        return 0
    with open(path, encoding='utf-8-sig', newline='') as f:
        rows = list(csv.reader(f))
    if not rows:
        return 0
    header, width = rows[0], len(rows[0])
    if width == OLD_WIDTH:
        print(f'{path}: 表头本身就是 {OLD_WIDTH} 列，是旧格式，不做处理')
        return 0

    fixed = kept = bad = 0
    out = [header]
    for r in rows[1:]:
        if not r:
            continue
        if len(r) == width:
            out.append(r)
            kept += 1
            continue
        nr = repair_row(r)
        if nr is None or len(nr) != width:
            bad += 1
            print(f'  [WARN] {r[0]}: 列数 {len(r)} 无法修复，丢弃')
            continue
        out.append(nr)
        fixed += 1

    if fixed:
        with open(path, 'w', encoding='utf-8-sig', newline='') as f:
            csv.writer(f).writerows(out)
    print(f'{path}: 修复 {fixed} 行，原本已对齐 {kept} 行，坏行 {bad} 行')
    return fixed


if __name__ == '__main__':
    total = 0
    for name in ('found_data_Shanghai_stock_list.csv',
                 'found_data_Shenzhen_stock_list.csv'):
        total += repair(os.path.join(ROOT, name))
    print(f'共修复 {total} 行')
    sys.exit(0 if total or True else 1)