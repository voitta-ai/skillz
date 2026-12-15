# CPU of the JVM's Java threads, from
#   jfr print --events jdk.ThreadCPULoad <file>
#
# usage: jfr print --events jdk.ThreadCPULoad rec.jfr | awk -v cpus=16 -f jfr-thread-cpu.awk | sort -k2 -nr
#
# jdk.ThreadCPULoad is emitted per Java thread every period (10 s under the default and profile
# settings), as a percentage of the whole machine. Each thread's FIRST event in a recording covers
# time from before the recording started (in one run it showed the JIT compiler threads at seven
# cores for one period), so it is dropped. Threads that are not Java threads (GC workers, the VM
# thread) emit nothing; compare the total with jfr-cpuload.awk's JVM figure to size them.
#
# Prints the average total over the periods seen, and per thread group (digits folded to N).
/^jdk\.ThreadCPULoad \{/ { ins = 1; next }
ins && /startTime = / { ts = $3; next }
ins && /user = / { v = $3; sub(/%/, "", v); u = v; next }
ins && /system = / { v = $3; sub(/%/, "", v); s = v; next }
ins && /eventThread = / {
	n = $0; sub(/^[^"]*"/, "", n); sub(/".*/, "", n)
	id = $0; sub(/.*javaThreadId = /, "", id); sub(/\).*/, "", id)
	next
}
ins && /^\}/ {
	ins = 0
	if (!(id in first)) { first[id] = 1; next }
	tot += u + s
	g = n
	gsub(/[0-9]+/, "N", g)
	grp[g] += u + s
	period[substr(ts, 1, 7)] = 1
}
END {
	k = 0
	for (p in period) k++
	if (!k) { print "no usable jdk.ThreadCPULoad events"; exit 1 }
	printf "total %.3f%% of machine over %d periods", tot / k, k
	if (cpus) printf " = %.3f cores", tot / k / 100 * cpus
	printf "\n"
	for (g in grp) printf "group %.3f%% %s\n", grp[g] / k, g
}
