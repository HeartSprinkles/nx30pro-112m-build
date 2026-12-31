# Sourced by board.d/02_network; keep this file compatible with BusyBox ash.
nx30pro_valid_mac() {
	case "$1" in *[!0-9a-fA-F:]*) return 1 ;; esac
	printf '%s\n' "$1" | grep -Eq '^[[:xdigit:]]{2}(:[[:xdigit:]]{2}){5}$' || return 1
	case "$1" in
		00:00:00:00:00:00) return 1 ;;
		?[02468aAcCeE]:*) return 0 ;;
		*) return 1 ;;
	esac
}

nx30pro_get_mac() {
	local source mac
	for source in pdt_data_1 Factory u-boot-env; do
		case "$source" in
			u-boot-env)
				command -v fw_printenv >/dev/null 2>&1 || continue
				mac=$(fw_printenv -n ethaddr 2>/dev/null) || mac=
				;;
			*) mac=$(mtd_get_mac_ascii "$source" ethaddr 2>/dev/null) || mac= ;;
		esac
		# A missing MTD partition can return success with empty output.
		nx30pro_valid_mac "$mac" || continue
		printf '%s\n' "$mac" | tr 'A-F' 'a-f'
		return 0
	done
	logger -t nx30pro-mac "No valid Ethernet MAC found; restore the recorded factory MAC manually" 2>/dev/null || :
	return 1
}
