# China_stock_regression_check

China_stock_regression_check is an automated regression analysis tool for Chinese stocks. It can fetch information from various websites and retrieve stock price data based on your scheduled time settings.

## install requirement lib

If you're missing any required libraries, you can install them using the following command:

```shell
pip install -r requirement.txt 

```
# main files description
## stock_check_main.py
stock_check_main.py is the primary executable file of this tool responsible for performing regression analysis on stock data.
## config.ini
config.ini is a configuration file used to set various parameters and options for the tool. You can customize your settings here.
### openclaw (optional)
If you want to use openclaw to fetch the F10 HTML instead of `requests`, enable it in `config.ini`:

```
[openclaw]
ENABLED=true
CMD_TEMPLATE=openclaw fetch "{url}"
```

The `{url}` placeholder will be replaced by the stock URL.

### schedule
You can adjust the daily execution time and whether to refresh F10 daily:

```
[schedule_configure]
EXECUTION_TIME=16:30
RUN_F10_DAILY=true
```

The daily run will generate a `value_summary_*.csv` file in `Summary_Data` with the top value scores.
#
Thank you for using the China_stock_regression_check tool! If you have any questions or suggestions, please feel free to contact me.
