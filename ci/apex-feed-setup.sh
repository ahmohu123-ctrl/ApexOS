#!/bin/sh
# ApexOS updates: point this machine at the ApexOS feed, once.
#
# Run it as root:   curl -fsSL https://raw.githubusercontent.com/ahmohu123-ctrl/apexos-feed/main/setup.sh | sudo sh
# Then open the Update window (Super+U) whenever you want the latest ApexOS.
# Running it again is safe: it changes nothing if the feed is already set up.
set -eu

FEED="https://raw.githubusercontent.com/ahmohu123-ctrl/apexos-feed/main"
LIST="/etc/apt/sources.list.d/apex.list"

if [ "$(id -u)" != "0" ]; then
  echo "This needs root. Run it like this:"
  echo "  curl -fsSL $FEED/setup.sh | sudo sh"
  exit 1
fi

mkdir -p /etc/apt/sources.list.d
touch "$LIST"

if grep -q "apexos-feed" "$LIST" 2>/dev/null; then
  echo "The ApexOS feed is already set up on this machine."
else
  echo "deb [trusted=yes] $FEED ./" >> "$LIST"
  echo "Added the ApexOS feed to $LIST."
fi

echo "Refreshing the package list..."
if apt-get update -o Dir::Etc::sourcelist="$LIST" -o Dir::Etc::sourceparts="-" -o APT::Get::List-Cleanup="0"; then
  echo
  echo "Done. ApexOS updates are now available on this machine."
  echo "Open the Update window (Super+U) and press Update to pull them."
else
  echo
  echo "The feed could not be reached. Check the network, then run this again."
  exit 1
fi
