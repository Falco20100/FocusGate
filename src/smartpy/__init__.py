"""Minimal compatibility shim for the ``smartpy`` helper package used by tinyllm.

tinyllm imports ``smartpy.utility.py_util.stringify_values_recursively`` for
tracing. The real smartpy package is not published on PyPI under that name and
pulls in heavy unrelated dependencies, so FocusGate provides just the helper
tinyllm needs.
"""
