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

### Result (2026-12-23)

**The gate holds: all eleven rules.** The rules were committed before the run, as `7d6a442`; the branch was rebased
later, with their text unchanged. The stack was built from that commit, whose services were those of #353. The copy was
equal to its source on six row counts and on a checksum of its passports before it was migrated. Its ingestion process
reported itself not ready, since the stub gateway has no route of the corpus's embedding profile; the gate loads no
document.

| # | Rule | Read |
|---|---|---|
| 1 | The campaign closes | `completed`, 237 s after its start |
| 2 | Every node is brought over | 1,276 of 1,276: 1,193 concepts, 63 communities, 20 domains |
| 3 | Nothing else is left | 1,276 passports, none of another node |
| 4 | The binding moves | the corpus binds the shipped profile |
| 5 | No other work starts | two jobs, both succeeded at the first attempt |
| 6 | The graph stands still | epoch 63 and the served run are the saved ones |
| 7 | Summaries stand still | 50 rows equal: 48 `fresh`, 2 `failed` |
| 8 | Membership stands still | no node moved |
| 9 | Criterion 1 | 1,193 concepts, 0 differences |
| 10 | Criterion 2 | 83 communities and domains, none with a capped member, 0 differences |
| 11 | The contracts | the maps' 283 nodes and 52 nodes' details (the rule asked for 45), no violation |

**Two corrections of the reading, none of a rule.** The first reading of rule 10 failed for the 20 domains and for no
community. The script had taken a domain's members from `community_members_v1`, which lists a concept under its level-1
community alone (document 10 §8). With the members taken through `parent_id` it holds. Later the page was opened on the
copy to look at the panel, and opening a node asks for its summary: the stub model wrote two texts, after rule 7 had
been read. The two rows were removed, the description process was stopped so that reading the page writes nothing, and
the rules were read again: eleven of eleven. A last reading made rules 9 and 11 stricter, with `capped`, each answer's
status and a missing profile among what they compare: eleven of eleven. The campaign itself ran once.

**A criterion the rules left out.** The plan also asks that no call of a model is recorded. The rules above say only
that no paid model can be reached. Read afterwards, the gateway's log holds two chat requests, both of the visit just
named, more than a minute after the campaign had closed, and both answered by the stub. The campaign made none.

**Reading it again.** [`tools/compose/passports.py`](../../tools/compose/passports.py) reads rules 2, 3, 9 and 10 on
any quiet corpus, and on the copy it gives the figures above. The other rules compare with a state saved before the
campaign, texts of summaries among it, so their script stays outside the repository. After the run the reviews of #350
to #353 changed code: a map node says whether its counts are lower bounds (`entity_counts_partial`), and an incomplete
passport profile fails at once. Neither changes what a passport holds, and the campaign was not run again.

**A second count.** A reviewer recounted rules 2 to 5, 9 and 10 with queries of their own, written before reading the
script: no difference, in the 336,204 stored rows either.

**Reported.**

- *Time.* The concepts took 222.6 s for 1,193 nodes, 0.19 s each; in the corpus's own journal this job takes 40.8 s at
  the median and 208.2 s at the most, over 63 epochs that each refresh a part of the concepts. The communities took
  11.4 s, against 7.5 s and 10.2 s. A `repassport` therefore holds this corpus for about four minutes.
- *What a full refresh moved.* 818 of the 1,193 concepts had been refreshed by the newest epoch, 375 earlier.

  | Concepts with | Refreshed by the newest epoch | Refreshed earlier | All |
  |---|---:|---:|---:|
  | another order of top terms | 475 | 313 | 788 (66 %) |
  | another set of top terms | 245 | 213 | 458 (38 %) |
  | other representative chunks, or another order | 0 | 17 | 17 (1.4 %) |
  | other leading entities, or another order | 0 | 100 | 100 (8.4 %) |

  The chunks and the entities moved only where a concept had waited for a refresh. The order of terms moved in both
  groups, in 83 % of those that had waited and in 58 % of the others. The likely reason in the others is the approximation
  [06 §7.2](../ssd/services/06-description-reconciliation-ssd.md#72-passports-of-concepts-descriptionrefresh_concepts)
  describes: a job ranks a concept's terms before the later concepts' counts have moved the totals. That was inferred
  from the text, not tested. No community's or domain's terms or chunks changed; 6 of the 83 have other leading entities
  or another order of them.
- *The cap.* No concept reaches 5,000 entities, so no profile is `capped` and the cut was not exercised here. The margin
  is thin: the largest concept holds 4,993, the next 4,852. One more batch may cap the largest, and the figures of its
  community and domain are lower bounds from then on, marked as such. `node_entities` holds 336,204 rows in 48 MB.
- *Leading names as built against those by distinct chunks*, medians, of a node's eight. The eight are ranked over all
  types from the summed counts, by the profile's rule; a profile itself stores five a type:

  | Level | Shared | Least shared | Own names, built and exact | Hubs, built and exact |
  |---|---:|---:|---|---|
  | domains | 7 | 4 | 7 and 7 | 4 and 3 |
  | communities | 6 | 0 | 7 and 7 | 0 and 1 |

  Of the five a profile stores for a type, 4 are shared at domains and 3 at communities (types with five or more). The
  figures of domains are those measured before the build. The medians hide a tail: 19 of the 63 communities and 2 of
  the 20 domains share four names of eight or fewer with the exact list. A chunk that several member concepts hold
  counts once for each, and that moves the order.
- *Density over the domains.* Every type varies widely between domains:

  | Type | Least | Median | Most |
  |---|---:|---:|---:|
  | T1 | 0.102 | 1.063 | 3.200 |
  | T2 | 0 | 0.874 | 1.817 |
  | T3 | 0 | 0.666 | 1.868 |
  | T4 | 0 | 0.225 | 0.664 |
  | T5 | 0 | 0.103 | 1.289 |
  | T6 | 0 | 0.032 | 0.368 |
- *More than one type.* 1,798 of the 89,963 entities with a mention (2.0 %) are mentioned under more than one, by the
  labels of their mentions.
- *The map's response*, over the readings, one request each. 33 to 80 ms and 30 KB for the 20 domains, 26 to 45 ms and
  131 KB for the 63 communities, 94 to 126 ms and 306 KB for the 200 largest concepts, which is the answer's
  limit. The lookup of 300 nodes' documents on this copy, without the planner's statistics, took 8.3 s before it was
  fenced in #353 and 34 ms after.
- *The page.* The panels of a community and two topics were opened in a headless browser: the table is laid out as a
  table, and no figure is marked as a lower bound.

**Seen while reading the page.** One thing named in two languages is two entities, since the corpus resolves names by
exact form. Its two names then stand side by side in a table and count apart. This is how the resolution profile works,
and nothing in this milestone changes it.

**Open for the owner:** do the cards tell the domains apart? A2 starts on that answer.
