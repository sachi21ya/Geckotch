"""Probe protocol v1: validated messages and a ProbePort over any transport (ADR-0009).

The web adapter (T0-5) and the JSON-RPC adapter for the Unity SDK (T1) share this
module; only the way a message travels differs.
"""

from adapters.probe_protocol.client import ProtocolProbe, Transport

__all__ = ["ProtocolProbe", "Transport"]
