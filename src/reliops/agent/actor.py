"""Network-disabled actor. The relay supplies actual model output and observations."""
import time
from reliops.gateway.client import Receiver
from reliops.gateway.contract import INPUT_LIMIT, OUTPUT_LIMIT
from reliops.gateway.wire import receive, send
from .protocol import CONTROL_FRAME, decision


def run(read_fd=0, write_fd=1):
    stop = time.monotonic() + 600
    config = receive(read_fd, CONTROL_FRAME, min(stop, time.monotonic()+10))
    if set(config) not in ({"episode_id"}, {'episode_id','direct'}) or type(config.get('direct',False)) is not bool:
        raise ValueError("actor initialization")
    # The actor never receives the real capability. The relay attaches transport
    # authentication after checking the exact model-selected semantics.
    receiver = Receiver(config["episode_id"], "relay-attaches-transport-authentication")
    while time.monotonic() < stop:
        send(write_fd, {"kind": "next"}, INPUT_LIMIT, stop)
        response = receive(read_fd, CONTROL_FRAME, stop)
        if response.get("kind") == "stop":
            return
        try:
            selected = decision(response,direct=config.get('direct',False))
        except (ValueError, KeyError, TypeError):
            send(write_fd, {"kind": "finish", "status": "format_error"}, INPUT_LIMIT, stop)
            return
        send(write_fd, selected, INPUT_LIMIT, stop)
        if selected["kind"] == "finish":
            return
        observation = receive(read_fd, OUTPUT_LIMIT, stop)
        receipt = receiver.accept(observation)  # immutable bytes stored first
        del receipt["capability"]
        send(write_fd, receipt, INPUT_LIMIT, stop)
        ack = receive(read_fd, INPUT_LIMIT, stop)
        if ack.get("kind") != "accepted":
            raise ValueError("delivery not acknowledged")


if __name__ == "__main__":
    run()
