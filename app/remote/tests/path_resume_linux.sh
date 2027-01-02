#!/usr/bin/env bash
# Two isolated installations, a local HTTPS station and either routed IPv6
# or two IPv4 NATs. No route to the host network, no system configuration.
set -euo pipefail
cd "$(dirname "$0")/.."
export CURIO_TEST_RELAY="$PWD/bin/curio-relay"
export CURIO_LINK_PATH="$PWD/bin/curio-link"
export CURIO_TEST_LAN=1
export CURIO_TEST_NETWORK="${1:-ipv6}"
case "$CURIO_TEST_NETWORK" in ipv6|nat) ;; *) exit 2 ;; esac
cd ../backend
exec unshare --user --map-root-user --net --mount bash -se <<'ISOLATED'
mount -t tmpfs tmpfs /run
export NO_PROXY="*" no_proxy="*"
ip link set lo up
ip addr add 11.0.0.1/32 dev lo
echo 1 > /proc/sys/net/ipv4/ip_forward
echo 1 > /proc/sys/net/ipv6/conf/all/forwarding
for i in 1 2; do
  ip netns add "node$i"
  ip -n "node$i" link set lo up
  ip link add "site$i" type veth peer name uplink
  ip link set "site$i" up
  if [[ $CURIO_TEST_NETWORK = ipv6 ]]; then
    ip link set dev uplink netns "node$i"
    ip addr add "10.0.$i.1/24" dev "site$i"
    ip -6 addr add "2001:abcd:$i::1/64" dev "site$i" nodad
    ip -n "node$i" link set dev uplink up
    ip -n "node$i" addr add "10.0.$i.2/24" dev uplink
    ip -n "node$i" -6 addr add "2001:abcd:$i::2/64" dev uplink nodad
    ip -n "node$i" route add default via "10.0.$i.1"
    ip -n "node$i" -6 route add default via "2001:abcd:$i::1"
  else
    ip netns add "nat$i"
    ip link set dev uplink netns "nat$i"
    ip addr add "11.0.$i.1/24" dev "site$i"
    ip -n "nat$i" link set dev uplink up
    ip -n "nat$i" addr add "11.0.$i.2/24" dev uplink
    ip -n "nat$i" route add default via "11.0.$i.1"
    ip -n "nat$i" link add downlink type veth peer name inside
    ip -n "nat$i" link set inside netns "node$i"
    ip -n "nat$i" link set dev downlink up
    ip -n "nat$i" addr add "10.1.0.1/24" dev downlink
    ip -n "node$i" link set inside up
    ip -n "node$i" addr add "10.1.0.2/24" dev inside
    ip -n "node$i" route add default via 10.1.0.1
    ip netns exec "nat$i" sh -ec 'echo 1 > /proc/sys/net/ipv4/ip_forward
        iptables -t nat -A POSTROUTING -o uplink -j MASQUERADE
        iptables -A INPUT -i uplink -p udp -j DROP
        iptables -A FORWARD -i uplink -m conntrack --ctstate NEW -j DROP'
  fi
  printf '#!/bin/sh\nexec nsenter --net=/run/netns/node%s "%s"\n' "$i" "$CURIO_LINK_PATH" > "/run/link$i"
  chmod 700 "/run/link$i"
done
if [[ $CURIO_TEST_NETWORK = nat ]]; then
  # Only block peer traffic until the workspace is ready. STUN stays reachable.
  iptables -A FORWARD -p udp -j DROP
  mkfifo /run/curio-udp
  (read -r _ < /run/curio-udp && iptables -D FORWARD -p udp -j DROP) &
fi
exec uv run --frozen --offline pytest -q --tb=short tests/test_remote.py::test_path_resume
ISOLATED
