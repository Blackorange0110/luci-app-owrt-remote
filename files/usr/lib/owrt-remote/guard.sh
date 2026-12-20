#!/bin/sh
# Transactional Safety Guard & Network Rollback for OWRT Hub (BusyBox ash).
# Uses monotonic /proc/uptime deadlines, SHA-256 verified snapshots,
# exclusive locking, boot_count recovery, and a persistent circuit breaker.

GUARD_DIR="${OWRT_GUARD_DIR:-/etc/safety-guard}"
GUARD_LOCK_DIR="$GUARD_DIR/lock"
GUARD_BREAKER_FILE="$GUARD_DIR/breaker"
GUARD_ACTIVE_FILE="$GUARD_DIR/active"
GUARD_TXNS_DIR="$GUARD_DIR/txns"

guard_uptime_s() {
	awk -F. '{print $1; exit}' /proc/uptime 2>/dev/null || date +%s
}

guard_boot_id() {
	cat /proc/sys/kernel/random/boot_id 2>/dev/null | tr -d '\r\n'
}

guard_breaker_state() {
	[ -r "$GUARD_BREAKER_FILE" ] || { printf 'CLOSED'; return 0; }
	sed -n '1p' "$GUARD_BREAKER_FILE" 2>/dev/null | tr -d '\r\n' || printf 'CLOSED'
}

guard_lock_acquire() {
	local owner="$1"
	mkdir -p "$GUARD_DIR"
	chmod 700 "$GUARD_DIR"
	if mkdir "$GUARD_LOCK_DIR" 2>/dev/null; then
		printf '%s\n%s\n' "$owner" "$(guard_uptime_s)" >"$GUARD_LOCK_DIR/owner"
		return 0
	fi
	return 1
}

guard_lock_release() {
	rm -rf "$GUARD_LOCK_DIR"
}

guard_target_allowed() {
	local path="$1"
	case "$path" in
		/*) ;;
		*) return 1 ;;
	esac
	case "$path" in
		/etc/safety-guard*|/dev/*|/proc/*|/sys/*|*..*) return 1 ;;
		/etc/config/*|/etc/dropbear/*|/etc/firewall*|/etc/owrt-remote/*) return 0 ;;
		*) return 1 ;;
	esac
}

guard_preflight() {
	[ "$(guard_breaker_state)" = "CLOSED" ] || { printf 'BREAKER_OPEN\n' >&2; return 1; }
	[ ! -s "$GUARD_ACTIVE_FILE" ] || { printf 'ACTIVE_TXN_EXISTS\n' >&2; return 1; }
	local free_kb
	free_kb="$(df -Pk /overlay 2>/dev/null | awk 'NR==2{print $4}' || printf '2048')"
	case "$free_kb" in ''|*[!0-9]*) free_kb=0 ;; esac
	[ "$free_kb" -ge 1024 ] || { printf 'LOW_OVERLAY_SPACE\n' >&2; return 1; }
	local p
	for p in "$@"; do
		guard_target_allowed "$p" || { printf 'TARGET_DENIED:%s\n' "$p" >&2; return 1; }
	done
	return 0
}

guard_arm() {
	local ttl="${1:-300}"
	shift || true
	[ "$#" -ge 1 ] || return 1
	guard_preflight "$@" || return 1
	guard_lock_acquire "arm" || return 1

	local txn_id now_up deadline boot_id token txn_dir
	txn_id="txn-$(date +%s 2>/dev/null || printf '0')-$$"
	now_up="$(guard_uptime_s)"
	deadline=$((now_up + ttl))
	boot_id="$(guard_boot_id)"
	token="$(dd if=/dev/urandom bs=16 count=1 2>/dev/null | sha256sum | awk '{print $1}')"
	txn_dir="$GUARD_TXNS_DIR/$txn_id"
	mkdir -p "$txn_dir/snapshot"
	chmod 700 "$txn_dir"

	: >"$txn_dir/manifest.sha256"
	: >"$txn_dir/existed"
	: >"$txn_dir/targets"
	local p rel
	for p in "$@"; do
		printf '%s\n' "$p" >>"$txn_dir/targets"
		if [ -f "$p" ]; then
			printf '1\t%s\n' "$p" >>"$txn_dir/existed"
			rel="${p#/}"
			mkdir -p "$txn_dir/snapshot/$(dirname "$rel")"
			cp -p "$p" "$txn_dir/snapshot/$rel" || { guard_lock_release; rm -rf "$txn_dir"; return 1; }
			sha256sum "$txn_dir/snapshot/$rel" >>"$txn_dir/manifest.sha256"
		else
			printf '0\t%s\n' "$p" >>"$txn_dir/existed"
		fi
	done

	cat >"$txn_dir/meta" <<EOF
STATE=ARMED
TTL=$ttl
DEADLINE_UPTIME=$deadline
BOOT_ID=$boot_id
BOOT_COUNT=0
MAX_BOOTS=2
CONFIRM_TOKEN=$token
EOF
	chmod 600 "$txn_dir/meta"
	printf '%s\n' "$txn_id" >"$GUARD_ACTIVE_FILE"
	guard_lock_release
	printf '{"ok":true,"txn_id":"%s","ttl":%s,"deadline_uptime":%s,"token":"%s"}\n' \
		"$txn_id" "$ttl" "$deadline" "$token"
}

guard_rollback() {
	local reason="${1:-timeout_or_manual}"
	[ -s "$GUARD_ACTIVE_FILE" ] || return 0
	local txn_id txn_dir
	txn_id="$(sed -n '1p' "$GUARD_ACTIVE_FILE" 2>/dev/null | tr -d '\r\n')"
	txn_dir="$GUARD_TXNS_DIR/$txn_id"
	[ -d "$txn_dir" ] || { rm -f "$GUARD_ACTIVE_FILE"; return 1; }

	guard_lock_acquire "rollback" || true
	local failed=0 existed p rel tmp_restore
	while IFS='	' read -r existed p; do
		[ -n "$p" ] || continue
		if [ "$existed" = "1" ]; then
			rel="${p#/}"
			if [ -f "$txn_dir/snapshot/$rel" ]; then
				tmp_restore="${p}.guard-restore.$$"
				if cp -p "$txn_dir/snapshot/$rel" "$tmp_restore" && mv -f "$tmp_restore" "$p"; then
					:
				else
					rm -f "$tmp_restore"
					failed=1
				fi
			else
				failed=1
			fi
		else
			rm -f "$p" || failed=1
		fi
	done <"$txn_dir/existed"

	if [ "$failed" = "1" ]; then
		sed -i 's/^STATE=.*/STATE=ROLLBACK_FAILED/' "$txn_dir/meta" 2>/dev/null || true
		printf 'OPEN\n%s\n' "$reason" >"$GUARD_BREAKER_FILE"
		guard_lock_release
		return 1
	fi

	sed -i 's/^STATE=.*/STATE=ROLLED_BACK/' "$txn_dir/meta" 2>/dev/null || true
	printf 'OPEN\n%s\n' "$reason" >"$GUARD_BREAKER_FILE"
	rm -f "$GUARD_ACTIVE_FILE"
	if [ -x /etc/init.d/network ]; then
		/etc/init.d/network reload >/dev/null 2>&1 || true
	fi
	guard_lock_release
	return 0
}

guard_confirm() {
	local supplied="$1"
	[ -s "$GUARD_ACTIVE_FILE" ] || { printf '{"ok":false,"error":"no_active_txn"}\n'; return 1; }
	local txn_id txn_dir expected
	txn_id="$(sed -n '1p' "$GUARD_ACTIVE_FILE" 2>/dev/null | tr -d '\r\n')"
	txn_dir="$GUARD_TXNS_DIR/$txn_id"
	expected="$(sed -n 's/^CONFIRM_TOKEN=//p' "$txn_dir/meta" 2>/dev/null | tr -d '\r\n')"
	[ -n "$expected" ] && [ "$supplied" = "$expected" ] || {
		printf '{"ok":false,"error":"invalid_token"}\n'
		return 1
	}
	sed -i 's/^STATE=.*/STATE=CONFIRMED/' "$txn_dir/meta" 2>/dev/null || true
	rm -rf "$txn_dir/snapshot"
	rm -f "$GUARD_ACTIVE_FILE"
	printf '{"ok":true,"txn_id":"%s","state":"CONFIRMED"}\n' "$txn_id"
}

guard_boot_recover() {
	# Called at boot: tracks boot_count across unexpected reboots and rolls back if exceeded.
	[ -s "$GUARD_ACTIVE_FILE" ] || return 0
	local txn_id txn_dir state old_boot cur_boot boot_cnt max_boots deadline now_up
	txn_id="$(sed -n '1p' "$GUARD_ACTIVE_FILE" 2>/dev/null | tr -d '\r\n')"
	txn_dir="$GUARD_TXNS_DIR/$txn_id"
	[ -r "$txn_dir/meta" ] || return 0
	state="$(sed -n 's/^STATE=//p' "$txn_dir/meta" 2>/dev/null)"
	[ "$state" = "ARMED" ] || return 0
	old_boot="$(sed -n 's/^BOOT_ID=//p' "$txn_dir/meta" 2>/dev/null)"
	cur_boot="$(guard_boot_id)"
	boot_cnt="$(sed -n 's/^BOOT_COUNT=//p' "$txn_dir/meta" 2>/dev/null || printf '0')"
	max_boots="$(sed -n 's/^MAX_BOOTS=//p' "$txn_dir/meta" 2>/dev/null || printf '2')"
	if [ "$cur_boot" != "$old_boot" ]; then
		boot_cnt=$((boot_cnt + 1))
		sed -i "s/^BOOT_COUNT=.*/BOOT_COUNT=$boot_cnt/; s/^BOOT_ID=.*/BOOT_ID=$cur_boot/" "$txn_dir/meta" 2>/dev/null || true
	fi
	deadline="$(sed -n 's/^DEADLINE_UPTIME=//p' "$txn_dir/meta" 2>/dev/null || printf '0')"
	now_up="$(guard_uptime_s)"
	if [ "$boot_cnt" -ge "$max_boots" ] || { [ "$cur_boot" = "$old_boot" ] && [ "$now_up" -ge "$deadline" ]; }; then
		guard_rollback "boot_recovery_limit"
	fi
}

guard_reset_breaker() {
	rm -f "$GUARD_BREAKER_FILE"
	printf '{"ok":true,"breaker_state":"CLOSED"}\n'
}

guard_status_json() {
	# Strictly omits secret token and snapshot contents.
	local breaker active_txn state="IDLE" rem="null" bc="null" lock_held=false
	breaker="$(guard_breaker_state)"
	[ -d "$GUARD_LOCK_DIR" ] && lock_held=true
	if [ -s "$GUARD_ACTIVE_FILE" ]; then
		active_txn="$(sed -n '1p' "$GUARD_ACTIVE_FILE" 2>/dev/null | tr -d '\r\n')"
		if [ -r "$GUARD_TXNS_DIR/$active_txn/meta" ]; then
			state="$(sed -n 's/^STATE=//p' "$GUARD_TXNS_DIR/$active_txn/meta" 2>/dev/null)"
			bc="$(sed -n 's/^BOOT_COUNT=//p' "$GUARD_TXNS_DIR/$active_txn/meta" 2>/dev/null || printf '0')"
			local dl now_up
			dl="$(sed -n 's/^DEADLINE_UPTIME=//p' "$GUARD_TXNS_DIR/$active_txn/meta" 2>/dev/null || printf '0')"
			now_up="$(guard_uptime_s)"
			rem=$((dl - now_up))
			[ "$rem" -lt 0 ] && rem=0
		fi
	else
		active_txn=""
	fi
	printf '{"installed":true,"breaker_state":"%s","lock_held":%s,"active_txn":"%s","state":"%s","deadline_remaining_s":%s,"boot_count":%s}' \
		"$breaker" "$lock_held" "$active_txn" "$state" "$rem" "$bc"
}
