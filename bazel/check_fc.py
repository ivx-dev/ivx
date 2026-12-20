"""Build-only compatibility check for the two Artheia output profiles."""
import sys
from pathlib import Path

from google.protobuf.descriptor_pb2 import FileDescriptorSet


def schema(path, package):
    model = FileDescriptorSet.FromString(path.read_bytes())
    types = {}
    for unit in model.file:
        if unit.syntax != "proto3" or unit.package != package:
            raise ValueError(f"unexpected schema {unit.name} in {path}")
        for enum in unit.enum_type:
            # gen-fc qualifies each value, unlike proto emit.
            prefix = enum.name + "_" if package == "system_ivxapi" else ""
            for value in enum.value:
                value.name = value.name.removeprefix(prefix)
            types[enum.name] = enum
        for msg in unit.message_type:
            for field in msg.field:
                if field.type_name:
                    field.type_name = field.type_name.removeprefix(f".{package}.")
            types[msg.name] = msg
    return types


def main(reference, fc, lock):
    expected = schema(reference, "system.ivxapi")
    generated = schema(fc, "system_ivxapi")
    for name in sorted(expected.keys() | generated.keys()):
        if generated.get(name) != expected.get(name):
            raise ValueError(f"gen-fc disagrees with locked proto emit for {name}")
    print('#pragma once\n#include "lib/ivxapi_codecs.hh"')
    for line in lock.read_text().splitlines():
        if line.startswith("message "):
            _, name, dispatch, *_ = line.split()
            native = "system_ivxapi_" + name
            print(f"static_assert(theia::runtime::codec_service_id<{native}>() == {dispatch});")
            print(f"static_assert({native}_size <= 4096);")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
