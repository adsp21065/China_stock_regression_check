import requests
from bs4 import BeautifulSoup
import openpyxl
import csv
import pandas as pd
import time
import subprocess
import xlrd
import efinance as ef
import configparser
import os

# 仓库根目录下的 config.ini，与启动时的 cwd 无关
CONFIG_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.ini')

def read_excel_column_format_string(file_path, column_name):
    try:
        if file_path.lower().endswith('.xls'):
            xls = xlrd.open_workbook(file_path)
            df = pd.read_excel(xls, engine='xlrd')  # 通过指定文件路径来读取Excel文件
        else:
            df = pd.read_excel(file_path)  # 使用默认引擎读取xlsx文件

        if column_name in df.columns:
            selected_column = df[column_name].astype(str)  # 将列数据转换为字符串
            selected_column = selected_column.apply(lambda x: x.zfill(6)[:6])  # 前面补零并保持总长度不超过6
            return selected_column
        else:
            return f"列 '{column_name}' 不存在"
    except Exception as e:
        return str(e)  # 如果出现错误，返回错误信息

def read_excel_column(file_path, column_name):
    try:
        df = pd.read_excel(file_path)  # 通过指定文件路径来读取Excel文件
        if column_name in df.columns:
            selected_column = df[column_name].astype(str)  # 将列数据转换为字符串
            selected_column = selected_column.apply(lambda x: x.zfill(6)[:6])  # 前面补零并保持总长度不超过6
            return selected_column
        else:
            return f"列 '{column_name}' 不存在"
    except Exception as e:
        return str(e)  # 如果出现错误，返回错误信息
    
def fetch_html(url, config=None):
    if config and config.has_section('openclaw'):
        enabled = config.getboolean('openclaw', 'ENABLED', fallback=False)
        cmd_template = config.get('openclaw', 'CMD_TEMPLATE', fallback='').strip()
        if enabled and cmd_template:
            cmd = cmd_template.format(url=url)
            result = subprocess.run(cmd, shell=True, text=True, capture_output=True)
            if result.returncode == 0 and result.stdout:
                return result.stdout
            print(f'openclaw 执行失败，返回码: {result.returncode}，stderr: {result.stderr}')
    # 搜狐服务端返回的 gzip 流有问题，urllib3 解压会无限等下去（表现为请求永不返回）。
    # 强制 identity 编码可绕开该问题；同时显式超时避免 DNS/TLS 卡死。
    response = requests.get(url, timeout=(10, 20), headers={
        'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
                      '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept-Encoding': 'identity',
    })
    if response.status_code == 200:
        # 搜狐 F10 页面是 GB2312 编码且响应头不带 charset，
        # requests 会按 ISO-8859-1 解码导致中文关键词全部匹配不上。
        # 优先按页面自身声明的编码解码。
        response.encoding = response.apparent_encoding or 'gb2312'
        return response.text
    raise RuntimeError(f'无法获取页面内容，状态码: {response.status_code}')


def find_text_in_table_2(url, target_texts, config=None):
    found_data = []  # 用于存储找到的数据

    try:
        html = fetch_html(url, config)
        # 使用BeautifulSoup解析HTML
        soup = BeautifulSoup(html, 'html.parser')

        # 找到所有<tr>元素
        rows = soup.find_all('tr')

        for row in rows:
            # 查找<td>元素中的文本内容
            cells = row.find_all('td')
            cell_texts = [cell.get_text(strip=True) for cell in cells]

            # 检查是否有包含任何目标文本的单元格
            for target_text in target_texts:
                if any(target_text in cell_text for cell_text in cell_texts):
                    print(cell_texts)
                    data = [cell_texts[0]]  # 第一列是名字
                    data.extend(cell_texts[1:])  # 从第二列开始是数字
                    found_data.append(data)

    except Exception as e:
        print(f'发生错误: {e}')

    return found_data  # 返回找到的数据



def parse_fields_by_label(url, target_texts, config=None):
    """按字段标签定位抓 F10，返回定长表格 [[label, v1, v2, v3], ...]。

    与 find_text_in_table 的区别：那个把每行 td 当无结构数组吐出去，列宽靠页面
    自己数——沪深表格列数不同就会整行错位（沪市实测少 10 列，ROE 读成空）。

    这里改为：只认"第一列恰好等于某个目标字段"的 tr，字段序号由 target_texts
    的下标决定，每字段固定 FIELD_SLOTS 槽。列宽因此是定义出来的，页面多一列
    少一列都不影响；缺的字段留空组并在结尾报出来。

    页面 td1 顺序与 KEY_WORD 一致（每股收益→…→净资产收益率），所以按 index 落位。
    """
    html = fetch_html(url, config)
    soup = BeautifulSoup(html, 'html.parser')
    time.sleep(2)

    slots = {}
    for tr in soup.find_all('tr'):
        cells = [c.get_text(strip=True) for c in tr.find_all('td')]
        if not cells:
            continue
        label = cells[0]
        # 前缀匹配：KEY_WORD 写"总股本"，页面标签是"总股本(万股)"，精确比会漏。
        # 取最长匹配，避免"每股收益"误配到"每股收益(扣除)"之类的衍生行。
        hit = max((t for t in target_texts if label.startswith(t)),
                  key=len, default=None)
        if hit is None:
            continue
        # 同一字段可能出现在多张表，取槽位更全的那次
        if hit in slots and len(slots[hit]) >= len(cells) - 1:
            continue
        slots[hit] = cells[1:]

    out, missing = [], []
    for label in target_texts:
        vals = slots.get(label)
        if vals is None:
            missing.append(label)
            out.append([label] + [''] * FIELD_SLOTS)
        else:
            out.append([label] + (list(vals) + [''] * FIELD_SLOTS)[:FIELD_SLOTS])
    # ST/退市页整页"暂无"：返回空表让 write_to_csv 跳过，不写整行空值
    # （与旧路径行为一致，否则这些股会在 CSV 里占一条全空行）
    if len(missing) == len(target_texts):
        return []
    if missing:
        print(f'[WARN] {url.split("/")[-2]}: 缺字段 {missing}')
    return out


def find_text_in_table(url, target_texts, config=None):
    found_rows = []  # 用于存储找到的行

    try:
        html = fetch_html(url, config)
        # 使用BeautifulSoup解析HTML
        soup = BeautifulSoup(html, 'html.parser')
        time.sleep(2)
        # 找到所有<tr>元素
        rows = soup.find_all('tr')

        # 遍历每一行并查找包含目标文本的行
        for row in rows:
            # 查找<td>元素中的文本内容
            cells = row.find_all('td')
            cell_texts = [cell.get_text(strip=True) for cell in cells]

            # 检查是否有包含任何目标文本的单元格
            if any(target in cell_text for target in target_texts for cell_text in cell_texts):
                print(cell_texts)
                found_rows.append(cell_texts)
            else:
                print('cannot find the data')

    except Exception as e:
        print(f'发生错误: {e}')

    return found_rows  # 返回找到的行

# 函数用于将数据写入Excel文件
def write_to_excel(data, output_file):
    workbook = openpyxl.Workbook()
    sheet = workbook.active

    for row in data:
        sheet.append(row)

    workbook.save(output_file)
    print(f'数据已写入到 {output_file}')

# 每个 F10 字段在 CSV 里占固定 3 列（数值 / 同比% / 当季环比%）。
# 页面表格的列宽在沪深之间不一致，按定宽补齐才能保证列与表头对齐。
FIELD_SLOTS = 3


def write_to_csv(data, output_file,first_flag,search_name):
    # 抓取失败时 data 为空：不写残行，避免后续行错位
    if not data:
        print(f'[WARN] {search_name} 未抓到任何数据，跳过写入')
        return
    with open(output_file, 'a', newline='', encoding='utf-8-sig') as csv_file:
        csv_writer = csv.writer(csv_file)

        # 仅当文件为空时才写表头。first_flag 由调用方按“本次第几条”传入，
        # 续跑时第一条的 first_flag 是 0，但文件已有内容，会重复插入表头。
        need_header = (first_flag == 0) and os.path.getsize(output_file) == 0
        if need_header:
            first_row =[item for row in data for item in [row[0], '同比%', '当季环比%']]
            csv_writer.writerow(['name']+ first_row)

        
        # 每个字段固定 3 个槽位（数值 / 同比% / 当季环比%）。
        # 搜狐沪市页面的"总股本/流通股本"用的是另一张 2 列表格，深市是标准 4 列表格：
        # 早先这里按 row[1:] 直接拍平，沪市每条少 10 个槽位，整行相对表头错位 10 列
        # （流通股本 ← 未分配利润、净资产收益率 ← 空），导致沪市 ROE 全读成 None。
        # 按字段定宽补齐后沪深结构一致，缺失的列填空串。
        stock_code = str(search_name).strip().zfill(6)[:6]
        second_row = []
        for row in data:
            vals = list(row[1:])
            second_row.extend((vals + [''] * FIELD_SLOTS)[:FIELD_SLOTS])
        csv_writer.writerow([stock_code]+second_row)
    
    print(f'数据已写入到 {output_file}')

def clean_found_csv(path):
    """清洗 found_data CSV：去中途重复表头、按代码去重（保留列数最全的一条）。

    串行续传版按“最后一行代码”比大小判断断点，一旦乱序或中断重跑就会重复
    追加；历史文件里也可能残留中途表头。合并前统一清一遍。
    """
    if not os.path.exists(path):
        return
    with open(path, 'r', newline='', encoding='utf-8-sig') as f:
        rows = list(csv.reader(f))
    if not rows:
        return
    header, ncol = rows[0], len(rows[0])

    data, idx = [], {}
    dropped_hdr = dropped_dup = 0
    for r in rows[1:]:
        if not r:
            continue
        if r[0] == 'name':
            dropped_hdr += 1
            continue
        code = r[0].strip().zfill(6)[:6]
        r[0] = code
        if code in idx:
            dropped_dup += 1
            if len(r) > len(data[idx[code]]):
                data[idx[code]] = r
            continue
        idx[code] = len(data)
        data.append(r)

    if dropped_hdr or dropped_dup:
        with open(path, 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(data)
        print(f'[clean] {path}: 去中途表头 {dropped_hdr}，去重复 {dropped_dup}，剩 {len(data)} 行')

    # 行宽校验：write_to_csv 已按 FIELD_SLOTS 定宽补齐，正常应 100% 等于表头宽。
    # 出现不等说明页面结构又变了（多出合并单元格、表格列数变动），此时列会整体
    # 左移却不会报错——下游只是读到 None，静默污染。这里必须喊出来。
    bad = [r for r in data if len(r) != ncol]
    if bad:
        from collections import Counter
        dist = Counter(len(r) for r in bad)
        print(f'[ERROR] {path}: {len(bad)}/{len(data)} 行宽与表头 {ncol} 列不符 '
              f'{dict(dist)}，列可能整体错位！样例: {bad[0][:3]}')
    return len(data)

def write_price_to_csv(data, output_file,first_flag,search_name):
    with open(output_file, 'a', newline='', encoding='utf-8-sig') as csv_file:
        csv_writer = csv.writer(csv_file)
        
        # 写入第一行，所有列表的第一个元素
        if(first_flag==0):
            csv_writer.writerow(['name']+ ['price'])

        
        # 写入第二行及以后的数据，股票代码统一补足 6 位
        csv_writer.writerow([str(search_name).strip().zfill(6)[:6]]+data)
    
    #print(f'数据已写入到 {output_file}')



def get_stock_f10_value():
    config=configparser.ConfigParser()
    config.read(CONFIG_PATH, encoding='utf-8-sig')
    if config.has_section('stock_list_configure'):
       # config.get 返回字符串，split 成列表（否则 for 会逐字符迭代）
       file_path_list = [x.strip() for x in config.get("stock_list_configure","STOCK_LIST_NAME").split(',') if x.strip()]
    else:
        file_path_list = ['Shenzhen_stock_list.xlsx','Shanghai_stock_list.xls'] # READ STOCK LIST
    for file_path in file_path_list:
        column_name = 'A股代码'
        checklist=[]
        selected_data = read_excel_column_format_string(file_path, column_name)
        #selected_data = read_excel_column(file_path, column_name)
        if isinstance(selected_data, pd.Series):
            print(f"成功读取列 '{column_name}' 的数据:")
            checklist=selected_data.tolist()
            print(checklist)
        else:
            print("读取列失败，错误信息：", selected_data)


        # 定义要爬取的网页URL
        last_element = 0
        number_List = 0
        for list_param in checklist:
            new_file_path=f'found_data_{file_path.split(".")[0]}.csv'
            if os.path.exists(new_file_path):
                with open(new_file_path, 'r', newline='',encoding='utf-8-sig') as csvfile:
                    reader = csv.reader(csvfile)
    
                    # 读取第一列的数据
                    first_column_data = [row[0] for row in reader]
    
                    if first_column_data:
                        last_element = first_column_data[-1]
                        print("第一列的最后一个元素是:", last_element)
                    else:
                        print("第一列没有数据")
                if int(last_element) > int(list_param):
                    continue

            if config.has_section('web_url_configure'):
                first_url=config.get("web_url_configure","WEBS_URL")
                web_name=config.get("web_url_configure","WEB_NAME")
                url=f'{first_url}/{list_param}/{web_name}'
            else:
                url = f'https://q.stock.sohu.com/cn/{list_param}/index.shtml'  
            
            # 调用函数并传入URL和要查找的文字
            if config.has_section('web_url_configure'):
                # 去掉可能残留的引号和空白，否则页面文本匹配不上
                key_word=config.get("web_url_configure","KEY_WORD")
                target_text = [w.strip().strip('"').strip("'") for w in key_word.split(',') if w.strip()]
            else:
                target_text = ["每股收益",'每股净资产','主营收入','净利润','销售毛利率','总股本','流通股本','每股资本公积金','每股未分配利润','净资产收益率']  # 将此替换为你要查找的文字

            
            for i in range(10):
                found_rows = find_text_in_table(url, target_text, config=config)
                if found_rows:
                    break

            # 调用函数，将找到的数据写入Excel文件
            output_file = f'found_data_{file_path.split(".")[0]}.csv'  # 设置输出的Excel文件名

            write_to_csv(found_rows, output_file,number_List,list_param)
            number_List=number_List+1


def get_stock_today_value():
    config=configparser.ConfigParser()
    config.read(CONFIG_PATH, encoding='utf-8-sig')
    if config.has_section('stock_list_configure'):
       # config.get 返回字符串，split 成列表（否则 for 会逐字符迭代）
       file_path_list = [x.strip() for x in config.get("stock_list_configure","STOCK_LIST_NAME").split(',') if x.strip()]
    else:
        file_path_list = ['Shenzhen_stock_list.xlsx','Shanghai_stock_list.xls'] # READ STOCK LIST
    for file_path in file_path_list:
        
        column_name = 'A股代码'
        checklist=[]
        #selected_data = read_excel_column_format_string(file_path, column_name)
        selected_data = read_excel_column(file_path, column_name)
        if isinstance(selected_data, pd.Series):
            print(f"成功读取列 '{column_name}' 的数据:")
            checklist=selected_data.tolist()
            print(checklist)
        else:
            print("读取列失败，错误信息：", selected_data)


        # 定义要爬取的网页URL
        number_List = 0
        output_file = f'price_{file_path.split(".")[0]}.csv'

        # 行情源由 config 的 [quote_source] SOURCE 决定，默认 tencent。
        # tencent / sina 走批量接口，efinance 为原逐只路径（东财不通时用不了）。
        source = 'tencent'
        if config.has_section('quote_source'):
            source = (config.get('quote_source', 'SOURCE', fallback='tencent')
                      or 'tencent').strip().lower()

        if source in ('tencent', 'sina'):
            try:
                from src import quote_source as qs
            except ImportError:      # 直接把本文件当脚本跑时
                import quote_source as qs
            prices = qs.get_prices(checklist, source=source)
            # 停牌等无实时价的股票用最后收盘价补齐，保证与清单等长
            prices = qs.fill_missing_with_last_close(prices, checklist)
            for list in checklist:
                value_now = prices.get(str(list).strip().zfill(6)[:6])
                if value_now is None:
                    print(f'[WARN] {list} 无价格，跳过')
                    continue
                write_price_to_csv([value_now], output_file, number_List, list)
                number_List = number_List + 1
        else:
            # 原始 efinance 逐只路径，保持原样
            for list in checklist:
                stock_code=list
                quote = ef.stock.get_latest_quote(stock_code)
                value_now=quote['最新价'].tolist()
                #print(value_now)
                write_price_to_csv(value_now, output_file,number_List,list)
                number_List=number_List+1
        print('finished........!!!!!!!')
# ---------------------------------------------------------------------------
# 并发版 F10 抓取。原 get_stock_f10_value 是串行逐只、且每轮重读整个 CSV 判断
# 断点，实测约 2.8s/只（1686 只接近 1.3 小时）。这里一次读入断点/清单，
# 并发抓取，结果按清单顺序一次性追加，格式与串行版完全一致。
# ---------------------------------------------------------------------------
F10_WORKERS = 8
F10_RETRY = 3


def _f10_one(stock_code, target_text, config, url):
    """抓单只，返回 (代码, 数据行) 。失败返回空列表。"""
    use_label = config.getboolean('web_url_configure', 'LABEL_PARSE', fallback=False)
    for _ in range(F10_RETRY):
        try:
            if use_label:
                found_rows = parse_fields_by_label(url, target_text, config=config)
            else:
                found_rows = find_text_in_table(url, target_text, config=config)
            if found_rows:
                return stock_code, found_rows
        except Exception as e:
            print(f'[WARN] {stock_code} 抓取失败: {type(e).__name__}')
    return stock_code, []


def get_stock_f10_value_fast():
    from concurrent.futures import ThreadPoolExecutor

    config = configparser.ConfigParser()
    config.read(CONFIG_PATH, encoding='utf-8-sig')
    if config.has_section('stock_list_configure'):
        file_path_list = [x.strip() for x in config.get(
            "stock_list_configure", "STOCK_LIST_NAME").split(',') if x.strip()]
    else:
        file_path_list = ['Shenzhen_stock_list.xlsx', 'Shanghai_stock_list.xls']

    if config.has_section('web_url_configure'):
        key_word = config.get("web_url_configure", "KEY_WORD")
        target_text = [w.strip().strip('"').strip("'") for w in key_word.split(',') if w.strip()]
    else:
        target_text = ["每股收益", '每股净资产', '主营收入', '净利润', '销售毛利率',
                       '总股本', '流通股本', '每股资本公积金', '每股未分配利润', '净资产收益率']

    for file_path in file_path_list:
        output_file = f'found_data_{file_path.split(".")[0]}.csv'
        selected_data = read_excel_column_format_string(file_path, 'A股代码')
        if not isinstance(selected_data, pd.Series):
            print(f'读取列失败: {selected_data}')
            continue
        checklist = [str(c).strip().zfill(6)[:6] for c in selected_data.tolist()]

        # 断点续传：已抓到的代码整段跳过（按已有代码集合过滤，不比较大小）
        done = set()
        if os.path.exists(output_file):
            with open(output_file, 'r', newline='', encoding='utf-8-sig') as f:
                done = {row[0].strip() for row in csv.reader(f) if row}
            done.discard('name')
        todo = [c for c in checklist if c not in done]
        print(f'{output_file}: 清单 {len(checklist)} 只，已完成 {len(done)} 只，待抓 {len(todo)} 只')
        if not todo:
            print('无需抓取')
            continue

        first_url = ''
        web_name = ''
        if config.has_section('web_url_configure'):
            first_url = config.get("web_url_configure", "WEBS_URL")
            web_name = config.get("web_url_configure", "WEB_NAME")

        total = len(todo)
        results = {}
        finished = 0
        with ThreadPoolExecutor(max_workers=F10_WORKERS) as ex:
            futures = []
            for code in todo:
                url = (f'{first_url}/{code}/{web_name}' if first_url
                       else f'https://q.stock.sohu.com/cn/{code}/index.shtml')
                futures.append(ex.submit(_f10_one, code, target_text, config, url))
            for fut in futures:
                code, rows = fut.result()
                finished += 1
                if rows:
                    results[code] = rows
                if finished % 20 == 0 or finished == total:
                    print(f'  进度 {finished}/{total}，成功 {len(results)}')

        # 按清单顺序写出，保证顺序稳定
        number_List = 0 if not os.path.exists(output_file) else len(done)
        missing = 0
        for code in todo:
            if code in results:
                write_to_csv(results[code], output_file, number_List, code)
                number_List += 1
            else:
                missing += 1
        print(f'{output_file}: 写入 {len(results)} 只，失败 {missing} 只')
        print('finished........!!!!!!!')

if __name__ == '__main__':

    get_stock_today_value()
