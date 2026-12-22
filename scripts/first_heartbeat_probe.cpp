// Can AirSim miss the ONE heartbeat PX4 sends when it connects?                   (SIM-68)
//
// Uses the REAL MavLinkCom library. A TCP client plays PX4: it connects and at once sends a
// heartbeat and one command, exactly once each, as SimulatorMavlink::send() and run() do. The
// server side is AirSim's MavLinkMultirotorApi::createMavEthernetConnection, in either order:
//
//   after    acceptTcp(), then subscribe()      upstream
//   before   subscribe(), then acceptTcp()      patches/cosys-airsim/0013
//
// "never" = the heartbeat reached no handler; that bring-up would be dead for good.
// "stuck" = it reached the handler only after another message arrived: a missed wake-up.
//
//   M=vendor/Cosys-AirSim/MavLinkCom
//   g++ -O2 -std=c++17 -pthread -I$M/include -I$M/common_utils -I$M scripts/first_heartbeat_probe.cpp \
//       $M/common_utils/*.cpp $M/src/*.cpp $M/src/impl/*.cpp $M/src/serial_com/{TcpClientPort,UdpClientPort,SerialPort,SocketInit,wifi}.cpp \
//       -o /tmp/heartbeat_probe
//   /tmp/heartbeat_probe after 2000; /tmp/heartbeat_probe before 2000      # exit 1 if any was lost
#include <arpa/inet.h>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <netinet/tcp.h>
#include <string>
#include <sys/socket.h>
#include <thread>
#include <unistd.h>

#include "MavLinkConnection.hpp"
#include "MavLinkMessages.hpp"
using namespace mavlinkcom;

// MAVLink 2 frame with its checksum, so the test does not lean on the code under test.
static uint16_t crc(uint16_t c, uint8_t b)
{
    b ^= c & 0xff;
    b ^= b << 4;
    return (c >> 8) ^ (b << 8) ^ (b << 3) ^ (b >> 4);
}
static std::string frame(uint8_t seq, uint32_t id, std::string payload, uint8_t extra)
{
    std::string f{ char(0xFD), char(payload.size()), 0, 0, char(seq), 1, 1, char(id), char(id >> 8), char(id >> 16) };
    f += payload;
    uint16_t c = 0xffff;
    for (size_t i = 1; i < f.size(); i++) c = crc(c, uint8_t(f[i]));
    c = crc(c, extra);
    return f + char(c & 0xff) + char(c >> 8);
}

int main(int argc, char** argv)
{
    using namespace std::chrono_literals;
    const bool before = argc > 1 && std::string(argv[1]) == "before";
    const int trials = argc > 2 ? std::atoi(argv[2]) : 1000;
    const std::string heartbeat = frame(0, 0, std::string("\0\0\0\0\0\x0c\0\0\x03", 9), 50);
    const std::string command = frame(1, 76, std::string(33, '\x01'), 152);
    int never = 0, stuck = 0;

    for (int t = 0; t < trials; t++) {
        const int port = 20000 + t % 20000;
        std::atomic<int> beats{ 0 };
        std::atomic_bool finish{ false }, nudge{ false };
        std::thread px4([&] {
            int s = -1;
            sockaddr_in a{};
            a.sin_family = AF_INET;
            a.sin_port = htons(uint16_t(port));
            a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
            while (true) { // PX4 retries until the simulator accepts
                s = socket(AF_INET, SOCK_STREAM, 0);
                if (connect(s, (sockaddr*)&a, sizeof a) == 0) break;
                close(s);
                std::this_thread::sleep_for(200us);
            }
            int one = 1;
            setsockopt(s, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
            if (send(s, heartbeat.data(), heartbeat.size(), MSG_NOSIGNAL) < 0) std::perror("send");
            if (send(s, command.data(), command.size(), MSG_NOSIGNAL) < 0) std::perror("send");
            while (!finish) {
                if (nudge.exchange(false)) (void)!send(s, command.data(), command.size(), MSG_NOSIGNAL);
                std::this_thread::sleep_for(200us);
            }
            close(s);
        });

        auto con = std::make_shared<MavLinkConnection>();
        auto listen = [&] { con->subscribe([&](std::shared_ptr<MavLinkConnection>, const MavLinkMessage& m) {
            if (m.msgid == 0) beats++; }); };
        if (before) listen();
        con->acceptTcp("hil", "127.0.0.1", port);
        if (!before) listen();

        auto wait = [&](int ms) { for (int i = 0; i < ms * 5 && !beats; i++) std::this_thread::sleep_for(200us); };
        wait(100);
        if (!beats) {
            nudge = true; // a later message wakes a stuck delivery thread, but cannot bring back a lost one
            wait(100);
            beats ? stuck++ : never++;
        }
        finish = true;
        px4.join();
        con->close();
    }
    std::printf("%s: %d connections, heartbeat never delivered %d, stuck until the next message %d\n",
                before ? "subscribe before accept" : "subscribe after accept (upstream)", trials, never, stuck);
    return never || stuck ? 1 : 0;
}
