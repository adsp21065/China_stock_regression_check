# China_stock_regression_check

China_stock_regression_check is an automated regression analysis tool for Chinese stocks. It can fetch information from various websites and retrieve stock price data based on your scheduled time settings.

## install requirement lib

If you're missing any required libraries, you can install them using the following command:

```shell
pip install -r requirements.txt 
```

> If your system Python is PEP 668 protected (default on Ubuntu 23.04+), create a venv first:
> ```shell
> python3 -m venv .venv && source .venv/bin/activate
> ```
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

Configure the daily run. The default time is 19:30 — after the A-share close (15:00)
and after F10 disclosures, so fundamentals are already updated.

```
[schedule_configure]
EXECUTION_TIME=19:30
RUN_F10_DAILY=true
USE_FAST_F10=true
ONLY_TRADING_DAY=true
```

- `ONLY_TRADING_DAY=true` skips weekends, public holidays and make-up workdays via
  `chinese_calendar`. That library only covers 2004–2027; past 2027 the scheduler
  falls back to a plain weekday check and prints a WARN — long holidays held in that
  window would be misjudged as trading days.
- Each successful run drops a lock file in `.run_lock/<date>` so a restart cannot
  double-run the same day. Delete that file to force a re-run. Failed runs do **not**
  lock, so the next tick retries.

### Running on a schedule

`deploy/install.sh` installs a **user-level** systemd unit (no root needed) and starts it:

```
bash deploy/install.sh
```

Run it once to keep the service alive after logout:

```
sudo loginctl enable-linger $USER
```

Without linger the service stops when your session ends. Logs land in
`~/.stock_screen/scheduler.log`; `journalctl --user -u china-stock-screen -f` also works.

Manual runs:

```
python scheduler.py --dry-run   # only report whether today should run
python scheduler.py --once      # run now, ignoring trading-day and lock checks
```

### Output

Each run writes to `Summary_Data/<date>/`:

- `value_summary_*.csv` — raw top value scores (1/PB, no filtering)
- `value_screen.csv` — filtered + neutralised ranking (see `FACTORS.md`);
  only produced when `[filter_configure] ENABLED=true`
#
Thank you for using the China_stock_regression_check tool! If you have any questions or suggestions, please feel free to contact me.
