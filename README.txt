DEMO 2 MULTI-CLIENT / MULTI-SERVER PROJECT

Files included:
  mn_topology.py       4-host, 3-switch topology
  sdn_controller.py    Ryu/OpenFlow 1.3 static route controller with link-failover
  udp_sender.py        reliable UDP sender; per-packet ACK, retry, sender summary and attempt CSV
  udp_receiver.py      receiver/ACK server with attempt-level CSV logging
  analyze_results.py   analyzes sender, attempt, receiver and controller event logs
  results/             CSV output folder
  screenshots/          evidence folder

TO INSTALL:
  Copy these files into your Ubuntu VM's ~/project folder (keep a backup of Demo 1 first).
  The controller event default path is /home/vboxuser/project/results/controller_events.csv.
  If your Ubuntu username differs, edit DEMO2_CONTROLLER_EVENTS environment variable in the Ryu launch command.

TO START:
  Terminal 1:
    cd ~/project
    source ~/ryu-venv/bin/activate
    export DEMO2_CONTROLLER_EVENTS="$HOME/project/results/controller_events.csv"
    python start_ryu.py --ofp-tcp-listen-port 6653 sdn_controller.py

  Terminal 2:
    sudo mn -c
    sudo mn --custom ~/project/mn_topology.py --topo backup --controller remote,ip=127.0.0.1,port=6653 --switch ovsk,protocols=OpenFlow13

  Mininet CLI, initial checks:
    nodes
    links
    pingall
    sh ovs-ofctl -O OpenFlow13 dump-flows s1

RECEIVERS (Mininet CLI):
  h2 python3 -u /home/vboxuser/project/udp_receiver.py --host 10.0.0.2 --port 5001 --log /home/vboxuser/project/results/server1_receiver.csv > /tmp/server1_receiver.log 2>&1 &
  h4 python3 -u /home/vboxuser/project/udp_receiver.py --host 10.0.0.4 --port 5001 --log /home/vboxuser/project/results/server2_receiver.csv > /tmp/server2_receiver.log 2>&1 &
  sh sleep 1
  h2 cat /tmp/server1_receiver.log
  h4 cat /tmp/server2_receiver.log

BASELINE SENDERS (run concurrently, one command after the other with &):
  h1 python3 -u /home/vboxuser/project/udp_sender.py --dest 10.0.0.2 --port 5001 --count 60 --timeout 0.4 --max-retries 4 --interval 0.05 --csv /home/vboxuser/project/results/client1_baseline.csv --attempt-log /home/vboxuser/project/results/client1_baseline_attempts.csv > /tmp/client1_baseline.log 2>&1 &
  h3 python3 -u /home/vboxuser/project/udp_sender.py --dest 10.0.0.4 --port 5001 --count 60 --timeout 0.4 --max-retries 4 --interval 0.05 --csv /home/vboxuser/project/results/client2_baseline.csv --attempt-log /home/vboxuser/project/results/client2_baseline_attempts.csv > /tmp/client2_baseline.log 2>&1 &
  sh sleep 8
  h1 cat /tmp/client1_baseline.log
  h3 cat /tmp/client2_baseline.log

FAILOVER TEST:
  Clear previous controller event file from Ubuntu shell BEFORE starting Ryu, if desired:
    rm -f ~/project/results/controller_events.csv
  (Controller creates it on startup.)
  In Mininet CLI start both senders simultaneously with longer duration:
  h1 python3 -u /home/vboxuser/project/udp_sender.py --dest 10.0.0.2 --port 5001 --count 100 --timeout 0.5 --max-retries 5 --interval 0.08 --csv /home/vboxuser/project/results/client1_failover.csv --attempt-log /home/vboxuser/project/results/client1_failover_attempts.csv > /tmp/client1_failover.log 2>&1 &
  h3 python3 -u /home/vboxuser/project/udp_sender.py --dest 10.0.0.4 --port 5001 --count 100 --timeout 0.5 --max-retries 5 --interval 0.08 --csv /home/vboxuser/project/results/client2_failover.csv --attempt-log /home/vboxuser/project/results/client2_failover_attempts.csv > /tmp/client2_failover.log 2>&1 &
  Wait 2 seconds, then trigger:
    link s1 s2 down
  Immediately before the link command, log a failure marker from Mininet CLI (single line):
    sh python3 -c "import csv,time; f=open('/home/vboxuser/project/results/controller_events.csv','a',newline=''); csv.writer(f).writerow([time.time(),'failure_triggered','link s1-s2 down imminent']); f.close()"
  Then trigger link down:
    link s1 s2 down
  Keep primary link down for about 3 seconds. Verify controller log says ALTERNATE PATH ACTIVATED.
  Then restore:
    link s1 s2 up
  Verify controller reports PRIMARY PATH RESTORED. Let sender jobs finish (~12-20 sec), then run `sh sleep 15` and check sender logs.

VERIFY ROUTES:
  sh ovs-ofctl -O OpenFlow13 dump-flows s1
  sh ovs-ofctl -O OpenFlow13 dump-flows s2
  sh ovs-ofctl -O OpenFlow13 dump-flows s3
  On s1, destination 10.0.0.2 or 10.0.0.4 should output port 2 on primary and port 3 on backup.
  On s2, destination clients 10.0.0.1 or 10.0.0.3 should output port 2 primary or port 3 backup.

ANALYZE (Ubuntu normal shell, after senders finish):
  python3 ~/project/analyze_results.py --sender ~/project/results/client1_baseline.csv --sender ~/project/results/client2_baseline.csv --attempts ~/project/results/client1_baseline_attempts.csv --attempts ~/project/results/client2_baseline_attempts.csv --receiver ~/project/results/server1_receiver.csv --receiver ~/project/results/server2_receiver.csv --controller-events ~/project/results/controller_events.csv --output ~/project/results/baseline_analysis.csv
  Repeat with failover filenames for failover run.

NOTE ON MEASUREMENTS:
  Attempt-level DATA loss is estimated by matching each (run_id, sequence, attempt) sent record with receiver records. Initial-send loss only uses attempt=1. The controller logs primary_link_down_detected and backup_activated timestamps. Analyzer's activation-to-first-ACK metric is NOT full failure-to-recovery time. To claim failure-to-recovery, manually use the actual link-down command timestamp as the failure marker and the first successful ACK after it; record both in your demo log. This tool does not separately quantify ACK loss.

DEMO SAFETY / REHEARSAL:
  Rehearse this before presentation. If failure testing behaves unexpectedly, restore link with `link s1 s2 up`, stop receivers with `pkill -f udp_receiver.py` inside Mininet hosts if needed, and exit Mininet `exit`. Clean up with `sudo mn -c` from Ubuntu shell.
