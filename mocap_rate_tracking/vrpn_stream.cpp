// Print every VRPN frame of one Motive rigid body to stdout, one CSV row per frame.
//
// mocap_rate_tracking.py starts this program and reads its output. It only
// listens to Motive; it never sends anything. Stop it with Ctrl+C.
//
// Usage: vrpn_stream <body>@<Motive PC IP>
// Row:   stamp,receive,x,y,z,qx,qy,qz,qw
//   stamp    time Motive took the frame (s, Motive PC clock)
//   receive  time this computer got the frame (s, this computer's monotonic clock)
//   x, y, z  position (m); qx, qy, qz, qw  orientation (quaternion)
#include <vrpn_Tracker.h>

#include <chrono>
#include <csignal>
#include <cstdio>
#include <thread>

static volatile std::sig_atomic_t stop_requested = 0;

static double now_s() {
  return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

static void on_signal(int) { stop_requested = 1; }

static void VRPN_CALLBACK on_pose(void *, const vrpn_TRACKERCB t) {
  printf("%.6f,%.6f,%.5f,%.5f,%.5f,%.6f,%.6f,%.6f,%.6f\n", t.msg_time.tv_sec + t.msg_time.tv_usec * 1e-6,
         now_s(), t.pos[0], t.pos[1], t.pos[2], t.quat[0], t.quat[1], t.quat[2], t.quat[3]);
  fflush(stdout);
}

int main(int argc, char **argv) {
  if (argc < 2) {
    fprintf(stderr, "usage: %s <body>@<Motive PC IP>\n", argv[0]);
    return 1;
  }
  std::signal(SIGINT, on_signal);
  std::signal(SIGTERM, on_signal);
  vrpn_Tracker_Remote tracker(argv[1]);
  tracker.register_change_handler(nullptr, on_pose);
  while (!stop_requested) {
    tracker.mainloop();  // read every 1 ms, so frames at 120 Hz are not bunched
    std::this_thread::sleep_for(std::chrono::milliseconds(1));
  }
  return 0;
}
