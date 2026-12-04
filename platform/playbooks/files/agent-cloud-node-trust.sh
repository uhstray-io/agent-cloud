#!/usr/bin/env bash
#
# agent-cloud-node-trust: the forced command a Proxmox node runs for the agent-cloud restricted key.
#
# Why the key can run only this script: the node's authorized_keys line for that key reads
#   from="<firewall_controller_cidr>",restrict,command="/usr/local/sbin/agent-cloud-node-trust" ssh-ed25519 ...
# sshd runs this script for every session that key opens, whatever command the client asked for.
# sshd passes the client's requested command in SSH_ORIGINAL_COMMAND, and this script reads nothing
# else from the client. The key holder cannot pass arguments, cannot pick another program, and
# `restrict` turns off port forwarding, agent forwarding, X11 forwarding and the pty.
#
# What it does:
#   install  reads on stdin an `address=<IPv4>` line, then one PEM certificate: the internal CA root.
#            It checks the certificate against the pinned ROOT_FINGERPRINT, installs it into the
#            system trust store, and sets one /etc/hosts line that maps the receiver name to the
#            address. It prints `changed` or `unchanged`.
#   verify   makes one HTTPS request to the receiver with the system trust store. It succeeds only
#            when the TLS check passes and an HTTP status comes back.
#
# The fixed values (the pinned fingerprint, the receiver name and port) come from
# /etc/agent-cloud-node-trust.conf, which the bootstrap playbook writes as root. This script parses
# that file line by line and never sources it. A malformed or incomplete file refuses every command.
#
# Trust on first use: the bootstrap playbook connects to each node once, on first contact, and
# records the node's SSH host key. Later runs pin that recorded key. This script handles no host keys.
#
# --prefix DIR is a test hook: every path this script touches is taken under DIR. sshd's forced
# command passes no arguments, so the key holder cannot reach the hook.

set -euo pipefail

PREFIX=""
work=""
tmp_ca=""
tmp_hosts=""

cleanup() {
  if [[ -n $work ]]; then rm -rf -- "$work"; fi
  if [[ -n $tmp_ca ]]; then rm -f -- "$tmp_ca"; fi
  if [[ -n $tmp_hosts ]]; then rm -f -- "$tmp_hosts"; fi
  return 0
}
trap cleanup EXIT

fail() {
  printf 'agent-cloud-node-trust: %s\n' "$1" >&2
  exit 1
}

if [[ $# -ge 1 ]]; then
  if [[ $1 == --prefix && $# -eq 2 && -n $2 ]]; then
    PREFIX=$2
  else
    fail "refused: the script takes no arguments"
  fi
fi

CONF=$PREFIX/etc/agent-cloud-node-trust.conf
HOSTS_DIR=$PREFIX/etc
HOSTS=$HOSTS_DIR/hosts
CA_DIR=$PREFIX/usr/local/share/ca-certificates
CA_FILE=$CA_DIR/agent-cloud-root.crt

ROOT_FP=""
RECV_NAME=""
RECV_PORT=""

# Reads the three keys of the config file. Any other line, a repeated key or a missing key refuses.
load_config() {
  local line key value seen_fp=0 seen_name=0 seen_port=0
  [[ -f $CONF ]] || fail "config: $CONF is missing"
  while IFS= read -r line || [[ -n $line ]]; do
    case $line in
      '') continue ;;
      ROOT_FINGERPRINT=*) key=ROOT_FINGERPRINT ;;
      RECEIVER_NAME=*) key=RECEIVER_NAME ;;
      RECEIVER_PORT=*) key=RECEIVER_PORT ;;
      *) fail "config: $CONF has a line that is not ROOT_FINGERPRINT, RECEIVER_NAME or RECEIVER_PORT" ;;
    esac
    value=${line#*=}
    case $key in
      ROOT_FINGERPRINT)
        (( seen_fp == 0 )) || fail "config: ROOT_FINGERPRINT appears twice"
        seen_fp=1
        ROOT_FP=$value ;;
      RECEIVER_NAME)
        (( seen_name == 0 )) || fail "config: RECEIVER_NAME appears twice"
        seen_name=1
        RECV_NAME=$value ;;
      RECEIVER_PORT)
        (( seen_port == 0 )) || fail "config: RECEIVER_PORT appears twice"
        seen_port=1
        RECV_PORT=$value ;;
    esac
  done < "$CONF"
  (( seen_fp == 1 && seen_name == 1 && seen_port == 1 )) || fail "config: $CONF lacks a required key"

  local re_fp='^[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){31}$'
  [[ $ROOT_FP =~ $re_fp ]] || fail "config: ROOT_FINGERPRINT is not a SHA-256 fingerprint"
  local re_name='^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)*$'
  [[ $RECV_NAME =~ $re_name ]] || fail "config: RECEIVER_NAME is not a DNS name"
  local re_port='^[1-9][0-9]{0,4}$'
  [[ $RECV_PORT =~ $re_port ]] && (( RECV_PORT <= 65535 )) || fail "config: RECEIVER_PORT is not a port number"
  return 0
}

# True when $1 is one IPv4 address in 10/8, 172.16/12 or 192.168/16, with no leading zeros.
is_rfc1918() {
  local re='^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$'
  [[ $1 =~ $re ]] || return 1
  local a=${BASH_REMATCH[1]} b=${BASH_REMATCH[2]} o
  for o in "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}" "${BASH_REMATCH[3]}" "${BASH_REMATCH[4]}"; do
    [[ $o != 0?* ]] || return 1
    (( o <= 255 )) || return 1
  done
  if (( a == 10 )); then return 0; fi
  if (( a == 172 && b >= 16 && b <= 31 )); then return 0; fi
  if (( a == 192 && b == 168 )); then return 0; fi
  return 1
}

do_install() {
  local in addr_line addr rest block fp_line got want
  local nonblank_all nonblank_block begins count n newline changed=0
  local hosts_new hosts_changed=0
  in=$work/stdin
  cat > "$in"

  addr_line=$(head -n 1 "$in")
  case $addr_line in
    address=*) addr=${addr_line#address=} ;;
    *) fail "refused: stdin must start with an address=<IPv4> line" ;;
  esac
  is_rfc1918 "$addr" || fail "refused: the address is not one RFC 1918 IPv4 address"

  rest=$work/rest
  tail -n +2 "$in" > "$rest"
  nonblank_all=$(grep -c '[^[:space:]]' "$rest" || true)
  begins=$(grep -c '^-----BEGIN ' "$rest" || true)
  [[ $begins -eq 1 ]] || fail "refused: stdin must hold exactly one PEM certificate (found $begins PEM blocks)"
  count=$(grep -c '^-----BEGIN CERTIFICATE-----$' "$rest" || true)
  [[ $count -eq 1 ]] || fail "refused: the PEM block is not a certificate"

  block=$work/cert.pem
  sed -n '/^-----BEGIN CERTIFICATE-----$/,/^-----END CERTIFICATE-----$/p' "$rest" > "$block"
  nonblank_block=$(grep -c '[^[:space:]]' "$block" || true)
  [[ $nonblank_block -eq $nonblank_all ]] || fail "refused: stdin holds text outside the one certificate"

  fp_line=$(openssl x509 -noout -fingerprint -sha256 -in "$block" 2>/dev/null) \
    || fail "refused: the PEM block is not a certificate openssl can read"
  got=$(printf '%s' "${fp_line#*=}" | tr '[:lower:]' '[:upper:]')
  want=$(printf '%s' "$ROOT_FP" | tr '[:lower:]' '[:upper:]')
  [[ $got == "$want" ]] || fail "refused: the certificate fingerprint does not match ROOT_FINGERPRINT"

  # Every refusal check is above. Build the new hosts content now, still before any write.
  [[ -f $HOSTS ]] || fail "refused: $HOSTS is missing"
  count=$(grep -c -E ' # agent-cloud-node-trust$' "$HOSTS" || true)
  [[ $count -le 1 ]] || fail "refused: $HOSTS holds more than one agent-cloud-node-trust line"
  newline="$addr $RECV_NAME # agent-cloud-node-trust"
  hosts_new=$work/hosts.new
  if [[ $count -eq 1 ]]; then
    n=$(grep -n -E ' # agent-cloud-node-trust$' "$HOSTS" | cut -d: -f1)
    sed "${n}s/.*/${newline}/" "$HOSTS" > "$hosts_new"
  else
    cat "$HOSTS" > "$hosts_new"
    if [[ -s $HOSTS && $(tail -c 1 "$HOSTS" | wc -l) -eq 0 ]]; then
      printf '\n' >> "$hosts_new"
    fi
    printf '%s\n' "$newline" >> "$hosts_new"
  fi
  cmp -s "$HOSTS" "$hosts_new" || hosts_changed=1

  # From here on the node is written.
  mkdir -p -- "$CA_DIR"
  if ! cmp -s "$block" "$CA_FILE" 2>/dev/null; then
    tmp_ca=$(mktemp "$CA_DIR/.agent-cloud-root.XXXXXX")
    cat "$block" > "$tmp_ca"
    chmod 0644 "$tmp_ca"
    mv -f "$tmp_ca" "$CA_FILE"
    tmp_ca=""
    # Remove the new root on failure: the next install compares it with the CA file and
    # must see a difference, so it runs update-ca-certificates again.
    update-ca-certificates >&2 || { rm -f -- "$CA_FILE"; fail "update-ca-certificates failed"; }
    changed=1
  fi

  if [[ $hosts_changed -eq 1 ]]; then
    tmp_hosts=$(mktemp "$HOSTS_DIR/.agent-cloud-hosts.XXXXXX")
    cat "$hosts_new" > "$tmp_hosts"
    chmod 0644 "$tmp_hosts"
    mv -f "$tmp_hosts" "$HOSTS"
    tmp_hosts=""
    changed=1
  fi

  if [[ $changed -eq 1 ]]; then
    echo changed
  else
    echo unchanged
  fi
}

do_verify() {
  local url status rc=0
  url="https://$RECV_NAME:$RECV_PORT/"
  status=$(curl -q -sS -o /dev/null -w '%{http_code}' --max-time 15 "$url" 2>"$work/curl.err") || rc=$?
  if [[ $rc -ne 0 ]]; then
    fail "verify: curl exited $rc for $RECV_NAME:$RECV_PORT ($(head -n 1 "$work/curl.err" || true))"
  fi
  local re_status='^[1-9][0-9][0-9]$'
  [[ $status =~ $re_status ]] || fail "verify: no HTTP status received from $RECV_NAME:$RECV_PORT"
  return 0
}

cmd=${SSH_ORIGINAL_COMMAND-}
case $cmd in
  install | verify) ;;
  '') fail "refused: no command (SSH_ORIGINAL_COMMAND is empty)" ;;
  *) fail "refused: unknown command" ;;
esac

load_config
work=$(mktemp -d)

case $cmd in
  install) do_install ;;
  verify) do_verify ;;
esac
