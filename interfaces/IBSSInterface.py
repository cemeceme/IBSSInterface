
import os
import sys
import stat
import time
import socket
import struct
import threading
import subprocess

from typing import Any, Generator, List, Callable
from pathlib import Path


if __name__ != '__main__': # Do not import RNS if running as main.
	import RNS
	from RNS import Reticulum
	from RNS.vendor.configobj import ConfigObj
	from RNS.Interfaces.Interface import Interface


# The index that represents IBSS mode for NL80211_ATTR_IFTYPE.
IBSS_MODE_INDEX = 1

# Defined in include/uapi/linux/nl80211.h
NL80211_BSS_STATUS_IBSS_JOINED = 2

TX_POWER_AUTOMATIC = 0
TX_POWER_LIMITED = 1
TX_POWER_FIXED = 2

NM_NAME = "org.freedesktop.NetworkManager"
NM_PATH = "/org/freedesktop/NetworkManager"
NM_INTERFACE = "org.freedesktop.NetworkManager"
NM_DEVICE_INTERFACE = "org.freedesktop.NetworkManager.Device"

WPA_NAME = "fi.w1.wpa_supplicant1"
WPA_PATH = "/fi/w1/wpa_supplicant1"
WPA_INTERFACE = "fi.w1.wpa_supplicant1"
WPA_BSS_INTERFACE = "fi.w1.wpa_supplicant1.BSS"
WPA_INTERFACE_INTERFACE = "fi.w1.wpa_supplicant1.Interface"

DBUS_NAME = "org.freedesktop.DBus"
DBUS_PATH = "/org/freedesktop/DBus"
DBUS_PROPERTIES_INTERFACE = "org.freedesktop.DBus.Properties"


def runPrivilegedSetup(interfaceName: str, ssid:str, frequency: int, bssid: str, socketPath: Path, apsync: int, retries: int, backend: str, logCommand: Callable[[str], None] = print) -> int:
	"""
		A function to handle the management of the requested link, to put it into an IBSS mode and return an open socket.
	"""
	try:
		# Get installed backends.
		import importlib.util
		hasPyroute2: bool = importlib.util.find_spec('pyroute2') != None
		hasDbusfast: bool = importlib.util.find_spec('dbus_fast') != None

		onlyIw: bool = not hasDbusfast and not hasPyroute2
		onlyWpaSupplicant: bool = not hasPyroute2 and hasDbusfast
		hasNone: bool = not hasPyroute2 and hasDbusfast

		if(hasNone and backend == "auto"):
			# No backends installed, and set to "auto". Show a message about how to install at least one of them.
			logCommand("Using this interface requires at least one backend module to be installed.")
			logCommand("You can install one with the command: python3 -m pip install pyroute2")
			logCommand("or with the command: python3 -m pip install dbus-fast")
			logCommand("You may need to also install it in the root context.")
			return(-1)
		

		if(backend == "iw"):
			return(IWSetup(interfaceName, ssid, frequency, bssid, socketPath, retries, logCommand))
		if(backend == "wpa_supplicant"):
			return(wpaSupplicantSetup(interfaceName, ssid, frequency, bssid, socketPath, apsync, retries, logCommand))

		# Auto backend, decide on which interface is more appropriate.
		driverName = Path("/sys/class/net/" + interfaceName + "/device/driver").readlink().name
		if(driverName == "brcmfmac" or onlyIw):
			# Use the IW based driver for brcmfac or if only IW is installed.
			return(IWSetup(interfaceName, ssid, frequency, bssid, socketPath, retries, logCommand))
		else:
			return(wpaSupplicantSetup(interfaceName, ssid, frequency, bssid, socketPath, apsync, retries, logCommand)) # Use the wpaSupplicant 
	except:
		return(-1)


def IWSetup(interfaceName: str, ssid:str, frequency: int, bssid: str, socketPath: Path, retries: int, logCommand: Callable[[str], None] = print) -> int:
	"""
		IW based management of the requested link.
	"""
	import importlib.util
	if importlib.util.find_spec('pyroute2') != None:
		from pyroute2 import IPRoute
		from pyroute2 import IW 
		from pyroute2.netlink import NLM_F_REQUEST, NLM_F_ACK, NLM_F_DUMP
		from pyroute2.netlink.nl80211 import nl80211cmd, NL80211_NAMES
		from pyroute2.netlink.exceptions import NetlinkError

		import errno
	else:
		logCommand("Using this interface backend requires a netlink connection module to be installed.")
		logCommand("You can install one with the command: python3 -m pip install pyroute2")
		logCommand("You may need to also install it in the root context.")
		return(-1)


	# Set the interface as unmanaged.
	res = subprocess.run(["nmcli", "device", "set", interfaceName, "managed", "no"], )
	if(res.returncode != 0):
		logCommand("Nmcli call to set interface to unmanaged returned " + str(res.returncode))

	# Pause for a second to make sure the command takes.
	time.sleep(1)
	
	
	ipr = IPRoute()
	iw = IW()

	# Define a convenience functions in this scope, since imports and access to the iw object would get messy otherwise.
	# If the IWSetup function grows much further, it would be wise to split up this entire file into multiple,
	# though since this is a plugin to reticulum, that would require some effort to figure out without polluting the interfaces folder too much.
	def iwCommand(commandName: str, flags: int, **attributes: Any) -> Generator[Any, Any, None] | tuple[Any, ...]:
		"""
			A convenience function to handle the verbosity of iw commands in a more pythonic form.
		"""

		msg = nl80211cmd()
		msg["cmd"] = NL80211_NAMES[commandName]
		msg["attrs"] = list(attributes.items())
		return(iw.nlm_request(msg, msg_type=iw.prid, msg_flags=flags))

	def getBSSID() -> str | None:
		"""
			Getter for the bssid that is currently connected to.
		"""
		for response in iwCommand("NL80211_CMD_GET_SCAN", NLM_F_REQUEST | NLM_F_DUMP, NL80211_ATTR_IFINDEX = interfaceIndex):
			bssRes = response.get_attr("NL80211_ATTR_BSS")
			if(bssRes == None):
				continue # No bss attribute in this response, try next.

			if(bssRes.get_attr("NL80211_BSS_STATUS") != NL80211_BSS_STATUS_IBSS_JOINED):
				continue # This responses bss is not in the joined state, check if another one is.

			return(bssRes.get_attr("NL80211_BSS_BSSID"))
		
		return(None)
	
	try:

		foundInterfaces = ipr.link_lookup(ifname=interfaceName)
		if(len(foundInterfaces) == 0):
			logCommand("Error getting interface \"" + interfaceName + "\": Interface not found.")
			return(-1)
		elif(len(foundInterfaces) > 1):
			logCommand("Error getting interface \"" + interfaceName + "\": Multiple matching interfaces found.")
			return(-1)

		interfaceIndex: int = foundInterfaces[0]

		# Set interface to IBSS mode.
		ipr.link("set", index=interfaceIndex, state="down")
		iw.set_interface_type(interfaceIndex, IBSS_MODE_INDEX)
		ipr.link("set", index=interfaceIndex, state="up")
		
		if(retries == 0):
			retries = -1 # Set retries to -1, if it should retry forever.

		joined: bool = False
		curBSSID: str | None = None
		while(retries != 0): # Retry until 0 is reached (or forever if negative).

			if(joined == True):
				# Disconnect from the IBSS if already joined to one.
				iw.leave_ibss(interfaceIndex)
				time.sleep(1) # Give the interface a bit of time to properly leave.
				joined = False

			# Build and send the IBSS join request.
			iwCommand("NL80211_CMD_JOIN_IBSS", NLM_F_REQUEST | NLM_F_ACK,
				NL80211_ATTR_IFINDEX = interfaceIndex,
				NL80211_ATTR_SSID = ssid.encode('utf-8'),
				NL80211_ATTR_WIPHY_FREQ = frequency,
				NL80211_ATTR_FREQ_FIXED = None,
				NL80211_ATTR_MAC = bssid,
				# NL80211_ATTR_MCAST_RATE = 12 # The multicast rate.
			)
			joined = True

			# Wait for a valid BSSID.
			for _ in range(10):
				time.sleep(1)
				curBSSID = getBSSID()
				if(curBSSID != None):
					break
 
			if(curBSSID == None):
				logCommand("Interface did not come up in time.")
				iw.leave_ibss(interfaceIndex)
				return(-1)

			# Check if the BSSID matches requested.
			if(curBSSID == bssid):
				break # BSSID matches, break retry loop.

			# BSSID doesn't match.
			if(retries > 0): # Decrement retries until 0 is reached.
				retries -= 1

			printString: str = "Interface did not come up with the requested BSSID. Was: " + str(curBSSID) + ","
			if(retries > 0):
				printString += " retrying..."
			else:
				printString += " and will be used instead."
			logCommand(printString)

		# Attempt to disable power save.
		try:
			iwCommand("NL80211_CMD_SET_POWER_SAVE", NLM_F_REQUEST | NLM_F_ACK,
				NL80211_ATTR_IFINDEX = interfaceIndex,
				NL80211_ATTR_PS_STATE = struct.pack('I', 0)
			)
		except NetlinkError as exception:
			if exception.code != errno.EOPNOTSUPP:
				raise

		# Set fixed transmit power.
		dbm = 40

		iwCommand("NL80211_CMD_SET_WIPHY", NLM_F_REQUEST | NLM_F_ACK,
			NL80211_ATTR_IFINDEX = interfaceIndex,
			NL80211_ATTR_WIPHY_TX_POWER_SETTING = TX_POWER_FIXED,
			NL80211_ATTR_WIPHY_TX_POWER_LEVEL = int(dbm * 100)
		)

		# Connect to socket.
		ibssSocket = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(socket.ETH_P_ALL))
		ibssSocket.bind((interfaceName, 0))

		# Open the socket for sending back the new ibss socket to the parent process.
		ipcSocket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
		ipcSocket.connect(str(socketPath))

		# Make sure that the bssid string is a valid value.
		if(curBSSID == None):
			curBSSID = "00:00:00:00:00:00"
	
		# Pass the ibss socket back.	
		socket.send_fds(ipcSocket, [bytes.fromhex(curBSSID.replace(":", ""))], [ibssSocket.fileno()])
		ipcSocket.close()

	except Exception as e:
		logCommand("Exception during IW setup: " + str(e))

	finally:
		ipr.close()
		iw.close()

	return(0)



def wpaSupplicantSetup(interfaceName: str, ssid:str, frequency: int, bssid: str, socketPath: Path, apsync: int, retries: int, logCommand: Callable[[str], None] = print) -> int:
	"""
		wpa_supplicant based management of the requested link.
	"""

	import importlib.util
	if importlib.util.find_spec('dbus_fast') != None:
		from dbus_fast import BusType, DBusError, Variant
		from dbus_fast.glib import MessageBus
		from dbus_fast.glib.proxy_object import ProxyInterface
	else:
		logCommand("Using this interface backend requires a dbus connection module to be installed.")
		logCommand("You can install one with the command: python3 -m pip install dbus-fast")
		logCommand("You may need to also install it in the root context.")
		return(-1)
	
	bus: MessageBus
	try:
		bus: MessageBus = MessageBus(bus_type=BusType.SYSTEM)
		bus.connect_sync()
	except Exception as e:
		logCommand("Failed to connect to dBus: " + str(e))
		return(-1)


	# Get the root interface for network manager.
	nmRootInterface: ProxyInterface = bus.get_proxy_object(NM_NAME, NM_PATH, bus.introspect_sync(NM_NAME, NM_PATH)).get_interface(NM_INTERFACE)

	# Fetch the requested device.
	devicePath: str = ""
	try:
		devicePath: str = nmRootInterface.call_get_device_by_ip_iface_sync(interfaceName)	
	except DBusError as e:
		logCommand("Error getting interface \"" + interfaceName + "\":  " + str(e))
		return(-1)

	# Check if the device is managed, and set to unmanaged if so.
	try:
		nmDeviceInterface: ProxyInterface = bus.get_proxy_object(NM_NAME, devicePath, bus.introspect_sync(NM_NAME, devicePath)).get_interface(NM_DEVICE_INTERFACE)
		managed: bool = nmDeviceInterface.get_managed_sync()
		if(managed):
			nmDeviceInterface.set_managed_sync(False)

		for _ in range(10):
			if(nmDeviceInterface.get_state_sync() == 10):
				break
			time.sleep(1)
		else:
			logCommand("NetworkManager did not release " + interfaceName)
			return -1
		
	except Exception as e:
		logCommand("Error setting interface \"" + interfaceName + "\" to unmanaged by NetworkManager: " + str(e))
		return(-1)


	wpaRootInterface: ProxyInterface = bus.get_proxy_object(WPA_NAME, WPA_PATH, bus.introspect_sync(WPA_NAME, WPA_PATH)).get_interface(WPA_INTERFACE)

	# Fetch the requested device.
	wpaDeviceInterface = None
	try:
		wpaDeviceInterface = wpaRootInterface.call_get_interface_sync(interfaceName)
	except DBusError:
		try:
			wpaDeviceInterface = wpaRootInterface.call_create_interface_sync(
			{
				"Ifname": Variant("s", interfaceName)
				# "Driver":     Variant("s", "nl80211"),
				# "ConfigFile": Variant("s", "/etc/wpa_supplicant/wpa_supplicant.conf"),

			})
		except DBusError as e:
			logCommand("Error getting interface \"" + interfaceName + "\":  " + str(e))
			return(-1)
	actualBssid: bytes
	try:
		wpaInterfaceInterface: ProxyInterface = bus.get_proxy_object(WPA_NAME, wpaDeviceInterface, bus.introspect_sync(WPA_NAME, wpaDeviceInterface)).get_interface(WPA_INTERFACE_INTERFACE)

		# Check if the interface has the IBSS capability.
		capabilities = wpaInterfaceInterface.get_capabilities_sync()["Modes"].value
		logCommand(str(capabilities))
		if(not("ibss" in capabilities or "ad-hoc" in capabilities or "adhoc" in capabilities)):
			logCommand("The interface does not have IBSS capabilites. Supported modes are: " + ", ".join(capabilities))
			return(-1)

		# Set AP_SYNC, so that the provided BSSID gets used.
		wpaInterfaceInterface.set_ap_scan_sync(apsync)

		# Bind the the property changed interface for tracking the connection state.
		# callbackEvent = threading.Event() TODO use this with callbacks instead of polling.
		# callbackEvent.wait(timeout=15)

		# Configure as an IBSS interface.
		networkPath = wpaInterfaceInterface.call_add_network_sync({
			"ssid": Variant("s", ssid), # The SSID to advertise for the network. Not used, and just so that other devices can see what it is.
			"mode": Variant("i", IBSS_MODE_INDEX), # Set to use IBSS mode.
			"frequency": Variant("i", frequency), # The channel/frequency to use.
			"bssid": Variant("s", bssid), # The BSSID to use, instead of relying on IBSS, as that may cause cell fracturing.
			"key_mgmt": Variant("s", "NONE"), # Make sure that the interface is unsecured (reticulum is the security),
			"pairwise": Variant("s", "NONE") # Doesn't seem necessary, but might make a difference for some chipsets.
		})


		logCommand("Netpath: " + networkPath)

		# Connect to the network that was configured.
		wpaInterfaceInterface.call_select_network_sync(networkPath)

		if(retries == 0):
			retries = -1 # Set retries to -1, if it should retry forever.

		while(retries != 0): # Retry until 0 is reached (or forever if negative).
			status = ""
			for _ in range(30):
				time.sleep(1)
				status = wpaInterfaceInterface.get_state_sync()
				if(status == "completed"):
					break; # Managed to connect, stop polling.
				logCommand("Status is: " + status)

			if(status != "completed"):
				logCommand("Interface did not come up in time.")
				return(-1)

			#Interface came up successfully.

			# Check if the BSSID is as requested.
			bssPath = wpaInterfaceInterface.get_current_bss_sync()
			wpaBssInterface: ProxyInterface = bus.get_proxy_object(WPA_NAME, bssPath, bus.introspect_sync(WPA_NAME, bssPath)).get_interface(WPA_BSS_INTERFACE)
			actualBssid = wpaBssInterface.get_bssid_sync()

			bssidString = ":".join(f"{b:02x}" for b in actualBssid)

			if(bssidString == bssid):
				logCommand("Bssid matches!")
				break;

			logCommand("Device reported BSSID of " + bssidString + " which is different to the requested " + bssid + ".")
			
			logCommand("The bssid doesnt match requested, reassociating in 10 seconds...")
			time.sleep(10)
			wpaInterfaceInterface.call_reassociate_sync()

			if(retries > 0): # Decrement retries until 0 is reached.
				retries -= 1

	except DBusError as e:
		logCommand("Error joining interface to IBSS: " + str(e))
		return(-1)

	if not hasattr(socket, "ETH_P_ALL"):
		# Add the ETH_P_ALL definition to the socket module if it doesn't exist. Required for pre python 3.12 cases such as in debian.
		# Note however, that on Raspberry PI OS 12(bookworm), dbus_fast may segfault, so this doesn't cover that.
		socket.ETH_P_ALL = 0x0003

	# Connect to socket.
	ibssSocket = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(socket.ETH_P_ALL))
	ibssSocket.bind((interfaceName, 0))

	# Open the socket for sending back the new ibss socket to the parent process.
	ipcSocket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
	ipcSocket.connect(str(socketPath))

	# Pass the ibss socket back.
	socket.send_fds(ipcSocket, [actualBssid], [ibssSocket.fileno()])
	ipcSocket.close()

	return(0)


if __name__ != '__main__': # Only define interface if not called as the main file.
	class IBSSInterface(Interface):

		DEFAULT_IFAC_SIZE = 8

		IBSS_HW_MTU = 1024

		# The default BSSID to use for the IBSS cell. "Reticu" in ascii.
		# An explicit default is chosen, so that cell fragmentation doesn't occur.
		DEFAULT_BSSID = b"\x52\x65\x74\x69\x63\x75"
		DEFAULT_SSID = "RNS-IBSS"
		DEFAULT_FREQUENCY = 2412

		AP_SCAN = 2 # See https://git.w1.fi/cgit/hostap/plain/wpa_supplicant/wpa_supplicant.conf for valid options.

		IPC_PATH = Path("/tmp/reticulumIBSSInterface.sock")

		
		DEST_MAC = b"\xff\xff\xff\xff\xff\xff" # Destination is the broadcast address.
		ETHERTYPE = 0x0A08 # A seemingly unused, arbitrarily chosen ethertype for reticulum.
		HEADER_LENGTH = 6 + 6 + 2 # 6 bytes for the destination mac, 6 bytes for the source mac, 2 bytes for the ethertype.

		def __init__(self, owner: RNS.Transport, configuration) -> None:

			__file__:str = os.path.join(Reticulum.get_instance().interfacepath, "IBSSInterface.py") # Set the proper file path, as reticulum loads doesn't load interfaces from paths directly.

			conf: ConfigObj = Interface.get_config_obj(configuration)
			self.name: str = conf["name"]
			ssid: str = conf["ssid"] if "network_name" in conf else self.DEFAULT_SSID
			bssid:bytes = bytes.fromhex(conf["bssid"].replace(":", "")) if "bssid" in conf else self.DEFAULT_BSSID
			interfaceName: str = conf["interface"]
			frequency: int = int(conf["frequency"]) if "frequency" in conf else self.DEFAULT_FREQUENCY
			retries: int = int(conf["retries"]) if "retries" in conf else 0
			monitorMode: bool = conf.as_bool("monitor_mode") if "monitor_mode" in conf else False # TODO
			backend: str = conf["backend"] if "backend" in conf else "auto"

			if(backend not in ["iw", "wpa_supplicant", "auto"]):
				RNS.log("Invalid backend given.", RNS.LOG_CRITICAL)
				RNS.panic()

			if(len(bssid) != 6):
				RNS.log("Invalid bssid given.", RNS.LOG_CRITICAL)
				RNS.panic()

			if(bssid[0] & 0x1):
				RNS.log("The given BSSID has an odd first byte. This may cause issues with some wi-fi interfaces.", RNS.LOG_WARNING)


			super().__init__()

			self.HW_MTU: int = self.IBSS_HW_MTU - self.HEADER_LENGTH
			self.online: bool = False
			self.bitrate: int = 1000000 # TODO derrive the bitrate from multicast rate setting.
			self.owner: RNS.Transport = owner

			if(self.IPC_PATH.exists()):
				# Unlink existing IPC file, if it was not closed cleanly.
				RNS.log("Unlinking existing IPC file", RNS.LOG_WARNING)
				self.IPC_PATH.unlink()
			
			# Create a local socket to receive the new socket from the subprocess.
			ipcSocket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
			ipcSocket.bind(str(self.IPC_PATH))
			os.chmod(self.IPC_PATH, stat.S_IRWXU | stat.S_IRWXG | stat.S_IRWXO)
			ipcSocket.listen(1)

			try:
				# Set up interface in a privileged context.
				subprocessRes:int = 0
				
				if(os.getuid() == 0):
					# Already root, run directly.
					RNS.log("Already root, running setup...", RNS.LOG_NOTICE)
					subprocessRes = runPrivilegedSetup(interfaceName, ssid, frequency, ":".join(f"{b:02x}" for b in bssid), self.IPC_PATH, self.AP_SCAN, retries, backend, RNS.log)
				else:
					RNS.log("Running subshell with root...", RNS.LOG_NOTICE)
					cmd: List[str] = [
						"sudo", # Run subprocess as root.
						sys.executable, __file__, "--setupIBSS", # Run the current script, using the same executor in "--setupIBSS" mode, to tell the script its meant to run the setup code.
						interfaceName, ssid, str(frequency), ":".join(f"{b:02x}" for b in bssid), str(self.IPC_PATH), str(self.AP_SCAN), str(retries), str(backend) # Pass in the arguments to use for the setup code.
					]
					setupProcess: subprocess.Popen[bytes] = subprocess.Popen(cmd, close_fds=False)
					# Wait for subprocess to finish.
					subprocessRes = setupProcess.wait()

				if(subprocessRes != 0):
					RNS.log("Failed to configure interface \"" + interfaceName + "\" for IBSS (" + str(subprocessRes)+ ")", RNS.LOG_CRITICAL)
					# Make sure to close the socket.
					ipcSocket.close()
					self.IPC_PATH.unlink()
					RNS.panic()

				# Receive and take overnership of the IBSS socket.
				ipcConnection, _ = ipcSocket.accept()
				data, fds, _, _ = socket.recv_fds(ipcConnection, 512, 1)
				self.socket: socket.socket = socket.fromfd(fds[0], socket.AF_UNIX, socket.SOCK_STREAM)

				# Fill the endpoint_id with the bssid value that gets passed back, so that it's visible on rnstatus.
				# TODO: It may also be a good idea to update this every now and then, in case the BSSID has changed.
				self.endpoint_id: bytes = data

				self.srcMac = self.socket.getsockname()[4]
				self.online = True

			finally:
				# Make sure to close the socket.
				ipcSocket.close()
				self.IPC_PATH.unlink()
				
			self.configure_device()

		def configure_device(self):
			# Start read loop on it's own thread.
			thread = threading.Thread(target=self.read_loop)
			thread.daemon = True
			thread.start()
			RNS.log(str(self) + " is configured and powered up")

		def detach(self) -> None:
			pass #TODO restore the state of the interface to the pre-init state.

		def should_ingress_limit(self):
			return False

		def read_loop(self) -> None:
			try:
				while True:
					data: bytes = self.socket.recv(self.HW_MTU)
					if(len(data) == 0):
						# The socket disconnected.
						raise BrokenPipeError()


					if(len(data) < self.HEADER_LENGTH):
						# Lower than minimum length data received.
						continue
					
					src, dst, etherType = struct.unpack_from("!6s6sH", data)
					if(etherType != self.ETHERTYPE):
						continue # Wrong ethertype, ignore.

					# Packet valid, hand off to the reticulum transport.
					self.rxb += len(data) - self.HEADER_LENGTH
					self.owner.inbound(data[self.HEADER_LENGTH:], self)

			except Exception as e:
				self.online = False
				RNS.log("An interface error occurred, the contained exception was: " + str(e), RNS.LOG_ERROR)
				RNS.log("The interface " + str(self) + " experienced an unrecoverable error and is now offline.", RNS.LOG_ERROR)

				if RNS.Reticulum.panic_on_interface_error:
					RNS.panic()

			self.online = False
			self.socket.close()

		def process_outgoing(self, data:bytes) -> None:
			"""Outgoing data to send over the interface."""
			if(not self.online):
				return # Not online, don't send.

			header: bytes = struct.pack("!6s6sH", self.DEST_MAC, self.srcMac, self.ETHERTYPE)
			sentBytes: int = self.socket.send(header + data)

			self.txb += len(data)
			if sentBytes != len(data) + self.HEADER_LENGTH:
				RNS.log("Sent " + str(sentBytes) + " instead of " + str(len(data) + self.HEADER_LENGTH), RNS.LOG_WARNING)

		def __str__(self) -> str:
			return f"IBSSInterface[{self.name}]"

	# Register interface.
	interface_class = IBSSInterface

if __name__ == '__main__':
	# Handler for when this file is run for privileged setup.
	if os.getuid() == 0 and sys.argv[1] == "--setupIBSS":
		if(len(sys.argv) < 8):
			print("8 arguments expected, but only " + str(len(sys.argv)) + " given.")
		sys.exit(runPrivilegedSetup(sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5], Path(sys.argv[6]), int(sys.argv[7]), int(sys.argv[8]), str(sys.argv[9]), print))
	else:
		print("Subscript must be run as root.", file=sys.stderr)
