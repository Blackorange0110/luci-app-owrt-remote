#!/bin/sh
# Universal management channels abstraction (no hardcoded provider servers).
# Supports arbitrary user-defined Reverse SSH servers, Hub Xray, Tailscale/Headscale.

OWRT_KNOWN_HOSTS_DEFAULT="/etc/owrt-remote/known_hosts"

channel_json_escape() {
	printf '%s' "$1" | awk 'BEGIN{printf "\""}{if(NR>1)printf "\\n";gsub(/\\/,"\\\\");gsub(/\"/,"\\\"");gsub(/\r/,"");gsub(/\t/,"\\t");printf "%s",$0}END{printf "\""}'
}

channel_uci_get() {
	uci -q get "owrtremote.$1.$2" 2>/dev/null || printf '%s' "${3:-}"
}

channel_list_sections() {
	uci -q show owrtremote 2>/dev/null | sed -n 's/^owrtremote\.\([^.=]*\)=channel$/\1/p'
}

channel_validate_known_hosts() {
	local kh_file="$1" host="$2" port="$3"
	[ -n "$kh_file" ] || kh_file="$OWRT_KNOWN_HOSTS_DEFAULT"
	[ -s "$kh_file" ] || return 1
	if [ -n "$port" ] && [ "$port" != "22" ]; then
		grep -qE "^(\[$host\]:$port|$host)([,[:space:]]|$)" "$kh_file" 2>/dev/null
	else
		grep -qE "^$host([,[:space:]]|$)" "$kh_file" 2>/dev/null
	fi
}

channel_build_ssh_args() {
	# Outputs newline-delimited argv for dbclient/ssh without -y bypass by default.
	local sec="$1" host port user key_file kh_file strict remote_port local_port
	host="$(channel_uci_get "$sec" host '')"
	port="$(channel_uci_get "$sec" port '22')"
	user="$(channel_uci_get "$sec" user 'root')"
	key_file="$(channel_uci_get "$sec" key_file '')"
	kh_file="$(channel_uci_get "$sec" known_hosts_file "$OWRT_KNOWN_HOSTS_DEFAULT")"
	strict="$(channel_uci_get "$sec" strict_host_key '1')"
	remote_port="$(channel_uci_get "$sec" remote_port '')"
	local_port="$(channel_uci_get "$sec" local_port '22')"

	[ -n "$host" ] || return 1
	[ -n "$key_file" ] && [ -r "$key_file" ] || return 1
	if [ "$strict" = "1" ] && ! channel_validate_known_hosts "$kh_file" "$host" "$port"; then
		return 2
	fi

	printf '%s\n' "-i" "$key_file" "-p" "$port" "-N" "-T"
	if [ -n "$remote_port" ]; then
		printf '%s\n' "-R" "127.0.0.1:${remote_port}:127.0.0.1:${local_port}"
	fi
	printf '%s\n' "${user}@${host}"
}

channel_run() {
	local sec="$1" dbclient_bin arg_lines
	[ -n "$sec" ] || return 1
	dbclient_bin="$(command -v dbclient 2>/dev/null || printf '/usr/bin/dbclient')"
	[ -x "$dbclient_bin" ] || return 1
	arg_lines="$(channel_build_ssh_args "$sec")" || return $?
	# shellcheck disable=SC2046
	set --
	local old_ifs="$IFS"
	IFS='
'
	set -- $arg_lines
	IFS="$old_ifs"
	exec "$dbclient_bin" "$@"
}

channels_status_json() {
	local sep="" sec ctype enabled host port prio kh_ok
	printf '['
	# 1. Legacy Hub Xray channel if configured
	local hub_url vps_host
	hub_url="$(uci -q get owrtremote.main.hub_url 2>/dev/null || true)"
	vps_host="$(uci -q get owrtremote.main.vps_host 2>/dev/null || true)"
	if [ -n "$hub_url" ] || [ -n "$vps_host" ]; then
		printf '{"id":"hub_default","type":"hub_xray","enabled":true,"endpoint":%s,"priority":10}' \
			"$(channel_json_escape "${vps_host:-$hub_url}")"
		sep=","
	fi
	# 2. Universal UCI channel sections
	for sec in $(channel_list_sections); do
		ctype="$(channel_uci_get "$sec" type 'reverse_ssh')"
		enabled="$(channel_uci_get "$sec" enabled '1')"
		host="$(channel_uci_get "$sec" host '')"
		port="$(channel_uci_get "$sec" port '22')"
		prio="$(channel_uci_get "$sec" priority '50')"
		kh_ok=false
		if [ "$ctype" = "reverse_ssh" ] && [ -n "$host" ]; then
			channel_validate_known_hosts "$(channel_uci_get "$sec" known_hosts_file "$OWRT_KNOWN_HOSTS_DEFAULT")" "$host" "$port" && kh_ok=true
		fi
		printf '%s{"id":%s,"type":%s,"enabled":%s,"endpoint":%s,"priority":%s,"host_key_verified":%s}' \
			"$sep" \
			"$(channel_json_escape "$sec")" \
			"$(channel_json_escape "$ctype")" \
			"$([ "$enabled" = "1" ] && printf true || printf false)" \
			"$(channel_json_escape "${host}${port:+:$port}")" \
			"$(printf '%s' "$prio" | grep -Eq '^[0-9]+$' && printf '%s' "$prio" || printf '50')" \
			"$kh_ok"
		sep=","
	done
	printf ']'
}
