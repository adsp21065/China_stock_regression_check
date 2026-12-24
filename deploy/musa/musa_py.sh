#!/bin/bash
# Run Python in the MUSA venv with a correct environment.
# Usage: musa_py.sh script.py [args...]
export PATH=/usr/local/musa/bin:$PATH
export LD_LIBRARY_PATH=/usr/local/musa/lib:/home/ubuntu/venvs/musa/lib/python3.10/site-packages/torch/lib:${LD_LIBRARY_PATH:-}
unset PYTHONPATH
cd /tmp
exec /home/ubuntu/venvs/musa/bin/python "$@"