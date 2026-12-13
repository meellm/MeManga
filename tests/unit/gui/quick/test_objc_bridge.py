"""The Objective-C bridge of the macOS title bar (S47) against a fake
runtime library: a missing library, the per-call prototype and its
arguments, a null receiver, selectors registered once; on a macOS
runner the real runtime answers one harmless message."""

from __future__ import annotations

import ctypes
import sys

import pytest

from memanga.gui.quick.platform import objc

MSG_SEND = 0x7F00


class Function:
    """A library function: records its calls and answers ``answer``."""

    def __init__(self, answer):
        self.answer = answer
        self.calls = []
        self.restype = None
        self.argtypes = None

    def __call__(self, *args):
        self.calls.append(args)
        return self.answer(*args)


class FakeLib:
    """The runtime library: classes and selectors get fixed addresses."""

    def __init__(self, classes=("NSObject",)):
        self.classes = {name.encode(): 0x1000 + i for i, name in enumerate(classes)}
        self.objc_getClass = Function(lambda name: self.classes.get(name))
        self.objc_registered = {}
        self.sel_registerName = Function(self._register)
        self.objc_msgSend = ctypes.c_void_p(MSG_SEND)

    def _register(self, name):
        return self.objc_registered.setdefault(name, 0x2000 + len(self.objc_registered))


class Prototype:
    """Stands for CFUNCTYPE: records each signature and each call."""

    def __init__(self, answer=0):
        self.answer = answer
        self.made = []
        self.calls = []

    def __call__(self, restype, *argtypes):
        signature = (restype, argtypes)
        self.made.append(signature)

        def bind(address):
            def call(*args):
                self.calls.append((address, signature, args))
                return self.answer
            return call
        return bind


def _runtime(answer=0, classes=("NSObject",)):
    prototype = Prototype(answer)
    lib = FakeLib(classes)
    runtime = objc.load(find=lambda name: f"/fake/lib{name}.dylib", cdll=lambda path: lib,
                        prototype=prototype)
    return runtime, lib, prototype


# S47 1
def test_load_raises_os_error_without_the_library():
    with pytest.raises(OSError):
        objc.load(find=lambda name: None, cdll=lambda path: pytest.fail("loaded"))


def test_load_types_the_runtime_functions():
    _unused, lib, _prototype = _runtime()
    assert lib.objc_getClass.restype is ctypes.c_void_p
    assert lib.objc_getClass.argtypes == [ctypes.c_char_p]
    assert lib.sel_registerName.restype is ctypes.c_void_p
    assert lib.sel_registerName.argtypes == [ctypes.c_char_p]


# S47 2
def test_send_casts_to_the_call_s_prototype_and_passes_the_arguments():
    runtime, lib, prototype = _runtime(answer=5)
    cls = runtime.cls("NSObject")
    assert cls == 0x1000
    got = runtime.send(cls, "setStyleMask:", 1 << 15, restype=None,
                       argtypes=(ctypes.c_ulong,))
    assert got == 5
    (signature,) = prototype.made
    assert signature == (None, (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong))
    ((address, _sig, args),) = prototype.calls
    assert address == MSG_SEND
    assert args == (cls, lib.objc_registered[b"setStyleMask:"], 1 << 15)
    # Without types: an object result and no arguments.
    runtime.send(cls, "window")
    assert prototype.made[-1] == (ctypes.c_void_p, (ctypes.c_void_p, ctypes.c_void_p))


def test_a_null_receiver_or_a_wrong_count_raises_before_any_call():
    runtime, _lib, prototype = _runtime()
    for receiver in (None, 0):
        with pytest.raises(ValueError):
            runtime.send(receiver, "window")
    with pytest.raises(TypeError):
        runtime.send(0x1000, "setTitleVisibility:", 1)
    assert prototype.calls == []
    assert runtime.responds(None, "window") is False


def test_selectors_are_registered_once_and_classes_must_exist():
    runtime, lib, _prototype = _runtime()
    assert runtime.sel("window") == runtime.sel("window")
    assert len(lib.sel_registerName.calls) == 1
    with pytest.raises(LookupError):
        runtime.cls("NSNoSuchClass")


def test_responds_asks_respondsToSelector_with_a_boolean_result():
    runtime, lib, prototype = _runtime(answer=True)
    assert runtime.responds(0x1000, "setToolbarStyle:") is True
    restype, argtypes = prototype.made[-1]
    assert restype is ctypes.c_bool and argtypes[-1] is ctypes.c_void_p
    *_rest, args = prototype.calls[-1]
    assert args == (0x1000, lib.objc_registered[b"respondsToSelector:"],
                    lib.objc_registered[b"setToolbarStyle:"])


# S47 3
def test_the_module_imports_without_the_library():
    assert callable(objc.load)
    assert not any(isinstance(value, type) and issubclass(value, ctypes.Structure)
                   for value in vars(objc).values())


# S47 4
@pytest.mark.skipif(sys.platform != "darwin", reason="macOS only")
def test_the_real_runtime_answers_nsobject_class():
    runtime = objc.load()
    ns_object = runtime.cls("NSObject")
    assert runtime.send(ns_object, "class")
    assert runtime.responds(ns_object, "alloc") is True
