"""D, ``nightplay diff`` (ADR-0142): an AI reads one change and writes tests on the version before
it; the tests run on both versions and are judged as observe runs are (core.observe). This
package holds what D adds around that: the change as the writer is given it, the runs' test
counts and SCRIPT ERRORs, and the writer's last line read through pydantic."""
