// PER's answers, one a line on stdin, through KeptConfig.h; after each what a permission reader has. For sitl/per.
//   get STATUS REVISION SCHEMA HEX | get none | changed | put STATUS REVISION | put none     ("-": empty)
#include "KeptConfig.h"

#include <iostream>
#include <sstream>

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    using namespace ivx::config;
    Kept k({"t07", "sitl", argv[1]}, [](const std::string& b) { return !b.empty(); });
    const char* names[] = {"Unread", "Proven", "Absent", "Away", "Foreign", "Rewound"};
    for (std::string line; std::getline(std::cin, line);) {
        std::istringstream in(line);
        std::string op, first;
        in >> op >> first;
        uint64_t revision = 0;
        std::string schema, bytes;
        if (op == "changed") k.changed();
        else if (op == "get" && first == "none") k.read(std::nullopt);
        else if (op == "get" && in >> revision >> schema >> bytes) k.read(Snapshot{uint32_t(std::stoul(first)), revision, schema == "-" ? "" : schema, bytes == "-" ? "" : bytes});
        else if (op == "put" && first == "none") k.written(std::nullopt);
        else if (op == "put" && in >> revision) k.written(Reply{uint32_t(std::stoul(first)), revision});
        else return 2;
        std::cout << names[int(k.state())] << ' ' << (k.value() ? *k.value() : "-") << std::endl;
    }
}
