"""Disable Python socket creation in each example process."""
import sys


def deny_socket(event, args):
    if event.startswith("socket."):
        raise PermissionError("external dispatch disabled in the synthetic example")


if __name__ == "__main__":
    sys.addaudithook(deny_socket)
    from reliops.agent.actor import run
    run()
