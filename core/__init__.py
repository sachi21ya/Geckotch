"""Domain model, test definition schema, executor and verifier.

core talks to the outside world only through the ports in core/ports.py and must
not import adapters, brain or apps (ADR-0001).
"""
