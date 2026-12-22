cmake_minimum_required(VERSION 3.16)
project(ivx_t02_client CXX)
# PLT-COM-T02's client against the pinned upstream schema. RADIO_PROTO is the
# fetched and hash-checked radio.proto (scripts/sitl-grpc).
set(CMAKE_CXX_STANDARD 17)
find_package(PkgConfig REQUIRED)
pkg_check_modules(GRPCPP REQUIRED IMPORTED_TARGET grpc++ protobuf)
find_program(PROTOC protoc REQUIRED)
find_program(GRPC_CPP_PLUGIN grpc_cpp_plugin REQUIRED)
get_filename_component(proto_dir "${RADIO_PROTO}" DIRECTORY)
set(gen "${CMAKE_CURRENT_BINARY_DIR}")
add_custom_command(
  OUTPUT ${gen}/radio.pb.cc ${gen}/radio.pb.h ${gen}/radio.grpc.pb.cc ${gen}/radio.grpc.pb.h
  COMMAND ${PROTOC} -I ${proto_dir} --cpp_out=${gen} --grpc_out=${gen}
          --plugin=protoc-gen-grpc=${GRPC_CPP_PLUGIN} ${RADIO_PROTO}
  DEPENDS ${RADIO_PROTO})
add_executable(t02-client client.cc ${gen}/radio.pb.cc ${gen}/radio.grpc.pb.cc)
target_include_directories(t02-client PRIVATE ${gen})
target_link_libraries(t02-client PRIVATE PkgConfig::GRPCPP)
