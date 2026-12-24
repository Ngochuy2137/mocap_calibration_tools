// Record every VRPN frame of one Motive rigid body to a CSV file, until Ctrl+C.
//
// Use it to check the quality of the mocap data that reaches this computer,
// for example while someone throws the box. It reads VRPN directly, so it does
// not need ROS or vrpn_mocap. It only listens; it never sends anything.
//
// Usage: mocap_record <body>@<Motive PC IP> [output.csv]
// Example: build/mocap_record box@192.168.1.10
//
// CSV columns (one row per frame):
//   stamp    time Motive took the frame (s, Motive PC clock)
//   receive  time this computer got the frame (s, this computer's monotonic clock)
//   x, y, z  position (m)
//   qx, qy, qz, qw  orientation (quaternion)
// The two clocks are not synchronised, so only differences inside one column
// have a meaning (frame gaps), plus the change of (receive - stamp) (jitter).
#include <vrpn_Tracker.h>

#include <chrono>
#include <csignal>
#include <cstdio>
#include <ctime>
#include <string>
#include <thread>

static volatile std::sig_atomic_t stop_requested = 0;
static FILE *out = nullptr;
static long frames_total = 0;
static long frames_this_second = 0;

static double now_s() {
  return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

static void on_signal(int) { stop_requested = 1; }

static void VRPN_CALLBACK on_pose(void *, const vrpn_TRACKERCB t) {
  fprintf(out, "%.6f,%.6f,%.5f,%.5f,%.5f,%.6f,%.6f,%.6f,%.6f\n",
          t.msg_time.tv_sec + t.msg_time.tv_usec * 1e-6, now_s(),
          t.pos[0], t.pos[1], t.pos[2], t.quat[0], t.quat[1], t.quat[2], t.quat[3]);
  frames_total++;
  frames_this_second++;
}

int main(int argc, char **argv) {
  if (argc < 2) {
    fprintf(stderr, "usage: %s <body>@<Motive PC IP> [output.csv]\n", argv[0]);
    return 1;
  }
  std::string path;
  if (argc >= 3) {
    path = argv[2];
  } else {
    char name[64];
    std::time_t t = std::time(nullptr);
    std::strftime(name, sizeof(name), "mocap_record_%Y%m%d_%H%M%S.csv", std::localtime(&t));
    path = name;
  }
  out = fopen(path.c_str(), "w");
  if (!out) {
    fprintf(stderr, "cannot write %s\n", path.c_str());
    return 1;
  }
  fprintf(out, "stamp,receive,x,y,z,qx,qy,qz,qw\n");
  std::signal(SIGINT, on_signal);
  std::signal(SIGTERM, on_signal);

  vrpn_Tracker_Remote tracker(argv[1]);
  tracker.register_change_handler(nullptr, on_pose);
  printf("Recording %s to %s. Press Ctrl+C to stop.\n", argv[1], path.c_str());
  printf("Frames per second (expected about 120; 0 means Motive sends nothing):\n");
  fflush(stdout);

  double next_print = now_s() + 1.0;
  while (!stop_requested) {
    tracker.mainloop();  // read every 1 ms, like vrpn_mocap with update_freq 1000
    std::this_thread::sleep_for(std::chrono::milliseconds(1));
    if (now_s() >= next_print) {
      printf("%ld ", frames_this_second);
      fflush(stdout);
      frames_this_second = 0;
      next_print += 1.0;
    }
  }
  fclose(out);
  printf("\nSaved %ld frames to %s\n", frames_total, path.c_str());
  return 0;
}
