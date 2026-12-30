# JVM CPU over a recording, from
#   jfr print --events jdk.CPULoad <file>
#
# usage: jfr print --events jdk.CPULoad rec.jfr | awk -v cpus=16 -f jfr-cpuload.awk
#
# jdk.CPULoad (one event a second under the default and profile settings) gives jvmUser, jvmSystem
# and machineTotal as percentages of the whole machine. `cpus` is the machine's CPU count
# (jdk.CPUInformation hwThreads); with it the JVM's average CPU is also printed in cores. Verified
# without a CPU limit only (jdk.ContainerConfiguration cpuQuota = -1, effectiveCpuCount = hwThreads):
# under a CPU quota, check which count jdk.CPULoad is relative to first.
/^jdk\.CPULoad \{/ { ins = 1; next }
ins && /jvmUser = / { v = $3; sub(/%/, "", v); u += v; next }
ins && /jvmSystem = / { v = $3; sub(/%/, "", v); s += v; next }
ins && /machineTotal = / { v = $3; sub(/%/, "", v); m += v; next }
ins && /^\}/ { n++; ins = 0 }
END {
	if (!n) { print "no jdk.CPULoad events"; exit 1 }
	printf "events %d  jvmUser %.3f%%  jvmSystem %.3f%%  machineTotal %.3f%%\n", n, u / n, s / n, m / n
	if (cpus) printf "jvm cores %.3f\n", (u + s) / n / 100 * cpus
}
