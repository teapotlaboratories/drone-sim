// SIM-67: does AirSim's ScheduledExecutor ever freeze for good under lockstep?
//
// Drives the REAL header the way MavLinkMultirotorApi does: the physics callback calls
// pauseForTime(1), and a second thread answers with pause(false), like PX4's actuator reply.
// A healthy executor always ticks again, at worst after the 1 s timer. No tick for 3 s is the
// permanent freeze. No Unreal, PX4 or GPU needed.
//
//   H=<plugin>/Source/ThirdParty/AirSimAirLib/include/common/common_utils
//   g++ -O2 -std=c++17 -pthread -I "$H" scripts/lockstep_race_probe.cpp -o /tmp/race_probe
//   /tmp/race_probe 60        # seconds; exit 1 if it froze
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <thread>

struct Utils // the header uses this without including it
{
    static void cleanupThread(std::thread& th)
    {
        if (th.joinable()) th.join();
    }
};
#include "ScheduledExecutor.hpp"

int main(int argc, char** argv)
{
    using namespace std::chrono;
    const int seconds_to_run = argc > 1 ? std::atoi(argv[1]) : 60;
    std::atomic<uint64_t> sent{ 0 };
    std::atomic_bool done{ false };
    common_utils::ScheduledExecutor executor;

    executor.initialize([&](uint64_t) {
        sent++;                    // the sensor message goes out...
        executor.pauseForTime(1);  // ...then physics waits for the reply
        return true; }, 20000);
    executor.setFrameNumber(0);

    std::thread px4([&] {
        uint64_t answered = 0;
        unsigned jitter = 1;
        while (!done) {
            if (sent == answered) continue;
            answered = sent;
            jitter = jitter * 1103515245u + 12345u;
            for (volatile unsigned i = 0; i < (jitter >> 16) % 4000; i = i + 1) {}
            executor.pause(false);
        }
    });

    executor.start();
    const auto begin = steady_clock::now();
    auto last_tick = begin;
    uint64_t last = 0, stalls = 0;
    int rc = 0;
    while (steady_clock::now() - begin < seconds(seconds_to_run)) {
        std::this_thread::sleep_for(milliseconds(50));
        const auto now = steady_clock::now();
        if (sent != last) {
            if (now - last_tick > milliseconds(700)) stalls++; // the 1 s timer rescued it
            last = sent;
            last_tick = now;
        }
        else if (now - last_tick > seconds(3)) {
            rc = 1;
            break;
        }
    }
    std::printf("%s after %.1f s: %llu steps, %llu one-second recoveries, paused=%d\n",
                rc ? "FROZEN" : "ok", duration<double>(steady_clock::now() - begin).count(),
                (unsigned long long)last, (unsigned long long)stalls, (int)executor.isPaused());
    done = true;
    px4.join();
    executor.stop();
    return rc;
}
