// SPDX-License-Identifier: Apache-2.0
/*
 * /init of the CPU 0 hot-plug probe (20261220-up-cpu-mpidr, rows U1 to
 * U3): prints what Linux's PSCI driver said at boot, takes CPU 1 off and
 * back on (control), then tries to take CPU 0 off, and powers off.
 *
 * Lines: "PSCI-LOG: <kernel line>" for each kernel line naming PSCI's
 * Trusted OS or MIGRATE_INFO, then
 * "HOTPLUG-PROBE: cpu1_off=A cpu1_on=B cpu0_off=C", each 0 or -errno.
 * If Linux crashes taking CPU 0 off, the HOTPLUG-PROBE line never comes.
 *
 * Built static: aarch64-linux-gnu-gcc -static -O2
 */
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/klog.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <unistd.h>

static char buf[1 << 17];

static int put(const char *path, const char *val)
{
	int fd = open(path, O_WRONLY);
	int r = 0;

	if (fd < 0)
		return -errno;
	if (write(fd, val, strlen(val)) < 0)
		r = -errno;
	close(fd);
	return r;
}

int main(void)
{
	int n, a, b, c;
	char *line, *save = NULL;

	mkdir("/sys", 0555);
	mount("sysfs", "/sys", "sysfs", 0, NULL);
	n = klogctl(3 /* SYSLOG_ACTION_READ_ALL */, buf, (int)sizeof(buf) - 1);
	if (n > 0) {
		buf[n] = '\0';
		for (line = strtok_r(buf, "\n", &save); line;
		     line = strtok_r(NULL, "\n", &save))
			if (strstr(line, "Trusted OS") ||
			    strstr(line, "MIGRATE_INFO"))
				printf("PSCI-LOG: %s\n", line);
	}
	fflush(stdout);
	a = put("/sys/devices/system/cpu/cpu1/online", "0");
	b = put("/sys/devices/system/cpu/cpu1/online", "1");
	c = put("/sys/devices/system/cpu/cpu0/online", "0");
	printf("HOTPLUG-PROBE: cpu1_off=%d cpu1_on=%d cpu0_off=%d\n", a, b, c);
	fflush(stdout);
	sync();
	sleep(1); /* let the console drain (20261114-console-drain) */
	reboot(RB_POWER_OFF);
	return 0;
}
