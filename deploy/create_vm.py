"""Create the stopped research VM with one HTTPS port bound to a chosen Mac address."""

# Parse named command-line options and produce --help/error messages.
import argparse
# Validate IPv4 syntax and test whether an address belongs to an allowed private network.
import ipaddress
# Serialize Lima's port-forwarding rules as JSON accepted by its --set expression.
import json
# Find the limactl program using the host's PATH search directories.
import shutil
# Launch Lima as a subprocess; this Python file does not implement a hypervisor.
import subprocess


# Entry point: validate the chosen listening address, then create (but do not start) one VM.
def main():
    # Use the module's opening description as the command's help text.
    parser = argparse.ArgumentParser(description=__doc__)
    # Require an explicit host address; IPv4Address rejects malformed addresses before creation.
    parser.add_argument("--listen-ip", required=True, type=ipaddress.IPv4Address,
                        # The help describes an address belonging to the Mac, not the Linux guest's
                        # address.
                        help="127.0.0.1 or this Mac's private LAN/VPN IPv4 address")
    # Read the validated --listen-ip option from the command line.
    address = parser.parse_args().listen_ip
    # Allow RFC 1918 LAN ranges and the 100.64/10 shared-address range used by some private VPNs.
    private = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")
    # Permit loopback or an address in the listed ranges; this does not verify the Mac owns it.
    if not address.is_loopback and not any(address in ipaddress.ip_network(cidr) for cidr in private):
        # Exit with a usage error before creating anything when the address is outside those ranges.
        parser.error("Choose a loopback, RFC 1918 LAN or private VPN address on this Mac.")
    # Resolve the installed Lima CLI; this helper, unlike update_vm.py, requires it on PATH.
    executable = shutil.which("limactl")
    # Detect a missing executable so the operator gets an actionable installation message.
    if not executable:
        # Abort rather than attempting to invoke a missing limactl program.
        parser.error("Install Lima first and check that limactl is on PATH.")
    # Forward TCP port 8443 on the selected Mac address to HTTPS port 8443 in the VM.
    forwards = [{"guestPort": 8443, "hostIP": str(address), "hostPort": 8443, "proto": "tcp"},
                # Ignore all remaining guest ports, so automatic discovery does not expose other
                # services.
                {"guestIP": "0.0.0.0", "guestIPMustBeZero": False, "proto": "any", "ignore": True}]
    # Disable SSH agent forwarding and automatic host public-key loading, then set these forwarding
    # rules.
    settings = ".ssh.forwardAgent = false | .ssh.loadDotSSHPubKeys = false | .portForwards = " + json.dumps(forwards)
    # Create the stopped research VM without prompts, using Apple's Virtualization.framework and no
    # host mounts.
    subprocess.run([executable, "create", "--name=research", "--tty=false", "--vm-type=vz", "--mount-none",
                    # Allocate 4 CPUs, 5 GiB RAM and a 32 GiB disk; apply settings to Lima's Docker
                    # template and fail on CLI errors.
                    # This template provides a container host; it does not install a graphical desktop
                    # or remote desktop server.
                    "--cpus=4", "--memory=5", "--disk=32", "--set", settings, "template:docker"], check=True)


# Run creation only when executed as a script, so importing this module has no VM side effects.
if __name__ == "__main__":
    # Start argument parsing and VM creation using the function above.
    main()
