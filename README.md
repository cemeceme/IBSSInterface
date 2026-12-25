# IBSS interface
An interface for utilizing Wifi IBSS (Independent Basic Service Set / ad-hoc) mode for reticulum communication.

### What is IBSS?
IBSS is a relatively old standard for wifi devices to communicate with each other without the need for an access point. However, since there is no additional routing that IBSS imposes, reticulum can then complete the stack to handle everything above.

There are however some caveats with IBSS:

* One is simply that a lot of wifi chipsets/driver/dongles do not support it, since it is an older standard. In addition, some chipsets (notably ones found on raspberry pis) do not properly implement the mode properly. In the common case, this means that the BSSID cannot be set, and only converges when a device is started within the range of another.

* Another is with the way IBSS works. Without going into technical details, devices will try to synchronize an internal clock with each other. This is unnecessary for reticulum, but can mean that when larger groups of devices on the same BSSID come into range, the network can take a long time to converge.

## Setup with rnsd
To install the interface, simply drop the contents of the `interfaces` folder into you reticulum installations' `interfaces` folder. Then add a configuration entry for the IBSS interface.

A minimal example configuration is:
```
[interfaces]
	[[IBSS Interface]]
		type = IBSSInterface
		enabled = Yes
		interface = "wlan0"
```

## Configuration options

* `type` : `IBSSInterface` - required
	* Specifies that this entry should use the IBSS interface
* `interface` : string - required
	* The name of the wireless interface to use. E.g. `wlan0`. Note that the IBSS interface will take ownership of the wireless interface, so you will not be able to use it to connect to an access point. Easiest way to get ownership back is to restart the device or re-plug the wifi dongle you used.
* `frequency` : int (MHz) - optional
	* Defaults to `2412`.
	* The frequency/channel to use for the IBSS cell. Devices on different frequencies cannot communicate with each other.

* `ssid`: string - optional
	* Defaults to `RNS-IBSS`.
	* The advertized name of the IBSS cell. Cells of differing SSIDs may not be able to connect to each other, especially if the chipset doesn't properly support setting the BSSID.

* `bssid`: string in hex notation - optional
	* Defaults to `52:65:74:69:63:75`.
	* A common identifier to use for the IBSS cell. Devices must use the same BSSID to communicate with each other. Some chipsets don't allow this to be set, and will use a random bssid regardless. In this case, both devices must see each other on startup, which will allow them to converge on the same bssid. You can use `iw dev <interface name> link` to check what the wireless interface ended up using.

* `retries`: int - optional
	* Defaults to `0`.
	* For cases where the chipset doesn't support setting the BSSID, `retries` sets the number of attempts to try and re-connect to the IBSS cell until the set BSSID matches the given one. If the BSSID still doesn't match at the end of all attempts, whatever is given will be used. A number of 0 means to retry forever. A positive number means to retry that many times.

* `backend`: string - optional
	* Defaults to `auto`.
	* Sets the backend to use to communicate with the wireless interface. Options are: `iw`, `wpa_supplicant` or `auto`. Some devices/chipsets may not work with one or the other. `auto` will attempt to use whichever is installed or choose one that has a better chance of working. If the interface fails to come up with one, try the other.

Additionally, see the common options that rnsd provides for interfaces.