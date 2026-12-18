# XAC Permission Lab

Run `python3 simulator.py` to open the local web interface. Python 3 and its standard library are sufficient. The program keeps synthetic content and permissions in memory. Ctrl-C stops the server.

## Independent experiments

Use the site picker at the top to visit each workspace. Switching retains each site's edits, links and history until the process exits. **Reset this site** restores only the current example.

| Site | Experiment |
| --- | --- |
| Research workspace | Redundant individual grant on Projects / Study / Protocol.txt |
| Museum collections | Approved exception on Catalogue / Loans / Overseas / Loan agreement.txt |
| Journal editorial board | Missing group grant on Submissions / Issue 12 / Review queue / Manuscript.txt |
| City planning | Excess editing rights on the Consultations library |
| Coastal observatory | Stale permission scope on Field records / Buoys |

## Sharing

Select a document or folder as Owner. **Grant access** assigns Read or Edit to a simulated user or group. On an inheriting item it first copies the current grants into an independent scope. **Create link** generates a local URL. Copy its address or open it as Guest and use **View as** to simulate a recipient. Links apply to the selected item and descendants that inherit through it. A child with a unique scope forms a boundary.

Anyone links accept Guest. Organisation links require a named member. Specific people links target the selected recipient. Existing access links provide navigation only. Read and Edit links can be revoked individually without changing direct grants. Share links are usable only with the running local instance. Site reset invalidates that site's links.

The persona picker is a research control. This simulator does not implement Microsoft authentication, email delivery, tenant-wide policies, or SharePoint API compatibility. Its scope and link rules are explicit simulation assumptions.

## Python experiments

Import Site from simulator, e.g. `Site(scenario="Stale folder permissions")`. Use reasons(user, item, action, token), change(actor, item, operation), share_link(actor, item, audience, role, recipient), and score(). The Python attributes site.policy and site.events provide the scenario policy and change history for experiments. Run `python3 -m unittest -v` for regression tests.
