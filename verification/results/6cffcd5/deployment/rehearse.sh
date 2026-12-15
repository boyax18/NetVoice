#!/usr/bin/env bash
# Verifier rehearsal of the Compose route (DEPLOYMENT.md §8.3 and §8.6), 1.2.3 -> 1.5.0 -> 1.2.3, project nvverify.
set -u
SRC=/mnt/c/Users/ronal/AppData/Local/Temp/claude/s/167286474567/scratchpad/verify/dock
R=$HOME/nvverify; rm -rf $R; mkdir -p $R; cp -r $SRC/repo $SRC/v123 $SRC/tls $SRC/compose-123.yml $SRC/compose-150.tmpl $R/
chmod 700 $R/tls; chmod 600 $R/tls/server.key; chmod 644 $R/tls/server.pem $R/tls/dev-ca.pem
cd $R; P="docker compose -p nvverify"; T="python3 repo/server/deploy/netvoice_deploy.py"; C=nvverify-netvoice-1
TLSARGS="--tls-cert $R/tls/server.pem --tls-key $R/tls/server.key --ca $R/tls/dev-ca.pem --public-ip 172.30.57.1 --allow-test-ca"
say() { echo; echo "##### $(date +%T) $*"; }
other() { docker inspect -f '{{.Name}} id={{printf "%.12s" .Id}} started={{.State.StartedAt}} restarts={{.RestartCount}} status={{.State.Status}}' ssg_finance-app-1 ssg_finance-db-1; }
check123() { docker exec $C python3 server/sim_client.py --server 172.30.57.1 --name Check123 --wait 1 2>&1 | head -4; docker exec $C python3 server/main.py --version; }
say "unrelated containers before"; other | tee other-before.txt
say "baseline: 1.2.3 under Compose"; $P -f compose-123.yml up -d --build 2>&1 | tail -3; sleep 3; check123
docker inspect -f 'labels project={{index .Config.Labels "com.docker.compose.project"}} service={{index .Config.Labels "com.docker.compose.service"}}; ports={{json .HostConfig.PortBindings}}' $C
say "8.3 step 3 preflight as documented (no flag)"; $T preflight --container $C $TLSARGS; echo "exit $?"
say "8.3 step 4 build as documented (no flag)"; $T build --container $C $TLSARGS; echo "exit $?"
say "build with --allow-compose-managed"; $T build --container $C $TLSARGS --allow-compose-managed 2>&1 | tee build.out | grep -v '^#\|^ *$' | tail -25; echo "exit ${PIPESTATUS[0]}"
IMG=$(grep -o 'Use --image [^ ]*' build.out | awk '{print $3}'); IMG=${IMG%.}; echo "image=$IMG"
sed -e "s|__IMAGE__|$IMG|" -e "s|__UID__|$(id -u):$(id -g)|" -e "s|__TLS__|$R/tls|g" compose-150.tmpl > compose-150.yml
say "8.6 upgrade: docker compose up -d netvoice with the edited file"; t0=$(date +%s.%N)
$P -f compose-150.yml up -d netvoice 2>&1 | tail -3
$T readiness --container $C --check-address 172.30.57.1; rc=$?; t1=$(date +%s.%N)
echo "readiness exit $rc; compose up -> READY $(echo "$t1 - $t0" | bc) s"
docker inspect -f 'labels project={{index .Config.Labels "com.docker.compose.project"}} service={{index .Config.Labels "com.docker.compose.service"}}; image={{.Config.Image}}; user={{.Config.User}}; readonly={{.HostConfig.ReadonlyRootfs}}; capdrop={{.HostConfig.CapDrop}}; ports={{json .HostConfig.PortBindings}}' $C
$P -f compose-150.yml ps --format '{{.Name}} {{.Image}} {{.Status}}'
docker logs $C 2>&1 | grep -E 'ready:|TLS certificate|OpenSSL|WARNING' | head -4
say "8.6 rollback: docker compose up -d with the kept 1.2.3 file"; t0=$(date +%s.%N)
$P -f compose-123.yml up -d netvoice 2>&1 | tail -3; sleep 2; check123; t1=$(date +%s.%N)
echo "rollback -> 1.2.3 serving $(echo "$t1 - $t0" | bc) s"
$P -f compose-123.yml ps --format '{{.Name}} {{.Image}} {{.Status}}'
say "OFFLINE build: pinned wheels, docker build --network none"
mkdir -p wheels && docker run --rm -v $R/repo/server/requirements.txt:/r.txt:ro -v $R/wheels:/w python:3.13-slim-trixie \
  sh -c "pip download -q --only-binary=:all: --require-hashes -r /r.txt -d /w" && ls wheels
$T build --container $C $TLSARGS --allow-compose-managed --wheels $R/wheels 2>&1 | tee build-offline.out | grep -E 'offline|OK|FAIL|PASSED|ERROR|OpenSSL|cryptography|Python' | head -12
grep -c -- '--network none' build-offline.out >/dev/null; docker history --no-trunc $(grep -o 'Use --image [^ ]*' build-offline.out | awk '{print $3}' | sed 's/\.$//') >/dev/null && echo "offline image built"
say "TOOL route from the Compose-managed 1.2.3 container (--allow-compose-managed)"
$T upgrade --container $C --confirm $C $TLSARGS --allow-compose-managed --image $IMG --backup-dir $R/backups 2>&1 | grep -v '^      ' | tail -14; echo "exit ${PIPESTATUS[0]}"
REC=$(ls -td $R/backups/*/ | head -1)record.json; echo "record $REC"; python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print({k: d[k] for k in ('status','old_version','new_version','backup_name')})" $REC
docker inspect -f 'new container: project={{index .Config.Labels "com.docker.compose.project"}} image={{.Config.Image}} ports={{json .HostConfig.PortBindings}} network={{.HostConfig.NetworkMode}} restart={{.HostConfig.RestartPolicy.Name}}' $C
$P -f compose-123.yml ps -a --format '{{.Name}} {{.Image}} {{.Status}}'
say "rollback guard: without --before-publication"; $T rollback --record $REC --confirm $C; echo "exit $?"
say "rollback with --before-publication"; t0=$(date +%s.%N); $T rollback --record $REC --confirm $C --before-publication; echo "exit $?"; check123; t1=$(date +%s.%N); echo "rollback $(echo "$t1 - $t0" | bc) s"
docker inspect -f 'restored: project={{index .Config.Labels "com.docker.compose.project"}} restart={{.HostConfig.RestartPolicy.Name}}' $C
say "AUTOMATIC RECOVERY: readiness through an address the certificate does not name (127.0.0.1)"
$T upgrade --container $C --confirm $C $TLSARGS --allow-compose-managed --image $IMG --backup-dir $R/backups --check-address 127.0.0.1 2>&1 | grep -v '^      ' | tail -8; echo "exit ${PIPESTATUS[0]}"
check123; docker ps -a --filter name=nvverify --format '{{.Names}} {{.Status}}'
say "COMPOSE OWNERSHIP after a tool upgrade: the next 'docker compose up -d' with the unchanged file"
$T upgrade --container $C --confirm $C $TLSARGS --allow-compose-managed --image $IMG --backup-dir $R/backups 2>&1 | grep -E 'DEPLOYED|ROLLED|ERROR'
docker ps -a --filter name=nvverify --format '{{.Names}} {{.Image}} {{.Status}}'
$P -f compose-123.yml up -d netvoice 2>&1 | tail -4; echo "compose up exit ${PIPESTATUS[0]}"; sleep 2
docker ps -a --filter name=nvverify --format '{{.Names}} {{.Image}} {{.Status}}'
docker exec $C python3 /opt/netvoice/server/main.py --version 2>/dev/null || docker exec $C python3 server/main.py --version
say "unrelated containers after"; other | tee other-after.txt; cmp other-before.txt other-after.txt && echo "UNRELATED UNCHANGED"
say "cleanup of the rehearsal's own objects"
for n in $(docker ps -a --filter name=nvverify-netvoice-1 --format "{{.Names}}"); do docker rm -f $n >/dev/null && echo "removed $n"; done
$P -f compose-123.yml down 2>&1 | tail -2
for i in $(docker images --format "{{.Repository}}:{{.Tag}}" | grep -E "^(netvoice-server|netvoice-server-backup):"); do docker rmi $i >/dev/null && echo "removed $i"; done
docker rmi nvverify-netvoice:1.2.3 >/dev/null 2>&1 && echo "removed nvverify-netvoice:1.2.3"
docker ps -a --format '{{.Names}}'; docker images --format '{{.Repository}}:{{.Tag}}' | grep -v -E '^(ssg_finance-app|mcr.microsoft.com|mysql|hello-world|python)' || true
say "done"
