import os, signal, subprocess, time
for pid in (2299303, 2299301):
    try:
        os.kill(pid, signal.SIGTERM)
        print('stopped', pid)
    except Exception as e:
        print('skip', pid, e)
os.chdir('/root/rw/rule_agent')
log = open('/root/rw/rule_agent/models/train_full.log', 'w')
p = subprocess.Popen(['nice', '-n', '10', 'python3', 'train_trees.py',
                      '--max-rows', '200000', '--max-depth', '5'],
                     stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
print('train_pid', p.pid)
time.sleep(2)
print('alive', p.poll() is None)
