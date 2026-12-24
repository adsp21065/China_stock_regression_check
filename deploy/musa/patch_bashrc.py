p = '/home/ubuntu/.bashrc'
s = open(p).read()
if 'MUSA_INSTALL_PATH' not in s:
    s += '''
# --- MUSA SDK 4.3.0 (MTT S80) ---
export MUSA_INSTALL_PATH=/usr/local/musa
export PATH=$MUSA_INSTALL_PATH/bin:$PATH
export LD_LIBRARY_PATH=$MUSA_INSTALL_PATH/lib:$LD_LIBRARY_PATH
'''
    open(p, 'w').write(s)
    print('bashrc patched')
else:
    print('already present')