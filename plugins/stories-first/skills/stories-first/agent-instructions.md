Stories first. Before you change what a person can do in this product:
1. Find the feature's page in stories/, or write one from stories/TEMPLATE.md.
2. Change the page first. Compare the change with every other story, also on open branches.
   When two conflict, or a step asks for something too early, write it under "Questions". Never pick a side yourself.
3. Show the product owner only what changed, in plain words, with the conflicts. Build nothing before they approve the wording.
   Record the date after "Confirmed:".
4. Build it with its tests. Put the example's number in the test's name: test("LN2.2 ...").
5. For a rule about money, privacy or who may do what: break it in a throwaway copy, and see a test fail because of it. Never commit the broken version.
6. Run: git fetch && node story-check.mjs. List the gaps that are left in the pull request.
7. A story is "Done" only after the product owner has tried it by hand.
Numbers never change and are never used again. Bring technical questions to the technical lead, never to the product owner.
