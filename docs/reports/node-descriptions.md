# Node descriptions: the gates of increments A1 and A2 (issues #342, #348)

The plan is [`docs/plans/node-descriptions.md`](../plans/node-descriptions.md). Each gate's rules are written here with
their date before its first run. The report gives counts and codes only: no name, title or text of the corpus.

## Gate A1: entity profiles under a `repassport`

### Rules (2026-12-23, before the first run)

**Corpus.** A copy of the lifelong demonstration's database ([report](lifelong-demo.md)), taken by a dump, restored in
a Compose project of its own that is built from this milestone's branch. The copy is migrated from 0038 to 0039. Its
gateway is the stub stack's, without a provider's key, so nothing in the project can reach a paid model. The original
stack is read once and not otherwise touched.

**Run.** The state is saved: every passport, every summary, the newest job, epoch and run. One `repassport` to the
shipped passport profile is then started through the coordinator's API. When it has closed, the rules are read.

| # | Rule | Passes when |
|---|---|---|
| 1 | The campaign closes | its status is `completed` |
| 2 | Every node is brought over | the passport of every active concept and of every active community of the served run is of the new profile |
| 3 | Nothing else is left | no passport of another node exists |
| 4 | The binding moves | the corpus binds the new profile |
| 5 | No other work starts | the jobs created since the saved state are the two refreshes, both succeeded |
| 6 | The graph stands still | the newest epoch and the served run are the saved ones |
| 7 | Summaries stand still | every summary row equals its saved one, its time stamp aside |
| 8 | Membership stands still | `member_count` and `members_sketch` of every node equal the saved ones |
| 9 | Criterion 1 | every active concept has a profile that equals, in every field, a count made from the contract views alone: zero differences |
| 10 | Criterion 2 | for every community without a capped member, each type's `entities` equals the distinct entities of its members' chunks, counted from the views: zero differences |
| 11 | The contracts | the map of each level and a sample of 45 nodes' details validate against the navigation contract, their passports against the description contract |

The gate passes when all eleven hold.

**Reported, deciding nothing:** each refresh's time beside the corpus's journal; the share of nodes whose top terms or
representative chunks changed (a recount reads today's totals and means, which have moved since a node was last
refreshed, so equality is not a rule); concepts at the cap and the rows stored; a community's leading names as built
against those by distinct chunks, with hubs and own names among them (a name is a node's own when at least half of the
chunks that mention it lie in the node); each type's density over the domains; forms that carry more than one type; the
map's response time and size by level.

The owner then reads the cards on the page: do they tell the domains apart.
