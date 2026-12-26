"""Run the signed local app in its login session with input piped in memory."""
import os, pathlib, subprocess, sys, tempfile, threading
flag=sys.argv[1]
assert flag in ('--check','--import-key','--test-cloud','--preview')
app=pathlib.Path.home()/'Applications/Inko.app'
assert subprocess.run(['codesign','--verify','--strict',str(app)]).returncode==0
with tempfile.TemporaryDirectory() as tmp:
    fifo=tmp+'/pipe'
    out=tmp+'/out'
    err=tmp+'/err'
    os.mkfifo(fifo,0o600)
    data=sys.stdin.buffer.read()
    def write():
        with open(fifo,'wb') as f:
            f.write(data)
    threading.Thread(target=write,daemon=True).start()
    run=subprocess.run(['open','-g','-n','-W','--stdin',fifo,'--stdout',out,'--stderr',err,str(app),'--args',flag],capture_output=True, timeout=40)
    if run.returncode: print(run.stderr.decode()[:300])
    log=pathlib.Path(out).read_text() if os.path.exists(out) else ''
    print(log.strip())
    if not log or flag=='--import-key' and 'Keychain verified' not in log: sys.exit(2)
