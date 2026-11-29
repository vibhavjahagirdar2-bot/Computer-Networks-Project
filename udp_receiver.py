#!/usr/bin/env python3
"""UDP receiver/ACK server. Run independently inside each Mininet server host."""
import argparse, csv, json, socket, time
from pathlib import Path

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--host', default='0.0.0.0')
    p.add_argument('--port', type=int, default=5001)
    p.add_argument('--log', default='results/receiver.csv')
    args = p.parse_args()
    log_path = Path(args.log); log_path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not log_path.exists() or log_path.stat().st_size == 0
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((args.host, args.port))
    print(f'Receiver listening on {args.host}:{args.port}', flush=True)
    seen = set()
    with log_path.open('a', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(['receive_unix','run_id','sequence','attempt','sender_ip','sender_port','duplicate'])
            f.flush()
        try:
            while True:
                data, sender = sock.recvfrom(65535)
                recv_ts = time.time()
                try:
                    msg = json.loads(data.decode())
                    run_id, seq, attempt = str(msg['run_id']), int(msg['seq']), int(msg.get('attempt',1))
                    if msg.get('type') != 'data' or seq < 1 or attempt < 1: continue
                except (UnicodeDecodeError, json.JSONDecodeError, KeyError, ValueError, TypeError):
                    print(f'Ignored malformed datagram from {sender}', flush=True); continue
                key = (run_id, seq)
                dup = key in seen; seen.add(key)
                w.writerow([f'{recv_ts:.9f}',run_id,seq,attempt,sender[0],sender[1],int(dup)]); f.flush()
                if not dup: print(f'Received run={run_id} seq={seq} attempt={attempt} from {sender[0]}', flush=True)
                ack = {'type':'ack','run_id':run_id,'seq':seq,'attempt':attempt,'receiver_time':recv_ts}
                sock.sendto(json.dumps(ack).encode(), sender)
        except KeyboardInterrupt:
            print('\nReceiver stopping', flush=True)
        finally:
            sock.close()
if __name__ == '__main__': main()
