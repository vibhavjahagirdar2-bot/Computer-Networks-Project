#!/usr/bin/env python3
"""Stop-and-wait reliable UDP sender with attempt-level CSV logging."""
import argparse, csv, json, socket, time, uuid
from pathlib import Path

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--dest',required=True); p.add_argument('--port',type=int,default=5001)
    p.add_argument('--count',type=int,default=50); p.add_argument('--timeout',type=float,default=0.5)
    p.add_argument('--max-retries',type=int,default=5); p.add_argument('--interval',type=float,default=0.05)
    p.add_argument('--csv',default='results/sender.csv'); p.add_argument('--attempt-log',default=None)
    p.add_argument('--run-id',default=None); args=p.parse_args()
    if args.count<1 or args.timeout<=0 or args.max_retries<0 or args.interval<0: raise SystemExit('Invalid arguments')
    run_id=args.run_id or uuid.uuid4().hex[:12]
    summary_path=Path(args.csv); summary_path.parent.mkdir(parents=True,exist_ok=True)
    attempt_path=Path(args.attempt_log) if args.attempt_log else summary_path.with_name(summary_path.stem+'_attempts.csv')
    summary_rows=[]; attempt_rows=[]
    sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); sock.settimeout(args.timeout)
    print(f'Sender {run_id}: {args.count} packets to {args.dest}:{args.port}',flush=True)
    started=time.time()
    for seq in range(1,args.count+1):
        acked=False; first_send=time.time(); ack_ts=None; tries=0
        while tries < args.max_retries+1 and not acked:
            tries+=1; send_ts=time.time()
            packet={'type':'data','run_id':run_id,'seq':seq,'attempt':tries,'sender_time':send_ts}
            sock.sendto(json.dumps(packet).encode(),(args.dest,args.port))
            attempt_rows.append({'run_id':run_id,'sequence':seq,'attempt':tries,'attempt_unix':f'{send_ts:.9f}'})
            deadline=time.monotonic()+args.timeout
            while time.monotonic()<deadline:
                try: raw,_=sock.recvfrom(65535)
                except socket.timeout: break
                try: ack=json.loads(raw.decode())
                except (UnicodeDecodeError,json.JSONDecodeError): continue
                if ack.get('type')=='ack' and ack.get('run_id')==run_id and int(ack.get('seq',-1))==seq and int(ack.get('attempt',-1))==tries:
                    acked=True; ack_ts=time.time(); break
            if not acked and tries<=args.max_retries: print(f'Timeout seq={seq}; retrying attempt {tries+1}',flush=True)
        finish=time.time(); elapsed=(ack_ts or finish)-first_send
        summary_rows.append({'run_id':run_id,'sequence':seq,'status':'ACKED' if acked else 'FAILED','attempts':tries,'retries':tries-1,'elapsed_seconds':f'{elapsed:.6f}','first_send_unix':f'{first_send:.9f}','ack_unix':f'{ack_ts:.9f}' if ack_ts else '', 'ack_received':int(acked)})
        print(f'Seq {seq}: {"ACKED" if acked else "FAILED"}, attempts={tries}, latency={elapsed:.3f}s',flush=True)
        if args.interval: time.sleep(args.interval)
    elapsed_total=time.time()-started
    def write(path, rows, fields):
        with path.open('w',newline='',encoding='utf-8') as f:
            w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(rows)
    write(summary_path,summary_rows,['run_id','sequence','status','attempts','retries','elapsed_seconds','first_send_unix','ack_unix','ack_received'])
    write(attempt_path,attempt_rows,['run_id','sequence','attempt','attempt_unix'])
    acked=sum(r['ack_received'] for r in summary_rows); retries=sum(r['retries'] for r in summary_rows)
    print('\n=== Sender summary ==='); print(f'Run ID: {run_id}'); print(f'Unique packets: {args.count}'); print(f'ACKed: {acked}/{args.count}'); print(f'Failed: {args.count-acked}'); print(f'Retransmissions: {retries}'); print(f'Duration: {elapsed_total:.3f}s'); print(f'Summary CSV: {summary_path}'); print(f'Attempt CSV: {attempt_path}',flush=True)
    sock.close()
if __name__=='__main__': main()
