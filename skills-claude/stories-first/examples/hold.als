sig Member {}
var sig Promised, Checked, Took in Member {}

fun counts : set Member { Promised & Checked }           // HD1.2
pred mustWait[m: Member] { some counts - m }             // HD1.3

pred promise[m: Member] {                                // HD1.1
  no counts and m not in Promised
  Promised' = Promised + m and Checked' = Checked and Took' = Took
}
pred cardChecked[m: Member] {                            // HD1.2
  m not in Checked
  Checked' = Checked + m and Promised' = Promised and Took' = Took
}
pred take[m: Member] {                                   // HD1.4
  no Took and m in counts and not mustWait[m]
  Took' = Took + m and Promised' = Promised and Checked' = Checked
}
pred nothing { Promised' = Promised and Checked' = Checked and Took' = Took }

fact { no Promised + Checked + Took
       always (nothing or some m: Member | promise[m] or cardChecked[m] or take[m]) }

run oneTakesIt { eventually some Took } for 2
check someoneCanTakeIt { always (some counts implies some m: counts | not mustWait[m]) } for 2
