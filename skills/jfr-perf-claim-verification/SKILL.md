---
name: jfr-perf-claim-verification
description: |
  Check a JDK Flight Recorder (JFR) claim about a code path's CPU cost ("method X is N% of CPU
  samples", "K times the baseline per request"). Record a canary pod and a control pod at the
  same time, then convert samples to CPU as a floor and an estimate. Use when: (1) a
  performance PR or report cites JFR sample shares as CPU cost; (2) you must run `jcmd JFR.start`
  in a production Kubernetes pod without copying environment variables, system properties or JVM
  arguments out of it; (3) you compare per-request cost between two pods that carry different
  load; (4) inclusive counts from `jfr print` come out low or zero; (5) the code path calls JNI
  (compression, crypto), whose CPU the Java samples cannot see.
author: Claude Code
version: 1.0.0
date: 2026-12-11
source: https://github.com/voitta-ai/skillz
source_file: skills/jfr-perf-claim-verification/SKILL.md
---

# JFR performance-claim verification

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file: `skills/jfr-perf-claim-verification/SKILL.md`).
> Updates go through the repo's worktree + PR workflow - open an issue,
> branch, PR.

## Problem

A JFR recording counts **samples**, not CPU. Take a claim such as "the new serializer is 8% of the
JVM's CPU samples and takes twice the samples per request of the old one". It can be right about
samples and still overstate the CPU. Checking it on production pods can also leak secrets. Four
things go wrong:

1. **The raw file carries secrets.** By default JFR records environment variables
   (`jdk.InitialEnvironmentVariable`), system properties (`jdk.InitialSystemProperty`), security
   properties (`jdk.InitialSecurityProperty`), JVM arguments (`jdk.JVMInformation`) and process
   command lines (`jdk.SystemProcess`). A raw `.jfr` copied off the pod carries all of them.
2. **`jfr print` shows 5 frames per stack by default.** It drops every frame more than five calls
   above the leaf, so inclusive counts come out low or zero.
3. **Java samples are not CPU.** The execution sampler works on elapsed-time intervals and samples
   only threads running Java code (JEP 509). In the verified run its samples covered only about 22%
   of Java-thread CPU, on both pods alike. So a share of samples is not a share of CPU. JFR gives a
   code path's CPU cost as a floor plus an estimate, with no ceiling.
4. **Pods with different load can sample at different rates.** JFR samples at most 5 Java threads
   per tick (JDK 21 and 25), and above that cap per-request sample counts are biased.

## Context / Trigger Conditions

- A PR description, review or design doc quotes a JFR percentage as CPU cost. Or it gives a
  "K times per request" figure between two builds.
- A canary runs the new code next to control pods that run the old code on the same instance
  type.
- The image is a full JDK with `jcmd`. If `jcmd` is not found in the container, the image lacks the
  JDK tools. Stop and ask before injecting a debug container.
- You have approval to exec into the pods. A recording is a production action:
  `settings=profile` adds overhead while it runs.

## Solution

### 1. Preflight, per pod

```bash
K="kubectl --context <ctx> -n <ns>"
$K exec <pod> -c <container> -- jcmd -l              # the app JVM, usually PID 1 (empty under -XX:-UsePerfData; `jcmd 1` still works)
$K exec <pod> -c <container> -- jcmd 1 JFR.check     # want: "No available recordings."
$K exec <pod> -c <container> -- df -h /tmp           # room for the raw file
```

Raw files were 140-230 MB for 10 minutes in the verified run. Also check the pod's
ephemeral-storage limit: a pod that writes past it is evicted.

Pick a control pod on the canary's instance type. Prefer one whose JVM is about as old and whose
share of traffic is about the same, on the same node if you can. Note each pod's JVM uptime and
request rate. Report any difference beside the per-request figures, and do not use it to explain a
gap you did not measure. Record both pods at the same time, because traffic mix and load change by
the hour.

### 2. Record both pods at once, with the secret-bearing events off

```bash
OFF='jdk.InitialEnvironmentVariable#enabled=false jdk.InitialSecurityProperty#enabled=false jdk.InitialSystemProperty#enabled=false jdk.JVMInformation#enabled=false jdk.SystemProcess#enabled=false'
for p in <canary-pod> <control-pod>; do
  $K exec $p -c <container> -- jcmd 1 JFR.start name=check settings=profile duration=600s \
    filename=/tmp/check.jfr $OFF &
done
wait
```

`jcmd 1 help JFR.start` lists `event-setting=value` where the JDK supports it (verified on
JDK 21). A setting for an event the JDK does not have only prints `Warning! The .jfc
option/setting '...' doesn't exist.`, and the recording starts. So "Started recording" proves
nothing about the settings. Prove that they took:

```bash
$K exec <pod> -c <container> -- jcmd 1 JFR.check name=check verbose=true \
  | grep -A1 -E 'jdk\.(InitialEnvironmentVariable|InitialSecurityProperty|InitialSystemProperty|JVMInformation|SystemProcess|ExecutionSample)\)'
# each secret-bearing event listed must show enabled=false; jdk.ExecutionSample shows the period
```

- **`enabled=true` on a secret-bearing event.** The setting did not take. A typo in its name looks
  like this. `JFR.stop name=check` writes the raw file to the `filename` you gave at start, with
  that event in it. Stop the recording, delete `/tmp/check.jfr` and fix the settings before you
  start again.
- **No line for one of the five.** This JDK does not have that event. `jdk.InitialSecurityProperty`
  is not on every JDK.

`settings=profile` samples Java stacks every 10 ms and `settings=default` every 20 ms. Write down
the `period=` that `JFR.check` shows for `jdk.ExecutionSample` on each pod, and use it wherever a
step below says "period". Do not assume 10 ms: the copy from step 3 does not hold it. With
`duration`, the JVM stops the recording and writes the file itself.

### 3. Copy out only the CPU events

After the recording ends, do this for each pod:

```bash
$K exec $p -c <container> -- jcmd 1 JFR.check    # want: no recording left
$K exec $p -c <container> -- nice -n 19 jfr -J-Xmx1g scrub \
  --include-events 'jdk.ExecutionSample,jdk.NativeMethodSample,jdk.CPULoad,jdk.ThreadCPULoad,jdk.CPUInformation,jdk.ContainerConfiguration' \
  /tmp/check.jfr /tmp/check-scrubbed.jfr
$K exec $p -c <container> -- wc -c /tmp/check-scrubbed.jfr
$K exec $p -c <container> -- cat /tmp/check-scrubbed.jfr > $p.jfr    # no -t: a TTY corrupts binary output
wc -c $p.jfr                                                           # must match the pod's count
$K exec $p -c <container> -- rm -f /tmp/check.jfr /tmp/check-scrubbed.jfr
```

- **Check the copy.** `jfr summary` lists every event type, most with Count 0 (185 rows, 8
  nonzero, on JDK 21). Every row with a nonzero Count must be one of those events,
  `jdk.Checkpoint` or `jdk.Metadata`:
  `jfr summary <pod>.jfr | awk '$1 ~ /^jdk\./ && $2 > 0'`.
- **Expect keyword hits on names.** A scan such as `strings <pod>.jfr | grep -i` finds
  `jvmArguments` and `InitialEnvironmentVariable`. These are type and field names in each chunk's
  metadata, not values.
- **Leave the JVM's folder.** After the recording, the JVM keeps an empty repository folder in
  `/tmp`. It belongs to the JVM.
- **Take the window from the recording.** Read Start and Duration from `jfr summary` (printed in
  UTC), not from your clock.

### 4. Count inclusive samples for like-for-like frames

```bash
jfr print --events jdk.ExecutionSample --stack-depth 64 <pod>.jfr \
  | awk -v frames='com.example.Codec.encodeJson com.example.Codec.encodeProto' -f scripts/jfr-frames.awk
```

- **Use `--stack-depth 64`.** It matches the recording's default `stackdepth`. A deeper stack loses
  frames only on the root side, so a frame near the leaf still counts. "cut" counts those stacks.
- **Compare whole paths.** On each build, take the whole path that turns the same input into
  bytes, not one inner call. In the verified run, the whole new path took 1.72 times the samples
  per request of the whole old path. Against the old path's inner `toByteArray` alone, it took
  3.00 times. The claim's 2.05 times sat between the two, and the claim did not say which frames
  it counted.
- **To check "P% of X is Y called from Z", use a chain.** `X+Y+Z` counts samples whose stack holds
  X, Y and Z, and `X+Y-Z` those that hold X and Y but not Z. A chain tests which frames a stack
  holds, not their order: a stack in which Y calls Z also matches `X+Y+Z`. If Z can also sit below
  Y, read some matching stacks to check the order.
- **To rank leaf frames, use the `self` lines.**
- **Check zeros.** An entry marked `[never sampled: <frame>]` is a true zero or a mistyped name.
  Check the name before reporting zero.

### 5. Check that both pods' samples are on one scale

- **The per-tick cap.** JFR samples at most 5 Java threads (and 1 native thread) per period:
  `MAX_NR_OF_JAVA_SAMPLES` in `jfrThreadSampler.cpp`, in jdk21u and jdk25u. Average samples per
  tick = total / (duration / period), with the period from step 2. Near 5, the busier pod is
  undersampled. A histogram of samples per printed millisecond shows the same:

  ```bash
  jfr print --events jdk.ExecutionSample --stack-depth 1 <pod>.jfr \
    | awk '/startTime = /{c[$3]++} END{for(k in c) h[c[k]]++; for(n in h) print n, h[n]}' | sort -n
  ```

- **Samples per JVM CPU-second.** Get the JVM's CPU from `jdk.CPULoad` with
  `scripts/jfr-cpuload.awk`, passing `-v cpus=` from `jdk.CPUInformation` hwThreads. Use the JVM's
  CPU, not the container's: the container can hold other processes, such as a native helper daemon.
  If samples per JVM CPU-second match across the pods, raw samples per request compare fairly.
- **The CPU count.** This step was verified only without a CPU limit, where
  `jdk.ContainerConfiguration` shows `cpuQuota = -1` and `effectiveCpuCount` equals `hwThreads`.
  Under a CPU quota, find out which count `jdk.CPULoad` is relative to before you use either.

### 6. Measure how much CPU the samples see

```bash
jfr print --events jdk.ThreadCPULoad <pod>.jfr | awk -v cpus=<n> -f scripts/jfr-thread-cpu.awk | sort -k2 -nr
```

- **Coverage.** Coverage = samples x period / Java-thread CPU time. The script drops each thread's
  first `ThreadCPULoad` event, which covers time before the recording.
- **GC and VM threads.** The JVM total from `jfr-cpuload.awk`, minus the Java-thread total, is the
  CPU of GC and VM threads.
- **JNI work stays unmeasured.** `NativeMethodSample` cannot cost it. Under profile settings it
  takes one thread per 20 ms, and threads idling in native waits fill that slot: 29,850 of 30,000
  possible in the verified run. Say that JNI compression or crypto is unmeasured.

### 7. Normalize per request: a floor and an estimate

- **Count requests over the exact window.** Take each pod's own request counter over the window. A
  load-balancer metric counts only the requests that pass through it.
- **Check the request mix.** Compare it by route and by caller. The per-request figures assume both
  pods see the same mix.
- **Compute two figures.** For the frames of step 4, with share = frame samples / all samples:
  - **Fully sampled, a floor:** frame samples x period / requests. Time the samples missed in the
    frame's own code (dropped stack walks, time outside Java code) can only add to it. It is a
    floor only in expectation, give or take the counting noise (about 1/sqrt(samples)). It also
    needs two conditions. First, the frame's work must not run in step with the sampler's ticks.
    Second, threads in Java code must be on a CPU: the sampler picks threads by their Java state,
    so a thread that the OS has preempted or that a CPU quota has throttled is still sampled. On
    saturated cores or under a quota, samples x period can exceed the CPU. A difference of two floors is not a
    floor.
  - **Proportional, an estimate:** share x JVM CPU per request. It holds if the frame's code is
    sampled at the pod's average rate. If it spends more of its time unsampled than the average, it
    costs more than this.
- **Report a floor and an estimate, not a range.** Nothing in JFR caps the cost from above. Only a
  measurement outside JFR can do that, such as an A/B of container CPU per request. Set the claim's
  figure against both.
- **Do not explain the gap without measuring it.** Call the gap between samples and CPU
  "unexplained" unless you measured where it goes.

## Verification

- **Settings.** `JFR.check verbose=true` shows `enabled=false` on both pods for every
  secret-bearing event it lists (five on a JDK that has `jdk.InitialSecurityProperty`), before the
  recording ends.
- **Period.** `JFR.check` shows the same `jdk.ExecutionSample` period on both pods. If it does not,
  the pods are on different scales: see "When the scales differ".
- **Copy.** In `jfr summary` of each copy, every row with a nonzero Count is an included event,
  `jdk.Checkpoint` or `jdk.Metadata`. The byte counts match on both sides.
- **Cleanup.** `JFR.check` reports no recordings afterwards, and the files are gone from `/tmp`.
- **Steady samples.** Per-minute sample counts are steady. If the first minute is an outlier,
  drop it.
- **Scale.** Samples per JVM CPU-second agree across the pods, or the report says they do not.
- **CPU count.** JVM CPU from `jdk.CPULoad` is at or below the container's CPU over the same
  window (1.21 against 1.32 cores in the verified run). If it is above, the CPU count is wrong.
- **Mix.** The request mix agrees across the pods.

## Example

Verified on 2026-12-11 with JDK 21.0.6 (Corretto): two pods on the same 16-vCPU instance type, 10
minutes, profile settings. The canary wrote log records with a new JSON serializer; the control
pod used protobuf. A PR made two claims:

- The JSON builder was 8.4% of CPU samples, at 2.05 times protobuf's samples per request.
- A rewrite that removes 63-66% of the builder's time would save "about 5% of sampled CPU".

Two frames are counted on the canary. The builder is the claim's frame. The whole serializer
path, the builder plus the codec's Java part, is like-for-like with the control's whole protobuf
path. Each figure below names which one it uses.

| | canary | control |
|---|---:|---:|
| requests/s | 1,392 | 2,646 |
| JVM CPU (`jdk.CPULoad`) | 1.21 cores, 0.868 ms/req | 1.94 cores, 0.732 ms/req |
| Java samples | 15,358 | 24,241 |
| average samples per 10 ms tick | 0.26 | 0.40 |
| samples per JVM CPU-second | 21.2 | 20.9 |
| Java-thread CPU seen by samples | 22.6% | 21.8% |
| GC and VM threads, share of JVM CPU | 6.0% | 4.4% |
| JSON builder, share of samples | 7.64% | - |
| whole serializer path, share of samples | 7.86% | 5.50% |
| whole serializer path, samples per million requests | 1,445 | 840 |

- **The share.** The builder was 7.64% of samples, against the claim's 8.4% (recorded at a
  different hour).
- **The per-request ratio.** Against the control's whole protobuf path, the whole JSON path took
  1.72 times the samples per request, and the builder alone 1.67 times. Against protobuf's
  `toByteArray` alone, the two took 3.00 and 2.91 times. The claim said 2.05 times.
- **The ratio held, the CPU did not.** The cap did not bind and the two pods sampled on one scale,
  so the per-request ratio held. But samples saw only about 22% of Java-thread CPU. For the whole
  JSON path against the whole protobuf path:
  - Fully sampled, the gap was +0.83% of the control's JVM CPU per request: 1,445 against 840
    samples per million requests, at 10 ms each. Each figure is a floor. Their difference is one
    only if both paths are sampled at the same rate. The pods' matching scale supports that but
    does not prove it.
  - The estimate was +3.8% if coverage was uniform: 7.86% x 0.868 ms against 5.50% x 0.732 ms.
  - JNI compression comes on top and was not measured.
  - The only ceiling came from outside JFR. An A/B of container CPU per request, which includes the
    compression, showed no change beyond its 4-5% hourly noise.
- **The claimed saving.** It applies to the builder alone. The builder's fully sampled time was
  1.62% of the canary's JVM CPU, so removing 63-66% of it saves at least 1.0%, as a floor in
  expectation: the pod used 1.21 of 16 cores, with no CPU limit. About 5% (7.64% x
  0.63-0.66) holds only if coverage was uniform.
- **A false JIT spike.** The canary's JIT threads looked like seven cores. That was only their
  first `ThreadCPULoad` event.

## Notes

- **Approval.** Run this only with approval for a production exec.
- **A/B evidence.** Note the recording window in any A/B evidence: profile settings add overhead
  to both pods while the recording runs.
- **When the scales differ.** If samples per JVM CPU-second differ between the pods, do not compare
  raw samples per request. Use the proportional figure and say why.
- **JDK 25 and later.** `jdk.CPUTimeSample` (JEP 509, experimental, Linux) samples by CPU time. Not
  tried here; it may narrow the gap between the floor and the estimate of step 7.

## References

- OpenJDK `jfrThreadSampler.cpp`, which defines the per-tick caps:
  https://github.com/openjdk/jdk21u/blob/master/src/hotspot/share/jfr/periodic/sampling/jfrThreadSampler.cpp
  and https://github.com/openjdk/jdk25u/blob/master/src/hotspot/share/jfr/periodic/sampling/jfrThreadSampler.cpp
- The `jfr` tool (print, summary, scrub), JDK 21 man page source:
  https://github.com/openjdk/jdk21u/blob/master/src/jdk.jfr/share/man/jfr.1
- `jcmd` and `JFR.start`: https://docs.oracle.com/en/java/javase/21/docs/specs/man/jcmd.html
- JEP 509, JFR CPU-Time Profiling (Experimental): https://openjdk.org/jeps/509
