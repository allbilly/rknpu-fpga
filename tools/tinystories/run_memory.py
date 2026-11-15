#!/usr/bin/env python3
"""Run the registered-RAM transfer/reset contract in both native simulators."""
from pathlib import Path
import datetime,hashlib,json,os,re,signal,subprocess,sys,time
ROOT=Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from tools.jobserver import jobserver_fds

def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    R=Path(__file__).resolve().parents[2];W=R/'build/tinystories-registered-memory'/datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ');W.mkdir(parents=True)
    def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
    files=[R/'rtl/tinystories/rk_shared_bram_regport.sv',R/'tests/tinystories/tb_shared_bram_regport.sv'];inputs={str(p):sha(p) for p in files}
    inputs[str(Path(__file__).resolve())]=sha(__file__)
    inputs[str(R/'tools/jobserver.py')]=sha(R/'tools/jobserver.py')
    r=dict(status='RUNNING',scope='Registered shared RAM source/native only; no FPGA, timing or whole application claim',inputs=inputs,commands=[],hardware_accessed=False)
    def save():(W/'report.json').write_text(json.dumps(r,indent=2)+'\n')
    def run(name,argv,limit=600):
        require(all(sha(p)==h for p,h in inputs.items()), 'Registered-memory source changed');start=time.monotonic()
        with (W/(name+'.log')).open('w') as log:
            child=subprocess.Popen(argv,cwd=R,stdout=log,stderr=subprocess.STDOUT,start_new_session=True,pass_fds=jobserver_fds())
            try:rc=child.wait(timeout=limit)
            except BaseException:
                os.killpg(child.pid,signal.SIGTERM)
                try:child.wait(timeout=10)
                except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);child.wait()
                raise
        text=(W/(name+'.log')).read_text();r['commands'].append(dict(name=name,argv=argv,returncode=rc,seconds=time.monotonic()-start,log_sha256=sha(W/(name+'.log'))));save()
        require(rc==0, f'{name} failed with return code {rc}: '+text[-5000:])
        require(not re.search(r'(?im)%Warning|warning:|error:|sorry:',text), 'Native tool diagnostic: '+text[-5000:])
        return text
    save()
    try:
        run('iverilog_version',['iverilog','-V']);run('vvp_version',['vvp','-V']);run('verilator_version',['verilator','--version'])
        run('iverilog_compile',['iverilog','-g2012','-Wall','-s','tb_shared_bram_regport','-o',str(W/'sim.vvp')]+list(map(str,files)))
        t=run('iverilog_run',['vvp',str(W/'sim.vvp')]);require('PASS shared_registered_bram transactions=134 stable_stalls reset_commit' in t, 'Missing Icarus registered-memory completion')
        run('verilator_compile',['verilator','--binary','--timing','--assert','-Wall','-j','2','--top-module','tb_shared_bram_regport','--Mdir',str(W/'obj'),'-o','sim']+list(map(str,files)))
        t=run('verilator_run',[str(W/'obj/sim')]);require('PASS shared_registered_bram transactions=133 stable_stalls reset_commit' in t, 'Missing Verilator registered-memory completion')
        require(all(sha(p)==h for p,h in inputs.items()), 'Registered-memory source changed');r['status']='PASS_SHARED_REGISTERED_MEMORY_BOTH_SIMULATORS'
    except BaseException as error:r.update(status='FAIL',error=repr(error));raise
    finally:r['finished_utc']=datetime.datetime.now(datetime.timezone.utc).isoformat();save();(R/'build/current-tinystories-registered-memory.txt').write_text(str(W)+'\n')
    print(json.dumps(dict(status=r['status'],report=str(W/'report.json'))))

if __name__=="__main__":
    main()
