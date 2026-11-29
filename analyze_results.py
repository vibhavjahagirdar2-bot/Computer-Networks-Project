#!/usr/bin/env python3
"""Analyze sender summary/attempt logs, receiver logs, and controller events."""
import argparse, csv, glob, os
from pathlib import Path

def read_csv(path):
    if not path or not Path(path).exists(): return []
    with open(path,newline='',encoding='utf-8') as f: return list(csv.DictReader(f))
def main():
    p=argparse.ArgumentParser(description='UDP multi-client packet loss and failover analyzer')
    p.add_argument('--sender',action='append',required=True,help='sender summary CSV (repeat for clients)')
    p.add_argument('--attempts',action='append',default=[],help='attempt CSV (repeat; same sender order)')
    p.add_argument('--receiver',action='append',default=[],help='receiver CSV (repeat for servers)')
    p.add_argument('--controller-events',default='results/controller_events.csv')
    p.add_argument('--output',default='results/analysis_summary.csv')
    args=p.parse_args()
    senders=[read_csv(x) for x in args.sender]; attempts=[read_csv(x) for x in args.attempts]; receivers=[read_csv(x) for x in args.receiver]
    recv_rows=[r for group in receivers for r in group]
    recv_by_run={}
    for r in recv_rows:
        recv_by_run.setdefault(r.get('run_id',''),[]).append(r)
    events=read_csv(args.controller_events)
    def event_ts(name):
        vals=[float(e['timestamp_unix']) for e in events if e.get('event')==name and e.get('timestamp_unix')]
        return min(vals) if vals else None
    failure_trigger=event_ts('failure_triggered'); detection=event_ts('primary_link_down_detected'); activated=event_ts('backup_activated'); restored=event_ts('primary_restored')
    print('=== Controller events ===')
    print('Failure trigger timestamp:', failure_trigger if failure_trigger is not None else 'not recorded')
    print('Primary link-down detection:', detection if detection is not None else 'not recorded')
    print('Alternate-path activation:', activated if activated is not None else 'not recorded')
    print('Primary restoration:', restored if restored is not None else 'not recorded')
    all_ack_ts=[]
    output_rows=[]
    for idx, summary in enumerate(senders):
        if not summary: continue
        run=summary[0].get('run_id',''); acked=sum(r.get('status')=='ACKED' for r in summary); count=len(summary)
        retry=sum(int(r.get('retries','0')) for r in summary)
        ack_lat=[float(r['elapsed_seconds']) for r in summary if r.get('status')=='ACKED' and r.get('elapsed_seconds')]
        ack_ts=[float(r['ack_unix']) for r in summary if r.get('ack_unix')]
        all_ack_ts.extend(ack_ts)
        attempt_rows=attempts[idx] if idx<len(attempts) else []
        rrows=recv_by_run.get(run,[])
        recv_keys={(r.get('sequence'),r.get('attempt')) for r in rrows}
        sent_keys={(r.get('sequence'),r.get('attempt')) for r in attempt_rows}
        data_attempts=len(sent_keys); received_attempts=len(sent_keys & recv_keys)
        loss_attempts=max(data_attempts-received_attempts,0)
        loss_pct=(loss_attempts/data_attempts*100) if data_attempts else 0
        # Loss of initial transmissions only (attempt=1); actual first-attempt receives.
        first_keys={(r.get('sequence'),'1') for r in attempt_rows if r.get('attempt')=='1'}
        first_recv=first_keys & recv_keys; first_loss=len(first_keys-first_recv)
        first_loss_pct=first_loss/len(first_keys)*100 if first_keys else 0
        recovered=sum(r.get('status')=='ACKED' and int(r.get('attempts','1'))>1 for r in summary)
        recovery=None
        if activated is not None:
            after=[t for t in ack_ts if t>=activated]
            if after: recovery=min(after)-(failure_trigger if failure_trigger is not None else activated)
        print(f'\nClient/run {run}:')
        print(f'  ACKed unique packets: {acked}/{count} ({acked/count*100:.1f}%)')
        print(f'  Failed unique packets: {count-acked}; retransmissions: {retry}; packets recovered after retry: {recovered}')
        print(f'  Data attempts received at receiver: {received_attempts}/{data_attempts}; attempt loss: {loss_attempts} ({loss_pct:.2f}%)')
        print(f'  Initial-send packet loss: {first_loss}/{len(first_keys)} ({first_loss_pct:.2f}%)')
        phase_stats={}
        for ar in attempt_rows:
            try: ts=float(ar['attempt_unix'])
            except (KeyError,ValueError): continue
            if activated is None:
                phase='primary_normal'
            elif ts < activated:
                phase='before_backup_activation'
            elif restored is not None and ts >= restored:
                phase='primary_after_restore'
            else:
                phase='alternate_after_activation'
            k=(ar.get('sequence'),ar.get('attempt'))
            stats=phase_stats.setdefault(phase,{'sent':0,'received':0})
            stats['sent']+=1
            if k in recv_keys: stats['received']+=1
        for phase, stats in phase_stats.items():
            lost=stats['sent']-stats['received']
            pct=lost/stats['sent']*100 if stats['sent'] else 0
            print(f'  {phase}: attempts lost {lost}/{stats["sent"]} ({pct:.2f}%)')
        if ack_lat: print(f'  Mean ACK latency (ACKed packets): {sum(ack_lat)/len(ack_lat):.6f}s')
        if recovery is not None: print(f'  Failure-trigger-to-first-ACK after alternate activation: {recovery:.6f}s' if failure_trigger is not None else f'  Activation-to-first-ACK: {recovery:.6f}s (no failure marker; not full recovery time)')
        outrow={'run_id':run,'unique_sent':count,'acked_unique':acked,'failed_unique':count-acked,'retransmissions':retry,'attempts_sent':data_attempts,'attempts_received':received_attempts,'attempt_loss':loss_attempts,'attempt_loss_percent':f'{loss_pct:.4f}','initial_send_loss':first_loss,'initial_send_loss_percent':f'{first_loss_pct:.4f}','mean_ack_latency_seconds':f'{sum(ack_lat)/len(ack_lat):.6f}' if ack_lat else '', 'failure_trigger_to_ack_after_activation_seconds':f'{recovery:.6f}' if recovery is not None else ''}
        for phase, stats in phase_stats.items():
            lost=stats['sent']-stats['received']; pct=lost/stats['sent']*100 if stats['sent'] else 0
            outrow[f'{phase}_sent']=stats['sent']; outrow[f'{phase}_lost']=lost; outrow[f'{phase}_loss_percent']=f'{pct:.4f}'
        output_rows.append(outrow)
    # Approximate measured recovery from controller backup activation to first ACK after activation.
    if activated is not None:
        after=[t for t in all_ack_ts if t>=activated]
        if after:
            origin=failure_trigger if failure_trigger is not None else activated
            label='failure-trigger-to-first-ACK-after-activation' if failure_trigger is not None else 'activation-to-first-ACK'
            print(f'\nAggregate {label}: {min(after)-origin:.6f}s')
    out=Path(args.output); out.parent.mkdir(parents=True,exist_ok=True)
    if output_rows:
        with out.open('w',newline='',encoding='utf-8') as f:
            w=csv.DictWriter(f,fieldnames=list(output_rows[0])); w.writeheader(); w.writerows(output_rows)
        print(f'\nSummary CSV saved: {out}')
    print('\nInterpretation: attempt-level loss counts DATA datagrams not found in receiver logs. ACK loss is not separately measured. Initial-send loss measures only attempt 1. When a failure_triggered marker is logged before link-down, the aggregate recovery estimate subtracts that marker from the first ACK at/after backup activation; this is a practical demonstration measurement, not a hardware-grade timestamp.')
if __name__=='__main__': main()
