import sys
import logging
import configparser
from src import check_f10
from src import find_out_better_value as fob
import shutil
from datetime import date
import os

def setup_logging_2():
    logging.basicConfig(level=logging.DEBUG, filename='app.log', filemode='w',
                        format='%(asctime)s [%(levelname)s] %(message)s')
    
class Logger(object):
    def __init__(self, filename='app.log'):
            self.terminal = sys.stdout
            
            self.log = open(filename,'a')
    def write(self, message):
        self.log.write(message)
        self.terminal.write(message)
        self.log.flush()
    def flush(self):
        pass

class Logger_error(object):
    def __init__(self, filename='app_err.log'):
            self.terminal_err = sys.stderr
            
            self.log = open(filename,'a')
    def write(self, message):
        self.log.write(message)
        self.terminal_err.write(message)
        self.log.flush()
    def flush(self):
        pass


def copy_to_date_folder(source_file, destination_root_folder):
    # 获取今天的日期
    today = date.today()

    # 根据日期创建文件夹名称（格式：YYYY-MM-DD）
    folder_name = today.strftime("%Y-%m-%d")

    # 构建目标文件夹的路径
    destination_folder = os.path.join(destination_root_folder, folder_name)

    # 确保目标文件夹存在（makedirs：根目录不存在时也能一次建全）
    os.makedirs(destination_folder, exist_ok=True)

    # 构建目标文件的完整路径
    destination_path = os.path.join(destination_folder, os.path.basename(source_file))

    # 复制文件到目标文件夹（move，源文件会被搬走）
    shutil.move(source_file, destination_path)
    return destination_path


def Regression_Stock_Main():
    config=configparser.ConfigParser()
    config.read("config.ini",encoding='utf-8-sig')
    if config.has_section('stock_list_configure'):
        # config.get 返回的是单个字符串，直接 for 会逐字符迭代，这里统一成列表
        raw_list = config.get("stock_list_configure", "STOCK_LIST_NAME")
        file_path_list = [item.strip() for item in raw_list.split(',') if item.strip()]
    else:
        file_path_list = ['Shenzhen_stock_list.xlsx','Shanghai_stock_list.xls'] # READ STOCK LIST
    
    run_f10_daily = config.getboolean("schedule_configure", "RUN_F10_DAILY", fallback=True)
    if run_f10_daily:
        # 并发版：断点按“已有代码集合”判断，不像串行版按最后一行的代码比大小，
        # 因此乱序写入也不会重复抓取（串行版会重复追加，见 found_data 清洗逻辑）。
        # 配置 USE_FAST_F10=false 可退回串行实现。
        use_fast = config.getboolean("schedule_configure", "USE_FAST_F10", fallback=True)
        if use_fast:
            check_f10.get_stock_f10_value_fast()
        else:
            check_f10.get_stock_f10_value()
        # 串行版/中断续跑可能留下重复行或中途表头，抓完统一清洗一次
        for fp in file_path_list:
            check_f10.clean_found_csv(f'found_data_{fp.split(".")[0]}.csv')

    #get the price every day
    check_f10.get_stock_today_value()

    #merger price and data
    fob.combin_name_today_price_and_history_value()
    for file_path in file_path_list:
        copy_path=f'merged_{file_path.split(".")[0]}.csv'
        summary_output = f'value_summary_{file_path.split(".")[0]}.csv'
        fob.build_value_summary(copy_path, summary_output)
        copy_to_date_folder(copy_path,'Summary_Data')
        copy_to_date_folder(summary_output, 'Summary_Data')
        price_path=f'price_{file_path.split(".")[0]}.csv'
        os.remove(price_path)

    # 可选：过滤 + 中性化后的选股榜（独立管线，失败不影响上面的旧流程）
    screen_csv = None
    if config.getboolean('filter_configure', 'ENABLED', fallback=False):
        try:
            from src import screen
            from src import snap_history
            from src import turnover_log
            import datetime as _dt
            meta = screen.build_screen_with_snapshot('value_screen.csv')
            if meta is not None:
                snap_history.save_snapshot(meta, _dt.date.today())
                # 换手率历史也顺手落一行，供次日 sentiment_factor 算自身分位；
                # 与 PB 快照同源同批，保证两边样本日期对齐。
                try:
                    turnover_log.append_day(_dt.date.today(), meta)
                except Exception as e:
                    print(f'[WARN] 换手历史落盘失败（不影响选股）: {type(e).__name__}: {e}')
            # copy_to_date_folder 走的是 shutil.move，源文件会被搬走；
            # 下面的决策要从归档后的位置读，否则 FileNotFoundError。
            screen_csv = copy_to_date_folder('value_screen.csv', 'Summary_Data')
        except Exception as e:
            screen_csv = None
            print(f'[WARN] 选股过滤失败（不影响主流程）: {type(e).__name__}: {e}')

    # 可选：买卖决策（读已归档的榜单 + 持仓状态，输出动作并落盘）
    if screen_csv and config.getboolean('decide_configure', 'ENABLED', fallback=False):
        try:
            from src import decide
            decide.decide(screen_csv)
        except Exception as e:
            print(f'[WARN] 买卖决策失败（不影响主流程）: {type(e).__name__}: {e}')

# 定义定时执行的函数（供外部调度器调用）
def scheduled_task():
    Regression_Stock_Main()

# 保留直接运行的支持（向后兼容）
if __name__ == "__main__":
    Regression_Stock_Main()
