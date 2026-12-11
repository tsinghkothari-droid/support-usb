#!/bin/bash
set -euo pipefail
[[ ${SUPPORT_USB_DISPOSABLE_TEST:-} == 1 && -f /.dockerenv && $EUID == 0 ]] || exit 1
# Manage only the test tunnel. Docker owns the fixture's underlying network.
install -d /etc/NetworkManager/conf.d
cat > /etc/NetworkManager/conf.d/90-support-usb-fixture.conf <<'NM'
[keyfile]
unmanaged-devices=*,except:interface-name:support-wg
NM
# The image already has the packages. Wait for the new container's system bus.
for _ in {1..30}; do
    if systemctl show --property=SystemState --value >/dev/null 2>&1; then
        break
    fi
    sleep 1
done
systemctl show --property=SystemState --value >/dev/null
systemctl restart NetworkManager.service
ip netns add support-peer
ip link add support-uplink type veth peer name peer-uplink
nmcli device set support-uplink managed no
ip link set peer-uplink netns support-peer
ip addr add 192.0.2.1/30 dev support-uplink
ip link set support-uplink up
ip -n support-peer addr add 192.0.2.2/30 dev peer-uplink
ip -n support-peer link set peer-uplink up

umask 077
profile_dir=$(mktemp -d)
# Ubuntu confines wg to its standard key directory.
install -d -m 0700 /etc/wireguard
controller_key=$(mktemp --suffix=.key /etc/wireguard/support-peer.XXXXXX)
wg genkey > "$controller_key"
wg genkey > "$profile_dir/target.key"
peer_key=$(wg pubkey < "$controller_key")
target_key=$(wg pubkey < "$profile_dir/target.key")
ip -n support-peer link add wg-peer type wireguard
ip -n support-peer addr add 10.253.0.1/32 dev wg-peer
ip netns exec support-peer wg set wg-peer listen-port 51820 private-key "$controller_key" peer "$target_key" allowed-ips 10.253.0.2/32
ip -n support-peer link set wg-peer up
ip -n support-peer route add 10.253.0.2/32 dev wg-peer

cat > "$profile_dir/target.conf" <<PROFILE
[Interface]
PrivateKey=$(cat "$profile_dir/target.key")
Address=10.253.0.2/32
[Peer]
PublicKey=$peer_key
AllowedIPs=10.253.0.1/32
Endpoint=192.0.2.2:51820
PROFILE
echo 'WireGuard peer ready in the isolated namespace.'
initial_route=$(ip route show default)
if ! /usr/bin/python3 usb/Private-Network.py join "$profile_dir/target.conf"; then
    nmcli -f NAME,TYPE,DEVICE connection show
    nmcli --wait 6 connection up id support-wg || true
    journalctl -u NetworkManager.service -n 45 --no-pager
    exit 1
fi
test "$(nmcli -g connection.autoconnect connection show support-wg)" = yes
ping -q -c 2 -W 3 10.253.0.1
test "$(ip route show default)" = "$initial_route"
ip route get 10.253.0.1 | grep -F 'dev support-wg'
/usr/bin/python3 usb/Private-Network.py leave
if nmcli connection show id support-wg >/dev/null 2>&1; then
    echo 'NetworkManager still has the support profile.' >&2
    exit 1
fi
echo 'PASS WireGuard route, handshake, and removal with the ordinary network route intact'
