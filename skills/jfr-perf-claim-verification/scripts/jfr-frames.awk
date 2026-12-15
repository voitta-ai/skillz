# Inclusive sample counts per frame, from
#   jfr print --events jdk.ExecutionSample --stack-depth 64 <file>
#
# usage:
#   jfr print --events jdk.ExecutionSample --stack-depth 64 rec.jfr \
#     | awk -v frames='com.example.Codec.encode com.example.Codec.encode+com.example.Esc.quote-com.example.Doc.write' \
#           -f jfr-frames.awk
#
# Each entry of `frames` is a frame name (package.Class.method, no argument list), or a chain
# A+B-C: samples whose stack holds A and B but not C. A sample counts once per entry however often
# a frame recurs in its stack.
#
# Prints: total samples; "cut", the samples whose stack was printed with "..." (deeper than
# --stack-depth or than the recording's stackdepth; only root-side frames are lost, so frames near
# the leaf still count); samples per minute; "incl <entry> <count> <percent of total>", marked
# "[never sampled: <frame>]" for a frame of the entry that no sample holds (a true zero or a
# mistyped name); and "self <count> <leaf frame>" for every leaf frame (sort -k2 -nr for the top
# ones). With no samples at all it prints a message and exits 1.
BEGIN {
	np = split(frames, pats, " ")
	for (i = 1; i <= np; i++) {
		p = pats[i]
		gsub(/\+/, " + ", p)
		gsub(/-/, " - ", p)
		nt[i] = split(p, t, " ")
		for (j = 1; j <= nt[i]; j++) {
			tok[i, j] = t[j]
			if (j % 2 == 1) want[t[j]] = 1
		}
	}
}
/^jdk\.ExecutionSample \{/ { ins = 1; leaf = ""; cut = 0; minute = ""; split("", seen); next }
ins && /^[ \t]*startTime = / { split($3, hm, ":"); minute = hm[1] ":" hm[2]; next }
ins && /^[ \t]*stackTrace = \[/ { inst = 1; next }
inst && /^[ \t]*\]/ { inst = 0; next }
inst {
	f = $0
	sub(/^[ \t]+/, "", f)
	if (f == "...") { cut = 1; next }
	sub(/\(.*/, "", f)
	if (leaf == "") leaf = f
	if (f in want) { seen[f] = 1; ever[f] = 1 }
	next
}
ins && /^\}/ {
	total++
	permin[minute]++
	self[leaf]++
	if (cut) cuts++
	for (i = 1; i <= np; i++) {
		ok = (tok[i, 1] in seen)
		for (j = 2; j < nt[i]; j += 2) {
			if (tok[i, j] == "+") ok = ok && (tok[i, j + 1] in seen)
			else ok = ok && !(tok[i, j + 1] in seen)
		}
		if (ok) incl[i]++
	}
	ins = 0
	next
}
END {
	if (!total) { print "no jdk.ExecutionSample events"; exit 1 }
	printf "total %d\ncut %d\n", total, cuts
	for (m in permin) printf "minute %s %d\n", m, permin[m]
	for (i = 1; i <= np; i++) {
		printf "incl %s %d %.2f%%", pats[i], incl[i], 100 * incl[i] / total
		# A frame no sample holds is a true zero or a mistyped name; say which to check.
		for (j = 1; j <= nt[i]; j += 2) if (!(tok[i, j] in ever)) printf "  [never sampled: %s]", tok[i, j]
		printf "\n"
	}
	for (f in self) printf "self %d %s\n", self[f], f
}
