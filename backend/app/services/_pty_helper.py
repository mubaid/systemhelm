"""Minimal post-exec PTY helper spawned via subprocess.Popen (no fork() in parent).

Invoked after `_posixsubprocess` has already called setsid(), setgroups(),
setgid(), setuid(), chdir(), and execve() cleanly in C. Attaches stdin (the
slave PTY) as the controlling terminal and execs an interactive bash shell.
"""

import fcntl
import os
import termios


def main() -> None:
    try:
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    except OSError:
        pass
    os.execv("/bin/bash", ["/bin/bash", "-i"])


if __name__ == "__main__":
    main()
